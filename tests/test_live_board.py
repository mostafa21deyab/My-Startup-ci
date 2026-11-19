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
from embodiq.robot_store import HOST_CONNECTED, HOST_INTERRUPTED, HOST_STOPPED, ROBOT_DEATH, RobotStore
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


RUNNING_BOTH = dict(
    conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0)],
    robot=[("2026-11-05T10:00:01+00:00", "picking", 0)])


def diagnose(path, clock, at, conveyor=(), robot=()):
    """Collection diagnostics at one pinned time: conveyor kinds through Store, robot kinds through RobotStore."""
    conveyor_store, robot_store = Store(path), RobotStore(path)
    clock.at(at)
    for kind in conveyor:
        conveyor_store.diagnostic("sim", CONVEYOR_ENDPOINT, kind, "fixture", "opc-session")
    for kind in robot:
        robot_store.diagnostic("robot-sim", ROBOT_ENDPOINT, kind, "fixture", "mqtt-session")
    conveyor_store.close()
    robot_store.close()


def our_outage(path, clock, back=True):
    """Both demo machines Running from 10:00:01; both collectors stopped at 10:00:03 and were back by 10:00:09
    (back=False: still stopped)."""
    record(path, clock, **RUNNING_BOTH)
    diagnose(path, clock, "2026-11-05T10:00:03+00:00", conveyor=["collector_stopped"], robot=[HOST_STOPPED])
    if not back:
        return
    diagnose(path, clock, "2026-11-05T10:00:08+00:00", conveyor=["collector_started", "connection_started"])
    diagnose(path, clock, "2026-11-05T10:00:09+00:00", conveyor=["subscribed", "collector_heartbeat"],
             robot=[HOST_CONNECTED])


def test_our_open_outage_is_one_not_listening_interval_and_no_machine_is_silent(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, **RUNNING_BOTH)
    diagnose(path, clock, "2026-11-05T10:00:03+00:00", conveyor=["collector_stopped"], robot=[HOST_STOPPED])
    clock.at("2026-11-05T10:00:20+00:00")
    with dashboard(path) as url:
        board = live(url)
    assert board["not_listening"] == [{
        "start": "2026-11-05T10:00:03+00:00", "end": None, "open": True, "sources": ["robot-sim", "sim"],
        "label": "Embodiq not listening 10:00:03–now"}]
    for machine in board["machines"]:
        assert machine["reporting_status"] == "Not listening"
        assert (machine["reported_state"], machine["last_reported_state"], machine["stale"]) == (
            "Unknown", "Running", True)
        assert machine["label"] == "Embodiq not listening · last said Running · stale"
        assert machine["since"] == "2026-11-05T10:00:03+00:00"
    assert not [m for m in board["machines"] if m["reporting_status"] == "Silent"]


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


