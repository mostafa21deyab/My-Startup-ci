"""Wear and injected faults of the physics packaging cell (#70, spec #62): the parts that wear, how use wears them,
what physical quantity each fault changes, and the physics fault scenario format.

No fault has a typed-in speed or a time ramp. Each wearing part keeps a damage D: 0 is new, 1 is out of spec (the
standard's failure point, for this unit). Every stroke (or litre of air, for a filter) adds damage, scaled by how the
part is used (Palmgren–Miner linear sum, assumed for seals):

    dD = uses · stress / (u · η_ref)

- η_ref: the part's characteristic life at reference use (cycles; litres for the filter), from the sources below;
- u: this unit's own life, drawn once per run from a Weibull law with shape β ≈ 3.4 and scale 1 (KANG), so two
  identical parts wear differently;
- stress (cylinder seals, guides, fittings, valve seals): (W/1.9 kg)^1.70 · (P/6.3 bar)^1.06 (KANG general
  log-linear fit) · 2^((T − 23 °C)/10) (Freudenberg: +10 °C doubles the ageing rate; ISO 19973-1 tests at 23 °C) ·
  the lubrication factor. Load does not age a valve, a fitting or a reed contact; only the parts listed use it.

Damage maps to a physical quantity between sourced end points: the new value at D = 0, the out-of-spec limit at
D = 1, and one large value at D = 2 (a point past the limit; its position is assumed). Between them the quantity
moves log-linearly in D, and past D = 2 at the same slope (the curve shape is assumed). The physics decides what any
signal shows: a part can be out of spec for a long time before the machine stops, and some never stop it.

A fault scenario for this simulator (`"format": "physics"`) sets each wearing part's starting age (its damage at
the run's start, a fraction of its own life: 0.97 is 97 % of the way to out of spec, 1.4 is past it) and the
operating conditions; events (a mis-set flow control after maintenance, a sensor that slips, a compressor that
loses capacity) begin at a stated machine hour. Physics runs at real speed from there. Starting ages and drawn lives
are recorded-fault truth only: they never appear in a sample (`embodiq.physics_cell.recorded_faults`).

Every number is simulated; parameters cite a source or say "assumed" (docs/physics-cell.md §10, research note
docs/research/2026-11-23-unlisted-faults-and-usage-wear.md, addendum "Wear parameters used by the simulator").
"""

import math

from .known_causes import KNOWN_CAUSES, PNEUMATIC


def _p(value, unit, status, source):
    return {"value": value, "unit": unit, "status": status, "source": source}


