"""Live board read model, read through the public /api/live endpoint on retained evidence.

Fixtures are written through Store and RobotStore (no broker, no OPC UA server). Diagnostics have no public time
parameter, so the collector clock is pinned the way tests/test_live_recovery.py pins it; the board's own clock is
the live check time (investigation.utc_now).
"""

import json
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

import embodiq.investigation as investigation
import embodiq.robot_store as robot_storage
import embodiq.store as storage
from embodiq.robot_store import HOST_CONNECTED, ROBOT_DEATH, RobotStore
from embodiq.store import Store
from test_combined_timeline import observe, robot_report
from test_dashboard import dashboard

ROBOT_ENDPOINT = "mqtt://127.0.0.1:1883"
CONVEYOR_ENDPOINT = "opc.tcp://127.0.0.1:4840"


class Clock:
    """One pinned clock for the collector's diagnostics and the board's check time."""

    def __init__(self, monkeypatch, now):
        self.now = now
        for module in (storage, robot_storage, investigation):
            monkeypatch.setattr(module, "utc_now", lambda: self.now)

    def at(self, now):
        self.now = now
        return self


def connect_conveyor(store, clock, at):
    """A monitored conveyor session: subscribed with a fresh heartbeat."""
    clock.at(at)
    store.diagnostic("sim", CONVEYOR_ENDPOINT, "subscribed", "fixture", "opc-session")
    store.diagnostic("sim", CONVEYOR_ENDPOINT, "collector_heartbeat", "fixture", "opc-session")


def connect_robot(store, clock, at):
    clock.at(at)
    store.diagnostic("robot-sim", ROBOT_ENDPOINT, HOST_CONNECTED, "fixture", "mqtt-session")


def live(url, query=""):
    with urlopen(url + "/api/live" + query) as response:
        return json.load(response)


def machines(board):
    return {machine["id"]: machine for machine in board["machines"]}


def record(path, clock, *, conveyor=(), robot=()):
    """Both demo machines connected at 10:00:00; then the given (received_at, ...) reports."""
    conveyor_store, robot_store = Store(path), RobotStore(path)
    connect_conveyor(conveyor_store, clock, "2026-11-05T10:00:00+00:00")
    connect_robot(robot_store, clock, "2026-11-05T10:00:00+00:00")
    for received_at, signal, value in conveyor:
        observe(conveyor_store, signal, value, received_at)
    for received_at, mode, fault_code in robot:
        robot_report(robot_store, received_at, mode, fault_code)
    conveyor_store.close()
    robot_store.close()


