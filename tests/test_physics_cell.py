"""The physics packaging cell (#69), through its public `play` sample stream (spec #62 Seam 2) and its first check.

Expected values come from the ticket, the research note (docs/research/2026-11-22-simulator-parameters-and-wear-
ranges.md) and vendor data, never from the code's own output: SMC's speed chart (≈ 580 mm/s horizontal, ≈ 360 mm/s
upward), the task spec (100 mm in 300-400 ms, 20-30 packs/min, 8 h shifts, fault 104 over 1000 ms), the derived
air budget (≈ 2.05 Nl per pack, ≈ 18 % of the SX 3 at 30 packs/min) and the signals real cells report (Q8).
The legacy simulator's digests were taken before #69 changed anything, so they prove it still plays the same.
"""

import hashlib
import json
import re
import time
from pathlib import Path

import pytest

from embodiq.fault_scenarios import load_scenario
from embodiq.simulators import SIMULATORS, simulator

PHYSICS, LEGACY = simulator("physics"), simulator("legacy")
HEALTHY = load_scenario("healthy")
NEW_PNEUMATIC = {"PackMLState", "RetractStrokeTime", "ValveSwitchCount", "CoilFault", "InletPressure", "AirFlow",
                 "AirUsed", "LeakDownExtended", "LeakDownRetracted"}
LEGACY_PNEUMATIC = {"Running", "FaultCode", "ValveCommand", "ExtendedSensor", "RetractedSensor", "StrokeTime",
                    "LineSpeed", "CycleCount"}


@pytest.fixture(scope="module")
def healthy():
    began = time.monotonic()
    samples = list(PHYSICS.play(HEALTHY, seed=3))
    return samples, time.monotonic() - began


def test_both_simulators_are_selectable_by_name_and_the_legacy_one_still_plays_old_scenarios_unchanged():
    assert set(SIMULATORS) == {"legacy", "physics"}
    from embodiq import packaging
    assert LEGACY.play is packaging.play
    digests = {"full-story": "e98b1766d4770f588f028df80202a0bc8662883e942cc9ee05b19acde0bd5127",
               "healthy": "b7ec5380706c3950144e81938a4381768d16a14c3e140d505c1cf7b000b4f0cd"}
    for name, digest in digests.items():
        samples = list(LEGACY.play(load_scenario(name)))
        assert hashlib.sha256(json.dumps(samples, sort_keys=True).encode()).hexdigest() == digest
    with pytest.raises(ValueError, match="Unknown simulator"):
        simulator("invented")


def test_the_physics_cell_is_the_default_and_each_simulator_says_how_its_runs_reach_the_truth_store():
    from embodiq import simulators
    assert simulators.DEFAULT == "physics"  # review S3, stories 7-9; the legacy cell stays selectable by name
    assert simulators.default_scenario("physics") == "physics-demo"  # the benchmark keeps physics-story
    assert simulators.default_scenario("legacy") == "full-story"
    legacy, physics = load_scenario("full-story"), load_scenario("physics-story")
    assert simulators.run_scenario("legacy", legacy) == legacy  # old runs keep their scenario record unchanged
    assert simulators.run_scenario("physics", physics) == dict(physics, simulator="physics")
    assert simulators.recorded_faults("legacy", legacy, 47, 60) is None  # its faults are injected, not recorded
    assert simulators.plays("legacy", legacy) and not simulators.plays("legacy", physics)
    assert simulators.plays("physics", physics) and not simulators.plays("physics", legacy)
    assert simulators.plays("physics", load_scenario("healthy")) and simulators.plays("legacy", load_scenario("healthy"))


def test_piston_speed_is_checked_against_the_vendor_speed_chart_within_the_stated_gap():
    check = PHYSICS.speed_check()
    # SMC SY catalog speed chart: ø32, 0.5 MPa, 50 % load, speed controller fully open (read by eye ± 25 mm/s).
    chart_horizontal, chart_upward = 580, 360
    # Stated gap (docs/physics-cell.md §6): the model runs faster than the chart, by no more than 80 %...
    for simulated, chart in ((check["horizontal_mm_s"], chart_horizontal), (check["upward_mm_s"], chart_upward)):
        assert chart <= simulated <= 1.8 * chart
    # ...and lifting the load slows it as much as the chart says (360 / 580 = 0.62), within 10 %.
    assert check["upward_mm_s"] / check["horizontal_mm_s"] == pytest.approx(chart_upward / chart_horizontal, rel=0.1)