# name -> (value, unit, status, source); status as in `physics_cell.PARAMETERS`. Source keys: the unlisted-faults
# research note (KANG, I1, I2A, I10099, FR, SAF, MW, CZ, AC …) and the parameters note (ISC review, TIP3, S3, GR100).
WEAR = {
    # Life law (KANG Tables 6-7: general log-linear fit, stage 1)
    "kang_intercept": _p(20.433, "ln cycles", "paper", "KANG: η = e^20.433 · W^-1.6986 · P^-1.0559"),
    "kang_load_exponent": _p(1.6986, "-", "paper", "KANG Table 7"),
    "kang_pressure_exponent": _p(1.0559, "-", "paper", "KANG Table 7"),
    "weibull_shape": _p(3.3654, "-", "paper", "KANG: one β for all 5 test cells (p = 0.58)"),
    "kang_reference_load": _p(1.9, "kg", "paper", "KANG use level"),
    "kang_reference_pressure": _p(6.3, "bar(g)", "paper", "ISO 19973-1 test pressure (I1), KANG use level"),
    "miner_sum": _p("linear", "-", "assumed", "Palmgren–Miner damage sum; not validated for seals (research Q3 rec 2)"),
    # Conditions
    "wear_reference_temperature": _p(23.0, "°C", "paper", "ISO 19973-1 test temperature 23 ± 10 °C (I1)"),
    "temperature_doubling": _p(10.0, "K", "claim", "FR: +10 °C doubles the elastomer ageing rate"),
    "lubrication_factory_grease": _p(1.0, "×", "paper", "ISO 19973-1 runs with no added lubrication (I1)"),
    "lubrication_oiled": _p(1.0, "×", "assumed", "no source gives a life gain for oiled air"),
    "lubrication_washed_out": _p(10.0, "×", "assumed", "oiled, then the oiler stopped (FT, SSY): runs dry; wear ∝ "
                                                         "friction (Archard), dry 5-20× lubricated (ISC 2024 review)"),
    # Characteristic lives at reference use
    "valve_b10": _p(47e6, "cycles", "unverified", "SMC SY B10 47 M (manual copy, one source; A4)"),
    "reed_b10": _p(2e6, "operations", "assumed", "GR100 minimum life at 24 V/10 mA (claim) taken as B10; not D-A93"),
    "fitting_life": _p("Kang η", "cycles", "assumed", "no fitting life found; the cylinder-seal law is used"),
    "filter_life": _p(2.0, "years", "assumed", "SAF: replace before 2 years; taken as the life at nominal flow"),
    "filter_duty": _p((16.0, 250.0), "h/day, days/year", "assumed", "research Q5 calendar arithmetic"),
    # End points: new (D = 0), out of spec (D = 1), large (D = 2)
    "leak_new": _p((1.2, 0.8), "dm³/h ANR", "paper", "ISO 10099 Table 1 acceptance, ø32 / ø25, per chamber; "
                                                         "each new unit draws 0 to this (assumed)"),
    "leak_limit": _p(12.0, "dm³/h ANR", "unverified", "ISO 19973-3 §8.3 via Chang 2017 and the ISO 19973-1 Annex B "
                                                       "snippet (corroborated number; bore row unverified)"),
    "leak_test_pressure": _p(6.3, "bar(g)", "paper", "ISO 19973-1 test pressure, for the ANR to C conversion"),
    "fitting_leak_large": _p(1 / 16, "inch hole", "derived", "TIP3 1/16″ orifice ≈ 2.7 Nl/s at 6 bar; at D = 2 "
                                                             "(assumed position)"),
    "bypass_large": _p(1 / 32, "inch hole", "derived", "TIP3 1/32″ orifice ≈ 0.69 Nl/s at 6 bar; at D = 2 "
                                                       "(assumed position)"),
    "leak_hole_b": _p(0.5, "-", "assumed", "critical pressure ratio of a leak orifice"),
    "friction_limit": _p(5.0, "× healthy", "derived", "CZ failure at 0.12 MPa minimum actuating pressure ≈ 97 N on "
                                                      "ø32 vs 10-18 N healthy: 5-10× (Q4), lower end"),
    "friction_large": _p(20.0, "× healthy", "assumed", "upper end of dry vs lubricated friction 5-20× (ISC review); "
                                                       "at D = 2"),
    "valve_off_time_limit": _p(2.5, "× catalog", "paper", "ISO 19973-2 Amd 1 Annex B: off-time > 2.5 × catalog"),
    "valve_limit_rest": _p(24.0, "h", "paper", "ISO 19973-2 Amd 1 B.3.4: off-time after a 24 h rest"),
    "valve_healthy_stiction": _p(0.3, "of the return force", "assumed", "spool seal stiction of a new valve"),
    "stiction_rest_law": _p("ln(1 + t / 1 s)", "-", "assumed", "static friction grows with the log of rest time "
                                                               "(Dieterich 1972, rocks); scaled to 1 at 24 h"),
    "valve_delay_law": _p("√((1 − x0)/(1 − x))", "-", "assumed", "spool travel time under the net return force; "
                                                                 "x = stiction / return force, stuck at x ≥ 1"),
    "valve_stuck_delay": _p(10.0, "s", "assumed", "a stuck spool waits longer than any PLC timeout"),
    "filter_new_drop": _p(0.01, "MPa", "assumed", "new element at the reference flow"),
    "filter_limit": _p(0.1, "MPa", "claim", "SAF p.7: replace when the pressure drop reaches 0.1 MPa"),
    "filter_large": _p(0.3, "MPa", "assumed", "at D = 2"),
    "filter_reference_flow": _p(100.0, "Nl/min", "assumed", "a station's flow while a cylinder fills"),
    # Idle times and the leak-down test (research A5, A6)
    "break_start": _p(4.0, "h into each shift", "assumed", "one break per 8 h shift"),
    "break_length": _p(0.5, "h", "assumed", "one 30 min break per shift"),
    "leak_test_settle": _p(10.0, "s", "derived", "A6: gas temperature settles in ≈ 1.6 s; hold after a settle"),
    "leak_test_hold": _p(30.0, "s", "derived", "A6: a 30-60 s hold after a 10 s settle"),
    "leak_test_supply_volume": _p(0.013, "L", "assumed", "0.5 m of the 5.7 mm tube between shut-off and valve"),
    "cell_test_hold": _p(10.0, "min", "assumed", "receiver decay with the compressor stopped (DOE method 2)"),
    "receiver_temperature_drift": _p(0.5, "K", "assumed", "one sd over a hold; A6: 1 K ≈ 0.03 bar"),
    "detection_scatter": _p(3.0, "× healthy scatter", "assumed", "a signal shows a fault when it moves this far from "
                                                                 "its no-fault twin"),
}

