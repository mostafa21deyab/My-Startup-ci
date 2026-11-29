import asyncio
from datetime import timedelta
import json
import sqlite3
import subprocess
import sys
from urllib.request import urlopen

from asyncua import ua

import embodiq.investigation as investigation
import embodiq.store as storage
from embodiq.collector import collect
from embodiq.simulator import conveyor
from embodiq.simulator import NAMESPACE
from embodiq.store import Store
from test_dashboard import dashboard
from test_observations import endpoint, eventually  # noqa: F401 (endpoint is a fixture)


def read_live(url):
    with urlopen(url + "/api/evidence") as response:
        return json.load(response)["live"]


def test_historical_subscription_is_not_live_health(tmp_path):
    path = tmp_path / "history.sqlite"
    store = Store(path)
    store.observe("sim", "local", NAMESPACE, "Running", "Running", ua.DataValue(ua.Variant(True)))
    store.diagnostic("sim", "local", "subscribed", "Historical subscription")
    store.close()
    with dashboard(path) as url:
        source = read_live(url)["sources"][0]
    assert source["collection"]["state"] == "unavailable"
    assert source["machine"]["state"] == "unknown"


async def test_real_subscription_establishes_live_reported_state(tmp_path, endpoint):
    path = tmp_path / "live.sqlite"
    stop = asyncio.Event()
    async with conveyor(endpoint):
        task = asyncio.create_task(collect(path, endpoint, stop=stop))
        try:
            with dashboard(path) as url:
                await eventually(lambda: read_live(url)["sources"] and
                                 read_live(url)["sources"][0]["collection"]["state"] == "connected", timeout=4)
                await eventually(lambda: read_live(url)["sources"][0]["machine"]["state"] == "running")
                source = read_live(url)["sources"][0]
                assert source["session_id"]
                assert source["machine"]["label"] == "Running (reported)"
                assert len(source["machine"]["evidence_ids"]) == 2
        finally:
            stop.set()
            await asyncio.wait_for(task, 8)


def test_recovery_awaits_usable_session_reports_and_keeps_earlier_gap(tmp_path, monkeypatch):
    path = tmp_path / "recovery.sqlite"
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    monkeypatch.setattr(investigation, "utc_now", lambda: now[0])
    store = Store(path)
    def event(kind, session):
        store.diagnostic("sim", "local", kind, "Scenario event", session)
    def report(signal, value, session, status=ua.StatusCodes.Good):
        store.observe("sim", "local", NAMESPACE, signal, signal,
                      ua.DataValue(ua.Variant(value), StatusCode=ua.StatusCode(status)), session_id=session)
    event("subscribed", "old")
    event("collector_heartbeat", "old")
    report("Running", True, "old")
    report("FaultCode", 0, "old")
    with dashboard(path) as url:
        assert read_live(url)["sources"][0]["machine"]["state"] == "running"
        now[0] = "2026-11-02T10:01:00+00:00"
        event("coverage_interrupted", "old")
        assert read_live(url)["sources"][0]["collection"]["state"] == "lost"
        assert read_live(url)["sources"][0]["machine"]["state"] == "unknown"
        now[0] = "2026-11-02T10:02:00+00:00"
        event("subscribed", "recovered")
        event("collector_heartbeat", "recovered")
        recovered = read_live(url)["sources"][0]
        assert recovered["collection"]["state"] == "connected"
        assert recovered["machine"]["reason"] == "awaiting_data"
        for status in (ua.StatusCodes.BadSensorFailure, ua.StatusCodes.UncertainDataSubNormal):
            report("Running", True, "recovered", status)
            report("FaultCode", 0, "recovered")
            assert read_live(url)["sources"][0]["machine"]["reason"] == "unusable_evidence"
        report("Running", False, "recovered")
        assert read_live(url)["sources"][0]["machine"]["state"] == "stopped"
        report("FaultCode", 42, "recovered")
        assert read_live(url)["sources"][0]["machine"]["fault_code"] == 42
        report("FaultCode", 0, "recovered")
        report("Running", True, "recovered")
        assert read_live(url)["sources"][0]["machine"]["state"] == "running"
        with urlopen(url + "/api/evidence") as response:
            gap = json.load(response)["investigation"]["sources"][0]["gaps"][0]
        assert gap["start"] == "2026-11-02T10:01:00+00:00"
        assert gap["end"] == "2026-11-02T10:02:00+00:00"
        assert gap["machine_state"] == "unknown"
    store.close()


