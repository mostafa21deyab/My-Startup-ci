from contextlib import contextmanager
from datetime import datetime, timezone
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from asyncua import ua

import embodiq.store as storage
from embodiq.dashboard import make_server
from embodiq.simulator import NAMESPACE
from embodiq.store import Store, read_rows


@contextmanager
def dashboard(path, **options):
    server = make_server(path, 0, **options)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_http_empty_evidence_does_not_create_database(tmp_path):
    path = tmp_path / "missing.sqlite"
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence") as response:
            payload = json.load(response)
            assert response.headers["Cache-Control"] == "no-store"
        assert payload["available"] is False
        assert payload["latest"] == payload["recent"] == payload["diagnostics"] == []
        with urlopen(url) as response:
            assert b"Live board" in response.read()
    assert not path.exists()


def test_http_workspace_exposes_recorded_faults_without_treating_stops_as_failures(tmp_path):
    path = tmp_path / "recorded.sqlite"
    store = Store(path)
    for source, signal, value in [("line-a", "Running", False),
                                   ("line-a", "FaultCode", 7),
                                   ("line-b", "Running", False)]:
        store.observe(source, "opc.tcp://" + source, NAMESPACE, signal, signal,
                      ua.DataValue(ua.Variant(value)), "2026-11-02T10:00:00+00:00")
    store.close()
    before = path.read_bytes()
    with dashboard(path) as url:
        with urlopen(url + "/api/workspace") as response:
            workspace = json.load(response)
        assert workspace["mode"] == "recorded"
        assert len(workspace["events"]) == 1
        event = workspace["events"][0]
        assert (event["kind"], event["source"], event["evidence_ids"]) == ("fault", "line-a", [2])
        assert event["title"] == "Fault code 7 reported"
        assert event["location"] is None
        assert workspace["live"]["sources"][0]["machine"]["state"] == "unknown"
        assert {source["source"] for source in workspace["sources"]} == {"line-a", "line-b"}
    assert path.read_bytes() == before


def test_http_workspace_keeps_gaps_quality_and_rule_interpretations_source_scoped(tmp_path, monkeypatch):
    path = tmp_path / "workspace.sqlite"
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    store = Store(path)
    for signal, value in (("Running", False), ("DownstreamAvailable", False), ("FaultCode", 0)):
        store.observe("sim", "local", NAMESPACE, signal, signal, ua.DataValue(ua.Variant(value)), session_id="one")
    now[0] = "2026-11-02T10:00:01+00:00"
    store.diagnostic("other", "other-endpoint", "coverage_interrupted", "Connection lost")
    now[0] = "2026-11-02T10:00:02+00:00"
    store.diagnostic("other", "other-endpoint", "subscribed", "Restored")
    store.observe("other", "other-endpoint", NAMESPACE, "Running", "Running",
                  ua.DataValue(ua.Variant(None), StatusCode=ua.StatusCode(ua.StatusCodes.BadSensorFailure)))
    store.close()
    with dashboard(path) as url:
        with urlopen(url + "/api/workspace") as response:
            workspace = json.load(response)
        events = {item["kind"]: item for item in workspace["events"]}
        assert set(events) == {"rule", "coverage", "quality"}
        assert events["rule"]["source"] == "sim"
        assert events["rule"]["evidence_ids"] == [1, 2, 3]
        assert "simulator rule" in events["rule"]["title"]
        assert events["coverage"]["source"] == "other"
        assert events["coverage"]["end"] == now[0]
        assert events["coverage"]["evidence_ids"] == []
        assert "unknown" in events["coverage"]["summary"].lower()
        assert events["quality"]["evidence_ids"] == [4]
        with urlopen(url + "/api/workspace?limit=1") as response:
            bounded = json.load(response)
        assert bounded["window"]["truncated"] is True
        assert not any(item["kind"] == "rule" for item in bounded["events"])


def test_http_workspace_and_detailed_evidence_are_shareable_and_read_only(tmp_path):
    path = tmp_path / "absent.sqlite"
    with dashboard(path) as url:
        with urlopen(url + "/?view=incidents&event=fault-1&q=line-a&kind=fault") as response:
            page = response.read().decode()
        assert 'aria-label="Workspace navigation"' in page
        assert 'src="/workspace.js"' in page
        with urlopen(url + "/evidence?observation=1") as response:
            assert b"Timeline and missing coverage" in response.read()
        with urlopen(url + "/api/workspace") as response:
            workspace = json.load(response)
        assert workspace["available"] is False
        assert workspace["events"] == workspace["sources"] == []
        for query in ("?limit=0", "?start=bad"):
            with pytest.raises(HTTPError) as error:
                urlopen(url + "/api/workspace" + query)
            assert error.value.code == 400
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url + "/api/workspace", data=b"{}", method="POST"))
        assert error.value.code == 501
    assert not path.exists()