# The known causes A-E as physical changes, and the unlisted faults (never on the known cause list, never trained).
# `wear`: damage grows with use from the starting age; else an event that begins at an hour. `would_show`: the sensor
# or test that would show it when none of the cell's signals or tests does (research Q4, A5-A6).
FAULT_KINDS = {
    "A": {"name": "fitting leak", "stations": PNEUMATIC, "wear": "pressure cycles of the line",
          "quantity": "leak conductance to atmosphere on one cylinder line",
          "would_show": "the station leak-down test in that line's position, or an ultrasonic leak survey"},
    "B": {"name": "extended end sensor dead or shifted", "stations": PNEUMATIC, "wear": "switch operations (dead)",
          "quantity": "reed contact (dead at D = 1) or switch point (a slip, in mm)",
          "would_show": "a position sensor (IO-Link) or a reed contact-resistance check"},
    "C": {"name": "guide friction", "stations": PNEUMATIC, "wear": "strokes under load and pressure",
          "quantity": "seal and guide friction factor",
          "would_show": "a minimum working pressure test (ISO 19973-3 §8.4)"},
    "D": {"name": "compressor pressure drop", "stations": ("air-line",), "wear": None,
          "quantity": "compressor delivery and a header leak",
          "would_show": "a compressor flow meter or the load/unload test (DOE method 1)"},
    "E": {"name": "valve sticking", "stations": PNEUMATIC, "wear": "switching cycles; rest time",
          "quantity": "spool stiction, worse after a rest",
          "would_show": "the valve off-time after a rest (ISO 19973-2 Amd 1 Annex B)"},
    "U1": {"name": "flow control mis-set", "stations": PNEUMATIC, "wear": None,
           "quantity": "one meter-out needle opening, after maintenance",
           "would_show": "extend and retract stroke times reported apart"},
    "U2": {"name": "filter clogging", "stations": PNEUMATIC, "wear": "air throughput",
           "quantity": "filter element conductance in the station supply",
           "would_show": "a filter differential pressure gauge (SAF: replace at 0.1 MPa)"},
    "U5": {"name": "piston-seal bypass", "stations": PNEUMATIC, "wear": "strokes under load and pressure",
           "quantity": "internal leak conductance across the piston",
           "would_show": "the station leak-down test, or a flow meter at standstill"},
}
UNLISTED = tuple(kind for kind in FAULT_KINDS if kind not in KNOWN_CAUSES)
LUBRICATION = {"factory grease": "lubrication_factory_grease", "oiled": "lubrication_oiled",
               "washed out": "lubrication_washed_out"}
