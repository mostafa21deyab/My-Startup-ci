"""Fault scenario playback of the simulated packaging cell, through its public `play` interface.

`play` is what the demo plays into the stations' OPC UA servers, and what later tickets use to generate simulated
incidents offline. Expected values come from the ticket (#45): fault 104 when a stroke exceeds 1000 ms, about 48 h
of machine time in about 60 s, the same seed gives the same run.
"""

import pytest

from embodiq.fault_scenarios import ScenarioError, load_scenario, parse_scenario
from embodiq.packaging import TRANSFER_TIMEOUT, play, plan


def strokes(samples, station="pusher"):
    return [s["stations"][station]["StrokeTime"] for s in samples]


def first_fault(samples, station="pusher"):
    return next((s for s in samples if s["stations"][station]["FaultCode"] == TRANSFER_TIMEOUT), None)


def test_the_same_seed_gives_the_same_run_and_another_seed_a_different_one():
    scenario = load_scenario("air-leak")
    assert list(play(scenario, seed=7)) == list(play(scenario, seed=7))
    assert strokes(play(scenario, seed=7)) != strokes(play(scenario, seed=8))


def test_about_48_hours_of_machine_time_play_in_about_60_seconds_and_compression_is_configurable():
    scenario = load_scenario("air-leak")
    default, fast = plan(scenario), plan(scenario, run_seconds=20)
    assert default["machine_hours"] == 48 and default["run_seconds"] == 60
    assert default["compression"] == 48 * 3600 / 60
    assert fast["compression"] == 48 * 3600 / 20
    for run_seconds in (60, 20):
        samples = list(play(scenario, run_seconds=run_seconds))
        assert samples[0]["machine_hours"] == 0 and samples[-1]["machine_hours"] == 48
        assert len(samples) - 1 == round(run_seconds / plan(scenario)["period_seconds"])


def test_an_air_leak_raises_stroke_time_until_fault_104_on_the_first_stroke_over_1000_ms():
    samples = list(play(load_scenario("air-leak")))
    fault = first_fault(samples)
    assert fault is not None
    before = samples[:fault["index"]]
    assert all(s["stations"]["pusher"]["FaultCode"] == 0 for s in before)
    assert all(t <= 1000 for t in strokes(before))
    assert fault["stations"]["pusher"]["StrokeTime"] > 1000
    healthy = [t for s in before if s["machine_hours"] < 8 for t in [s["stations"]["pusher"]["StrokeTime"]]]
    assert max(healthy) < 600  # a healthy push is well inside the timeout
    # Gradual: the timeout comes hours after the injected fault begins, late enough to watch it build up.
    assert 24 < fault["machine_hours"] < 44
    # The pusher stays Faulted; the cell stops around it (a downstream stop cascades), the air line keeps running.
    after = samples[fault["index"]:]
    assert all(s["stations"]["pusher"]["FaultCode"] == 104 and s["stations"]["pusher"]["Running"] is False
               for s in after)
    assert all(s["stations"][name]["Running"] is False and s["stations"][name]["FaultCode"] == 0
               for s in after for name in ("infeed", "sealer"))
    assert all(s["palletizer"] == "stopped" for s in after)
    assert all(s["stations"]["air-line"]["Running"] is True for s in after)


def test_a_healthy_run_never_raises_fault_104():
    samples = list(play(load_scenario("healthy")))
    assert first_fault(samples) is None
    assert all(s["stations"]["sealer"]["FaultCode"] == 0 for s in samples)


def test_pneumatic_stations_report_their_signals_and_inlet_pressure_is_optional():
    sample = next(iter(play(load_scenario("air-leak"))))
    pneumatic = {"Running", "FaultCode", "ValveCommand", "ExtendedSensor", "RetractedSensor", "StrokeTime",
                 "LineSpeed", "CycleCount"}
    assert set(sample["stations"]["pusher"]) == pneumatic | {"InletPressure"}
    assert set(sample["stations"]["sealer"]) == pneumatic  # inlet pressure sensor not fitted
    assert set(sample["stations"]["air-line"]) == {"Running", "FaultCode", "HeaderPressure"}
    assert set(sample["stations"]["infeed"]) == {"Running", "FaultCode", "LineSpeed", "CycleCount"}
    assert 5.5 < sample["stations"]["air-line"]["HeaderPressure"] < 7


