import asyncio
import json
from urllib.request import urlopen

import pytest
from asyncua import ua

import embodiq.investigation as investigation
import embodiq.store as storage
from embodiq.collector import collect
from embodiq.simulator import NAMESPACE, conveyor, update
from embodiq.store import Store
from test_dashboard import dashboard
from test_observations import endpoint, eventually  # noqa: F401 (endpoint is a fixture)


def evidence(url):
    with urlopen(url + "/api/evidence") as response:
        return json.load(response)


async def test_indistinguishable_command_feedback_scenarios_remain_unresolved(tmp_path, endpoint):
    signatures = []
    for scenario in ("no-feedback-a", "no-feedback-b"):
        path = tmp_path / (scenario + ".sqlite")
        stop = asyncio.Event()
        stages = []
        async with conveyor(endpoint, scenario=scenario) as nodes:
            task = asyncio.create_task(collect(path, endpoint, stop=stop))
            try:
                with dashboard(path) as url:
                    await eventually(lambda: evidence(url)["live"]["sources"] and
                                     evidence(url)["live"]["sources"][0]["machine"]["state"] == "stopped")
                    assert not evidence(url)["investigation"]["sources"][0]["explanations"]
                    await update(nodes, 1, scenario=scenario)
                    await eventually(lambda: evidence(url)["live"]["sources"][0]["machine"]["state"] == "running")
                    await update(nodes, 4, scenario=scenario)
                    await eventually(lambda: any(row["signal"] == "MotorFeedback" and row["value_json"] == "false"
                                                 for row in evidence(url)["latest"]))
                    assert evidence(url)["live"]["sources"][0]["machine"]["state"] != "mismatch"
                    await eventually(lambda: evidence(url)["live"]["sources"][0]["machine"]["state"] == "mismatch")
                    await update(nodes, 6, scenario=scenario)
                    await eventually(lambda: any(item["kind"] == "command_feedback_mismatch"
                                                 for item in evidence(url)["investigation"]["sources"][0]["explanations"]))
                    data = evidence(url)
                    machine = data["live"]["sources"][0]["machine"]
                    assert "unknown" in machine["detail"].lower()
                    assert "fault_code" not in machine
                    source = data["investigation"]["sources"][0]
                    reports = {row["id"]: row for row in source["observations"]}
                    explanation = next(item for item in source["explanations"]
                                       if item["kind"] == "command_feedback_mismatch")
                    assert {reports[key]["signal"] for key in explanation["evidence_ids"]} >= {
                        "RunCommand", "MotorFeedback", "FaultCode"}
                    stages.append(sorted((row["signal"], row["value_json"]) for row in data["latest"]))
                    stages.append((machine["label"], machine["detail"], explanation["kind"]))
                    assert scenario not in json.dumps(data)
                    await update(nodes, 8, scenario=scenario)
                    await eventually(lambda: evidence(url)["live"]["sources"][0]["machine"]["state"] == "running")
            finally:
                stop.set()
                await asyncio.wait_for(task, 8)
        with dashboard(path) as url:
            assert any(item["kind"] == "command_feedback_mismatch"
                       for item in evidence(url)["investigation"]["sources"][0]["explanations"])
        signatures.append(stages)
    assert signatures[0] == signatures[1]


@pytest.fixture
def recorded_feedback(tmp_path, monkeypatch):
    path = tmp_path / "feedback.sqlite"
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    monkeypatch.setattr(investigation, "utc_now", lambda: now[0])
    store = Store(path)

    def report(signal, value, status=ua.StatusCodes.Good, session="session", node=None):
        store.observe("sim", "local", NAMESPACE, node or signal, signal,
                      ua.DataValue(ua.Variant(value), StatusCode=ua.StatusCode(status)), session_id=session)

    store.diagnostic("sim", "local", "subscribed", "Test subscription", "session")
    store.diagnostic("sim", "local", "collector_heartbeat", "Monitoring", "session")
    for name, value in (("RunCommand", True), ("MotorFeedback", False), ("Running", False),
                        ("FaultCode", 0), ("DownstreamAvailable", True)):
        report(name, value)
    try:
        with dashboard(path) as url:
            yield now, store, report, url
    finally:
        store.close()


def test_settling_window_rejects_transient_ordering_and_intentional_off(recorded_feedback):
    now, store, report, url = recorded_feedback
    now[0] = "2026-11-02T10:00:01.999000+00:00"
    report("MotorTemperature", 37.0)
    assert evidence(url)["live"]["sources"][0]["machine"]["state"] == "stopped"
    assert not evidence(url)["investigation"]["sources"][0]["explanations"]
    # Feedback arrives within the settling window, despite separate delivery order.
    report("MotorFeedback", True)
    report("Running", True)
    now[0] = "2026-11-02T10:00:02+00:00"
    report("MotorTemperature", 38.0)
    assert evidence(url)["live"]["sources"][0]["machine"]["state"] == "running"
    assert not evidence(url)["investigation"]["sources"][0]["explanations"]
    report("RunCommand", False)
    report("MotorFeedback", False)
    report("Running", False)
    now[0] = "2026-11-02T10:00:05+00:00"
    report("MotorTemperature", 39.0)
    assert evidence(url)["live"]["sources"][0]["machine"]["state"] == "stopped"
    assert not evidence(url)["investigation"]["sources"][0]["explanations"]