SCENARIO_FIELDS = {"format", "name", "title", "machine_hours", "seed", "faults"}
OPTIONAL_FIELDS = {"conditions", "reset_hours"}
CONDITION_FIELDS = {"ambient_c", "pack_mass_kg", "stations"}
STATION_CONDITION_FIELDS = {"lubrication", "temperature_c"}
COMMON_FAULT_FIELDS = {"id", "kind", "station", "component"}
FAULT_FIELDS = {"A": {"starting_age", "line"}, "B": {"starting_age", "mode", "begins_hours", "shift_mm"},
                "C": {"starting_age"}, "D": {"begins_hours", "capacity", "leak_mm"},
                "E": {"starting_age"}, "U1": {"begins_hours", "direction", "opening"},
                "U2": {"starting_age"}, "U5": {"starting_age"}}


def v(name):
    return WEAR[name]["value"]


class PhysicsScenarioError(ValueError):
    pass


def _number(value, what, low, high):
    if type(value) not in (int, float) or not low <= value <= high:
        raise PhysicsScenarioError(f"{what} must be a number between {low} and {high}")
    return float(value)


def parse(data):
    """Validate a physics fault scenario; unknown fields are refused, so a typo never silently drops a fault."""
    if extra := set(data) - SCENARIO_FIELDS - OPTIONAL_FIELDS:
        raise PhysicsScenarioError(f"Unknown fault scenario fields: {', '.join(sorted(extra))}")
    if missing := SCENARIO_FIELDS - set(data):
        raise PhysicsScenarioError(f"Missing fault scenario fields: {', '.join(sorted(missing))}")
    for field in ("name", "title"):
        if not isinstance(data[field], str) or not data[field].strip():
            raise PhysicsScenarioError(f"Fault scenario {field} must be text")
    hours = _number(data["machine_hours"], "machine_hours", 1, 24 * 14)
    if type(data["seed"]) is not int:
        raise PhysicsScenarioError("Fault scenario seed must be a whole number")
    conditions = data.get("conditions") or {}
    if extra := set(conditions) - CONDITION_FIELDS:
        raise PhysicsScenarioError(f"Unknown conditions: {', '.join(sorted(extra))}")
    parsed_conditions = {"ambient_c": _number(conditions.get("ambient_c", 20.0), "ambient_c", -10, 60),
                         "stations": {}}
    if "pack_mass_kg" in conditions:
        parsed_conditions["pack_mass_kg"] = _number(conditions["pack_mass_kg"], "pack_mass_kg", 0.1, 20)
    for station, given in (conditions.get("stations") or {}).items():
        if station not in PNEUMATIC:
            raise PhysicsScenarioError(f"Station conditions apply to {', '.join(PNEUMATIC)}, not {station!r}")
        if extra := set(given) - STATION_CONDITION_FIELDS:
            raise PhysicsScenarioError(f"Unknown station conditions: {', '.join(sorted(extra))}")
        lubrication = given.get("lubrication", "factory grease")
        if lubrication not in LUBRICATION:
            raise PhysicsScenarioError(f"Lubrication must be one of: {', '.join(LUBRICATION)}")
        parsed_conditions["stations"][station] = {
            "lubrication": lubrication,
            "temperature_c": _number(given.get("temperature_c", parsed_conditions["ambient_c"]), "temperature_c",
                                     -10, 80)}
    for station in PNEUMATIC:
        parsed_conditions["stations"].setdefault(station, {"lubrication": "factory grease",
                                                           "temperature_c": parsed_conditions["ambient_c"]})
    reset = data.get("reset_hours")
    if reset is not None:
        _number(reset, "reset_hours", 0.1, 24)
    if not isinstance(data["faults"], list):
        raise PhysicsScenarioError("Fault scenario faults must be a list")
    faults, ids = [], set()
    for fault in data["faults"]:
        faults.append(_fault(fault, ids, hours))
    scenario = {"format": "physics", "name": data["name"], "title": data["title"], "machine_hours": hours,
                "seed": data["seed"], "conditions": parsed_conditions, "faults": faults}
    if reset is not None:
        scenario["reset_hours"] = float(reset)
    return scenario


