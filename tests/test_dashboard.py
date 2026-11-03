from contextlib import contextmanager
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from asyncua import ua

from embodiq.dashboard import make_server
from embodiq.simulator import NAMESPACE
from embodiq.store import Store, read_rows


@contextmanager
def dashboard(path):
    server = make_server(path, 0)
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
            assert b"Machine evidence" in response.read()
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


def test_http_unreadable_evidence_is_explicit(tmp_path):
    path = tmp_path / "broken.sqlite"
    path.write_text("not a database")
    with dashboard(path) as url:
        with pytest.raises(HTTPError) as error:
            urlopen(url + "/api/evidence")
        assert error.value.code == 503
        assert json.load(error.value)["error"] == "Evidence database unavailable"
