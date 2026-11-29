"""Live board counts and areas, read through the public /api/live endpoint on a 50-machine recorded fixture.

49 fictional conveyors (OPC UA) and the demo robot (Sparkplug B), grouped by a static area config passed to the
dashboard server. Expected counts are worked out by hand from the fixture below, not recomputed by the code's rules.
"""

from asyncua import ua

from embodiq.robot_store import RobotStore
from embodiq.simulator import NAMESPACE
from embodiq.store import Store
from test_combined_timeline import robot_report
from test_dashboard import dashboard
from test_live_board import Clock, connect_robot, live, record

CONNECTED_AT, EARLY, LATER, NOW = ("2026-11-05T10:00:00+00:00", "2026-11-05T10:00:01+00:00",
                                    "2026-11-05T10:20:00+00:00", "2026-11-05T10:20:02+00:00")
CONVEYORS = [f"c{n:02d}" for n in range(1, 50)]
FAULTED, STOPPED, SILENT, QUIET = {"c03", "c15", "c40"}, {"c05", "c22", "c49"}, {"c07", "c30"}, {"c10", "c11"}
AREAS = [
    {"name": "Inbound", "lines": [{"name": "Line A", "machines": ["robot-sim"] + CONVEYORS[0:11]},
                                  {"name": "Line B", "machines": CONVEYORS[11:20]}]},
    {"name": "Sortation", "lines": [{"name": "Loop 1", "machines": CONVEYORS[20:35]}]},
    {"name": "Outbound", "lines": [{"name": "Line C", "machines": CONVEYORS[35:47] + ["not-monitored"]}]},
]


def endpoint(source):
    return f"opc.tcp://{source}.example:4840"


def observe(store, source, signal, value, received_at):
    store.observe(source, endpoint(source), NAMESPACE, signal, signal, ua.DataValue(ua.Variant(value)),
                  received_at=received_at, session_id="opc-" + source)


def record_fleet(path, clock, faulted=FAULTED, stopped=STOPPED):
    """All 50 connected at 10:00:00. At 10:00:01 the faulted, stopped and quiet ones say Running and the rest say
    Stopped; at 10:20:00 each reports its fixture state (a change), except the quiet ones, which say nothing new."""
    store, robots = Store(path), RobotStore(path)
    clock.at(CONNECTED_AT)
    for source in CONVEYORS:
        store.diagnostic(source, endpoint(source), "subscribed", "fixture", "opc-" + source)
    connect_robot(robots, clock, CONNECTED_AT)
    for source in CONVEYORS:
        observe(store, source, "Running", source in faulted | stopped | QUIET, EARLY)
        observe(store, source, "FaultCode", 0, EARLY)
    robot_report(robots, EARLY, "picking", 0)
    clock.at(LATER)
    for source in CONVEYORS:
        store.diagnostic(source, endpoint(source), "collector_heartbeat", "fixture", "opc-" + source)
        if source in faulted:
            observe(store, source, "FaultCode", 31, LATER)
        elif source in stopped:
            observe(store, source, "Running", False, LATER)
        elif source not in QUIET:
            observe(store, source, "Running", True, LATER)
    robot_report(robots, LATER, "idle", 0)
    clock.at("2026-11-05T10:20:01+00:00")
    for source in SILENT:
        store.diagnostic(source, endpoint(source), "coverage_interrupted", "fixture", "opc-" + source)
    store.close()
    robots.close()
    clock.at(NOW)


