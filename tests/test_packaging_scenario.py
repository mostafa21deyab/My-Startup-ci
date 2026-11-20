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