def test_each_injected_fault_begins_once_at_its_onset():
    scenario = load_scenario("air-leak")
    onsets = [(s["machine_hours"], fault) for s in play(scenario) for fault in s["onsets"]]
    [(hours, fault)] = onsets
    assert fault["cause"] == "A" and fault["station"] == "pusher"
    assert hours >= fault["onset_hours"] and hours - fault["onset_hours"] < plan(scenario)["step_hours"]


@pytest.mark.parametrize("change, message", [
    ({"cause": "Z"}, "Unknown known cause"),
    ({"station": "lift"}, "Unknown station"),
    ({"onset_hours": 60}, "within the scenario"),
    ({"surprise": True}, "Unknown injected fault fields"),
])
def test_a_scenario_with_an_unknown_cause_station_time_or_field_is_refused(change, message):
    fault = {"id": "A1", "cause": "A", "station": "pusher", "component": "fitting P1-F2",
             "onset_hours": 10, "ramp_hours": 20} | change
    with pytest.raises(ScenarioError, match=message):
        parse_scenario({"name": "x", "title": "x", "machine_hours": 48, "seed": 1, "faults": [fault]})


# --- #47: all five known causes, each with its own signal pattern, and the full-story fault scenario ---------------

def one_fault(cause, station, component, onset=10, seed=47, hours=48, **extra):
    return parse_scenario({"name": "t", "title": "t", "machine_hours": hours, "seed": seed, "faults": [
        {"id": "F1", "cause": cause, "station": station, "component": component, "onset_hours": onset} | extra]})


def timeouts(samples):
    """(sample, station) each time a station starts reporting fault 104."""
    found, active = [], set()
    for sample in samples:
        now = {name for name, report in sample["stations"].items() if report["FaultCode"] == TRANSFER_TIMEOUT}
        found += [(sample, name) for name in sorted(now - active)]
        active = now
    return found


def test_a_dead_extended_end_sensor_times_out_on_the_first_stroke_with_pressure_normal_and_no_warning():
    scenario = one_fault("B", "pusher", "end sensor P1-S2", mode="dead")
    samples = list(play(scenario))
    [(fault, station)] = timeouts(samples)
    assert station == "pusher"
    # Sudden: the first sample at or after onset, nothing built up before it.
    assert 10 <= fault["machine_hours"] < 10 + plan(scenario)["step_hours"]
    assert max(strokes(samples[:fault["index"]])) < 600
    pusher = fault["stations"]["pusher"]
    # Commanded out, the rod reached the end but the sensor never says so: the PLC timer runs out just past 1000 ms.
    assert (pusher["ValveCommand"], pusher["ExtendedSensor"], pusher["RetractedSensor"]) == (True, False, False)
    assert 1000 < pusher["StrokeTime"] < 1050
    healthy = samples[fault["index"] - 1]["stations"]["pusher"]["InletPressure"]
    assert abs(pusher["InletPressure"] - healthy) < 0.1  # pressure is normal


def test_a_shifted_end_sensor_switches_late_so_the_stroke_reads_long_with_pressure_normal():
    samples = list(play(one_fault("B", "sealer", "end sensor S1-S2", mode="shifted")))
    [(fault, station)] = timeouts(samples)
    assert station == "sealer" and fault["machine_hours"] - 10 < 0.5
    assert 1050 < fault["stations"]["sealer"]["StrokeTime"] < 1600  # a real reading, just late
    assert abs(fault["stations"]["air-line"]["HeaderPressure"] - 6.2) < 0.1


def window(samples, fault, hours, station="pusher", signal="StrokeTime"):
    """A station's signal over the `hours` of machine time before its timeout."""
    return [s["stations"][station][signal] for s in samples[:fault["index"]]
            if s["machine_hours"] > fault["machine_hours"] - hours]


def jitter(values):
    return sum(abs(b - a) for a, b in zip(values, values[1:])) / (len(values) - 1)


