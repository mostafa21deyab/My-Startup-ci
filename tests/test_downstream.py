import asyncio
import json
from urllib.request import urlopen

from asyncua import ua

from embodiq.collector import collect
from embodiq.simulator import NAMESPACE, conveyor, update
from embodiq.store import Store
import embodiq.store as storage
from test_dashboard import dashboard
from test_observations import endpoint, eventually  # noqa: F401 (endpoint is a fixture)


def evidence(url):
    with urlopen(url + "/api/evidence") as response:
        return json.load(response)


async def test_downstream_block_and_recovery_are_investigable_after_reopening(tmp_path, endpoint):
    path = tmp_path / "downstream.sqlite"
    stop = asyncio.Event()
    async with conveyor(endpoint, scenario="downstream") as nodes:
        task = asyncio.create_task(collect(path, endpoint, stop=stop))
        try:
            with dashboard(path) as url:
                await eventually(lambda: evidence(url)["live"]["sources"] and
                                 evidence(url)["live"]["sources"][0]["machine"]["state"] == "running")
                await update(nodes, 3, scenario="downstream")
                await eventually(lambda: any(row["signal"] == "ParcelCount" and row["value_json"] == "3"
                                             for row in evidence(url)["latest"]))
                await update(nodes, 4, scenario="downstream")
                await eventually(lambda: evidence(url)["live"]["sources"][0]["machine"]["state"] == "blocked")
                blocked = evidence(url)
                source = blocked["investigation"]["sources"][0]
                explanation = source["explanations"][-1]
                assert explanation["kind"] == "downstream_interlock"
                reports = {row["id"]: row for row in source["observations"]}
                assert {reports[key]["signal"] for key in explanation["evidence_ids"]} == {
                    "Running", "DownstreamAvailable", "FaultCode"}
                assert "simulator rule" in explanation["label"]
                assert "motor failure" not in explanation["label"].lower()
                with urlopen(url + "/api/observations/" + str(explanation["evidence_ids"][0])) as response:
                    assert json.load(response)["decoded_datavalue"]["status_code"] == 0
                await update(nodes, 6, scenario="downstream")
                await eventually(lambda: any(row["signal"] == "MotorTemperature" and row["value_json"] == "35.0"
                                             for row in evidence(url)["latest"]))
                assert next(row for row in evidence(url)["latest"] if row["signal"] == "ParcelCount")["value_json"] == "3"
                await update(nodes, 7, scenario="downstream")
                await eventually(lambda: evidence(url)["live"]["sources"][0]["machine"]["state"] == "running")
                await eventually(lambda: any(row["signal"] == "ParcelCount" and row["value_json"] == "4"
                                             for row in evidence(url)["latest"]))
        finally:
            stop.set()
            await asyncio.wait_for(task, 8)
    with dashboard(path) as url:
        source = evidence(url)["investigation"]["sources"][0]
        assert any(item["kind"] == "downstream_interlock" for item in source["explanations"])
        assert {row["signal"] for row in source["observations"]} >= {"DownstreamAvailable", "ParcelCount"}


def test_page_presents_rule_explanations_separately_from_observations(tmp_path):
    with dashboard(tmp_path / "missing.sqlite") as url:
        with urlopen(url + "/evidence") as response:
            page = response.read().decode()
    assert "Rule explanations" in page
    assert "Parcel counter" in page


def test_delivered_subscription_start_reports_can_support_a_later_interlock(tmp_path, monkeypatch):
    path = tmp_path / "initial-reports.sqlite"
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    store = Store(path)
    store.diagnostic("sim", "local", "collector_started", "Starting collection")
    now[0] = "2026-11-02T10:00:01+00:00"
    for signal, value in (("Running", True), ("DownstreamAvailable", True), ("FaultCode", 0)):
        store.observe("sim", "local", NAMESPACE, signal, signal,
                      ua.DataValue(ua.Variant(value)), session_id="session")
    now[0] = "2026-11-02T10:00:02+00:00"
    store.diagnostic("sim", "local", "subscribed", "Subscription completed", "session")
    now[0] = "2026-11-02T10:00:03+00:00"
    for signal in ("DownstreamAvailable", "Running"):
        store.observe("sim", "local", NAMESPACE, signal, signal,
                      ua.DataValue(ua.Variant(False)), session_id="session")
    store.close()
    with dashboard(path) as url:
        source = evidence(url)["investigation"]["sources"][0]
    assert len(source["explanations"]) == 1
    assert source["explanations"][0]["recorded_at"] == "2026-11-02T10:00:03+00:00"


def test_interlock_requires_usable_reports_outside_gaps_and_counter_discontinuities_stay_explicit(tmp_path, monkeypatch):
    path = tmp_path / "uncertainty.sqlite"
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    store = Store(path)

    def report(signal, value, session, status=ua.StatusCodes.Good):
        store.observe("sim", "local", NAMESPACE, signal, signal,
                      ua.DataValue(ua.Variant(value), StatusCode=ua.StatusCode(status)), session_id=session)

    store.diagnostic("sim", "local", "subscribed", "Initial session", "one")
    for signal, value in (("Running", False), ("DownstreamAvailable", False), ("FaultCode", 0), ("ParcelCount", 3)):
        report(signal, value, "one")
    with dashboard(path) as url:
        assert len(evidence(url)["investigation"]["sources"][0]["explanations"]) == 1
        now[0] = "2026-11-02T10:00:01+00:00"
        store.diagnostic("sim", "local", "coverage_interrupted", "Detected gap", "one")
        for signal, value in (("Running", False), ("DownstreamAvailable", False), ("FaultCode", 0)):
            report(signal, value, "one")
        assert len(evidence(url)["investigation"]["sources"][0]["explanations"]) == 1
        now[0] = "2026-11-02T10:00:02+00:00"
        store.diagnostic("sim", "local", "subscribed", "Recovered session", "two")
        report("Running", False, "two")
        report("FaultCode", 0, "two")
        report("DownstreamAvailable", False, "two", ua.StatusCodes.BadSensorFailure)
        report("ParcelCount", 0, "two")
        assert len(evidence(url)["investigation"]["sources"][0]["explanations"]) == 1
        report("DownstreamAvailable", False, "two", ua.StatusCodes.UncertainDataSubNormal)
        assert len(evidence(url)["investigation"]["sources"][0]["explanations"]) == 1
        now[0] = "2026-11-02T10:00:03+00:00"
        report("DownstreamAvailable", False, "two")
        assert len(evidence(url)["investigation"]["sources"][0]["explanations"]) == 2
        report("ParcelCount", 5, "two")
        report("ParcelCount", 1, "two")
        source = evidence(url)["investigation"]["sources"][0]
        assert [item["kind"] for item in source["counter_events"]] == ["counter_session", "counter_reset"]
        assert "no negative throughput" in source["counter_events"][-1]["label"]
        with urlopen(url + "/api/evidence?limit=3") as response:
            limited = json.load(response)["investigation"]
        assert limited["window"]["truncated"] is True
        assert limited["sources"][0]["explanations"] == []
    store.close()
