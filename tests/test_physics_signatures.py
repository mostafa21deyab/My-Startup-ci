"""Each known cause and unlisted fault shows its physical signature on the signals real cells report (#70, Seam 2).

Every fault is played beside its no-fault twin: the same scenario and seed without that fault. The physics cell draws
all its noise per sample up front, so the two runs differ only by what the fault does physically. The expected
signatures are the vendors' own troubleshooting entries and the research note's Q1 table
(docs/research/2026-11-23-unlisted-faults-and-usage-wear.md; Festo DSBC FD §9 Tab. 7, SMC trouble-check sheets
b01/b02/b03, SMC SAF, SAS), never the code's output. Where the physics disagrees with the research note's own
reasoning, the cross-check table in docs/physics-cell.md §11 says so and the register holds the problem (K14).
"""

from statistics import median

import pytest

from embodiq.fault_scenarios import parse_scenario
from embodiq.simulators import simulator

PHYSICS = simulator("physics")


def scenario(faults, hours=24, seed=21, **conditions):
    return parse_scenario({"format": "physics", "name": "signature", "title": "signature", "machine_hours": hours,
                           "seed": seed, "conditions": conditions, "faults": faults})


def pair(fault, hours=24, **conditions):
    """(faulted run, no-fault twin) on the same seed."""
    return (list(PHYSICS.play(scenario([fault], hours, **conditions), run_seconds=hours * 1.25)),
            list(PHYSICS.play(scenario([], hours, **conditions), run_seconds=hours * 1.25)))


def running(samples, station):
    return [s for s in samples if s["stations"][station]["Running"]]


def moving(samples, station):
    """Samples taken while the pusher's rod was between its ends: the station draws air for a stroke."""
    return [s for s in running(samples, station) if 0 < s["stations"]["pusher"]["Position"] < 100]


def idle(samples, station):
    return [s for s in samples if s["stations"][station]["PackMLState"] == 4]  # PackML Idle: a break


def change(faulted, twin, station, signal, pick=running):
    """Median change of a signal, faulted minus twin, over the samples both runs share in a state."""
    shared = {s["index"] for s in pick(faulted, station)} & {s["index"] for s in pick(twin, station)}
    return median(f["stations"][station][signal] - t["stations"][station][signal]
                  for f, t in zip(faulted, twin) if f["index"] in shared)


def first_stop(samples):
    return next((s for s in samples if any(r["FaultCode"] for r in s["stations"].values())), None)


def test_u1_a_flow_control_mis_set_slows_one_direction_only_at_normal_pressures():
    # Festo FD §9: "one-way flow control valves throttle the exhaust air too much"; SMC b01 "Restrictor is not
    # adjusted properly". Research Q1: that direction's travel time steps, the other stays, pressures stay normal.
    faulted, twin = pair({"id": "U1", "kind": "U1", "station": "sealer", "component": "flow control S1-F2",
                          "begins_hours": 6, "direction": "extend", "opening": 0.6})
    before = [s["stations"] for s in faulted if s["machine_hours"] < 6]
    assert before == [t["stations"] for t in twin if t["machine_hours"] < 6]  # nothing until it is mis-set: a step
    after = [f for f in faulted if f["machine_hours"] > 6]
    twin_after = [t for t in twin if t["machine_hours"] > 6]
    assert change(after, twin_after, "sealer", "StrokeTime") > 40
    assert abs(change(after, twin_after, "sealer", "RetractStrokeTime")) < 5
    assert abs(change(after, twin_after, "sealer", "InletPressure")) < 0.03
    assert abs(change(after, twin_after, "air-line", "HeaderPressure", pick=lambda s, _: s)) < 0.01
    assert change(after, twin_after, "sealer", "AirFlow", pick=idle) == 0  # no flow at standstill