def test_a_robot_death_makes_only_the_robot_silent_with_its_last_state_stale(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, conveyor=RUNNING_BOTH["conveyor"], robot=[("2026-11-05T10:00:01+00:00", "faulted", 17)])
    diagnose(path, clock, "2026-11-05T10:00:03+00:00", robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:04+00:00")
    with dashboard(path) as url:
        board = live(url)
    assert board["not_listening"] == []
    conveyor, robot = machines(board)["sim"], machines(board)["robot-sim"]
    assert (conveyor["reporting_status"], conveyor["reported_state"], conveyor["stale"]) == (
        "Reporting", "Running", False)
    assert (robot["reporting_status"], robot["reported_state"], robot["fault_code"]) == ("Silent", "Unknown", None)
    assert (robot["last_reported_state"], robot["stale"], robot["last_heard"]) == (
        "Faulted", True, "2026-11-05T10:00:01+00:00")
    assert robot["label"] == "Silent · last said Faulted · stale"
    assert robot["since"] == "2026-11-05T10:00:03+00:00"


def test_one_lost_source_is_silent_but_losing_every_source_at_once_is_our_outage(tmp_path, monkeypatch):
    one, every = tmp_path / "one.sqlite", tmp_path / "every.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    for path in (one, every):
        record(path, clock, **RUNNING_BOTH)
        diagnose(path, clock, "2026-11-05T10:00:03+00:00", conveyor=["coverage_interrupted"])
    diagnose(every, clock, "2026-11-05T10:00:04+00:00", robot=[HOST_INTERRUPTED])
    clock.at("2026-11-05T10:00:05+00:00")
    with dashboard(one) as url:
        single = live(url)
    with dashboard(every) as url:
        both = live(url)
    assert single["not_listening"] == []
    assert {m["id"]: m["reporting_status"] for m in single["machines"]} == {
        "sim": "Silent", "robot-sim": "Reporting"}
    assert machines(single)["sim"]["label"] == "Silent · last said Running · stale"
    assert both["not_listening"] == [{
        "start": "2026-11-05T10:00:04+00:00", "end": None, "open": True, "sources": ["robot-sim", "sim"],
        "label": "Embodiq not listening 10:00:04–now"}]  # from the moment both were unreachable
    assert {m["reporting_status"] for m in both["machines"]} == {"Not listening"}
    # Not listening is counted like every reporting status, and area headers agree with the totals.
    assert both["totals"]["reporting_status"] == {"Reporting": 0, "Quiet": 0, "Silent": 0, "Not listening": 2}
    assert [area["summary"] for area in both["areas"]] == ["Inbound 1 Not listening", "Unassigned 1 Not listening"]
    assert {m["reporting_label"] for m in both["machines"]} == {"Embodiq not listening"}
    assert {m["reporting_label"] for m in single["machines"]} == {"Silent", "Reporting"}


def test_a_past_outage_of_both_collectors_is_one_closed_interval_and_machines_report_again(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, **RUNNING_BOTH)
    diagnose(path, clock, "2026-11-05T10:00:03+00:00", conveyor=["collector_stopped"])
    diagnose(path, clock, "2026-11-05T10:00:03.500000+00:00", robot=[HOST_STOPPED])
    diagnose(path, clock, "2026-11-05T10:00:08+00:00", conveyor=["collector_started", "connection_started"])
    diagnose(path, clock, "2026-11-05T10:00:09+00:00", conveyor=["subscribed", "collector_heartbeat"],
             robot=[HOST_CONNECTED])
    clock.at("2026-11-05T10:00:10+00:00")
    with dashboard(path) as url:
        board = live(url)
    assert board["not_listening"] == [{
        "start": "2026-11-05T10:00:03+00:00", "end": "2026-11-05T10:00:09+00:00", "open": False,
        "sources": ["robot-sim", "sim"], "label": "Embodiq not listening 10:00:03–10:00:09"}]
    assert {(m["reporting_status"], m["reported_state"], m["stale"]) for m in board["machines"]} == {
        ("Reporting", "Running", False)}


def test_one_collector_down_names_its_machines_and_a_stopped_heartbeat_is_our_side(tmp_path, monkeypatch):
    robot_down, crashed = tmp_path / "robot-down.sqlite", tmp_path / "crashed.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(robot_down, clock, **RUNNING_BOTH)
    diagnose(robot_down, clock, "2026-11-05T10:00:03+00:00", robot=[HOST_INTERRUPTED])
    clock.at("2026-11-05T10:00:04+00:00")
    with dashboard(robot_down) as url:
        board = live(url)
    assert [(o["sources"], o["label"]) for o in board["not_listening"]] == [
        (["robot-sim"], "Embodiq not listening to robot-sim 10:00:03–now")]
    assert {m["id"]: m["reporting_status"] for m in board["machines"]} == {
        "sim": "Reporting", "robot-sim": "Not listening"}
    clock.at("2026-11-05T10:00:00+00:00")
    record(crashed, clock, **RUNNING_BOTH)
    clock.at("2026-11-05T10:00:20+00:00")  # the conveyor collector's last heartbeat was at 10:00:00
    with dashboard(crashed) as url:
        board = live(url)
    assert [(o["sources"], o["start"], o["open"]) for o in board["not_listening"]] == [
        (["sim"], "2026-11-05T10:00:00+00:00", True)]
    assert machines(board)["sim"]["label"] == "Embodiq not listening · last said Running · stale"
    assert machines(board)["robot-sim"]["reporting_status"] == "Reporting"
    diagnose(crashed, clock, "2026-11-05T10:00:20+00:00", conveyor=["collector_started", "connection_started"])
    diagnose(crashed, clock, "2026-11-05T10:00:21+00:00", conveyor=["subscribed", "collector_heartbeat"])
    clock.at("2026-11-05T10:00:22+00:00")  # restarted with no stop recorded: unknown since its last activity
    with dashboard(crashed) as url:
        board = live(url)
    assert [o["label"] for o in board["not_listening"]] == ["Embodiq not listening to sim 10:00:00–10:00:20"]
    assert machines(board)["sim"]["reporting_status"] == "Reporting"


def strip(machine):
    return [(s["state"], s["start"], s["end"]) for s in machine["strip"]]


def test_strip_segments_keep_a_one_second_fault_and_split_by_received_time_with_a_silent_tail(
        tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:05+00:00", "FaultCode", 31), ("2026-11-05T10:00:06+00:00", "FaultCode", 0)],
           robot=[("2026-11-05T10:00:01+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0)])
    diagnose(path, clock, "2026-11-05T10:00:07+00:00", conveyor=["collector_heartbeat"], robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:10+00:00")
    with dashboard(path) as url:
        board = machines(live(url))
    conveyor, robot = board["sim"], board["robot-sim"]
    assert strip(conveyor) == [
        ("Running", "2026-11-05T10:00:01+00:00", "2026-11-05T10:00:05+00:00"),
        ("Faulted", "2026-11-05T10:00:05+00:00", "2026-11-05T10:00:06+00:00"),
        ("Running", "2026-11-05T10:00:06+00:00", "2026-11-05T10:00:10+00:00")]
    fault = conveyor["strip"][1]
    assert (fault["label"], fault["fault_code"], fault["changed_at"]) == (
        "Faulted 31 · still reports running", 31, "2026-11-05T10:00:05+00:00")
    assert strip(robot) == [
        ("Running", "2026-11-05T10:00:01+00:00", "2026-11-05T10:00:03+00:00"),
        ("Stopped", "2026-11-05T10:00:03+00:00", "2026-11-05T10:00:07+00:00"),
        ("Silent", "2026-11-05T10:00:07+00:00", "2026-11-05T10:00:10+00:00")]
    assert [s["label"] for s in robot["strip"]] == ["Running (robot says picking)", "Stopped (robot says idle)", "Silent"]


def test_strip_shows_our_outage_as_not_listening_and_clips_an_older_state_to_the_window(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    our_outage(path, clock)
    diagnose(path, clock, "2026-11-05T10:00:12+00:00", conveyor=["collector_heartbeat"], robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:13+00:00")
    with dashboard(path) as url:
        board = machines(live(url))
        short = machines(live(url, "?minutes=1"))
    assert strip(board["sim"]) == [
        ("Running", "2026-11-05T10:00:01+00:00", "2026-11-05T10:00:03+00:00"),
        ("Not listening", "2026-11-05T10:00:03+00:00", "2026-11-05T10:00:09+00:00"),
        ("Running", "2026-11-05T10:00:09+00:00", "2026-11-05T10:00:13+00:00")]
    assert board["sim"]["strip"][2]["changed_at"] == "2026-11-05T10:00:01+00:00"  # same state, said before
    assert board["sim"]["strip"][1]["label"] == "Embodiq not listening"
    assert strip(board["robot-sim"])[1:] == [
        ("Not listening", "2026-11-05T10:00:03+00:00", "2026-11-05T10:00:09+00:00"),
        ("Running", "2026-11-05T10:00:09+00:00", "2026-11-05T10:00:12+00:00"),
        ("Silent", "2026-11-05T10:00:12+00:00", "2026-11-05T10:00:13+00:00")]
    clock.at("2026-11-05T10:20:00+00:00")
    with dashboard(path) as url:
        later = machines(live(url, "?minutes=1"))
    assert strip(later["sim"])[-1][0] == "Not listening"  # heartbeat stopped at 10:00:12: our side
    assert later["sim"]["strip"][0]["start"] == "2026-11-05T10:19:00+00:00"
    assert short["sim"]["strip"][0]["start"] == "2026-11-05T10:00:01+00:00"  # nothing drawn before the first report


def test_a_strip_splits_when_the_machine_changes_its_own_word_so_the_label_stays_current(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, conveyor=RUNNING_BOTH["conveyor"],
           robot=[("2026-11-05T10:00:01+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0),
                  ("2026-11-05T10:00:05+00:00", "stopped", 0)])
    clock.at("2026-11-05T10:00:06+00:00")
    with dashboard(path) as url:
        robot = machines(live(url))["robot-sim"]
    assert [(s["state"], s["label"], s["start"], s["changed_at"]) for s in robot["strip"]] == [
        ("Running", "Running (robot says picking)", "2026-11-05T10:00:01+00:00", "2026-11-05T10:00:01+00:00"),
        ("Stopped", "Stopped (robot says idle)", "2026-11-05T10:00:03+00:00", "2026-11-05T10:00:03+00:00"),
        ("Stopped", "Stopped", "2026-11-05T10:00:05+00:00", "2026-11-05T10:00:05+00:00")]
    assert (robot["label"], robot["since"]) == ("Stopped", "2026-11-05T10:00:03+00:00")  # Stopped since idle


def test_a_connected_machine_whose_reports_repeat_the_same_state_is_quiet(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock,
           conveyor=[*RUNNING_BOTH["conveyor"], ("2026-11-05T10:19:00+00:00", "Running", True),
                     ("2026-11-05T10:19:30+00:00", "MotorTemperature", 38.0)],
           robot=[("2026-11-05T10:00:01+00:00", "picking", 0), ("2026-11-05T10:19:00+00:00", "picking", 0),
                  ("2026-11-05T10:19:40+00:00", "idle", 0)])
    diagnose(path, clock, "2026-11-05T10:20:00+00:00", conveyor=["collector_heartbeat"])
    clock.at("2026-11-05T10:20:02+00:00")
    with dashboard(path) as url:
        board = live(url)
    conveyor, robot = machines(board)["sim"], machines(board)["robot-sim"]
    assert (conveyor["reporting_status"], conveyor["last_heard"]) == ("Quiet", "2026-11-05T10:19:30+00:00")
    assert robot["reporting_status"] == "Reporting"