def test_http_reads_latest_and_recent_quality_and_rejects_writes(tmp_path):
    path = tmp_path / "evidence.sqlite"
    store = Store(path)
    for name, value in [("Running", True), ("FaultCode", 0)] + [("MotorTemperature", 30.0 + i) for i in range(25)]:
        store.observe("conveyor-sim", "opc.tcp://127.0.0.1:4840/embodiq/", NAMESPACE,
                      "ns=2;s=" + name, name, ua.DataValue(ua.Variant(value)))
    store.observe("conveyor-sim", "opc.tcp://127.0.0.1:4840/embodiq/", NAMESPACE,
                  "ns=2;s=MotorTemperature", "MotorTemperature",
                  ua.DataValue(ua.Variant(None), StatusCode=ua.StatusCode(ua.StatusCodes.BadSensorFailure)))
    store.diagnostic("conveyor-sim", "local", "coverage_interrupted", "Test interruption")
    store.close()
    before = read_rows(path, "observations", 1000)
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence") as response:
            payload = json.load(response)
        assert len(payload["recent"]) == 20
        assert {r["signal"] for r in payload["latest"]} == {"Running", "FaultCode", "MotorTemperature"}
        latest = payload["latest"][0]
        assert latest["status_code"] == ua.StatusCodes.BadSensorFailure
        assert latest["value_json"] == "null"
        assert latest["source_timestamp"] is None
        assert payload["diagnostics"][0]["kind"] == "coverage_interrupted"
        for request, status in [(Request(url + "/api/evidence", method="POST", data=b"{}"), 501),
                                (url + "/missing", 404)]:
            with pytest.raises(HTTPError) as error:
                urlopen(request)
            assert error.value.code == status
    assert read_rows(path, "observations", 1000) == before


@pytest.mark.parametrize("route", ["/api/evidence", "/api/workspace"])
def test_http_unreadable_evidence_is_explicit(tmp_path, route):
    path = tmp_path / "broken.sqlite"
    path.write_text("not a database")
    with dashboard(path) as url:
        with pytest.raises(HTTPError) as error:
            urlopen(url + route)
        assert error.value.code == 503
        assert json.load(error.value)["error"] == "Evidence database unavailable"


def test_http_recorded_investigation_preserves_gap_and_separates_sources(tmp_path, monkeypatch):
    path = tmp_path / "investigation.sqlite"
    store = Store(path)
    def diagnostic(time, kind):
        with monkeypatch.context() as clock:
            clock.setattr(storage, "utc_now", lambda: time)
            store.diagnostic("line-a", "opc.tcp://line-a", kind, "Scenario event")
    store.observe("line-a", "opc.tcp://line-a", NAMESPACE, "ns=2;s=Running", "Running",
                  ua.DataValue(ua.Variant(True)), "2026-11-02T10:00:00+00:00")
    diagnostic("2026-11-02T10:01:00+00:00", "coverage_interrupted")
    diagnostic("2026-11-02T10:02:00+00:00", "subscribed")
    store.observe("line-a", "opc.tcp://line-a", NAMESPACE, "ns=2;s=Running", "Running",
                  ua.DataValue(ua.Variant(False)), "2026-11-02T10:02:01+00:00")
    store.observe("line-b", "opc.tcp://line-b", NAMESPACE, "ns=2;s=Running", "Running",
                  ua.DataValue(ua.Variant(True)), "2026-11-02T10:02:00+00:00")
    store.close()
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence?start=2026-11-02T10:00:00Z&end=2026-11-02T10:03:00Z") as response:
            investigation = json.load(response)["investigation"]
    assert investigation["mode"] == "recorded"
    sources = {source["source"]: source for source in investigation["sources"]}
    assert len(sources["line-a"]["observations"]) == 2
    assert len(sources["line-b"]["observations"]) == 1
    gap = sources["line-a"]["gaps"][0]
    assert gap["start"] == "2026-11-02T10:01:00+00:00"
    assert gap["end"] == "2026-11-02T10:02:00+00:00"
    assert gap["machine_state"] == "unknown"
    assert sources["line-b"]["gaps"] == []
    assert investigation["window"]["truncated"] is False