def test_u1_closed_far_enough_stops_the_cell_at_once_out_of_spec_and_stop_together():
    faulted, _ = pair({"id": "U1", "kind": "U1", "station": "pusher", "component": "flow control P1-F2",
                       "begins_hours": 6, "direction": "extend", "opening": 0.15})
    stop = first_stop(faulted)
    assert stop is not None and 6 <= stop["machine_hours"] < 6.5
    assert stop["stations"]["pusher"]["FaultCode"] == 104
    marks = {(m["id"], m["mark"]): s["machine_hours"] for s in faulted for m in s["marks"]}
    assert marks[("U1", "out_of_spec")] == marks[("U1", "stop")] == stop["machine_hours"]  # sudden: ② = ③


def test_u2_a_clogging_filter_sags_the_station_pressure_under_flow_with_the_header_normal():
    # SMC SAF: "Clog of the element", replace when the pressure drop reaches 0.1 MPa. Research Q1: the inlet sags
    # during strokes, the static pressure and the header stay normal, both directions slow slightly.
    faulted, twin = pair({"id": "U2", "kind": "U2", "station": "pusher", "component": "filter P1-FR1",
                          "starting_age": 1.6})
    assert change(faulted, twin, "pusher", "InletPressure", pick=moving) < -0.1  # sags while a stroke draws air
    assert abs(change(faulted, twin, "pusher", "InletPressure", pick=idle)) < 0.01  # static pressure normal
    assert abs(change(faulted, twin, "air-line", "HeaderPressure", pick=lambda s, _: s)) < 0.01
    assert change(faulted, twin, "pusher", "StrokeTime") > 0 and change(faulted, twin, "pusher",
                                                                        "RetractStrokeTime") >= 0


def test_u5_a_piston_seal_bypass_flows_at_both_end_positions():
    # SMC b02/b03: "There is always leakage from the silencer" -> "Wear of cylinder piston seal". Research Q1:
    # flow out of the valve exhaust at both end positions; seen only with a station flow signal.
    faulted, twin = pair({"id": "U5", "kind": "U5", "station": "sealer", "component": "piston seal S1-K1",
                          "starting_age": 1.5})
    assert change(faulted, twin, "sealer", "AirFlow", pick=idle) > 0.5  # l/min at standstill (a break)
    assert change(faulted, twin, "sealer", "AirFlow") > 0.5  # and while running
    assert change(faulted, twin, "sealer", "LeakDownExtended", pick=idle) > 0.5
    assert change(faulted, twin, "sealer", "LeakDownRetracted", pick=idle) > 0.5  # both holds: across the piston


def test_a_a_fitting_leak_shows_in_its_own_line_only():
    # SMC b03 external leakage at fittings and tubes. A leak on the cap line leaks only while that line holds air:
    # it shows in the extended leak-down hold and in the running flow, not in the retracted hold.
    faulted, twin = pair({"id": "A1", "kind": "A", "station": "pusher", "component": "fitting P1-F2",
                          "starting_age": 1.5, "line": "cap"})
    assert change(faulted, twin, "pusher", "LeakDownExtended", pick=idle) > 1.0
    assert abs(change(faulted, twin, "pusher", "LeakDownRetracted", pick=idle)) < 0.05
    assert change(faulted, twin, "pusher", "AirFlow") > 1.0
    assert first_stop(faulted) is None  # far past its limit and the pusher still makes its strokes


def test_c_guide_friction_slows_both_directions_at_normal_pressure():
    # Festo FD §9 / research Q1: higher friction slows the stroke and adds breakaway; pressure stays normal.
    faulted, twin = pair({"id": "C1", "kind": "C", "station": "sealer", "component": "guide S1-G1",
                          "starting_age": 1.6})
    assert change(faulted, twin, "sealer", "StrokeTime") > 10 and change(faulted, twin, "sealer",
                                                                         "RetractStrokeTime") > 10
    assert abs(change(faulted, twin, "sealer", "InletPressure")) < 0.03
    assert change(faulted, twin, "sealer", "AirFlow", pick=idle) == 0


