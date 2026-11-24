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

from embodiq.fault_scenarios import parse_scenario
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
