"""Conveyor (OPC UA) and robot (Sparkplug) on one receive-ordered timeline, read via public HTTP."""

import json
from urllib.request import urlopen

from asyncua import ua

from embodiq.robot_store import RobotStore
from embodiq.simulator import NAMESPACE
from embodiq.store import Store
import embodiq.store as storage
from test_dashboard import dashboard

CAVEAT = "No causal link established; robot times are publisher-asserted."


def get(url, route):
    with urlopen(url + route) as response:
        return json.load(response)


def robot_report(store, received_at, mode, fault_code, message_type="DDATA", asserted="2020-01-01T00:00:00.000+00:00",
                 historical=False):
    """A retained robot report written through the recorder's store, as collect-mqtt would."""
    return store.report(
        {"source": "robot-sim", "broker_endpoint": "mqtt://127.0.0.1:1883",
         "topic": "spBv1.0/embodiq-demo/" + message_type + "/robot-cell-1/robot-1", "message_type": message_type,
         "group_id": "embodiq-demo", "edge_node_id": "robot-cell-1", "device_id": "robot-1", "host_id": None,
         "raw_payload": b"\x00", "decode_status": "decoded", "decode_detail": None, "birth_status": "after_birth",
         "publisher_asserted_time": asserted, "seq": 2, "bd_seq": None, "mqtt_qos": 0, "mqtt_retain": 0,
         "received_at": received_at, "session_id": "mqtt-session"},
        [{"name": "Mode", "alias": None, "datatype": "String", "value": mode, "is_null": False,
          "is_historical": historical, "is_transient": False, "publisher_asserted_time": asserted, "quality": None},
         {"name": "FaultCode", "alias": None, "datatype": "UInt16", "value": fault_code, "is_null": False,
          "is_historical": historical, "is_transient": False, "publisher_asserted_time": asserted, "quality": None}])