def test_guide_friction_slows_and_scatters_strokes_while_pressure_stays_normal_unlike_a_leak():
    friction = list(play(one_fault("C", "pusher", "guide P1-G1", ramp_hours=20)))
    leak = list(play(one_fault("A", "pusher", "fitting P1-F2", ramp_hours=20)))
    [(f_fault, f_station)], [(l_fault, _)] = timeouts(friction), timeouts(leak)
    assert f_station == "pusher" and f_fault["machine_hours"] - 10 > 8  # gradual: hours of build-up
    healthy = [s["stations"]["pusher"]["InletPressure"] for s in friction[:30]]
    healthy = sum(healthy) / len(healthy)
    # Both slow the stroke for hours before the timeout ...
    assert min(window(friction, f_fault, 1)) > 700 and min(window(leak, l_fault, 1)) > 700
    # ... but only the leak takes pressure with it; friction's strokes scatter more (stick-slip).
    assert abs(sum(window(friction, f_fault, 2, signal="InletPressure")) / len(window(friction, f_fault, 2))
               - healthy) < 0.05
    assert healthy - max(window(leak, l_fault, 2, signal="InletPressure")) > 0.1
    assert jitter(window(friction, f_fault, 6)) > 1.5 * jitter(window(leak, l_fault, 6))
    for samples, fault in ((friction, f_fault), (leak, l_fault)):
        pusher = fault["stations"]["pusher"]
        assert (pusher["ValveCommand"], pusher["ExtendedSensor"], pusher["RetractedSensor"]) == (True, False, False)


@pytest.mark.parametrize("ramp_hours", [0.5, 6])
def test_a_compressor_drop_on_the_shared_air_line_slows_both_pneumatic_stations_at_once(ramp_hours):
    samples = list(play(one_fault("D", "air-line", "compressor AL-K1", ramp_hours=ramp_hours)))
    found = timeouts(samples)
    fault = found[0][0]
    assert {station for sample, station in found if sample is fault} <= {"pusher", "sealer"}
    assert fault["machine_hours"] < 10 + ramp_hours + 1
    before = samples[fault["index"] - 1]["stations"]
    healthy = samples[40]["stations"]  # machine hour 8: before the drop
    assert healthy["air-line"]["HeaderPressure"] - fault["stations"]["air-line"]["HeaderPressure"] > 1.5
    assert healthy["pusher"]["InletPressure"] - fault["stations"]["pusher"]["InletPressure"] > 1.5
    # Both stations slowed together; the one that did not time out stops with the cell (a cascade).
    assert before["pusher"]["StrokeTime"] > healthy["pusher"]["StrokeTime"] + 100
    assert fault["stations"]["sealer"]["StrokeTime"] > healthy["sealer"]["StrokeTime"] + 100
    assert all(fault["stations"][name]["Running"] is False for name in ("infeed", "pusher", "sealer"))


def test_a_compressor_drop_can_only_be_injected_on_the_air_line():
    with pytest.raises(ScenarioError, match="cannot be injected on pusher"):
        one_fault("D", "pusher", "compressor AL-K1")
    with pytest.raises(ScenarioError, match="cannot be injected on air-line"):
        one_fault("A", "air-line", "fitting P1-F2")


@pytest.mark.parametrize("seed", range(12))
def test_a_sticking_valve_makes_isolated_late_strokes_then_times_out_with_the_rod_never_leaving(seed):
    samples = list(play(one_fault("E", "sealer", "valve S1-V1", seed=seed, ramp_hours=4)))
    [(fault, station)] = timeouts(samples)
    assert station == "sealer" and 10 < fault["machine_hours"] < 10 + 4 + 4
    sealer = fault["stations"]["sealer"]
    assert (sealer["ValveCommand"], sealer["ExtendedSensor"], sealer["RetractedSensor"]) == (True, False, True)
    # Pressure is normal; the header does not move.
    assert abs(fault["stations"]["air-line"]["HeaderPressure"] - 6.2) < 0.1


def test_a_sticking_valve_shows_late_strokes_between_normal_ones_before_it_times_out():
    late = 0
    for seed in range(12):
        samples = list(play(one_fault("E", "sealer", "valve S1-V1", seed=seed, ramp_hours=4)))
        [(fault, _)] = timeouts(samples)
        before = window(samples, fault, 4, station="sealer")
        late += sum(1 for a, b, c in zip(before, before[1:], before[2:]) if b > 450 and a < 400 and c < 400)
    assert late >= 6  # intermittent spikes, not a steady rise