def _fault(fault, ids, hours):
    if not isinstance(fault, dict):
        raise PhysicsScenarioError("Each injected fault must be an object")
    kind = FAULT_KINDS.get(fault.get("kind"))
    if kind is None:
        raise PhysicsScenarioError(f"Unknown fault kind {fault.get('kind')!r}; playable: {', '.join(FAULT_KINDS)}")
    allowed = COMMON_FAULT_FIELDS | FAULT_FIELDS[fault["kind"]]
    if extra := set(fault) - allowed:
        raise PhysicsScenarioError(f"Unknown fields for fault kind {fault['kind']}: {', '.join(sorted(extra))}")
    if missing := COMMON_FAULT_FIELDS - set(fault):
        raise PhysicsScenarioError(f"Missing injected fault fields: {', '.join(sorted(missing))}")
    if not isinstance(fault["id"], str) or not fault["id"] or fault["id"] in ids:
        raise PhysicsScenarioError("Each injected fault needs its own text id")
    ids.add(fault["id"])
    if fault["station"] not in kind["stations"]:
        raise PhysicsScenarioError(f"Fault kind {fault['kind']} cannot act on {fault['station']!r}")
    if not isinstance(fault["component"], str) or not fault["component"].strip():
        raise PhysicsScenarioError("Injected fault component must be text")
    parsed = {key: fault[key] for key in COMMON_FAULT_FIELDS}
    letter = fault["kind"]
    mode = fault.get("mode", "dead")
    if letter == "B" and mode not in ("dead", "shifted"):
        raise PhysicsScenarioError("Fault kind B mode must be dead or shifted")
    event = letter in ("D", "U1") or (letter == "B" and mode == "shifted")
    if event:
        if "starting_age" in fault:
            raise PhysicsScenarioError(f"Fault kind {letter} ({mode if letter == 'B' else 'event'}) begins at an "
                                       "hour; it has no starting age")
        if not 0 <= _number(fault.get("begins_hours", -1), "begins_hours", 0, hours) < hours:
            raise PhysicsScenarioError("begins_hours must be within the scenario")
        parsed["begins_hours"] = float(fault["begins_hours"])
    else:
        if "begins_hours" in fault:
            raise PhysicsScenarioError(f"Fault kind {letter} wears from its starting age; it has no begins_hours")
        parsed["starting_age"] = _number(fault.get("starting_age", -1), "starting_age", 0, 3)
    if letter == "A":
        parsed["line"] = fault.get("line", "cap")
        if parsed["line"] not in ("cap", "rod"):
            raise PhysicsScenarioError("Fault kind A line must be cap or rod")
    if letter == "B":
        parsed["mode"] = mode
        if mode == "shifted":
            parsed["shift_mm"] = _number(fault.get("shift_mm", 0), "shift_mm", -30, 30)
    if letter == "D":
        parsed["capacity"] = _number(fault.get("capacity", 1.0), "capacity", 0, 1)
        parsed["leak_mm"] = _number(fault.get("leak_mm", 0.0), "leak_mm", 0, 10)
        if parsed["capacity"] == 1.0 and parsed["leak_mm"] == 0.0:
            raise PhysicsScenarioError("Fault kind D needs a capacity below 1 or a header leak_mm")
    if letter == "U1":
        parsed["direction"] = fault.get("direction", "extend")
        if parsed["direction"] not in ("extend", "retract"):
            raise PhysicsScenarioError("Fault kind U1 direction must be extend or retract")
        parsed["opening"] = _number(fault.get("opening", 1.0), "opening", 0.01, 10)
    return parsed