def test_a_healthy_run_never_raises_fault_104_and_plays_48_machine_hours_in_minutes(healthy):
    samples, seconds = healthy
    assert samples[0]["machine_hours"] == 0 and samples[-1]["machine_hours"] == 48
    assert len(samples) - 1 == round(60 / PHYSICS.PERIOD)
    assert all(report["FaultCode"] == 0 for sample in samples for report in sample["stations"].values())
    # It runs all the time except one 30 min break per 8 h shift (#70: the leak-down tests need idle times).
    for sample in samples:
        on_break = 4.0 <= sample["machine_hours"] % 8 < 4.5
        assert sample["stations"]["pusher"]["Running"] is not on_break
        assert sample["palletizer"] == ("stopped" if on_break else "picking")
        assert not sample["onsets"] and not sample["repairs"] and not sample["marks"]
    assert seconds < 120  # "a 48-machine-hour run in minutes" on the demo Mac (measured time in notes)


def test_healthy_stroke_times_sit_at_the_commissioned_targets(healthy):
    samples, _ = healthy
    for station, low, high in (("pusher", 300, 400), ("sealer", 250, 350)):  # 100 mm in 300-400 ms (task spec)
        for signal in ("StrokeTime", "RetractStrokeTime"):
            values = [s["stations"][station][signal] for s in samples]
            assert low - 5 <= min(values) and max(values) <= high + 5
            assert max(values) - min(values) < 30  # healthy strokes scatter by milliseconds, not by hundreds
            assert max(values) < PHYSICS.TIMEOUT_MS


def test_the_same_seed_gives_the_same_run_and_another_seed_a_different_one():
    short = dict(HEALTHY, machine_hours=8)
    assert list(PHYSICS.play(short, seed=7, run_seconds=5)) == list(PHYSICS.play(short, seed=7, run_seconds=5))
    other = list(PHYSICS.play(short, seed=8, run_seconds=5))
    assert [s["stations"]["pusher"]["StrokeTime"] for s in other] != [
        s["stations"]["pusher"]["StrokeTime"] for s in PHYSICS.play(short, seed=7, run_seconds=5)]


def test_every_station_reports_the_signals_real_cells_report(healthy):
    samples, _ = healthy
    stations = samples[0]["stations"]
    assert set(stations["pusher"]) == LEGACY_PNEUMATIC | NEW_PNEUMATIC | {"Position"}  # IO-Link position on P1
    assert set(stations["sealer"]) == LEGACY_PNEUMATIC | NEW_PNEUMATIC
    assert set(stations["infeed"]) == {"Running", "FaultCode", "PackMLState", "LineSpeed", "CycleCount"}
    assert set(stations["air-line"]) == {"Running", "FaultCode", "HeaderPressure", "ReceiverPressure",
                                         "CompressorState", "CompressorRunHours", "CompressorLoadedHours",
                                         "LeakDownRate"}
    # Every reported signal has an OPC UA type and unit in the station's published signal list.
    for name, report in stations.items():
        assert set(report) == set(PHYSICS.STATIONS[name]["signals"])
    execute, idle = 6, 4  # PackML Execute and Idle (ISA-TR88.00.02); Idle during a break
    assert {s["stations"][n]["PackMLState"] for s in samples for n in ("infeed", "pusher", "sealer")} == {execute,
                                                                                                         idle}
    assert all(s["stations"][n]["CoilFault"] is False for s in samples for n in ("pusher", "sealer"))
    positions = {s["stations"]["pusher"]["Position"] for s in samples}
    assert min(positions) >= 0 and max(positions) <= 100  # 100 mm stroke
    assert {s["stations"]["pusher"]["ValveCommand"] for s in samples} == {True, False}  # moments across the cycle


def test_counters_and_totals_only_grow_and_count_the_packs_the_line_speed_implies(healthy):
    samples, _ = healthy
    packs = 0.0
    for before, after in zip(samples, samples[1:]):
        h0, h1 = before["machine_hours"], after["machine_hours"]
        # Packs per minute over the 0.2 machine hours, less the minutes of the step that fall in a break.
        breaks = sum(max(0.0, min(h1, k * 8 + 4.5) - max(h0, k * 8 + 4.0)) for k in range(7))
        packs += after["stations"]["infeed"]["LineSpeed"] * (0.2 - breaks) * 60
        for station in ("pusher", "sealer"):
            a, b = before["stations"][station], after["stations"][station]
            assert b["ValveSwitchCount"] >= a["ValveSwitchCount"] and b["AirUsed"] >= a["AirUsed"]
            if after["stations"][station]["Running"]:
                assert b["AirUsed"] > a["AirUsed"]
    last = samples[-1]["stations"]
    assert last["pusher"]["ValveSwitchCount"] == pytest.approx(packs, abs=2)  # one coil switch-on per pack
    assert last["air-line"]["CompressorRunHours"] == 48