def test_d_a_compressor_losing_capacity_drops_the_header_and_slows_both_stations_together():
    # Research Q1 / D: the shared header falls, so both pneumatic stations slow down together.
    faulted, twin = pair({"id": "D1", "kind": "D", "station": "air-line", "component": "compressor AL-K1",
                          "begins_hours": 2, "capacity": 0.12})
    after = [s for s in faulted if s["machine_hours"] > 2.5]
    twin_after = [t for t in twin if t["machine_hours"] > 2.5]
    shared = lambda s, _: [x for x in s if x["stations"]["pusher"]["Running"]]  # noqa: E731
    assert change(after, twin_after, "air-line", "HeaderPressure", pick=shared) < -1.0
    assert change(after, twin_after, "pusher", "StrokeTime") > 5 and change(after, twin_after, "sealer",
                                                                            "StrokeTime") > 5
    assert first_stop(faulted) is None  # with less air each stroke uses less: the cell runs on, slower


def test_d_a_burst_header_hose_empties_the_270_l_receiver_within_minutes_and_stops_the_cell():
    faulted, _ = pair({"id": "D2", "kind": "D", "station": "air-line", "component": "header hose AL-H1",
                       "begins_hours": 2, "leak_mm": 6.0})
    stop = first_stop(faulted)
    assert stop is not None and 2 <= stop["machine_hours"] < 2.5  # within the 0.2 h after it bursts
    assert stop["stations"]["air-line"]["HeaderPressure"] < 1.0


def test_e_a_sticking_valve_starts_late_after_a_rest_and_runs_normally_in_between():
    # ISO 19973-2 Amd 1 tests the off-time after a 24 h rest; SMC: switch valves at least once per 30 days. A valve
    # far past its limit runs its strokes almost normally, then sticks on the first stroke after a break.
    faulted, twin = pair({"id": "E1", "kind": "E", "station": "sealer", "component": "valve S1-V1",
                          "starting_age": 2.0})
    stop = first_stop(faulted)
    assert stop is not None and 4.5 <= stop["machine_hours"] < 5.0  # right after the first break (4.0-4.5 h)
    before = [s for s in faulted if s["machine_hours"] < 4.0]
    assert abs(change(before, [t for t in twin if t["machine_hours"] < 4.0], "sealer", "StrokeTime")) < 3
    sealer = stop["stations"]["sealer"]
    assert sealer["FaultCode"] == 104 and sealer["ValveCommand"] and sealer["RetractedSensor"]  # never left


def test_b_a_dead_end_sensor_stops_the_cell_with_no_warning_before():
    # SMC b01 / research: the PLC never sees "extended" and times out on the next stroke; pressure is normal.
    faulted, twin = pair({"id": "B1", "kind": "B", "station": "pusher", "component": "extended end sensor P1-S2",
                          "starting_age": 0.9995})
    stop = first_stop(faulted)
    assert stop is not None
    before = [s["stations"] for s in faulted if s["index"] < stop["index"]]
    assert before == [t["stations"] for t in twin[:len(before)]]  # nothing shows before it dies
    pusher = stop["stations"]["pusher"]
    assert pusher["FaultCode"] == 104 and pusher["ValveCommand"] and not pusher["ExtendedSensor"]
    marks = {(m["id"], m["mark"]) for m in stop["marks"]}
    assert {("B1", "out_of_spec"), ("B1", "stop")} <= marks


@pytest.mark.parametrize("shift, stops", [(1.0, False), (5.0, True)])
def test_b_a_slipped_sensor_reads_longer_or_never_switches(shift, stops):
    faulted, twin = pair({"id": "B2", "kind": "B", "station": "sealer", "component": "extended end sensor S1-S2",
                          "mode": "shifted", "begins_hours": 3, "shift_mm": shift})
    assert (first_stop(faulted) is not None) is stops
    if not stops:  # switching 1 mm later: the PLC reads a slightly longer stroke at once
        after = [s for s in faulted if s["machine_hours"] > 3]
        assert change(after, [t for t in twin if t["machine_hours"] > 3], "sealer", "StrokeTime") > 1