def test_liveness_expiry_and_unchanged_signals_are_distinct(tmp_path, monkeypatch):
    path = tmp_path / "expiry.sqlite"
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    monkeypatch.setattr(investigation, "utc_now", lambda: now[0])
    store = Store(path)
    for signal, value in (("Running", True), ("FaultCode", 0)):
        store.observe("sim", "local", NAMESPACE, signal, signal,
                      ua.DataValue(ua.Variant(value)), session_id="session")
    store.diagnostic("sim", "local", "subscribed", "Scenario", "session")
    store.diagnostic("sim", "local", "collector_heartbeat", "Scenario", "session")
    with dashboard(path) as url:
        initial = read_live(url)["sources"][0]["machine"]["evidence_ids"]
        now[0] = "2026-11-02T10:00:07+00:00"
        stale = read_live(url)["sources"][0]
        assert stale["collection"]["state"] == "stale"
        assert stale["machine"]["state"] == "unknown"
        store.diagnostic("sim", "local", "collector_heartbeat", "Still monitoring unchanged signals", "session")
        current = read_live(url)["sources"][0]
        assert current["collection"]["state"] == "connected"
        assert current["machine"]["state"] == "running"
        assert current["machine"]["evidence_ids"] == initial
    store.close()


async def test_abrupt_collector_exit_expires_without_a_shutdown_report(tmp_path, endpoint, monkeypatch):
    path = tmp_path / "crash.sqlite"
    Store(path).close()
    async with conveyor(endpoint):
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "collect", "--db", str(path),
                                    "--endpoint", endpoint], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            with dashboard(path) as url:
                await eventually(lambda: read_live(url)["sources"] and
                                 read_live(url)["sources"][0]["machine"]["state"] == "running")
                heartbeat = read_live(url)["sources"][0]["collection"]["last_heartbeat_at"]
                process.kill()
                process.wait(timeout=5)
                later = investigation.parse_time(heartbeat) + timedelta(seconds=7)
                monkeypatch.setattr(investigation, "utc_now", lambda: later.isoformat())
                stale = read_live(url)["sources"][0]
                assert stale["collection"]["state"] == "stale"
                assert stale["machine"]["state"] == "unknown"
                with urlopen(url + "/api/evidence") as response:
                    assert not any(event["kind"] == "collector_stopped" for event in json.load(response)["diagnostics"])
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)


def test_page_separates_live_assessment_from_recorded_history(tmp_path):
    with dashboard(tmp_path / "missing.sqlite") as url:
        with urlopen(url + "/evidence") as response:
            page = response.read().decode()
    assert "Live assessment" in page
    assert "Historical connection records do not establish" in page


def test_live_reports_do_not_cross_source_or_signal_identity(tmp_path):
    path = tmp_path / "identities.sqlite"
    store = Store(path)
    for source in ("line-a", "line-b"):
        store.diagnostic(source, "local", "subscribed", "Scenario", "session")
        for signal, value in (("Running", True), ("FaultCode", 0)):
            store.observe(source, "local", NAMESPACE, signal, signal,
                          ua.DataValue(ua.Variant(value)), session_id="session")
    store.diagnostic("line-a", "local", "collector_heartbeat", "Monitoring line-a only", "session")
    with dashboard(path) as url:
        sources = {source["source"]: source for source in read_live(url)["sources"]}
        assert sources["line-a"]["machine"]["state"] == "running"
        assert sources["line-b"]["machine"]["state"] == "unknown"
        store.observe("line-a", "local", "another-namespace", "another-running-node", "Running",
                      ua.DataValue(ua.Variant(False)), session_id="session")
        sources = {source["source"]: source for source in read_live(url)["sources"]}
        assert sources["line-a"]["machine"]["reason"] == "conflicting_evidence"
    store.close()


def test_old_saved_database_remains_read_only_inspectable(tmp_path):
    path = tmp_path / "legacy.sqlite"
    store = Store(path)
    store.observe("sim", "local", NAMESPACE, "Running", "Running", ua.DataValue(ua.Variant(True)))
    store.diagnostic("sim", "local", "subscribed", "Legacy diagnostic")
    store.close()
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE observations DROP COLUMN session_id")
        db.execute("ALTER TABLE collection_diagnostics DROP COLUMN session_id")
    before = path.read_bytes()
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence") as response:
            payload = json.load(response)
        assert payload["latest"][0]["value_json"] == "true"
        assert payload["live"]["sources"][0]["machine"]["state"] == "unknown"
        with urlopen(url + "/api/workspace") as response:
            workspace = json.load(response)
        assert workspace["sources"][0]["observations"][0]["value_json"] == "true"
        assert workspace["events"] == []
    assert path.read_bytes() == before