def test_counts_agree_across_totals_areas_and_machines_for_a_50_machine_fleet(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    record_fleet(path, Clock(monkeypatch, CONNECTED_AT))
    with dashboard(path, live_areas=AREAS) as url:
        board = live(url)
    assert len(board["machines"]) == 50
    totals = board["totals"]
    assert totals["reporting_status"] == {"Reporting": 46, "Quiet": 2, "Silent": 2, "Not listening": 0}
    # The two Silent machines last said Running; their reported state is Running or Unknown, never Stopped/Faulted.
    assert (totals["reported_state"]["Faulted"], totals["reported_state"]["Stopped"]) == (3, 4)
    assert totals["reported_state"]["Running"] + totals["reported_state"]["Unknown"] == 43
    assert sum(totals["reported_state"].values()) == sum(totals["reporting_status"].values()) == 50
    assert [(a["name"], a["summary"]) for a in board["areas"]] == [
        ("Inbound", "Inbound 2 Faulted · 1 Silent · 2 Stopped · 16 Running"),
        ("Sortation", "Sortation 1 Silent · 1 Stopped · 13 Running"),
        ("Outbound", "Outbound 1 Faulted · 11 Running"),
        ("Unassigned", "Unassigned 1 Stopped · 1 Running"),
    ]
    by_id = {m["id"]: m for m in board["machines"]}
    placed = [(area["name"], line["name"], machine) for area in board["areas"] for line in area["lines"]
              for machine in line["machines"]]
    assert sorted(machine for _, _, machine in placed) == sorted(by_id), "every machine placed exactly once"
    assert "not-monitored" not in by_id, "a configured machine with no evidence is not invented"
    assert [m for _, line, m in placed if line == "Line A"] == ["robot-sim"] + CONVEYORS[0:11]
    assert [(line, m) for area, line, m in placed if area == "Unassigned"] == [(None, "c48"), (None, "c49")]
    for area, line, machine in placed:
        assert (by_id[machine]["area"], by_id[machine]["line"]) == (area, line)
    for area in board["areas"]:
        members = [by_id[m] for line in area["lines"] for m in line["machines"]]
        assert area["machine_count"] == len(members)
        for axis in ("reported_state", "reporting_status"):
            for value, count in area["counts"][axis].items():
                assert count == sum(m[axis] == value for m in members), (area["name"], axis, value)
    for axis in ("reported_state", "reporting_status"):
        for value, count in totals[axis].items():
            assert count == sum(area["counts"][axis][value] for area in board["areas"])
            assert count == sum(m[axis] == value for m in board["machines"])


def test_tile_positions_never_change_with_state(tmp_path, monkeypatch):
    calm, busy = tmp_path / "calm.sqlite", tmp_path / "busy.sqlite"
    record_fleet(calm, Clock(monkeypatch, CONNECTED_AT), faulted=set(), stopped=set())
    record_fleet(busy, Clock(monkeypatch, CONNECTED_AT), faulted={"c01", "c02", "c48"}, stopped={"c12", "c47"})
    layouts = []
    for path in (calm, busy):
        with dashboard(path, live_areas=AREAS) as url:
            board = live(url)
        layouts.append(([(a["name"], [(l["name"], l["machines"]) for l in a["lines"]]) for a in board["areas"]],
                        [m["id"] for m in board["machines"]]))
    assert layouts[0] == layouts[1]
    assert layouts[0][0][0][0] == "Inbound" and layouts[0][0][-1][0] == "Unassigned"


def test_unconfigured_machines_go_to_unassigned_and_a_starting_board_counts_zero(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, CONNECTED_AT)
    record(path, clock, conveyor=[(EARLY, "Running", True), (EARLY, "FaultCode", 0)], robot=[(EARLY, "idle", 0)])
    clock.at("2026-11-05T10:00:02+00:00")
    with dashboard(path, live_areas=AREAS) as url:
        board = live(url)
    assert [(a["name"], a["summary"], a["lines"]) for a in board["areas"]] == [
        ("Inbound", "Inbound 1 Stopped", [{"name": "Line A", "machines": ["robot-sim"]}]),
        ("Unassigned", "Unassigned 1 Running", [{"name": None, "machines": ["sim"]}])]
    with dashboard(tmp_path / "missing.sqlite") as url:
        board = live(url)
    assert board["status"] == "starting"
    assert board["areas"] == []
    assert board["totals"] == {"reported_state": {"Faulted": 0, "Stopped": 0, "Running": 0, "Unknown": 0},
                               "reporting_status": {"Reporting": 0, "Quiet": 0, "Silent": 0, "Not listening": 0}}


def test_the_area_config_can_name_a_machine_and_its_source_label(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, CONNECTED_AT)
    record(path, clock, conveyor=[(EARLY, "Running", True), (EARLY, "FaultCode", 0)], robot=[(EARLY, "picking", 0)])
    clock.at("2026-11-05T10:00:02+00:00")
    areas = [{"name": "Packaging", "lines": [{"name": "Cell 1", "machines": [
        {"id": "sim", "name": "Pusher P1", "source_label": "Pusher · OPC UA"}, "robot-sim"]}]}]
    with dashboard(path, live_areas=areas) as url:
        board = live(url)
    assert [(m["id"], m["name"], m["source_label"]) for m in board["machines"]] == [
        ("sim", "Pusher P1", "Pusher · OPC UA"), ("robot-sim", "robot-sim", "Robot · Sparkplug B over MQTT")]
    assert board["areas"][0]["lines"] == [{"name": "Cell 1", "machines": ["sim", "robot-sim"]}]