def record(path, monkeypatch):
    """Robot fault at :10.5, conveyor stop at :11 (nearby); a lone conveyor report at :40."""
    now = ["2026-11-05T10:00:10+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    conveyor = Store(path)
    conveyor.observe("sim", "opc.tcp://127.0.0.1:4840", NAMESPACE, "Running", "Running",
                     ua.DataValue(ua.Variant(True)), session_id="opc-session")
    robot = RobotStore(path)
    robot_report(robot, "2026-11-05T10:00:10.500000+00:00", "faulted", 17)
    now[0] = "2026-11-05T10:00:11+00:00"
    conveyor.observe("sim", "opc.tcp://127.0.0.1:4840", NAMESPACE, "Running", "Running",
                     ua.DataValue(ua.Variant(False)), session_id="opc-session")
    now[0] = "2026-11-05T10:00:40+00:00"
    conveyor.observe("sim", "opc.tcp://127.0.0.1:4840", NAMESPACE, "Running", "Running",
                     ua.DataValue(ua.Variant(True)), session_id="opc-session")
    conveyor.close()
    robot.close()


def test_timeline_orders_both_sources_by_receive_time_with_their_own_time_semantics(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    record(path, monkeypatch)
    with dashboard(path) as url:
        timeline = get(url, "/api/timeline")
    entries = timeline["entries"]
    assert [(e["source_kind"], e["summary"]) for e in entries] == [
        ("opc_ua", "Running = true"),
        ("sparkplug", "Mode = \"faulted\", FaultCode = 17"),
        ("opc_ua", "Running = false"),
        ("opc_ua", "Running = true"),
    ]
    conveyor, robot = entries[0], entries[1]
    assert conveyor["source_label"] == "Conveyor · OPC UA"
    assert robot["source_label"] == "Robot · Sparkplug B over MQTT"
    assert (robot["source"], robot["endpoint"]) == ("robot-sim", "mqtt://127.0.0.1:1883")
    assert robot["received_at"] == "2026-11-05T10:00:10.500000+00:00"
    assert robot["own_times"] == {"publisher_asserted_time": "2020-01-01T00:00:00.000+00:00"}
    assert "not verified" in robot["time_semantics"]
    assert set(conveyor["own_times"]) == {"source_timestamp", "server_timestamp"}
    assert "OPC UA" in conveyor["time_semantics"]
    assert robot["inspect"] == "/api/robot-reports/%d" % robot["id"]
    assert conveyor["inspect"] == "/api/observations/%d" % conveyor["id"]
    assert "collector receive time" in timeline["order"]


def test_nearby_reports_from_different_sources_carry_the_caveat_and_nothing_else_is_derived(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    record(path, monkeypatch)
    with dashboard(path) as url:
        timeline = get(url, "/api/timeline")
    first, robot, stop, lone = timeline["entries"]
    assert timeline["nearby_seconds"] == 5
    assert robot["caveat"] == stop["caveat"] == first["caveat"] == CAVEAT
    assert {(n["source_kind"], n["id"]) for n in robot["nearby_other_source"]} == {
        ("opc_ua", first["id"]), ("opc_ua", stop["id"])}
    # 29 s after the robot report is not nearby; same-source neighbours never get the caveat.
    assert lone["caveat"] is None and lone["nearby_other_source"] == []
    allowed = {"source_kind", "source_label", "time_semantics", "id", "source", "endpoint", "received_at",
               "message_type", "summary", "status_code", "own_times", "state_change", "inspect", "nearby_other_source",
               "caveat"}
    assert all(set(entry) <= allowed for entry in timeline["entries"])
    assert not {"incident", "assessment", "explanation", "cause"} & set(timeline)


def test_the_caveat_marks_only_nearby_changes_across_sources_not_every_periodic_report(tmp_path, monkeypatch):
    """A change is a new value of a state signal (Running, FaultCode, Mode) or a robot birth/death. A repeated
    robot report and a conveyor temperature reading are not changes, so they get no caveat even when nearby."""
    path = tmp_path / "evidence.sqlite"
    now = ["2026-11-05T10:00:10+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    conveyor, robot = Store(path), RobotStore(path)

    def observe(signal, value, at):
        now[0] = at
        conveyor.observe("sim", "opc.tcp://127.0.0.1:4840", NAMESPACE, signal, signal, ua.DataValue(ua.Variant(value)),
                         session_id="opc-session")
    observe("Running", True, "2026-11-05T10:00:10+00:00")
    robot_report(robot, "2026-11-05T10:00:10.500000+00:00", "faulted", 17)
    observe("MotorTemperature", 36.0, "2026-11-05T10:00:11+00:00")
    robot_report(robot, "2026-11-05T10:00:11.500000+00:00", "faulted", 17)  # the same state, reported again
    observe("Running", False, "2026-11-05T10:00:12+00:00")
    conveyor.close()
    robot.close()
    with dashboard(path) as url:
        running, fault, temperature, repeat, stop = get(url, "/api/timeline")["entries"]
    assert [e["state_change"] for e in (running, fault, temperature, repeat, stop)] == [True, True, False, False, True]
    assert temperature["caveat"] is None and repeat["caveat"] is None
    assert fault["caveat"] == stop["caveat"] == CAVEAT
    assert [n["id"] for n in fault["nearby_other_source"]] == [running["id"], stop["id"]]
    assert stop["nearby_other_source"] == [{"source_kind": "sparkplug", "id": fault["id"]}]


def test_historical_robot_reports_stay_out_of_the_receive_ordered_timeline(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    record(path, monkeypatch)
    robot = RobotStore(path)
    robot_report(robot, "2026-11-05T10:00:41+00:00", "picking", 0, historical=True)
    robot.close()
    with dashboard(path) as url:
        entries = get(url, "/api/timeline")["entries"]
    assert [e["source_kind"] for e in entries] == ["opc_ua", "sparkplug", "opc_ua", "opc_ua"]
    assert entries[-1]["caveat"] is None


def test_timeline_window_and_limit(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    record(path, monkeypatch)
    with dashboard(path) as url:
        windowed = get(url, "/api/timeline?start=2026-11-05T10:00:10.200Z&end=2026-11-05T10:00:30Z")
        limited = get(url, "/api/timeline?limit=1")
    assert [e["summary"] for e in windowed["entries"]] == ['Mode = "faulted", FaultCode = 17', "Running = false"]
    assert limited["truncated"] is True
    assert [e["received_at"] for e in limited["entries"]] == [
        "2026-11-05T10:00:10.500000+00:00", "2026-11-05T10:00:40+00:00"]
    with dashboard(tmp_path / "absent.sqlite") as url:
        assert get(url, "/api/timeline")["entries"] == []
    assert not (tmp_path / "absent.sqlite").exists()


def test_evidence_page_offers_the_combined_timeline_and_caveat(tmp_path):
    with dashboard(tmp_path / "none.sqlite") as url:
        with urlopen(url + "/evidence") as response:
            page = response.read().decode()
    assert "Conveyor and robot · one timeline" in page
    assert "/api/timeline" in page
    assert "Ordered by collector receive time" in page


def test_workspace_incidents_and_overview_ignore_robot_reports(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    record(path, monkeypatch)
    with dashboard(path) as url:
        before = {route: get(url, route) for route in ("/api/workspace", "/api/incidents", "/api/overview")}
    robot = RobotStore(path)
    for second in range(12, 20):
        robot_report(robot, f"2026-11-05T10:00:{second}+00:00", "faulted", 99)
    robot.close()
    with dashboard(path) as url:
        after = {route: get(url, route) for route in ("/api/workspace", "/api/incidents", "/api/overview")}
    for route in before:
        text = json.dumps(after[route])
        assert "robot-sim" not in text and "sparkplug" not in text.lower(), route
    assert after["/api/incidents"]["incidents"] == before["/api/incidents"]["incidents"]
