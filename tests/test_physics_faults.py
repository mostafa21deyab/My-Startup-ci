"""Wear and faults on the physics cell (#70, spec #62), through the public `play` sample stream (Seam 2).

Expected values come from the ticket, the research notes (docs/research/2026-11-23-unlisted-faults-and-usage-wear.md,
docs/research/2026-11-22-simulator-parameters-and-wear-ranges.md) and the vendors' own troubleshooting tables, never
from the code's own output:
- wear follows use: Kang 2008 life ∝ load^-1.70 · pressure^-1.06, ×2 per +10 °C, lubrication washed out wears faster;
- signatures (research Q1 table, Festo FD §9 Tab. 7, SMC b01/b02/b03, SAF, SAS): U1 one direction only, normal
  pressures; U2 station pressure sags under flow, header normal; U5 flow at both end positions; A flow and leak-down
  on the leaking line; C slower strokes at normal pressure; D header falls, both stations slow; E late start after a
  rest; B dead: the PLC never sees "extended";
- leak-down (research A6): a cylinder at the 12 dm³/h limit decays ≈ 1.8 bar/min in a ≈ 0.11 L station hold, about
  10× a new one, and adds only ≈ 0.00075 bar/min to the whole-cell decay of a 270 L receiver.
"""

import re
from pathlib import Path

import pytest

from embodiq.fault_scenarios import ScenarioError, load_scenario, parse_scenario
from embodiq.leak_check import truth_shown
from embodiq.physics_faults import UNLISTED, WEAR
from embodiq.simulators import simulator

PHYSICS = simulator("physics")


def physics(faults, hours=48, seed=5, **conditions):
    return parse_scenario({"format": "physics", "name": "test", "title": "test", "machine_hours": hours,
                           "seed": seed, "conditions": conditions, "faults": faults})


def first_stop(samples):
    return next((s["machine_hours"] for s in samples
                 if any(r["FaultCode"] for r in s["stations"].values())), None)


def stroke_rise(samples, until):
    """How much the pusher's extend stroke grew from the start to the running sample at `until` hours (ms)."""
    running = [s for s in samples if s["stations"]["pusher"]["Running"] and s["machine_hours"] <= until]
    return running[-1]["stations"]["pusher"]["StrokeTime"] - running[0]["stations"]["pusher"]["StrokeTime"]


def test_the_same_wear_fault_under_heavier_use_wears_faster_no_typed_in_speed():
    # A pusher guide already past out of spec (starting age 2.1 of its life), its oiler stopped (washed out).
    guide = [{"id": "C1", "kind": "C", "station": "pusher", "component": "guide P1-G1", "starting_age": 2.1}]
    washed = {"pusher": {"lubrication": "washed out"}}
    light = list(PHYSICS.play(physics(guide, pack_mass_kg=1.0, stations=washed)))
    heavy = list(PHYSICS.play(physics(guide, pack_mass_kg=5.0, stations=washed)))
    hot = list(PHYSICS.play(physics(guide, pack_mass_kg=1.0, ambient_c=40.0, stations=washed)))
    # Same part, same starting age, same seed: only the use differs. The heavier pack stops it sooner...
    stop_heavy, stop_light = first_stop(heavy), first_stop(light)
    assert stop_heavy is not None and (stop_light is None or stop_heavy < stop_light)
    # ...and the stroke slows gradually on the way (friction, through the physics), faster when heavier or hotter.
    until = stop_heavy - 1
    assert stroke_rise(heavy, until) > stroke_rise(light, until) + 20
    assert stroke_rise(hot, until) > stroke_rise(light, until) + 10
    assert max(s["stations"]["pusher"]["StrokeTime"] for s in heavy if s["machine_hours"] < stop_heavy) < 1000