def is_event(fault):
    return "begins_hours" in fault


# --- Damage law -------------------------------------------------------------------------------------------------
def kang_life(load_kg, pressure_bar):
    """KANG characteristic life (cycles) at a load and gauge pressure."""
    return math.exp(v("kang_intercept")) * max(load_kg, 1e-3) ** -v("kang_load_exponent") * max(
        pressure_bar, 0.1) ** -v("kang_pressure_exponent")


def b10_to_scale(b10):
    """Weibull characteristic life from a B10 at the Weibull shape (derived: η = B10 / (−ln 0.9)^(1/β))."""
    return b10 / (-math.log(0.9)) ** (1 / v("weibull_shape"))


def temperature_factor(celsius):
    return 2 ** ((celsius - v("wear_reference_temperature")) / v("temperature_doubling"))


def lubrication_factor(name):
    return v(LUBRICATION[name])


def pressure_factor(bar):
    return (max(bar, 0.1) / v("kang_reference_pressure")) ** v("kang_pressure_exponent")


def load_factor(kg):
    return (max(kg, 1e-3) / v("kang_reference_load")) ** v("kang_load_exponent")


def reference_life(kind):
    """η_ref (cycles, or Nl for a filter left to the caller) at the reference use of each wearing kind."""
    if kind in ("A", "C", "U5"):
        return kang_life(v("kang_reference_load"), v("kang_reference_pressure"))
    if kind == "E":
        return b10_to_scale(v("valve_b10"))
    if kind == "B":
        return b10_to_scale(v("reed_b10"))
    raise KeyError(kind)


def draw_life(rng):
    """This unit's life multiplier u: Weibull, shape β (KANG), scale 1."""
    return rng.weibullvariate(1.0, v("weibull_shape"))


def between(damage, new, limit, large):
    """The physical quantity at a damage: log-linear from new (D = 0) to the limit (D = 1) to the large value
    (D = 2), and on at the second segment's slope past it (curve shape assumed)."""
    d = max(damage, 0.0)
    low, high, x = (new, limit, d) if d <= 1 else (limit, large, d - 1)
    return low * (high / low) ** x


def leak_conductance(dm3_per_hour, gauge_bar=None):
    """ISO 6358 C (dm³/(s·bar)) of a choked leak passing this ANR flow at the test pressure (derived)."""
    gauge = v("leak_test_pressure") if gauge_bar is None else gauge_bar
    return dm3_per_hour / 3600 / (gauge + 1.01325)


def hole_conductance(inches):
    """ISO 6358 C of a round leak hole, from TIP3's 1/32″ ≈ 0.69 Nl/s at 6 bar (≈ 0.1 dm³/(s·bar)), ∝ area."""
    return 0.69 / 7.0 * (inches / (1 / 32)) ** 2


def stiction_rest(seconds):
    """Rest-time factor h: 1 after the ISO 24 h rest, log in the rest time (assumed form)."""
    return math.log1p(max(seconds, 0.0)) / math.log1p(v("valve_limit_rest") * 3600)


def stiction_limit():
    """Stiction ratio x at which a valve with D = 1 reaches 2.5× catalog off-time after a 24 h rest (derived from
    the ISO limit and the delay law)."""
    x0 = v("valve_healthy_stiction")
    return 1 - (1 - x0) / v("valve_off_time_limit") ** 2


def valve_delay_factor(damage, rest_seconds):
    """Switching delay over the healthy one after `rest_seconds` at rest; None when the spool sticks."""
    x0 = v("valve_healthy_stiction")
    x = x0 + (stiction_limit() - x0) * max(damage, 0.0) * stiction_rest(rest_seconds)
    return None if x >= 1 else math.sqrt((1 - x0) / (1 - x))