def test_with_reset_hours_maintenance_fixes_the_timed_out_station_and_the_cell_runs_healthy_again():
    scenario = parse_scenario({"name": "t", "title": "t", "machine_hours": 48, "seed": 47, "reset_hours": 2,
                               "faults": [{"id": "F1", "cause": "A", "station": "pusher", "component": "fitting P1-F2",
                                           "onset_hours": 10, "ramp_hours": 10}]})
    samples = list(play(scenario))
    [(fault, _)] = timeouts(samples)
    [reset] = [s for s in samples if s["repairs"]]
    assert reset["repairs"] == ["F1"]
    assert 2 <= reset["machine_hours"] - fault["machine_hours"] < 2 + plan(scenario)["step_hours"]
    stopped = samples[fault["index"]:reset["index"]]
    assert all(s["stations"]["pusher"]["FaultCode"] == 104 and s["palletizer"] == "stopped" for s in stopped)
    after = samples[reset["index"]:]
    assert all(s["stations"][name]["Running"] is True and s["stations"][name]["FaultCode"] == 0
               for s in after for name in ("infeed", "pusher", "sealer"))
    assert max(strokes(after)) < 600 and all(s["palletizer"] == "picking" for s in after)


@pytest.mark.parametrize("seed", [None, 1, 2, 3, 4, 5, 6, 7])
def test_the_full_story_plays_every_injected_fault_to_its_own_fault_104_with_the_cell_reset_between(seed):
    scenario = load_scenario("full-story")
    faults = scenario["faults"]
    assert sorted({f["cause"] for f in faults}) == ["A", "B", "C", "D", "E"]
    assert [f["cause"] for f in faults].count("E") == 2
    samples = list(play(scenario, seed=seed))
    found = []  # (sample, stations) per stop: a compressor drop may time out both pneumatic stations at once
    for sample, station in timeouts(samples):
        if found and found[-1][0] is sample:
            found[-1][1].add(station)
        else:
            found.append((sample, {station}))
    # One stop per injected fault, in order: each after its own onset and before the next fault begins.
    assert len(found) == len(faults)
    for (sample, stations), fault, after in zip(found, faults, faults[1:] + [None]):
        assert sample["machine_hours"] >= fault["onset_hours"]
        assert stations == {fault["station"]} or fault["station"] == "air-line"
        if after:
            assert sample["machine_hours"] + scenario["reset_hours"] < after["onset_hours"]
    # Each fault is repaired once, after its timeout; the cell runs again before the next one.
    repairs = [(s["index"], fault_id) for s in samples for fault_id in s["repairs"]]
    assert [fault_id for _, fault_id in repairs] == [f["id"] for f in faults][:len(repairs)]
    assert len(repairs) >= len(faults) - 1
    for (index, _), (sample, _) in zip(repairs, found):
        assert index > sample["index"] and samples[index]["palletizer"] == "picking"


@pytest.mark.parametrize("fault, message", [
    ({"cause": "B", "mode": "loose"}, "mode must be one of"),
    ({"cause": "A", "mode": "dead"}, "Only known cause B takes a mode"),
])
def test_only_an_end_sensor_fault_takes_a_mode_dead_or_shifted(fault, message):
    with pytest.raises(ScenarioError, match=message):
        one_fault(station="pusher", component="x", **fault)
    assert one_fault("B", "pusher", "x")["faults"][0]["mode"] == "dead"


@pytest.mark.parametrize("reset_hours", [0, -1, "2", 48])
def test_a_scenario_with_an_impossible_reset_time_is_refused(reset_hours):
    with pytest.raises(ScenarioError, match="reset_hours"):
        parse_scenario({"name": "x", "title": "x", "machine_hours": 48, "seed": 1, "reset_hours": reset_hours,
                        "faults": []})


def test_an_unknown_scenario_name_is_refused_with_the_built_in_names():
    with pytest.raises(ScenarioError, match="Unknown fault scenario 'nope'; built in: air-leak, full-story, healthy"):
        load_scenario("nope")


def test_early_warning_can_expect_gradual_faults_and_a_slow_compressor_drop_only():
    from embodiq.fault_scenarios import development
    expected = {"A1": "gradual", "B1": "sudden", "E1": "random", "C1": "gradual", "D1": "gradual", "E2": "random"}
    assert {f["id"]: development(f) for f in load_scenario("full-story")["faults"]} == expected
    assert development(one_fault("D", "air-line", "x", ramp_hours=0.5)["faults"][0]) == "sudden"


def test_the_unfamiliar_fault_is_marked_never_to_be_trained():
    from embodiq.fault_scenarios import KNOWN_CAUSES
    assert [letter for letter, cause in KNOWN_CAUSES.items() if not cause.trained] == ["E"]
    assert sorted(KNOWN_CAUSES) == ["A", "B", "C", "D", "E"]