STORY = [{"id": "C1", "kind": "C", "station": "pusher", "component": "guide P1-G1", "starting_age": 2.1},
         {"id": "E1", "kind": "E", "station": "sealer", "component": "valve S1-V1", "starting_age": 1.2},
         {"id": "U5", "kind": "U5", "station": "sealer", "component": "piston seal S1-K1", "starting_age": 0.9},
         {"id": "U1", "kind": "U1", "station": "sealer", "component": "flow control S1-F2", "begins_hours": 30,
          "direction": "retract", "opening": 0.1}]


def test_starting_ages_and_drawn_lives_live_only_in_the_recorded_faults_which_keep_out_of_spec_and_stop():
    scenario = physics(STORY, pack_mass_kg=5.0, stations={"pusher": {"lubrication": "washed out"}})
    samples = list(PHYSICS.play(scenario))
    text = repr(samples)
    for word in ("starting_age", "life", "damage", "friction_factor", "leak_dm3", "out_of_spec_before_run"):
        assert word not in text  # never in a sample: not the stations' reports, not the marks
    assert all(set(m) == {"id", "mark"} for s in samples for m in s["marks"])
    recorded = {f["id"]: f for f in PHYSICS.recorded_faults(scenario)}
    c1, e1, u5, u1 = recorded["C1"], recorded["E1"], recorded["U5"], recorded["U1"]
    # The truth keeps each part's starting age and its own drawn life (Weibull, KANG β), and the use behind it.
    assert c1["params"]["starting_age"] == 2.1 and c1["params"]["life_multiplier"] > 0
    assert c1["params"]["conditions"] == {"lubrication": "washed out", "temperature_c": 20.0, "load_kg": 5.5}
    assert c1["kind"] == "C" and c1["listed"] and not u1["listed"] and not u5["listed"]
    # ② out of spec and ③ stop: C1 was past its limit before the run began and stopped the pusher in it.
    stop_hour = first_stop(samples)
    assert c1["out_of_spec_hours"] == 0 and c1["params"]["out_of_spec_before_run"] is True
    assert c1["stop_hours"] == stop_hour
    assert c1["shown_by"] and "pusher-sim/StrokeTime" in c1["shown_by"]  # the stroke slowed before the stop
    # U1 is sudden: out of spec at its step, which came while the cell stood stopped (no reset): no stop of its own.
    assert u1["began_hours"] == u1["out_of_spec_hours"] == 30.0 and u1["stop_hours"] is None
    assert u5["out_of_spec_hours"] is None and u5["params"]["starting_age"] == 0.9  # not yet at its limit
    # A failure none of the signals or tests shows is "not detectable", with the sensor or test that would.
    assert e1["not_detectable"] is True and "off-time after a rest" in e1["would_show"]
    assert c1["not_detectable"] is False
    # The leak check that guards every live page and API knows these fields and the unlisted faults' ids.
    for shown in (repr({"starting_age": 2.1}), repr({"life_multiplier": 1.1}), "out_of_spec_at", "U5 began"):
        assert truth_shown(shown, scenario)


def wear_rows(text):
    return {m[0]: m[1:] for m in re.findall(r"^\| `(\w+)` \| ([^|]+) \| ([^|]*) \| (\w+) \| ([^|]+) \|$", text, re.M)}


def test_every_wear_parameter_cites_a_source_or_says_assumed_in_the_code_the_cell_doc_and_the_research_note():
    root = Path(__file__).resolve().parent.parent
    doc = (root / "docs" / "physics-cell.md").read_text()
    cell = wear_rows(doc[doc.index("## 10. Wear and faults"):doc.index("## 11.")])
    note = (root / "docs" / "research" / "2026-11-23-unlisted-faults-and-usage-wear.md").read_text()
    research = wear_rows(note[note.index("Addendum 2026-11-24: wear parameters"):])
    for rows in (cell, research):
        assert set(rows) == set(WEAR)
        for name, parameter in WEAR.items():
            value = parameter["value"]
            shown = " / ".join(f"{v:g}" if isinstance(v, float) else str(v) for v in value) if isinstance(
                value, tuple) else (f"{value:g}" if isinstance(value, float) else str(value))
            assert rows[name][0].strip() == shown and rows[name][2] == parameter["status"]
            assert parameter["status"] in {"claim", "paper", "derived", "assumed", "unverified"}
            assert parameter["source"].strip()