def test_faulted_wins_over_running_with_the_motion_note_and_idle_robot_is_stopped_in_its_own_word(
        tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:05+00:00", "FaultCode", 31)],
           robot=[("2026-11-05T10:00:02+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0)])
    clock.at("2026-11-05T10:00:06+00:00")
    with dashboard(path) as url:
        board = live(url)
    assert board["status"] == "ok"
    assert board["generated_at"] == "2026-11-05T10:00:06+00:00"
    assert board["time_zone"] == "UTC"
    assert board["window"] == {"start": "2026-11-05T09:45:06+00:00", "end": "2026-11-05T10:00:06+00:00",
                               "minutes": 15}
    conveyor, robot = machines(board)["sim"], machines(board)["robot-sim"]
    assert (conveyor["reported_state"], conveyor["fault_code"], conveyor["motion_note"]) == (
        "Faulted", 31, "still reports running")
    assert conveyor["label"] == "Faulted 31 · still reports running"
    assert conveyor["own_word"] is None
    assert conveyor["since"] == "2026-11-05T10:00:05+00:00"
    assert (conveyor["reporting_status"], conveyor["last_heard"]) == ("Reporting", "2026-11-05T10:00:05+00:00")
    assert (robot["reported_state"], robot["own_word"], robot["label"]) == (
        "Stopped", "idle", "Stopped (robot says idle)")
    assert robot["fault_code"] is None and robot["motion_note"] is None
    assert robot["since"] == robot["last_heard"] == "2026-11-05T10:00:03+00:00"
    assert robot["reporting_status"] == "Reporting"


def test_connected_machine_with_no_report_in_the_window_is_quiet_and_robot_stopped_keeps_its_own_word(
        tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0)],
           robot=[("2026-11-05T10:00:01+00:00", "picking", 0), ("2026-11-05T10:20:00+00:00", "stopped", 0)])
    store = Store(path)
    clock.at("2026-11-05T10:20:00+00:00")
    store.diagnostic("sim", CONVEYOR_ENDPOINT, "collector_heartbeat", "fixture", "opc-session")
    store.close()
    clock.at("2026-11-05T10:20:02+00:00")
    with dashboard(path) as url:
        board = machines(live(url))
        short = machines(live(url, "?minutes=1"))
    conveyor, robot = board["sim"], board["robot-sim"]
    assert (conveyor["reported_state"], conveyor["label"], conveyor["since"]) == (
        "Running", "Running", "2026-11-05T10:00:01+00:00")
    assert conveyor["reporting_status"] == "Quiet"
    assert conveyor["last_heard"] == "2026-11-05T10:00:01+00:00"
    assert (robot["reported_state"], robot["own_word"], robot["label"]) == ("Stopped", "stopped", "Stopped")
    assert robot["reporting_status"] == short["robot-sim"]["reporting_status"] == "Reporting"
    assert short["sim"]["reporting_status"] == "Quiet"


def test_robot_mode_faulted_with_a_fault_code_is_faulted_and_a_running_conveyor_is_running(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", False), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:04+00:00", "Running", True)],
           robot=[("2026-11-05T10:00:02+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "faulted", 17)])
    clock.at("2026-11-05T10:00:05+00:00")
    with dashboard(path) as url:
        board = machines(live(url))
    assert (board["robot-sim"]["label"], board["robot-sim"]["since"]) == ("Faulted 17", "2026-11-05T10:00:03+00:00")
    assert board["robot-sim"]["source_label"] == "Robot · Sparkplug B over MQTT"
    assert (board["sim"]["label"], board["sim"]["since"]) == ("Running", "2026-11-05T10:00:04+00:00")
    assert board["sim"]["source_label"] == "Conveyor · OPC UA"


def test_a_machine_we_no_longer_hear_is_silent_not_stopped(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0)],
           robot=[("2026-11-05T10:00:01+00:00", "picking", 0)])
    conveyor_store, robot_store = Store(path), RobotStore(path)
    clock.at("2026-11-05T10:00:03+00:00")
    conveyor_store.diagnostic("sim", CONVEYOR_ENDPOINT, "coverage_interrupted", "fixture", "opc-session")
    robot_store.diagnostic("robot-sim", ROBOT_ENDPOINT, ROBOT_DEATH, "fixture", "mqtt-session",
                           edge_node="embodiq-demo/robot-cell-1")
    conveyor_store.close()
    robot_store.close()
    clock.at("2026-11-05T10:00:04+00:00")
    with dashboard(path) as url:
        board = machines(live(url))
    for machine in board.values():
        assert machine["reporting_status"] == "Silent"
        assert machine["last_heard"] == "2026-11-05T10:00:01+00:00"


def test_startup_no_data_unavailable_database_and_bad_parameters_are_distinct(tmp_path, monkeypatch):
    Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    missing, empty, started, broken = (tmp_path / name for name in ("missing", "empty", "started", "broken"))
    Store(empty).close()
    store = Store(started)
    store.diagnostic("sim", CONVEYOR_ENDPOINT, "connection_started", "fixture", "opc-session")
    store.close()
    broken.write_bytes(b"not a database, " * 64)
    with dashboard(missing) as url:
        assert (live(url)["status"], live(url)["machines"]) == ("starting", [])
        for query in ("?minutes=0", "?minutes=61", "?minutes=abc", "?minutes=", "?since=1"):
            with pytest.raises(HTTPError) as error:
                urlopen(url + "/api/live" + query)
            assert error.value.code == 400, query
    assert not missing.exists()
    with dashboard(empty) as url:
        assert live(url)["status"] == "starting"
    with dashboard(started) as url:
        board = live(url)
    assert board["status"] == "no_data"
    assert [(m["id"], m["reported_state"], m["last_heard"]) for m in board["machines"]] == [("sim", "Unknown", None)]
    with dashboard(broken) as url:
        with pytest.raises(HTTPError) as error:
            urlopen(url + "/api/live")
    assert error.value.code == 503
    assert json.load(error.value) == {"error": "Evidence database unavailable"}