def test_the_air_budget_closes_as_the_research_note_derives_it(healthy):
    samples, _ = healthy
    last = samples[-1]["stations"]
    per_pack = (last["pusher"]["AirUsed"] + last["sealer"]["AirUsed"]) / last["pusher"]["CycleCount"]
    assert per_pack == pytest.approx(2.05, rel=0.25)  # ≈ 2.05 Nl per pack (derived in the research note)
    # A compressor delivering 5.7 l/s runs loaded about 18 % of the time at 30 packs/min, less at lower speeds.
    loaded = last["air-line"]["CompressorLoadedHours"] / last["air-line"]["CompressorRunHours"]
    assert 0.05 < loaded < 0.30
    receiver = [s["stations"]["air-line"]["ReceiverPressure"] for s in samples]
    states = {s["stations"]["air-line"]["CompressorState"] for s in samples}
    assert states <= {0, 3, 6} and {3, 6} <= states  # Unloaded, Loaded; Stopped while a whole-cell test holds
    assert min(receiver) > 6.3  # never so low that the regulator loses the 6 bar header
    header = [s["stations"]["air-line"]["HeaderPressure"] for s in samples]
    inlet = [s["stations"][n]["InletPressure"] for s in samples for n in ("pusher", "sealer")]
    assert 5.8 < min(header) and max(header) < 6.1 and max(inlet) < 6.1 and min(inlet) > 5.7
    flows = [s["stations"]["pusher"]["AirFlow"] for s in samples if s["stations"]["pusher"]["Running"]]
    assert 15 < sorted(flows)[len(flows) // 2] < 60  # ≈ 1 Nl per pusher cycle at 20-30 cycles per minute, l/min


def test_line_speed_shifts_and_part_spread_are_drawn_per_run():
    short = dict(HEALTHY, machine_hours=24)
    runs = {seed: list(PHYSICS.play(short, seed=seed, run_seconds=6)) for seed in range(1, 5)}
    patterns = set()
    for samples in runs.values():
        speeds = [(s["machine_hours"], s["stations"]["infeed"]["LineSpeed"]) for s in samples]
        assert {speed for _, speed in speeds} <= {20.0, 25.0, 30.0}
        for shift in range(3):  # one line speed per 8 h shift
            assert len({speed for hours, speed in speeds if shift * 8 <= hours < (shift + 1) * 8}) == 1
        patterns.add(tuple(speed for hours, speed in speeds if hours in (0, 8, 16)))
    assert len(patterns) > 1
    # Two pushers of the same part number use slightly different air per cycle (dead volume, valve spread).
    per_cycle = [s[-1]["stations"]["pusher"]["AirUsed"] / s[-1]["stations"]["pusher"]["CycleCount"]
                 for s in runs.values()]
    assert len({round(v, 3) for v in per_cycle}) > 1 and max(per_cycle) / min(per_cycle) < 1.25


def test_the_physics_cell_refuses_fault_scenarios_until_wear_and_faults_exist():
    with pytest.raises(ValueError, match="healthy"):
        next(PHYSICS.play(load_scenario("air-leak")))


def test_the_equations_and_every_parameter_with_its_source_are_documented():
    doc = (Path(__file__).resolve().parent.parent / "docs" / "physics-cell.md").read_text()
    doc = doc[doc.index("## 8. Parameter table"):doc.index("## 9.")]  # §10 holds the wear table (#70)
    rows = {m[0]: m[1:] for m in re.findall(r"^\| `(\w+)` \| ([^|]+) \| ([^|]*) \| (\w+) \| ([^|]+) \|$", doc, re.M)}
    assert set(rows) == set(PHYSICS.PARAMETERS)
    for name, parameter in PHYSICS.PARAMETERS.items():
        value = parameter["value"]
        shown = " / ".join(f"{v:g}" if isinstance(v, float) else str(v) for v in value) if isinstance(
            value, tuple) else (f"{value:g}" if isinstance(value, float) else str(value))
        assert rows[name][0].strip() == shown and rows[name][2] == parameter["status"]
        assert parameter["status"] in {"claim", "paper", "derived", "given", "calibrated", "assumed", "unverified"}
        assert parameter["source"].strip()