def test_no_fault_speed_or_ramp_in_a_physics_scenario_and_legacy_scenarios_keep_their_simulator():
    # A physics fault has a state (a starting age) or an event hour, never a speed or a ramp.
    for field in ("ramp_hours", "severity", "rate", "onset_hours"):
        with pytest.raises(ScenarioError, match="Unknown fields"):
            physics([{"id": "C1", "kind": "C", "station": "pusher", "component": "g", "starting_age": 0.5,
                      field: 1}])
    with pytest.raises(ScenarioError, match="begins_hours"):  # a wearing part has no begin hour
        physics([{"id": "C1", "kind": "C", "station": "pusher", "component": "g", "begins_hours": 2}])
    with pytest.raises(ScenarioError, match="starting_age"):  # an event has no starting age
        physics([{"id": "U1", "kind": "U1", "station": "pusher", "component": "n", "starting_age": 0.5,
                  "begins_hours": 2}])
    # Legacy scenarios still load in their own format and play on the old simulator only.
    legacy = load_scenario("full-story")
    assert "format" not in legacy and legacy["faults"][0]["ramp_hours"] == 8
    with pytest.raises(ValueError, match="legacy simulator"):
        next(PHYSICS.play(legacy))
    story = load_scenario("physics-story")
    assert story["format"] == "physics" and {f["kind"] for f in story["faults"]} >= set(UNLISTED)


def leak_tests(samples, station):
    """The leak-down readings a run published (one per test: at the start and at each break)."""
    seen = []
    for sample in samples:
        reading = (sample["stations"][station]["LeakDownExtended"], sample["stations"][station]["LeakDownRetracted"],
                   sample["stations"]["air-line"]["LeakDownRate"])
        if not seen or reading != seen[-1]:
            seen.append(reading)
    return seen


def test_a_cylinder_at_its_leak_limit_shows_in_the_station_leak_down_test_and_not_in_the_whole_cell_decay():
    at_limit = [{"id": "U5", "kind": "U5", "station": "pusher", "component": "piston seal P1-K1",
                 "starting_age": 1.0}]  # 12 dm³/h across the piston: the ISO 19973-3 leak limit
    healthy = {seed: leak_tests(list(PHYSICS.play(physics([], hours=24, seed=seed), run_seconds=15)), "pusher")
               for seed in range(11, 16)}
    leaking = {seed: leak_tests(list(PHYSICS.play(physics(at_limit, hours=24, seed=seed), run_seconds=15)),
                                "pusher") for seed in range(11, 16)}
    for seed in healthy:
        assert len(healthy[seed]) == 4  # tested at the start and at each of the three breaks in 24 h
        for new, worn in zip(healthy[seed], leaking[seed]):
            # Station hold (≈ 0.11 L): a new cylinder decays ≈ 0.18 bar/min, one at the limit ≈ 1.8 (research A6).
            assert max(new[:2]) < 0.6
            assert 1.0 < min(worn[:2]) < 2.6 and min(worn[:2]) > 4 * max(new[:2])
            # Whole cell (270 L receiver + pipe, compressor stopped): the leak adds ≈ 0.00075 bar/min to ≈ 0.06,
            # less than the decay moves from run to run (temperature drift during the hold), so it does not show.
            assert 0.04 < new[2] < 0.09
            assert 0 < worn[2] - new[2] < 0.002
    cell = [reading[2] for tests in healthy.values() for reading in tests]
    added = [worn[2] - new[2] for seed in healthy for new, worn in zip(healthy[seed], leaking[seed])]
    assert max(added) < (max(cell) - min(cell)) / 2