@pytest.mark.parametrize("status", [ua.StatusCodes.BadSensorFailure, ua.StatusCodes.UncertainDataSubNormal])
def test_unusable_feedback_cannot_establish_mismatch(recorded_feedback, status):
    now, store, report, url = recorded_feedback
    now[0] = "2026-11-02T10:00:01+00:00"
    report("MotorFeedback", False, status)
    now[0] = "2026-11-02T10:00:04+00:00"
    report("MotorTemperature", 38.0)
    data = evidence(url)
    assert data["live"]["sources"][0]["machine"]["state"] != "mismatch"
    assert not data["investigation"]["sources"][0]["explanations"]


def test_mismatch_requires_uninterrupted_same_session_evidence(recorded_feedback):
    now, store, report, url = recorded_feedback
    now[0] = "2026-11-02T10:00:01+00:00"
    store.diagnostic("sim", "local", "coverage_interrupted", "Connection cut", "session")
    now[0] = "2026-11-02T10:00:03+00:00"
    report("MotorTemperature", 38.0)
    data = evidence(url)
    assert data["live"]["sources"][0]["machine"]["state"] == "unknown"
    assert not data["investigation"]["sources"][0]["explanations"]
    now[0] = "2026-11-02T10:00:04+00:00"
    store.diagnostic("sim", "local", "subscribed", "Recovered subscription", "recovered")
    store.diagnostic("sim", "local", "collector_heartbeat", "Monitoring", "recovered")
    for name, value in (("Running", False), ("FaultCode", 0), ("DownstreamAvailable", True)):
        report(name, value, session="recovered")
    now[0] = "2026-11-02T10:00:07+00:00"
    report("MotorTemperature", 39.0, session="recovered")
    data = evidence(url)
    assert data["live"]["sources"][0]["machine"]["state"] != "mismatch"
    assert not data["investigation"]["sources"][0]["explanations"]


def test_explicit_fault_is_not_replaced_by_mismatch(recorded_feedback):
    now, store, report, url = recorded_feedback
    now[0] = "2026-11-02T10:00:01+00:00"
    report("FaultCode", 42)
    now[0] = "2026-11-02T10:00:04+00:00"
    report("MotorTemperature", 38.0)
    data = evidence(url)
    assert data["live"]["sources"][0]["machine"]["fault_code"] == 42
    assert not data["investigation"]["sources"][0]["explanations"]


def test_quiet_settled_mismatch_remains_in_history_after_recovery(recorded_feedback):
    now, store, report, url = recorded_feedback
    now[0] = "2026-11-02T10:00:03+00:00"
    store.diagnostic("sim", "local", "collector_heartbeat", "Monitoring", "session")
    settled = evidence(url)
    assert settled["live"]["sources"][0]["machine"]["state"] == "mismatch"
    explanations = settled["investigation"]["sources"][0]["explanations"]
    assert len(explanations) == 1
    assert explanations[0]["kind"] == "command_feedback_mismatch"
    assert explanations[0]["recorded_at"] == "2026-11-02T10:00:03+00:00"
    heartbeat = next(row for row in settled["diagnostics"]
                     if row["recorded_at"] == now[0] and row["kind"] == "collector_heartbeat")
    assert explanations[0]["diagnostic_ids"] == [heartbeat["id"]]

    now[0] = "2026-11-02T10:00:04+00:00"
    report("MotorFeedback", True)
    report("Running", True)
    recovered = evidence(url)
    assert recovered["live"]["sources"][0]["machine"]["state"] == "running"
    assert recovered["investigation"]["sources"][0]["explanations"] == explanations


@pytest.mark.parametrize("status", [ua.StatusCodes.BadSensorFailure, ua.StatusCodes.UncertainDataSubNormal])
def test_usable_fault_remains_reported_when_running_is_unusable(recorded_feedback, status):
    now, store, report, url = recorded_feedback
    now[0] = "2026-11-02T10:00:01+00:00"
    report("Running", False, status)
    report("FaultCode", 42)
    data = evidence(url)
    machine = data["live"]["sources"][0]["machine"]
    assert machine["state"] == "fault"
    assert machine["fault_code"] == 42
    assert machine["running_state"] == "unknown"
    assert "physical cause" in machine["detail"]
    reports = {row["id"]: row for row in data["latest"]}
    assert [reports[identifier]["signal"] for identifier in machine["evidence_ids"]] == ["FaultCode"]


@pytest.mark.parametrize("boundary", ["gap", "new_session", "expired_monitoring"])
def test_monitoring_cannot_settle_mismatch_across_unknown_coverage(recorded_feedback, boundary):
    now, store, report, url = recorded_feedback
    if boundary == "gap":
        now[0] = "2026-11-02T10:00:01+00:00"
        store.diagnostic("sim", "local", "coverage_interrupted", "Connection cut", "session")
    now[0] = "2026-11-02T10:00:07+00:00" if boundary == "expired_monitoring" else "2026-11-02T10:00:03+00:00"
    session = "recovered" if boundary == "new_session" else "session"
    store.diagnostic("sim", "local", "collector_heartbeat", "Monitoring", session)
    assert not evidence(url)["investigation"]["sources"][0]["explanations"]