def test_http_inspects_original_decoded_observation_without_writes(tmp_path):
    path = tmp_path / "inspection.sqlite"
    store = Store(path)
    store.observe("line-a", "opc.tcp://line-a", NAMESPACE, "ns=2;s=Running", "Running",
                  ua.DataValue(ua.Variant(None),
                               StatusCode=ua.StatusCode(ua.StatusCodes.BadSensorFailure),
                               SourceTimestamp=None,
                               ServerTimestamp=datetime(2026, 11, 2, 10, tzinfo=timezone.utc),
                               SourcePicoseconds=17))
    store.close()
    with dashboard(path) as url:
        with urlopen(url + "/api/observations/1") as response:
            observation = json.load(response)
        assert observation["source"] == "line-a"
        decoded = observation["decoded_datavalue"]
        assert decoded["value"] is None
        assert decoded["status_code"] == ua.StatusCodes.BadSensorFailure
        assert decoded["source_timestamp"] is None
        assert decoded["server_timestamp"] == "2026-11-02T10:00:00+00:00"
        assert decoded["source_picoseconds"] == 17
        assert observation["evidence_kind"] == "decoded OPC UA DataValue; not original network packets"
        for request, status in [(url + "/api/observations/999", 404),
                                (Request(url + "/api/observations/1", method="POST", data=b"{}"), 501)]:
            with pytest.raises(HTTPError) as error:
                urlopen(request)
            assert error.value.code == status


def test_automatic_recorded_window_fits_a_short_experiment(tmp_path):
    path = tmp_path / "short.sqlite"
    store = Store(path)
    for received_at, running in (("2026-11-02T10:00:00+00:00", True),
                                 ("2026-11-02T10:02:00+00:00", False)):
        store.observe("sim", "local", NAMESPACE, "Running", "Running",
                      ua.DataValue(ua.Variant(running)), received_at)
    store.close()
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence") as response:
            window = json.load(response)["investigation"]["window"]
    assert window["start"] == "2026-11-02T10:00:00+00:00"
    assert window["end"] == "2026-11-02T10:02:00+00:00"


def test_http_window_keeps_original_gap_boundary_and_exposes_truncation(tmp_path, monkeypatch):
    path = tmp_path / "window.sqlite"
    store = Store(path)
    for time, kind in [("10:00:00", "subscribed"), ("10:01:00", "coverage_interrupted"),
                       ("10:01:40", "coverage_interrupted"), ("10:03:00", "subscribed")]:
        with monkeypatch.context() as clock:
            clock.setattr(storage, "utc_now", lambda: "2026-11-02T" + time + "+00:00")
            store.diagnostic("line-a", "opc.tcp://line-a", kind, "Scenario event")
    for second in range(1, 5):
        store.observe("line-a", "opc.tcp://line-a", NAMESPACE, "ns=2;s=Running", "Running",
                      ua.DataValue(ua.Variant(True)), "2026-11-02T10:03:0" + str(second) + "+00:00")
    store.close()
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence?start=2026-11-02T10:02:00Z&end=2026-11-02T10:04:00Z&limit=2") as response:
            investigation = json.load(response)["investigation"]
        gap = investigation["sources"][0]["gaps"][0]
        assert gap["start"] == "2026-11-02T10:01:00+00:00"
        assert gap["visible_start"] == "2026-11-02T10:02:00+00:00"
        assert gap["clipped_start"] is True
        assert investigation["window"]["truncated"] is True
        assert len(investigation["sources"][0]["observations"]) == 2
        for query in ["?limit=0", "?start=not-a-time", "?start=2026-11-02T10:00:00",
                      "?start=2026-11-03T00:00:00Z&end=2026-11-02T00:00:00Z"]:
            with pytest.raises(HTTPError) as error:
                urlopen(url + "/api/evidence" + query)
            assert error.value.code == 400


def test_http_languages_name_the_site_default_for_every_page(tmp_path):
    """#95: the shared header's EN/DE switch starts a new viewer in the site's default language."""
    for site, choices in (("en", ["en", "de"]), ("de", ["de", "en"])):
        with dashboard(tmp_path / f"{site}.sqlite", language=site) as url:
            with urlopen(url + "/api/languages") as response:
                payload = json.load(response)
        assert payload["site"] == site
        assert [choice["id"] for choice in payload["choices"]] == choices
        assert {choice["name"] for choice in payload["choices"]} == {"English", "Deutsch"}
