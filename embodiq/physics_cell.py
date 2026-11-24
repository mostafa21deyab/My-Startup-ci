"""The physics packaging cell: the simulated packaging cell built from published, validated physics (#69, spec #62).

It sits beside the first simulator (`embodiq.packaging`, now selectable as "legacy" through `embodiq.simulators`)
and has the same `play(scenario, seed, run_seconds)` sample stream, the same stations, sources and OPC UA layout,
so the demo, collector, evidence store, bands, TSPulse and early warning take it unchanged. Wear, injected faults,
breaks and leak-down tests (#70): `embodiq.physics_faults` and docs/physics-cell.md §9-11.

Equations, parameters and sources: `docs/physics-cell.md` (committed before any model ran on this simulator).
Every parameter in `PARAMETERS` names its source or says "assumed". In short, per pneumatic station:
- ISO 6358 flow through each restriction (valve, tube, speed controller, cushion), subsonic and choked; elements in
  series are combined numerically as ISO 6358-3 §6 does (`series`); tube C, b, m from ISO 6358-3 Formulae 13-17;
- two chamber pressures (Richer & Hurmuzlu 2000 form, via Carneiro & Almeida 2006), piston motion with static
  Stribeck/Coulomb + viscous friction, rigid end stops, air cushioning over the cushion length, a spool delay plus
  first-order opening, and reed end sensors with switch point, hysteresis and operate time;
- the stroke time is set by a meter-out flow control that a technician adjusts at commissioning until the stroke
  reads its target (`commission`): a setting, not a part property;
- one Kaeser SX 3 compressor (pressure-switch load/unload) and 270 L receiver feed a regulated cell header.
Healthy samples differ only through physical inputs: per-unit spread of parts (drawn per run), per-stroke friction,
pack mass and regulator ripple, sensor noise, the moment within the machine cycle a sample is taken.

Numbers this simulator produces are simulated, never measurements of a real machine.
"""

from contextlib import asynccontextmanager
import math
import random

import numpy as np
from asyncua import ua

from . import physics_faults as wear
from .air_bridge import CALIBRATED as BRIDGE, SOURCE as BRIDGE_SOURCE
from .packaging import (DEFAULT_RUN_SECONDS, LINE_SPEEDS, NAMESPACE, PALLETIZER, PERIOD, PNEUMATIC, SHIFT_HOURS,
                        TIMEOUT_MS, TRANSFER_TIMEOUT, plan, signal_server)
from .packaging import write_sample as _write_sample

__all__ = ["DEFAULT_RUN_SECONDS", "NAMESPACE", "PALLETIZER", "PERIOD", "PNEUMATIC", "TIMEOUT_MS", "TRANSFER_TIMEOUT",
           "PARAMETERS", "STATIONS", "SIGNAL_TYPES", "PACKML", "COMPRESSOR_STATES", "plan", "play", "speed_check",
           "tube", "station_server", "write_sample"]


class HealthyOnly(ValueError):
    """A legacy fault scenario on the physics cell: its faults are ramps and severities, not physical states."""


# --- Parameter table -------------------------------------------------------------------------------------------
# name -> (value, unit, status, source). Status: claim (vendor document), paper (paper or standard), derived (our
# arithmetic from cited numbers), calibrated (MetroPT-3's training split, `embodiq.air_bridge`, #71), assumed (no
# source). Source keys are those of the research note
# docs/research/2026-11-22-simulator-parameters-and-wear-ranges.md; SC1 is the SMC AS in-line catalog (below).
def _p(value, unit, status, source):
    return {"value": value, "unit": unit, "status": status, "source": source}


PARAMETERS = {
    # Gas and flow
    "gas_constant": _p(287.0, "J/(kg·K)", "paper", "ideal-gas constant of air"),
    "reference_temperature": _p(293.15, "K", "paper", "ISO 6358:1989 T0"),
    "reference_density": _p(1.185, "kg/m³", "unverified", "ISO 6358 ρ0 (ideal gas gives 1.182-1.188)"),
    "atmosphere": _p(101.325, "kPa", "assumed", "standard atmosphere at the cell"),
    "alpha_charging": _p(1.4, "-", "paper", "Richer & Hurmuzlu 2000 via CA06 p.302"),
    "alpha_discharging": _p(1.0, "-", "paper", "Richer & Hurmuzlu 2000 via CA06 p.302"),
    "alpha_volume": _p(1.2, "-", "paper", "Richer & Hurmuzlu 2000 via CA06 p.302"),
    "subsonic_index_default": _p(0.5, "-", "assumed", "ISO 6358 default m where none is published (I3)"),
    "laminar_ratio": _p(0.98, "-", "assumed", "flow made linear in Δp above this pressure ratio (numerics)"),
    # Pusher P1: Festo DSBC-32-100-PPVA-N3
    "pusher_bore": _p(32.0, "mm", "claim", "F1"),
    "pusher_rod": _p(12.0, "mm", "claim", "F1"),
    "pusher_stroke": _p(100.0, "mm", "assumed", "our pick within F1's 1-2800 mm"),
    "pusher_moving_mass": _p(0.200, "kg", "derived", "F1: 110 g + 9 g per 10 mm stroke"),
    "pusher_cushion_length": _p(17.0, "mm", "claim", "F2/F3 datasheets (F1 2013 catalog says 20)"),
    "pusher_dead_volume": _p(5.0, "cm³", "assumed", "none published (note 1)"),
    "pusher_static_friction": _p((10.0, 5.0), "N", "paper", "AN05 Table 3, Festo DNGU-32 proxy, extend/retract"),
    "pusher_coulomb_friction": _p((8.8, 3.7), "N", "paper", "AN05 Table 3 (proxy)"),
    "pusher_viscous_friction": _p((44.0, 40.0), "N·s/m", "paper", "AN05 Table 3 (proxy)"),
    "pusher_stribeck_velocity": _p((10.0, 13.0), "mm/s", "paper", "AN05 Table 3 (proxy)"),
    "pusher_stribeck_exponent": _p((2.0, 2.0), "-", "paper", "Assad et al. 2014 Eq. 12"),
    "pusher_plate_mass": _p(0.5, "kg", "assumed", "pusher plate on the rod"),
    "pack_mass": _p((1.0, 5.0), "kg", "assumed", "range; one value drawn per run"),
    "pack_sliding_friction": _p(0.3, "-", "assumed", "μ of a pack sliding on the transfer plate"),
    # Sealer S1: Festo DSNU-25-50-PPV
    "sealer_bore": _p(25.0, "mm", "claim", "F4"),
    "sealer_rod": _p(10.0, "mm", "claim", "F4"),
    "sealer_stroke": _p(50.0, "mm", "claim", "F4 (model -50)"),
    "sealer_moving_mass": _p(0.101, "kg", "derived", "F4: 71 g + 6 g per 10 mm stroke"),
    "sealer_cushion_length": _p(17.0, "mm", "claim", "F4"),
    "sealer_dead_volume": _p(3.0, "cm³", "assumed", "none published"),
    "sealer_static_friction": _p((15.0, 18.0), "N", "paper", "TR19, SMC CM2L25 proxy, extend/retract"),
    "sealer_coulomb_friction": _p((6.0, 5.8), "N", "paper", "TR19 (proxy)"),
    "sealer_viscous_friction": _p((30.0, 25.0), "N·s/m", "paper", "TR19 σ2 (proxy)"),
    "sealer_stribeck_velocity": _p((14.0, 12.0), "mm/s", "paper", "TR19 (proxy)"),
    "sealer_stribeck_exponent": _p((2.5, 1.2), "-", "paper", "TR19 (proxy)"),
    "sealer_head_mass": _p(0.5, "kg", "assumed", "sealing head on the rod; mounted horizontal"),
    # Valves: SMC SY5120-01, one per station
    "valve_supply_C": _p(1.9, "dm³/(s·bar)", "claim", "S2 flow table, P→A"),
    "valve_supply_b": _p(0.35, "-", "claim", "S2, P→A"),
    "valve_exhaust_C": _p(2.4, "dm³/(s·bar)", "claim", "S2, A→EA"),
    "valve_exhaust_b": _p(0.39, "-", "claim", "S2, A→EA"),
    "valve_response": _p(19.0, "ms", "claim", "S2: ≤ 19 ms at 0.5 MPa (upper bound)"),
    "valve_dead_time": _p(5.0, "ms", "assumed", "pure delay before the spool opens (Q2 item 6 form)"),
    "valve_response_spread": _p((0.7, 1.0), "× catalog", "assumed", "per unit; the catalog gives an upper bound"),
    # Speed controller (meter-out) and cushion needle
    "speed_controller_free_C": _p(1.6, "dm³/(s·bar)", "claim", "SC1 AS3002F ø8, free flow (needle closed)"),
    "speed_controller_free_b": _p(0.2, "-", "claim", "SC1 AS3002F ø8"),
    "speed_controller_open_C": _p(1.9, "dm³/(s·bar)", "claim", "SC1 AS3002F ø8, controlled flow, needle open"),
    "speed_controller_b": _p(0.1, "-", "claim", "SC1 AS3002F ø8, controlled flow (kept when throttled: assumed)"),
    "cushion_C": _p(0.15, "dm³/(s·bar)", "assumed", "cushion needle opening; no source"),
    "pusher_stroke_target": _p((300.0, 400.0), "ms", "given", "task spec: 100 mm in 300-400 ms; drawn per unit"),
    "sealer_stroke_target": _p((250.0, 350.0), "ms", "assumed", "drawn per unit"),
    "commissioning_line_speed": _p(25.0, "packs/min", "assumed", "speed the technician sets the needles at"),
    # Tubes and station supply
    "tube_inner_diameter": _p(5.7, "mm", "claim", "F8 Festo PUN-H 8×1.25"),
    "tube_length": _p(1.0, "m", "assumed", "valve to cylinder, each line (SMC chart uses 1 m)"),
    "station_supply_C": _p(5.0, "dm³/(s·bar)", "assumed", "header branch + station air-management unit"),
    "station_supply_b": _p(0.4, "-", "assumed", "header branch + station air-management unit"),
    # End sensors: SMC D-A93 reed
    "sensor_hysteresis": _p(2.0, "mm", "claim", "S3: ≤ 2 mm"),
    "sensor_operate_time": _p(1.2, "ms", "claim", "S3"),
    "sensor_switch_offset": _p(2.0, "mm", "assumed", "switch point before the stroke end (installation)"),
    "sensor_position_spread": _p(0.5, "mm", "assumed", "per unit, one standard deviation"),
    # Air supply: Kaeser SX 3 + AIRCENTER
    "compressor_delivery": _p(5.7, "l/s", "claim", "K1: 0.34 m³/min at 7.5 bar"),
    "receiver_volume": _p(270.0, "L", "claim", "K1"),
    "pipe_volume": _p(10.0, "L", "assumed", "header pipe to the cell"),
    "unload_pressure": _p(7.5, "bar(g)", "assumed", "band top at the SX 3 rating pressure"),
    "load_pressure": _p(BRIDGE["load_pressure"], "bar(g)", "calibrated",
                        f"{BRIDGE_SOURCE}: scaled, the train's load point share between its limit and unload point"),
    "header_set_point": _p(6.0, "bar(g)", "assumed", "cell regulator (task spec)"),
    "regulator_droop": _p(0.02, "bar per Nl/s", "assumed", "header falls with mean cell flow"),
    "regulator_headroom": _p(0.3, "bar", "assumed", "receiver must exceed the set point by this to hold it"),
    "network_leak": _p(BRIDGE["network_leak"], "% of delivery", "calibrated",
                       f"{BRIDGE_SOURCE}: kept as a share, DOE load/unload test on its lowest-demand cycles"),
    # Operation, PLC and sensors
    "line_speeds": _p(LINE_SPEEDS, "packs/min", "given", "task spec 20-30; one per shift, drawn per run"),
    "shift_length": _p(float(SHIFT_HOURS), "h", "given", "task spec"),
    "plc_timeout": _p(float(TIMEOUT_MS), "ms", "given", "task spec, fault 104"),
    "plc_scan": _p(2.0, "ms", "assumed", "stroke time resolution of the PLC"),
    "ambient_temperature": _p(20.0, "°C", "assumed", "constant; air at T0"),
    "flow_filter": _p(3.0, "s", "assumed", "within the 0.05-5 s filters of real flow sensors (Q8)"),
    "flow_noise": _p(1.0, "% of reading", "assumed", "one standard deviation"),
    "pressure_noise": _p(0.002, "bar", "assumed", "station sensors, one standard deviation"),
    "air_line_pressure_noise": _p(BRIDGE["air_line_pressure_noise"], "bar", "calibrated",
                                  f"{BRIDGE_SOURCE}: kept, TP3 noise; header and receiver sensors, one sd"),
    "regulator_ripple": _p(0.003, "bar", "assumed", "per stroke, one standard deviation"),
    "unit_friction_spread": _p(0.10, "log sd", "assumed", "per unit (K7: no source)"),
    "unit_valve_spread": _p(0.03, "sd", "assumed", "per unit, relative C"),
    "unit_dead_volume_spread": _p(0.10, "sd", "assumed", "per unit, relative"),
    "stroke_friction_spread": _p(0.03, "log sd", "assumed", "per stroke (K7: no source)"),
    "stroke_pack_mass_spread": _p(0.02, "sd", "assumed", "per pack, relative"),
}
SOURCES = {"SC1": "SMC AS in-line speed controllers catalog, Flow Rate and Sonic Conductance, p.3: "
                  "https://static.smc.eu/pdf/AS-B_in-line_EU.pdf (AS3002F, current successor of AS3001F)"}


def _v(name):
    return PARAMETERS[name]["value"]


R, T0, RHO0 = _v("gas_constant"), _v("reference_temperature"), _v("reference_density")
P_ATM = _v("atmosphere") * 1e3
BAR, MM, DM3 = 1e5, 1e-3, 1e-8  # Pa, m, m³/(s·Pa) per dm³/(s·bar)
RT = R * T0
A_IN, A_OUT, A_VOL = _v("alpha_charging"), _v("alpha_discharging"), _v("alpha_volume")
M_DEFAULT, R_LIN = _v("subsonic_index_default"), _v("laminar_ratio")
REFERENCE_LITRE = RHO0 * 1e-3  # kg of air in one litre at ISO 6358 reference conditions (20 °C, 100 kPa)


# --- ISO 6358 elements -----------------------------------------------------------------------------------------
def _outlet_pressure(p1, q, C, b, m):
    """Downstream pressure at which an element passes q from p1; None when q is above its choked flow."""
    qmax = C * RHO0 * p1
    if q > qmax:
        return None
    phi = q / qmax
    return (b + (1 - b) * math.sqrt(max(0.0, 1 - phi ** (1 / m)))) * p1


def series(*elements, p1=7 * BAR):
    """One ISO 6358 element (C, b, m) for elements in series with no volume between them, found numerically: the
    flow is marched through the elements (ISO 6358-3 §6 method); C from the choked flow, b where the flow first falls
    below 99.9 % of it, m from the flow at the midpoint between b and 1."""
    def end(q):
        p = p1
        for C, b, m in elements:
            p = _outlet_pressure(p, q, C, b, m)
            if p is None:
                return -1.0
        return p

    def bisect(ok, lo, hi, rounds=40):
        for _ in range(rounds):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if ok(mid) else (lo, mid)
        return lo

    qmax = bisect(lambda q: end(q) >= 0, 0.0, min(C for C, _, _ in elements) * RHO0 * p1)
    q_at = lambda r: bisect(lambda q: end(q) >= r * p1, 0.0, qmax, 30)  # noqa: E731
    b = bisect(lambda r: q_at(r) >= 0.999 * qmax, 0.0, 1.0, 25)
    r = (1 + b) / 2
    m = math.log(max(q_at(r) / qmax, 1e-9)) / math.log(1 - ((r - b) / (1 - b)) ** 2)
    return qmax / (RHO0 * p1), b, m


def tube(diameter_mm, length_m):
    """(C in dm³/(s·bar), b, m) of a resin tube, ISO 6358-3:2014 Formulae 13-17 (±15 % per the standard)."""
    d = diameter_mm * MM
    k = 2.35e-3 * d ** -0.31
    C = math.pi * d * d / (2e3 * math.sqrt(k * length_m / d + 1))
    b = 4.8e2 * C / d ** 2
    return C / DM3, b, 0.58 - 0.1 * b


def _element(C_dm3, b, m=M_DEFAULT):
    return C_dm3 * DM3, b, m


def _vflow(p1, p2, C, b, m):
    """Signed ISO 6358 mass flow from node 1 to node 2 (arrays), and the element's conductance dq/dΔp where the flow
    is linear (near equal pressures; 0 elsewhere), for the linearly implicit pressure step."""
    high, low = np.maximum(p1, p2), np.minimum(p1, p2)
    r = low / high
    x = (np.minimum(r, R_LIN) - b) / (1 - b)
    phi = np.where(r <= b, 1.0, np.clip(1 - x * x, 0.0, None) ** m)
    linear = r > R_LIN
    phi = np.where(linear, phi * (1 - r) / (1 - R_LIN), phi)
    conductance = np.where(linear, C * RHO0 * (1 - ((R_LIN - b) / (1 - b)) ** 2) ** m / (1 - R_LIN), 0.0)
    return np.sign(p1 - p2) * C * RHO0 * high * phi, conductance


# --- The cylinder cycle, many at once ----------------------------------------------------------------------------
DT_MOVE, DT_PARK = 1e-3, 1e-2  # s; the stroke converges to < 0.5 ms at 1 ms (docs/physics-cell.md)
LANE_KEYS = ("AA", "AB", "Arod", "L", "M_ext", "M_ret", "V0A", "V0B", "ps", "half", "Fs_e", "Fc_e", "vs_e", "n_e",
             "s2_e", "Fs_r", "Fc_r", "vs_r", "n_r", "s2_r", "Fload", "Fg", "td_on", "td_off", "tau", "on_ext",
             "on_ret", "hyst", "cushion", "phase", "leakA", "leakB", "bypass") + tuple(
    f"{path}_{k}" for path in ("sup", "exA", "exB", "cuA", "cuB") for k in ("C", "b", "m"))
LEAK_B, LEAK_M = 0.5, 0.5  # critical ratio and subsonic index of a leak hole (assumed; physics_faults.WEAR)
TIMEOUT_S = 1.0  # the PLC timeout, s (TIMEOUT_MS)


def cycles(lanes, count=2, window=None):
    """Integrate `count` machine cycles of every lane (one cylinder each) in lockstep and measure the last one.

    A cycle starts with the valve energised (extend), de-energises at `half` (retract) and ends at 2·`half`. One
    cycle starts from rest (retracted, rod side at supply); more start at the first retract from rest (extended,
    cap side at supply), and the cycles before the last bring the chambers to their periodic state.
    Returns per lane: extend and retract times (s, from command to end sensor; nan if never reached), header air
    used in the last cycle (kg), and at the moment `phase` (s into the last cycle): position, valve command, end
    sensors, instantaneous header flow and its mean over the `window` (s, default the flow filter) before it
    (kg/s; the cycles are periodic, so a window longer than a cycle repeats the last one); and the position when
    the PLC timeout ran out after each command (`x_extend_timeout`, `x_retract_timeout`).
    Leaks (#70): `leakA`, `leakB` are leak conductances from each chamber's line to atmosphere and `bypass` one
    across the piston (m³/(s·Pa); 0 for none). `td_on`, `td_off` are the valve's dead times when it switches on and
    off; the spool position follows them as a first-order lag, so a spool that never starts moving stays put."""
    n = len(lanes["AA"])
    g = {k: np.asarray(lanes[k], dtype=float) for k in LANE_KEYS}
    AA, AB, Arod, L = g["AA"], g["AB"], g["Arod"], g["L"]
    half, ps, T = g["half"], g["ps"], 2 * g["half"]
    sup = (g["sup_C"], g["sup_b"], g["sup_m"])
    exA, exB = (g["exA_C"], g["exA_b"], g["exA_m"]), (g["exB_C"], g["exB_b"], g["exB_m"])
    cuA, cuB = (g["cuA_C"], g["cuA_b"], g["cuA_m"]), (g["cuB_C"], g["cuB_b"], g["cuB_m"])
    last_start, finish = (count - 1) * T, count * T
    window = _v("flow_filter") if window is None else window
    whole, rest = np.floor(window / T), np.mod(window, T)
    wraps = g["phase"] < rest  # the window's partial cycle starts in the cycle before
    snap_at, window_at = last_start + g["phase"], last_start + np.mod(g["phase"] - rest, T)
    warm = count > 1
    t, x, v = (half.copy(), L.copy(), np.zeros(n)) if warm else (np.zeros(n), np.zeros(n), np.zeros(n))
    pA, pB = (ps.copy(), np.full(n, P_ATM)) if warm else (np.full(n, P_ATM), ps.copy())
    spool = np.full(n, 1.0 if warm else 0.0)  # 1: P→A and B→exhaust open
    leakA, leakB, bypass = g["leakA"], g["leakB"], g["bypass"]
    used = np.zeros(n)
    ext_t, ret_t = np.full(n, np.nan), np.full(n, np.nan)
    ext_on, ret_on = np.full(n, warm), np.full(n, not warm)
    snap = {k: np.full(n, np.nan) for k in ("x", "command", "extended", "retracted", "flow", "total", "before",
                                            "x_ext_to", "x_ret_to")}
    ext_to_at = last_start + np.minimum(TIMEOUT_S, half - DT_MOVE)
    ret_to_at = last_start + half + np.minimum(TIMEOUT_S, half - 2 * DT_MOVE)
    while True:
        active = t < finish
        if not active.any():
            break
        k = np.floor(t / T)
        phase = t - k * T
        on = phase < half
        since = np.where(on, phase, phase - half)
        moving = since >= np.where(on, g["td_on"], g["td_off"])
        s = spool
        settled = (v == 0) & (since > 0.1) & ((on & (x >= L)) | (~on & (x <= 0))) & (np.abs(
            spool - on) < 1e-6)
        dt = np.where(active, np.where(settled, DT_PARK, DT_MOVE), 0.0)
        # Volumes and flows (supply path into each chamber, exhaust path through its meter-out and cushion).
        VA, VB = g["V0A"] + AA * x, g["V0B"] + AB * (L - x)
        cushionA, cushionB = x < g["cushion"], x > L - g["cushion"]
        (qAs, kAs), (qBs, kBs) = _vflow(ps, pA, *sup), _vflow(ps, pB, *sup)
        (qAc, kAc), (qAx, kAx) = _vflow(pA, P_ATM, *cuA), _vflow(pA, P_ATM, *exA)
        (qBc, kBc), (qBx, kBx) = _vflow(pB, P_ATM, *cuB), _vflow(pB, P_ATM, *exB)
        qAs, qBs = s * qAs, (1 - s) * qBs
        qAe, qBe = (1 - s) * np.where(cushionA, qAc, qAx), s * np.where(cushionB, qBc, qBx)
        kA = s * kAs + (1 - s) * np.where(cushionA, kAc, kAx)  # linear-flow conductance on each chamber
        kB = (1 - s) * kBs + s * np.where(cushionB, kBc, kBx)
        inA, outA = np.maximum(qAs, 0) + np.maximum(-qAe, 0), np.maximum(-qAs, 0) + np.maximum(qAe, 0)
        inB, outB = np.maximum(qBs, 0) + np.maximum(-qBe, 0), np.maximum(-qBs, 0) + np.maximum(qBe, 0)
        # Leaks to atmosphere from each line, and across the piston (A to B when pA > pB).
        (qAl, kAl), (qBl, kBl) = _vflow(pA, P_ATM, leakA, LEAK_B, LEAK_M), _vflow(pB, P_ATM, leakB, LEAK_B, LEAK_M)
        qp, kp = _vflow(pA, pB, bypass, LEAK_B, LEAK_M)
        outA, outB = outA + qAl + np.maximum(qp, 0), outB + qBl + np.maximum(-qp, 0)
        inA, inB = inA + np.maximum(-qp, 0), inB + np.maximum(qp, 0)
        kA, kB = kA + kAl + kp, kB + kBl + kp
        dpA = RT / VA * (A_IN * inA - A_OUT * outA) - A_VOL * pA / VA * AA * v
        dpB = RT / VB * (A_IN * inB - A_OUT * outB) + A_VOL * pB / VB * AB * v
        # Piston: pressure force, then static/Coulomb/viscous friction (Karnopp stick at v = 0), end stops.
        F = pA * AA - pB * AB - P_ATM * Arod - g["Fg"]
        out = (v > 0) | ((v == 0) & (F > 0))
        M = np.where(on, g["M_ext"], g["M_ret"])
        load = np.where(on & out, g["Fload"], 0.0)
        Fs = np.where(out, g["Fs_e"], g["Fs_r"]) + load
        Fc = np.where(out, g["Fc_e"], g["Fc_r"]) + load
        vs, nn, s2 = (np.where(out, g[f"{k}_e"], g[f"{k}_r"]) for k in ("vs", "n", "s2"))
        stuck = v == 0
        a = np.where(stuck, np.where(np.abs(F) > Fs, (F - np.sign(F) * Fs) / M, 0.0),
                     (F - (Fc + (Fs - Fc) * np.exp(-(np.abs(v) / vs) ** nn)) * np.sign(v) - s2 * v) / M)
        vn = v + a * dt
        vn = np.where(~stuck & (np.sign(vn) != np.sign(v)), 0.0, vn)
        xn = x + vn * dt
        high, low = xn >= L, xn <= 0
        xn = np.clip(xn, 0.0, L)
        vn = np.where((high & (vn > 0)) | (low & (vn < 0)), 0.0, vn)
        header = qAs + qBs
        used = used + header * dt * (k == count - 1)
        # Linearly implicit in the linear-flow part, so a resting chamber settles stably at long steps.
        pA = np.maximum(pA + dpA * dt / (1 + dt * RT / VA * A_IN * kA), 1e3)
        pB = np.maximum(pB + dpB * dt / (1 + dt * RT / VB * A_IN * kB), 1e3)
        x, v, t = xn, vn, t + dt
        spool = np.where(moving, spool + (on - spool) * (1 - np.exp(-dt / g["tau"])), spool)
        # End sensors: on at the switch point, off past it by the hysteresis.
        ext_on = np.where(x >= L - g["on_ext"], True, np.where(x < L - g["on_ext"] - g["hyst"], False, ext_on))
        ret_on = np.where(x <= g["on_ret"], True, np.where(x > g["on_ret"] + g["hyst"], False, ret_on))
        mine = (k == count - 1) & active
        ext_t = np.where(np.isnan(ext_t) & mine & on & ext_on, since + dt, ext_t)
        ret_t = np.where(np.isnan(ret_t) & mine & ~on & ret_on, since + dt, ret_t)
        before = np.isnan(snap["before"]) & (t >= window_at)
        snap["before"] = np.where(before, used, snap["before"])
        for key, when in (("x_ext_to", ext_to_at), ("x_ret_to", ret_to_at)):
            snap[key] = np.where(np.isnan(snap[key]) & (t >= when), x, snap[key])
        now = np.isnan(snap["x"]) & (t >= snap_at)
        for key, value in (("x", x), ("command", on), ("extended", ext_on), ("retracted", ret_on),
                           ("flow", header), ("total", used)):
            snap[key] = np.where(now, value, snap[key])
    return {"extend": ext_t, "retract": ret_t, "used": used, "x": snap["x"], "command": snap["command"] > 0,
            "extended": snap["extended"] > 0, "retracted": snap["retracted"] > 0, "flow": snap["flow"],
            "x_extend_timeout": snap["x_ext_to"], "x_retract_timeout": snap["x_ret_to"],
            "mean_flow": (whole * used + snap["total"] - snap["before"] + np.where(wraps, used, 0.0)) / window}


# --- Parts: one physical unit per pneumatic station --------------------------------------------------------------
G = 9.81
CHART = {"horizontal_mm_s": 580.0, "upward_mm_s": 360.0, "reading_mm_s": 25.0,
         "source": "SMC SY catalog CAT.EUS11-83Bb, Cylinder Speed Chart (front matter p.1): SY5120-01, CM2 ø32, "
                   "300 mm stroke, 0.5 MPa, 50 % load, T0806 × 1 m, AS3001F-08 fully open; read by eye ± 25 mm/s"}


def _area(diameter_mm):
    return math.pi / 4 * (diameter_mm * MM) ** 2


def _friction(prefix, factor=1.0):
    """Lane friction values (SI) for one cylinder, extend and retract, forces scaled by `factor`."""
    out = {}
    for key, name, scale in (("Fs", "static_friction", factor), ("Fc", "coulomb_friction", factor),
                             ("s2", "viscous_friction", factor), ("vs", "stribeck_velocity", MM),
                             ("n", "stribeck_exponent", 1.0)):
        extend, retract = _v(f"{prefix}_{name}")
        out[f"{key}_e"], out[f"{key}_r"] = extend * scale, retract * scale
    return out


def _paths(valve, meter_out, line, supply_line=None, cushion=False, filter_element=None):
    """Lane flow paths: supply (into either chamber), exhaust through each meter-out (A: retract, B: extend), and
    through each cushion needle then the meter-out over the cushion length. `filter_element` (#70, U2): the station
    filter's element in front of the supply line."""
    supply = [valve["supply"], line, _element(_v("speed_controller_free_C"), _v("speed_controller_free_b"))]
    if supply_line:
        supply.insert(0, supply_line)
    if filter_element:
        supply.insert(0, filter_element)
    out = dict(zip(("sup_C", "sup_b", "sup_m"), series(*supply)))
    for side, C in zip("AB", meter_out):
        controller = _element(C, _v("speed_controller_b"))
        exhaust = series(controller, line, valve["exhaust"])
        through = series(_element(_v("cushion_C"), _v("speed_controller_b")), controller, line,
                         valve["exhaust"]) if cushion else exhaust
        out.update(zip((f"ex{side}_C", f"ex{side}_b", f"ex{side}_m"), exhaust))
        out.update(zip((f"cu{side}_C", f"cu{side}_b", f"cu{side}_m"), through))
    return out


def _valve(spread=1.0, response=1.0):
    total = _v("valve_response") * MM * response
    dead = _v("valve_dead_time") * MM * response
    return {"supply": _element(_v("valve_supply_C") * spread, _v("valve_supply_b")),
            "exhaust": _element(_v("valve_exhaust_C") * spread, _v("valve_exhaust_b")),
            "td": dead, "tau": (total - dead) / 2.3}  # t_d + 2.3·τ = catalog response (90 % open)


def speed_check():
    """The first check (#69): the SMC speed-chart case simulated with this model, beside the chart.

    SY5120-01 valve, ø32 cylinder with 12 mm rod and 300 mm stroke, 0.5 MPa, 50 % load (load weight half the
    theoretical extend force), 1 m tube of 6 mm bore, speed controllers fully open on both lines, rubber bumpers (no
    air cushion). Average speed = stroke / time from valve command to stroke end. The CM2's moving mass is not
    published: Festo's DSBC formula is used (assumed). Returns simulated and chart speeds (mm/s) and the gap."""
    bore, rod, stroke = 32.0, 12.0, 300.0
    AA, Arod = _area(bore), _area(rod)
    pressure = 0.5e6
    load = 0.5 * pressure * AA / G  # kg whose weight is 50 % of the theoretical force
    valve, line = _valve(), _element(*tube(6.0, 1.0))
    volume = _v("pusher_dead_volume") * 1e-6 + _area(6.0) * 1.0
    moving = 0.110 + 0.009 * stroke / 10
    lane = {"AA": AA, "AB": AA - Arod, "Arod": Arod, "L": stroke * MM, "M_ext": moving + load, "M_ret": moving,
            "V0A": volume, "V0B": volume, "ps": P_ATM + pressure, "half": 2.0, "Fload": 0.0, "Fg": 0.0,
            "td_on": valve["td"], "td_off": valve["td"], "tau": valve["tau"], "on_ext": 0.0, "on_ret": 0.0,
            "hyst": 0.0, "cushion": 0.0, "leakA": 0.0, "leakB": 0.0, "bypass": 0.0,
            "phase": 0.0, **_friction("pusher"), **_paths(valve, (_v("speed_controller_open_C"),) * 2, line)}
    lanes = {key: [lane[key], lane[key]] for key in LANE_KEYS}
    lanes["Fg"] = [0.0, load * G]  # horizontal, then lifting the load
    out = cycles(lanes, count=1)
    horizontal, upward = (stroke / float(out["extend"][i]) for i in (0, 1))  # mm/s
    return {"horizontal_mm_s": round(horizontal), "upward_mm_s": round(upward), "chart": CHART,
            "gap": {"horizontal": round(horizontal / CHART["horizontal_mm_s"] - 1, 3),
                    "upward": round(upward / CHART["upward_mm_s"] - 1, 3),
                    "ratio_upward_to_horizontal": round(upward / horizontal, 3),
                    "chart_ratio": round(CHART["upward_mm_s"] / CHART["horizontal_mm_s"], 3)}}


def _unit(station, rng, pack_mass):
    """One station's physical unit, its per-unit spread drawn from `rng` (a random.Random)."""
    prefix = "pusher" if station == "pusher" else "sealer"
    AA, Arod = _area(_v(f"{prefix}_bore")), _area(_v(f"{prefix}_rod"))
    volume = _area(_v("tube_inner_diameter")) * _v("tube_length")
    dead = _v(f"{prefix}_dead_volume") * 1e-6
    friction = math.exp(rng.gauss(0, _v("unit_friction_spread")))
    valve = _valve(1 + rng.gauss(0, _v("unit_valve_spread")), rng.uniform(*_v("valve_response_spread")))
    mass = _v(f"{prefix}_moving_mass") + _v("pusher_plate_mass" if prefix == "pusher" else "sealer_head_mass")
    pushes = prefix == "pusher"
    unit = {"station": station, "valve": valve, "friction_factor": friction,
            "target_ms": (rng.uniform(*_v(f"{prefix}_stroke_target")), rng.uniform(*_v(f"{prefix}_stroke_target"))),
            "AA": AA, "AB": AA - Arod, "Arod": Arod, "L": _v(f"{prefix}_stroke") * MM, "M_ret": mass,
            "M_ext": mass + (pack_mass if pushes else 0.0), "Fg": 0.0,
            "Fload": _v("pack_sliding_friction") * pack_mass * G if pushes else 0.0,
            "V0A": dead * (1 + rng.gauss(0, _v("unit_dead_volume_spread"))) + volume,
            "V0B": dead * (1 + rng.gauss(0, _v("unit_dead_volume_spread"))) + volume,
            "td_on": valve["td"], "td_off": valve["td"], "tau": valve["tau"], "hyst": _v("sensor_hysteresis") * MM,
            "leakA": 0.0, "leakB": 0.0, "bypass": 0.0,
            "on_ext": (_v("sensor_switch_offset") + rng.gauss(0, _v("sensor_position_spread"))) * MM,
            "on_ret": (_v("sensor_switch_offset") + rng.gauss(0, _v("sensor_position_spread"))) * MM,
            "cushion": _v(f"{prefix}_cushion_length") * MM}
    unit.update(_friction(prefix, friction))
    return unit


SUPPLY_LINE = _element(_v("station_supply_C"), _v("station_supply_b"))
LINE = _element(*tube(_v("tube_inner_diameter"), _v("tube_length")))


def _lanes(units, **overrides):
    """Lane arrays for `units` (one per lane); each override is a sequence (one value per lane) or one value."""
    lanes = {key: [unit[key] for unit in units] for key in LANE_KEYS if key in units[0]}
    for key, value in overrides.items():
        lanes[key] = list(value) if isinstance(value, (list, tuple, np.ndarray)) else [value] * len(units)
    return lanes


OPENINGS = np.geomspace(0.03, _v("speed_controller_open_C"), 12)  # needle openings tried first, dm³/(s·bar)
REFINE = np.geomspace(0.8, 1.25, 6)  # then around the first pick


def commission(units, supply_bar):
    """The technician's job: turn each meter-out needle until the PLC reads the unit's target stroke times at the
    commissioning line speed. Done on this model in two rounds: every unit's needles over a range of openings at
    once, then a narrow range around the first pick, each time log-log interpolation to the targets (no needle
    opens past fully open). Returns each unit with its meter-out openings (dm³/(s·bar); A: retract, B: extend),
    its flow paths and its air per cycle (Nl, interpolated the same way)."""
    half = 60 / _v("commissioning_line_speed") / 2
    operate = _v("sensor_operate_time") * MM
    full = _v("speed_controller_open_C")
    picks = [(OPENINGS, OPENINGS)] * len(units)
    for round_ in range(2):
        probe = [dict(unit, **_paths(unit["valve"], (a, b), LINE, SUPPLY_LINE, cushion=True))
                 for unit, (A, B) in zip(units, picks) for a, b in zip(A, B)]
        out = cycles(_lanes(probe, ps=P_ATM + supply_bar * BAR, half=half, phase=0.0), count=1)
        chosen, start = [], 0
        for unit, (A, B) in zip(units, picks):
            part = slice(start, start + len(A))
            start += len(A)
            pair = []
            for times, target, tried in ((out["retract"][part], unit["target_ms"][1], A),
                                         (out["extend"][part], unit["target_ms"][0], B)):
                reads = -np.log(np.nan_to_num((times + operate) * 1e3, nan=1e6))  # rises as the needle opens
                pair.append(min(full, float(np.exp(np.interp(-math.log(target), reads, np.log(tried))))))
            air = float(np.interp(math.log(pair[1]), np.log(B), out["used"][part])) / REFERENCE_LITRE
            chosen.append((pair, air))
        picks = [(np.minimum(pair[0] * REFINE, full), np.minimum(pair[1] * REFINE, full)) for pair, _ in chosen]
    return [dict(unit, meter_out=tuple(pair), air_per_cycle_nl=air,
                 **_paths(unit["valve"], tuple(pair), LINE, SUPPLY_LINE, cushion=True))
            for unit, (pair, air) in zip(units, chosen)]


# --- Air supply: compressor, receiver, regulated cell header ------------------------------------------------------
class AirSupply:
    """Kaeser SX 3 with a pressure switch and the receiver: dp/dt = (R·T/V)·(ṁ_compressor − ṁ_demand), CA06 Eq. 10
    with n = 1 and fixed volume. Loads at the load pressure, unloads at the unload pressure. Over an interval of
    constant demand the pressure is piecewise linear, so it is advanced exactly from switch to switch. The motor runs
    all the time (unloaded running between loads, assumed)."""

    def __init__(self, pressure_bar, loaded):
        self.p, self.loaded, self.loaded_seconds = pressure_bar * BAR, loaded, 0.0
        self.volume = (_v("receiver_volume") + _v("pipe_volume")) * 1e-3
        self.delivery = _v("compressor_delivery") * 1e-3 * P_ATM / RT  # kg/s of free air at intake (20 °C)
        self.leak = self.delivery * _v("network_leak") / 100
        self.low, self.high = _v("load_pressure") * BAR, _v("unload_pressure") * BAR
        self.capacity = 1.0  # share of the rated delivery the compressor still gives (D, #70)

    def copy(self):
        twin = AirSupply.__new__(AirSupply)
        twin.__dict__.update(self.__dict__)
        return twin

    def advance(self, seconds, demand, stopped=False):
        """Run `seconds` with the cell drawing `demand` kg/s (the network leak is added here). `stopped`: the
        compressor is held off (the whole-cell leak-down test, #70); it resumes at its pressure switch after."""
        demand += self.leak
        stopped = stopped and seconds > 0
        while seconds > 0:
            delivery = self.delivery * self.capacity if self.loaded and not stopped else 0.0
            rate = RT / self.volume * (delivery - demand)
            goal = self.high if self.loaded else self.low
            switch = rate and (goal - self.p) * rate > 0 and not stopped
            to_switch = (goal - self.p) / rate if switch else math.inf
            step = min(seconds, to_switch)
            self.p = max(self.p + rate * step, 0.0)
            self.loaded_seconds += step if self.loaded and not stopped else 0.0
            seconds -= step
            if step == to_switch:
                self.loaded = not self.loaded
        if stopped:
            self.loaded = self.p <= self.low


# --- Stations and signals ------------------------------------------------------------------------------------------
B, D, U16, U64 = ua.VariantType.Boolean, ua.VariantType.Double, ua.VariantType.UInt16, ua.VariantType.UInt64
# PackML unit states, ISA-TR88.00.02 / OPC 30050 numbering; only these occur here (Idle: a break, #70).
PACKML = {"Idle": 4, "Execute": 6, "Aborted": 9}
# OPC 40250-1 compressor states, in the order the spec lists them (the numbering is ours, assumed).
COMPRESSOR_STATES = {"Stopped": 0, "Starting": 1, "Stopping": 2, "Unloaded": 3, "Loading": 4, "Unloading": 5,
                     "Loaded": 6}
PNEUMATIC_SIGNALS = {
    "Running": (B, ""), "FaultCode": (U16, ""), "PackMLState": (U16, "PackML state"),
    "ValveCommand": (B, ""), "ExtendedSensor": (B, ""), "RetractedSensor": (B, ""),
    "StrokeTime": (D, "ms"),  # extend: valve command to extended end sensor, as the PLC measures it
    "RetractStrokeTime": (D, "ms"), "ValveSwitchCount": (U64, "switches"), "CoilFault": (B, ""),
    "InletPressure": (D, "bar"), "AirFlow": (D, "l/min"), "AirUsed": (U64, "l"),
    "LineSpeed": (D, "packs/min"), "CycleCount": (U64, "cycles"),
    # Station leak-down test at idle times (#70): pressure decay of the shut-off station, cylinder held each way.
    "LeakDownExtended": (D, "bar/min"), "LeakDownRetracted": (D, "bar/min")}
INFEED_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "PackMLState": (U16, "PackML state"),
                  "LineSpeed": (D, "packs/min"), "CycleCount": (U64, "packs")}
AIR_LINE_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "HeaderPressure": (D, "bar"),
                    "ReceiverPressure": (D, "bar"), "CompressorState": (U16, "OPC 40250-1 state"),
                    "CompressorRunHours": (U64, "h"), "CompressorLoadedHours": (U64, "h"),
                    "LeakDownRate": (D, "bar/min")}  # whole-cell decay, compressor stopped (#70)
LEAK_TESTS = ("LeakDownExtended", "LeakDownRetracted")
# Same stations, sources and names as the legacy cell. Both pneumatic stations have a station air-management unit
# (flow, used air, pressure); the pusher also has an IO-Link position sensor. `unbanded`: Doubles that get no
# healthy band (the position at a random moment of the cycle says nothing about health on its own; a leak-down
# reading comes once per idle time, not as a stream per line speed: how to judge it is #72).
STATIONS = {
    "infeed": {"source": "infeed-sim", "name": "Infeed conveyor C1", "signals": INFEED_SIGNALS},
    "pusher": {"source": "pusher-sim", "name": "Pusher P1",
               "signals": {**PNEUMATIC_SIGNALS, "Position": (D, "mm")}, "unbanded": ("Position", *LEAK_TESTS)},
    "sealer": {"source": "sealer-sim", "name": "Case sealer S1", "signals": PNEUMATIC_SIGNALS,
               "unbanded": LEAK_TESTS},
    "air-line": {"source": "air-line-sim", "name": "Air line · compressor header", "signals": AIR_LINE_SIGNALS,
                 "unbanded": ("LeakDownRate",)},
}
SIGNAL_TYPES = {name: kind for spec in STATIONS.values() for name, (kind, _) in spec["signals"].items()}
BLOCK = 512  # samples integrated together


def header_pressure(cell_flow_nl_s):
    """The regulated cell header (bar g) at a mean cell flow, before ripple: the set point less the droop."""
    return _v("header_set_point") - _v("regulator_droop") * cell_flow_nl_s


def _bar_g(pa):
    return (pa - P_ATM) / BAR


def _inlet(header_abs, flow, supply=None):
    """Station pressure (Pa abs) behind its supply line (and filter) while it draws `flow` kg/s from the header."""
    if flow <= 0:
        return header_abs
    C, b, m = supply or SUPPLY_LINE
    return _outlet_pressure(header_abs, min(flow, C * RHO0 * header_abs), C, b, m)


# --- Wear, injected faults, idle times and the leak-down test (#70) ------------------------------------------------
LIMIT_LEAK = wear.leak_conductance(wear.v("leak_limit")) * DM3
LARGE_LEAK, LARGE_BYPASS = (wear.hole_conductance(wear.v(k)) * DM3 for k in ("fitting_leak_large", "bypass_large"))
NEW_LEAK = dict(zip(PNEUMATIC, (wear.leak_conductance(value) * DM3 for value in wear.v("leak_new"))))
SUPPLY_VOLUME = wear.v("leak_test_supply_volume") * 1e-3
HEADROOM = _v("regulator_headroom")
COMMISSIONED = P_ATM + _v("header_set_point") * BAR  # supply pressure at commissioning (Pa abs)


def _filter_conductance(drop_mpa):
    """ISO 6358 C (SI) of a filter element dropping `drop_mpa` at the reference flow from the header set point."""
    p1 = P_ATM + _v("header_set_point") * BAR
    q = wear.v("filter_reference_flow") / 60 * REFERENCE_LITRE
    x = ((p1 - drop_mpa * 1e6) / p1 - LEAK_B) / (1 - LEAK_B)
    return q / (RHO0 * p1 * (1 - x * x) ** LEAK_M)


FILTER = tuple(_filter_conductance(wear.v(k)) for k in ("filter_new_drop", "filter_limit", "filter_large"))


def _breaks(h0, h1):
    """Within the step (h0, h1]: seconds of break, seconds the whole-cell test holds the compressor stopped, and
    whether a break starts (a leak-down test) or ends (the first stroke after a rest) in it."""
    start, length = wear.v("break_start"), wear.v("break_length")
    hold = wear.v("cell_test_hold") / 60
    idle = held = 0.0
    starts = ends = False
    for k in range(max(0, int(h0 // SHIFT_HOURS) - 1), int(h1 // SHIFT_HOURS) + 2):
        begin = k * SHIFT_HOURS + start
        idle += max(0.0, min(h1, begin + length) - max(h0, begin))
        held += max(0.0, min(h1, begin + hold) - max(h0, begin))
        starts |= h0 < begin <= h1
        ends |= h0 < begin + length <= h1
    return idle * 3600, held * 3600, starts, ends


def _in_break(h):
    return (h % SHIFT_HOURS - wear.v("break_start")) % SHIFT_HOURS < wear.v("break_length")


def _in_hold(h):
    return (h % SHIFT_HOURS - wear.v("break_start")) % SHIFT_HOURS < wear.v("cell_test_hold") / 60


def _leak_flow(p1, conductance):
    """Mass flow (kg/s) out of a volume at p1 through a leak of this conductance to atmosphere."""
    return max(0.0, float(_vflow(np.asarray(p1, float), np.asarray(P_ATM, float), conductance, LEAK_B,
                                 LEAK_M)[0]))


def _decay(volume, conductance, p0):
    """A held, shut-off volume leaking to atmosphere: pressure after the settle and after the hold (Pa abs)."""
    p, t, dt, readings = p0, 0.0, 0.05, []
    for until in (wear.v("leak_test_settle"), wear.v("leak_test_settle") + wear.v("leak_test_hold")):
        while t < until - 1e-9:
            p = max(P_ATM, p - RT / volume * A_OUT * _leak_flow(p, conductance) * dt)
            t += dt
        readings.append(p)
    return readings


class _Run:
    """One physics run: the healthy cell of #69 plus the scenario's wearing parts, events, breaks and leak-down
    tests. Samples come in blocks: the slow state (damage, events, the receiver) is laid out for a block assuming
    the cell runs, every cycle of the block is integrated together, then the samples are emitted in order; a stop
    ends the block, and after a reset the next block starts from the state at the stop."""

    def __init__(self, scenario, seed=None, run_seconds=DEFAULT_RUN_SECONDS):
        if scenario["faults"] and scenario.get("format") != "physics":
            raise HealthyOnly("The physics cell plays healthy scenarios and physics fault scenarios (format "
                              "physics: starting ages, events and conditions); play this scenario on the legacy "
                              "simulator")
        self.scenario, self.steps = scenario, plan(scenario, run_seconds)
        self.seed = seed = scenario["seed"] if seed is None else seed
        rng = random.Random(f"physics:{seed}")
        shifts = math.ceil(scenario["machine_hours"] / SHIFT_HOURS) + 1
        speeds = [rng.choice(LINE_SPEEDS) for _ in range(shifts)]
        drawn = rng.uniform(*_v("pack_mass"))
        conditions = scenario.get("conditions") or {}
        self.pack_mass = conditions.get("pack_mass_kg", drawn)
        self.stations = conditions.get("stations") or {}
        units = commission([_unit(name, rng, self.pack_mass) for name in PNEUMATIC], _v("header_set_point"))
        self.supply = AirSupply(rng.uniform(_v("load_pressure"), _v("unload_pressure")), rng.random() < 0.5)
        new = random.Random(f"physics-new-leaks:{seed}")  # each new unit leaks up to the ISO 10099 acceptance value
        for unit in units:
            unit.update({key: new.uniform(0, NEW_LEAK[unit["station"]]) for key in ("leakA", "leakB", "bypass")})
        self.units = {unit["station"]: unit for unit in units}
        self.load = {"pusher": self.pack_mass + _v("pusher_plate_mass"), "sealer": _v("sealer_head_mass")}
        self.filter_life = {name: wear.v("filter_life") * wear.v("filter_duty")[1] * wear.v("filter_duty")[0] * 60
                            * _v("commissioning_line_speed") * self.units[name]["air_per_cycle_nl"]
                            for name in PNEUMATIC}
        self.n = n = self.steps["samples"] + 1
        self.hours = [round(i * self.steps["step_hours"], 9) for i in range(n)]
        self.speed = np.array([speeds[int(h // SHIFT_HOURS)] for h in self.hours], dtype=float)
        self.half = 30 / self.speed
        # Every random draw is made here, per sample, so a fault never reshuffles the noise: a run with a fault and
        # its no-fault twin differ only by physics.
        noise = np.random.default_rng([seed, 70])
        self.phase = noise.uniform(0, 1, n) * 2 * self.half
        ripple = noise.normal(0, _v("regulator_ripple"), n)
        nominal = sum(u["air_per_cycle_nl"] for u in units) * self.speed / 60  # Nl/s, for the regulator droop
        self.regulated = header_pressure(nominal) + ripple
        self.idle_regulated = _v("header_set_point") + ripple
        scan, sensor = _v("plc_scan"), _v("pressure_noise")
        self.draws = {name: {"friction": np.exp(noise.normal(0, _v("stroke_friction_spread"), n)),
                             "mass": 1 + noise.normal(0, _v("stroke_pack_mass_spread"), n),
                             "jitter": noise.uniform(0, scan, (n, 2)), "rested": noise.uniform(0, scan, (n, 2)),
                             "flow": noise.normal(0, _v("flow_noise") / 100, n), "inlet": noise.normal(0, sensor, n),
                             "leak": noise.normal(0, sensor, (n, 2, 2))} for name in PNEUMATIC}
        air_sensor = _v("air_line_pressure_noise")  # same draws as before #71, scaled to the calibrated sd
        self.air_noise = {"header": noise.normal(0, air_sensor, n), "receiver": noise.normal(0, air_sensor, n),
                          "drift": noise.normal(0, wear.v("receiver_temperature_drift"), n),
                          "test": noise.normal(0, air_sensor, (n, 2))}
        self.faults = {}
        for spec in scenario["faults"]:
            life = wear.draw_life(random.Random(f"physics-wear:{seed}:{spec['id']}"))
            self.faults[spec["id"]] = {"spec": spec, "kind": spec["kind"], "station": spec["station"], "life": life}
        self.truth = {fid: {"marks": {}, "quantity": {}} for fid in self.faults}
        self._paths_cache, self._pending, self.stop_reports, self.causes = {}, (), {}, []

    # Slow state ------------------------------------------------------------------------------------------------
    def initial(self):
        return {fid: {"D": f["spec"].get("starting_age", 0.0), "begun": not wear.is_event(f["spec"]),
                      "out": False, "repaired": False} for fid, f in self.faults.items()}

    def _rate(self, fid, header_bar, air_nl):
        """Damage per cycle of one wearing part (per Nl of air for a filter) at this use."""
        f = self.faults[fid]
        kind, station, life = f["kind"], f["station"], f["life"]
        given = self.stations.get(station, {})
        heat = wear.temperature_factor(given.get("temperature_c", (self.scenario.get("conditions") or {}).get(
            "ambient_c", 20.0)))
        dry = wear.lubrication_factor(given.get("lubrication", "factory grease"))
        pressure = wear.pressure_factor(header_bar)
        if kind in ("C", "U5"):
            return wear.load_factor(self.load[station]) * pressure * heat * dry / (wear.reference_life(kind) * life)
        if kind == "A":
            return pressure * heat / (wear.reference_life(kind) * life)
        if kind == "E":
            return pressure * heat * dry / (wear.reference_life(kind) * life)
        if kind == "B":
            return 0.0 if f["spec"]["mode"] == "shifted" else 1 / (wear.reference_life(kind) * life)
        if kind == "U2":
            return air_nl / (life * self.filter_life[station])
        return 0.0

    def _step(self, i, state, running, header_bar, air_nl, marks):
        """Move the slow state over the step ending at sample i: events that begin, wear from the cycles run,
        parts that cross out of spec (marks)."""
        h = self.hours[i]
        idle, _, _, _ = _breaks(self.hours[i - 1], h) if i else (0.0, 0.0, False, False)
        seconds = max(0.0, self.steps["step_hours"] * 3600 - idle) if i and running else 0.0
        cycles_run = self.speed[i] * seconds / 60
        for fid, f in self.faults.items():
            part = state[fid]
            if part["repaired"]:
                continue
            if not part["begun"] and h >= f["spec"]["begins_hours"] - 1e-9:
                part["begun"] = True
                marks.append({"id": fid, "mark": "began"})
            if not part["begun"]:
                continue
            if i == 0 and not wear.is_event(f["spec"]):
                marks.append({"id": fid, "mark": "began"})
            if cycles_run and not wear.is_event(f["spec"]):
                part["D"] += cycles_run * self._rate(fid, header_bar, air_nl.get(f["station"], 0.0))
            if not part["out"] and (wear.is_event(f["spec"]) or part["D"] >= 1.0):
                part["out"] = True
                marks.append({"id": fid, "mark": "out_of_spec"})

    def physical(self, station, state):
        """The station's physical quantities in this state (the healthy unit's when nothing acts on it)."""
        unit = self.units[station]
        out = {"friction": 1.0, "leakA": unit["leakA"], "leakB": unit["leakB"], "bypass": unit["bypass"],
               "valve": None, "dead": False, "shift": 0.0, "meter": [1.0, 1.0], "filter": None}
        for fid, f in self.faults.items():
            part = state[fid]
            if f["station"] != station or not part["begun"] or part["repaired"]:
                continue
            spec, D = f["spec"], part["D"]
            if f["kind"] == "C":
                out["friction"] *= wear.between(D, 1.0, wear.v("friction_limit"), wear.v("friction_large"))
            elif f["kind"] == "A":
                key = "leakA" if spec["line"] == "cap" else "leakB"
                out[key] += wear.between(D, NEW_LEAK[station], LIMIT_LEAK, LARGE_LEAK)
            elif f["kind"] == "U5":
                out["bypass"] = max(out["bypass"], wear.between(D, NEW_LEAK[station], LIMIT_LEAK, LARGE_BYPASS))
            elif f["kind"] == "E":
                out["valve"] = max(out["valve"] or 0.0, D)
            elif f["kind"] == "B":
                if spec["mode"] == "dead":
                    out["dead"] |= D >= 1.0
                else:
                    out["shift"] += spec["shift_mm"]
            elif f["kind"] == "U1":
                out["meter"][0 if spec["direction"] == "retract" else 1] *= spec["opening"]
            elif f["kind"] == "U2":
                out["filter"] = wear.between(D, *FILTER)
        return out

    def air(self, state):
        """The air line's quantities: compressor capacity share and header leak conductance (SI)."""
        capacity, leak = 1.0, 0.0
        for fid, f in self.faults.items():
            part = state[fid]
            if f["kind"] == "D" and part["begun"] and not part["repaired"]:
                capacity *= f["spec"]["capacity"]
                leak += wear.hole_conductance(f["spec"]["leak_mm"] / 25.4) * DM3
        return capacity, leak

    def paths(self, station, physical):
        """Flow paths after a needle mis-set or with a filter element (cached; the healthy unit's otherwise)."""
        unit = self.units[station]
        if physical["meter"] == [1.0, 1.0] and physical["filter"] is None:
            return {k: unit[k] for k in LANE_KEYS if k[:3] in ("sup", "exA", "exB", "cuA", "cuB")}
        filt = None if physical["filter"] is None else round(math.log(physical["filter"]), 2)
        key = (station, tuple(round(m, 4) for m in physical["meter"]), filt)
        if key not in self._paths_cache:
            meter = tuple(c * m for c, m in zip(unit["meter_out"], physical["meter"]))
            element = None if filt is None else (math.exp(filt), LEAK_B, LEAK_M)
            self._paths_cache[key] = _paths(unit["valve"], meter, LINE, SUPPLY_LINE, cushion=True,
                                            filter_element=element)
        return self._paths_cache[key]

    def supply_path(self, physical):
        if physical["filter"] is None:
            return SUPPLY_LINE
        return series((physical["filter"], LEAK_B, LEAK_M), SUPPLY_LINE)

    def idle_flow(self, station, physical, header_bar):
        """Standing leak flow (kg/s) of a station resting retracted: its rod line and the piston bypass."""
        return _leak_flow(P_ATM + header_bar * BAR, physical["leakB"] + physical["bypass"])

    # A block -----------------------------------------------------------------------------------------------------
    def block(self, start, state, supply, air_nl):
        """Lay out and integrate the samples from `start` (the cell running) up to BLOCK samples on. Returns per
        sample: the slow state's marks and quantities, the header, the receiver and the integrated cycles."""
        end = min(self.n, start + BLOCK)
        rows = []
        for i in range(start, end):
            marks = []
            regulated = self.idle_regulated[i] if _in_break(self.hours[i]) else self.regulated[i]
            self._step(i, state, True, float(regulated), air_nl, marks)
            rows.append({"marks": marks, "state": {fid: dict(p) for fid, p in state.items()},
                         "break": _in_break(self.hours[i]),
                         "rested": i > 0 and _breaks(self.hours[i - 1], self.hours[i])[3]})
        air = self.receiver(start, rows, supply)
        header = np.array([row["header"] for row in air])
        return {"start": start, "end": end, "rows": rows, "header": header, "air": air,
                "results": self.integrate(start, rows, header)}

    def integrate(self, start, rows, header):
        """Every running sample's cycle for both stations (and the first stroke after a rest), in one lockstep."""
        lanes, where = {k: [] for k in LANE_KEYS}, []
        for offset, row in enumerate(rows):
            i = start + offset
            if row["break"]:
                continue
            for name in PNEUMATIC:
                unit, physical = self.units[name], self.physical(name, row["state"])
                draw = self.draws[name]
                lane = {k: unit.get(k) for k in LANE_KEYS}
                lane.update(self.paths(name, physical))
                mass = draw["mass"][i]
                lane.update(ps=P_ATM + header[offset] * BAR, half=self.half[i], phase=self.phase[i],
                            M_ext=unit["M_ret"] + (unit["M_ext"] - unit["M_ret"]) * mass, Fload=unit["Fload"] * mass,
                            leakA=physical["leakA"], leakB=physical["leakB"], bypass=physical["bypass"])
                for k in ("Fs_e", "Fc_e", "Fs_r", "Fc_r"):
                    lane[k] = unit[k] * draw["friction"][i] * physical["friction"]
                for k in ("s2_e", "s2_r"):
                    lane[k] = unit[k] * physical["friction"]
                if physical["dead"]:
                    lane["on_ext"] = -1.0  # never switches: the PLC never sees "extended"
                else:
                    lane["on_ext"] = unit["on_ext"] - physical["shift"] * MM
                delays = [("running", self.half[i])] + ([("rested", wear.v("break_length") * 3600)]
                                                         if row["rested"] and physical["valve"] is not None else [])
                for kind, rest in delays:
                    one = dict(lane)
                    if physical["valve"] is not None:
                        factor = wear.valve_delay_factor(physical["valve"], rest)
                        stuck = wear.v("valve_stuck_delay")
                        one["td_on"] = stuck if factor is None else unit["td_on"] * factor
                        if kind == "running":
                            one["td_off"] = one["td_on"]
                    for k in LANE_KEYS:
                        lanes[k].append(one[k])
                    where.append((i, name, kind))
        out = cycles(lanes) if where else None
        results = {"lanes": {}, "air": {}}
        for index, (i, name, kind) in enumerate(where):
            row = {k: out[k][index] for k in out}
            results["lanes"].setdefault(i, {}).setdefault(name, {})[kind] = row
            if kind == "running":
                results["air"].setdefault(i, {})[name] = (float(row["used"]), float(row["used"]) / REFERENCE_LITRE)
        return results

    def demand(self, state, header_bar, running, speed):
        """The cell's air demand (kg/s) at a header pressure: each station's commissioned air per cycle, scaled
        with the supply pressure (ideal gas: a chamber filled to p holds air ∝ p; derived), at the line speed, plus
        its leaks (each line holds air half the cycle, the piston bypass all of it); at rest only the standing
        leaks; and any header leak (D)."""
        p = P_ATM + max(header_bar, 0.0) * BAR
        total = 0.0
        for name in PNEUMATIC:
            unit, physical = self.units[name], self.physical(name, state)
            if running:
                total += unit["air_per_cycle_nl"] * REFERENCE_LITRE * p / COMMISSIONED * speed / 60 + _leak_flow(
                    p, (physical["leakA"] + physical["leakB"]) / 2 + physical["bypass"])
            else:
                total += self.idle_flow(name, physical, header_bar)
        return total + _leak_flow(p, self.air(state)[1])

    def receiver(self, start, rows, supply):
        """The air supply over the block's steps, with breaks and the whole-cell test hold. While the compressor
        keeps up, the regulator holds the header; once the receiver has fallen to the set point plus the
        regulator's headroom, the header settles where the cell's demand meets what the compressor still delivers
        (the receiver just above it)."""
        supply = supply.copy()
        out = []
        for offset, row in enumerate(rows):
            i = start + offset
            capacity, _ = self.air(row["state"])
            supply.capacity = capacity
            regulated = float(self.idle_regulated[i] if row["break"] else self.regulated[i])
            header = regulated
            if i:
                idle, held, _, _ = _breaks(self.hours[i - 1], self.hours[i])
                step = self.steps["step_hours"] * 3600
                running_kg = self.demand(row["state"], regulated, True, self.speed[i])
                idle_kg = self.demand(row["state"], regulated, False, self.speed[i])
                supply.advance(max(step - idle, 0.0), running_kg)
                supply.advance(held, idle_kg, stopped=True)
                supply.advance(max(idle - held, 0.0), idle_kg)
                if _bar_g(supply.p + P_ATM) - HEADROOM < regulated:
                    header = self.balance(row["state"], not row["break"], self.speed[i], supply, regulated)
                    supply.p, supply.loaded = max(supply.p, (header + HEADROOM) * BAR), True
            out.append({"gauge": _bar_g(supply.p + P_ATM), "supply": supply.copy(), "header": header})
        return out

    def balance(self, state, running, speed, supply, regulated):
        """The header (bar g) at which the compressor's remaining delivery meets the cell's demand and the network
        leak; at most the regulated pressure, at least 0 (no air left)."""
        spare = lambda bar: supply.delivery * supply.capacity - supply.leak - self.demand(  # noqa: E731
            state, bar, running, speed)
        if spare(regulated) >= 0:
            return regulated
        if spare(0.0) <= 0:
            return 0.0
        low, high = 0.0, regulated
        for _ in range(30):
            mid = (low + high) / 2
            low, high = (mid, high) if spare(mid) >= 0 else (low, mid)
        return low

    # Leak-down tests ----------------------------------------------------------------------------------------------
    def leak_down(self, i, state, header_bar):
        """The station tests (cylinder held extended, then retracted) and the whole-cell decay at sample i."""
        p0 = P_ATM + header_bar * BAR
        hold = wear.v("leak_test_hold") / 60
        tests, idle = {}, 0.0
        for name in PNEUMATIC:
            unit, physical = self.units[name], self.physical(name, state)
            noise = self.draws[name]["leak"][i]
            readings = []
            for side, (volume, conductance) in enumerate((
                    (unit["AA"] * unit["L"] + unit["V0A"] + SUPPLY_VOLUME, physical["leakA"] + physical["bypass"]),
                    (unit["AB"] * unit["L"] + unit["V0B"] + SUPPLY_VOLUME, physical["leakB"] + physical["bypass"]))):
                settled, held = _decay(volume, conductance, p0)
                measured = (settled + noise[side][0] * BAR) - (held + noise[side][1] * BAR)
                readings.append(round(float(max(measured, 0.0) / BAR / hold), 3))
            tests[name] = dict(zip(LEAK_TESTS, readings))
            idle += self.idle_flow(name, physical, header_bar)
        _, leak = self.air(state)
        receiver = self.supply_volume_flow(idle + _leak_flow(p0, leak))
        minutes = wear.v("cell_test_hold")
        drift = (self.supply.p + P_ATM) * self.air_noise["drift"][i] / T0 / minutes / BAR
        sensor = (self.air_noise["test"][i][0] - self.air_noise["test"][i][1]) / minutes
        tests["air-line"] = round(float(receiver + drift + sensor), 4)
        return tests

    def supply_volume_flow(self, demand):
        """Receiver decay (bar/min) with the compressor stopped: the network leak plus `demand` kg/s."""
        return RT / self.supply.volume * (self.supply.leak + demand) / BAR * 60

    # Samples ------------------------------------------------------------------------------------------------------
    def samples(self):
        state, supply = self.initial(), self.supply
        air_nl = {name: self.units[name]["air_per_cycle_nl"] for name in PNEUMATIC}
        counts = dict.fromkeys(("infeed", *PNEUMATIC), 0.0)
        used = dict.fromkeys(PNEUMATIC, 0.0)
        last = {name: {} for name in PNEUMATIC}
        tests = None
        i = 0
        while i < self.n:
            block = self.block(i, state, supply, air_nl)
            stop = None
            for offset, row in enumerate(block["rows"]):
                i = block["start"] + offset
                state = row["state"]
                supply = block["air"][offset]["supply"]
                self.supply = supply
                header = float(block["header"][offset])
                sample, stop, tests = self._emit(i, row, header, block, counts, used, last, tests, air_nl)
                yield sample
                if stop:
                    break
            i += 1
            if not stop:
                continue
            # Stopped: the cell waits for maintenance (or the run's end); damage stays where it was.
            stopped_at, reset = self.hours[i - 1], self.scenario.get("reset_hours")
            while i < self.n:
                marks, h = [], self.hours[i]
                repairs = reset is not None and h >= stopped_at + reset - 1e-9
                if repairs:  # maintenance replaces the parts that stopped it; other worn parts stay as they are
                    for fid in self.causes:
                        state[fid]["repaired"] = True
                        marks.append({"id": fid, "mark": "repaired"})
                    break
                self._step(i, state, False, 0.0, air_nl, marks)
                header = self._stopped_header(i, state, supply)
                tests = self._tests_due(i, state, header, tests)
                yield self._stopped(i, stop, header, supply, counts, used, last, tests, marks, state, air_nl)
                i += 1
            if i < self.n and reset is not None:
                self._pending = marks  # repair marks go out with the first sample after the reset
            else:
                break

    def _tests_due(self, i, state, header, tests):
        if i == 0 or _breaks(self.hours[i - 1], self.hours[i])[2]:
            return self.leak_down(i, state, header)
        return tests

    def _stopped_header(self, i, state, supply):
        """Advance the air supply over a step with the cell stopped; the header as in `receiver`."""
        supply.capacity = self.air(state)[0]
        regulated = float(self.idle_regulated[i])
        _, held, _, _ = _breaks(self.hours[i - 1], self.hours[i])
        idle_kg = self.demand(state, regulated, False, self.speed[i])
        supply.advance(held, idle_kg, stopped=True)
        supply.advance(self.steps["step_hours"] * 3600 - held, idle_kg)
        if _bar_g(supply.p + P_ATM) - HEADROOM >= regulated:
            return regulated
        header = self.balance(state, False, self.speed[i], supply, regulated)
        supply.p, supply.loaded = max(supply.p, (header + HEADROOM) * BAR), True
        return header

    def _air_report(self, i, header, supply, tests):
        held = _in_hold(self.hours[i])
        return {"Running": True, "FaultCode": 0,
                "HeaderPressure": round(float(header + self.air_noise["header"][i]), 3),
                "ReceiverPressure": round(float(_bar_g(supply.p + P_ATM) + self.air_noise["receiver"][i]), 3),
                "CompressorState": COMPRESSOR_STATES["Stopped" if held else "Loaded" if supply.loaded
                                                     else "Unloaded"],
                "CompressorRunHours": int(self.hours[i]),
                "CompressorLoadedHours": int(supply.loaded_seconds // 3600), "LeakDownRate": tests["air-line"]}

    def _running_seconds(self, i, running):
        """Seconds the cell ran in the step ending at sample i (all of it but the break, unless it was stopped)."""
        if not i or not running:
            return 0.0
        return max(0.0, self.steps["step_hours"] * 3600 - _breaks(self.hours[i - 1], self.hours[i])[0])

    def _count(self, i, name, physical, header, counts, used, seconds, air_nl):
        """Counters and totals over the step ending at sample i: cycles while running, standing leaks otherwise."""
        if not i:
            return
        done = self.speed[i] * seconds / 60
        counts[name] += done
        used[name] += done * air_nl[name] + self.idle_flow(name, physical, header) * (
            self.steps["step_hours"] * 3600 - seconds) / REFERENCE_LITRE

    def _emit(self, i, row, header, block, counts, used, last, tests, air_nl):
        h = self.hours[i]
        marks = list(getattr(self, "_pending", ())) + row["marks"]
        self._pending = ()
        state = row["state"]
        tests = self._tests_due(i, state, header, tests)
        lanes = block["results"]["lanes"].get(i)
        for name, (_, litres) in block["results"]["air"].get(i, {}).items():
            air_nl[name] = litres
        seconds = self._running_seconds(i, True)
        operate = _v("sensor_operate_time")
        stations, timed_out = {}, {}
        for name in PNEUMATIC:
            unit, physical, draw = self.units[name], self.physical(name, state), self.draws[name]
            supply_path = self.supply_path(physical)
            report = {"FaultCode": 0, "CoilFault": False, "LineSpeed": float(self.speed[i])}
            if lanes is None:  # a break: the cell idles retracted, valves off, the station's leaks still flow
                standing = self.idle_flow(name, physical, header)
                report.update({k: last[name][k] for k in ("StrokeTime", "RetractStrokeTime") if k in last[name]},
                              Running=False, PackMLState=PACKML["Idle"], ValveCommand=False, ExtendedSensor=False,
                              RetractedSensor=True, AirFlow=round(float(max(standing / REFERENCE_LITRE * 60 * (
                                  1 + draw["flow"][i]), 0.0)), 2))
                inlet = _bar_g(_inlet(P_ATM + header * BAR, standing, supply_path))
                if name == "pusher":
                    report["Position"] = 0.0
                self._count(i, name, physical, header, counts, used, seconds, air_nl)
            else:
                out = lanes[name]["running"]
                times = [float(out[k] * 1e3 + operate + draw["jitter"][i][j]) for j, k in
                         enumerate(("extend", "retract"))]
                if "rested" in lanes[name]:  # the first stroke after the break, if it is the one that times out
                    rest = lanes[name]["rested"]
                    first = [float(rest[k] * 1e3 + operate + draw["rested"][i][j])
                             for j, k in enumerate(("extend", "retract"))]
                    first = [TIMEOUT_MS + 1.0 if math.isnan(t) else t for t in first]
                    if max(first) > TIMEOUT_MS:
                        times, out = first, rest
                extend, retract = (TIMEOUT_MS + 1.0 if math.isnan(t) else t for t in times)
                if max(extend, retract) > TIMEOUT_MS:
                    timed_out[name] = (extend > TIMEOUT_MS, out, physical)
                    if extend <= TIMEOUT_MS and "StrokeTime" in last[name]:
                        extend = last[name]["StrokeTime"]  # it never got back to extend again: the last extend
                flow = float(out["mean_flow"]) / REFERENCE_LITRE * 60 * (1 + draw["flow"][i])
                inlet = _bar_g(_inlet(P_ATM + header * BAR, float(out["flow"]), supply_path))
                report.update(Running=True, PackMLState=PACKML["Execute"], ValveCommand=bool(out["command"]),
                              ExtendedSensor=bool(out["extended"]), RetractedSensor=bool(out["retracted"]),
                              StrokeTime=round(min(extend, 9999.0), 1), RetractStrokeTime=round(min(retract, 9999.0), 1),
                              AirFlow=round(float(max(flow, 0.0)), 1))
                if name == "pusher":
                    report["Position"] = round(float(out["x"]) / MM * 20) / 20  # 0.05 mm resolution
                last[name] = report
                self._count(i, name, physical, header, counts, used, seconds, air_nl)
            report.update(InletPressure=round(float(inlet + draw["inlet"][i]), 3),
                          ValveSwitchCount=int(counts[name]), AirUsed=int(used[name]), CycleCount=int(counts[name]),
                          **tests[name])
            stations[name] = report
        running = lanes is not None
        if timed_out:  # the stations that just timed out stop the cell on this sample
            for name in PNEUMATIC:
                stations[name].update(Running=False, PackMLState=PACKML["Aborted"])
            for name, (extending, out, physical) in timed_out.items():
                unit = self.units[name]
                x = float(out["x_extend_timeout" if extending else "x_retract_timeout"])
                on_ext = -1.0 if physical["dead"] else unit["on_ext"] - physical["shift"] * MM
                stations[name].update(FaultCode=TRANSFER_TIMEOUT, ValveCommand=extending,
                                      ExtendedSensor=not extending and x >= unit["L"] - on_ext,
                                      RetractedSensor=extending and x <= unit["on_ret"])
                self.stop_reports[name] = {k: stations[name][k] for k in ("ValveCommand", "ExtendedSensor",
                                                                          "RetractedSensor")}
            self.causes = self._causes(i, row, header, timed_out)
            marks += [{"id": fid, "mark": "stop"} for fid in self.causes]
            running = False
        counts["infeed"] += self.speed[i] * seconds / 60
        idle = lanes is None
        sample = {"index": i, "machine_hours": h, "stations": {
            "infeed": {"Running": running, "FaultCode": 0,
                       "PackMLState": PACKML["Idle" if idle else "Execute" if running else "Aborted"],
                       "LineSpeed": float(self.speed[i]), "CycleCount": int(counts["infeed"])},
            "pusher": stations["pusher"], "sealer": stations["sealer"],
            "air-line": self._air_report(i, header, self.supply, tests)},
            "palletizer": "picking" if running else "stopped", "onsets": [], "repairs": [], "marks": marks}
        self._record(i, marks, state)
        if timed_out:
            self.stopped_by = tuple(timed_out)
        return sample, (tuple(timed_out) if timed_out else None), tests

    def _times_out(self, i, row, header, stations):
        """Whether any of these stations' strokes at sample i (with the first one after a rest) exceed the PLC
        timeout in this row's state."""
        lanes = self.integrate(i, [row], np.array([header]))["lanes"].get(i, {})
        operate = _v("sensor_operate_time")
        for name in stations:
            for kind, out in lanes.get(name, {}).items():
                for k in ("extend", "retract"):
                    if math.isnan(out[k]) or out[k] * 1e3 + operate > TIMEOUT_MS:
                        return True
        return False

    def _causes(self, i, row, header, timed_out):
        """The faults that stopped the cell: each out-of-spec fault on a timed-out station or the air line whose
        removal alone lets those strokes finish (the sample re-integrated without it). When none does alone, they
        stopped it together and all count."""
        candidates = [fid for fid, f in self.faults.items() if row["state"][fid]["begun"] and row["state"][fid][
            "out"] and not row["state"][fid]["repaired"] and f["station"] in (*timed_out, "air-line")]
        causes = []
        for fid in candidates:
            trial = {key: dict(part) for key, part in row["state"].items()}
            trial[fid]["repaired"] = True
            regulated = self.regulated[i] if self.faults[fid]["kind"] == "D" else header
            if not self._times_out(i, dict(row, state=trial), regulated, timed_out):
                causes.append(fid)
        return causes or candidates

    def _stopped(self, i, stop, header, supply, counts, used, last, tests, marks, state, air_nl):
        stations = {}
        for name in PNEUMATIC:
            physical = self.physical(name, state)
            standing = self.idle_flow(name, physical, header)
            report = {"Running": False, "FaultCode": 0, "PackMLState": PACKML["Aborted"], "CoilFault": False,
                      "LineSpeed": float(self.speed[i]), "ValveCommand": False, "ExtendedSensor": False,
                      "RetractedSensor": True, "AirFlow": round(standing / REFERENCE_LITRE * 60, 2),
                      **{k: last[name][k] for k in ("StrokeTime", "RetractStrokeTime", "Position") if k in last[name]}}
            if name in stop:
                report.update(FaultCode=TRANSFER_TIMEOUT, **self.stop_reports[name])
            self._count(i, name, physical, header, counts, used, 0.0, air_nl)
            inlet = _bar_g(_inlet(P_ATM + header * BAR, standing, self.supply_path(physical)))
            report.update(InletPressure=round(float(inlet + self.draws[name]["inlet"][i]), 3),
                          ValveSwitchCount=int(counts[name]), AirUsed=int(used[name]), CycleCount=int(counts[name]),
                          **tests[name])
            stations[name] = report
        self.supply = supply
        self._record(i, marks, state)
        return {"index": i, "machine_hours": self.hours[i], "stations": {
            "infeed": {"Running": False, "FaultCode": 0, "PackMLState": PACKML["Aborted"],
                       "LineSpeed": float(self.speed[i]), "CycleCount": int(counts["infeed"])},
            "pusher": stations["pusher"], "sealer": stations["sealer"],
            "air-line": self._air_report(i, header, supply, tests)},
            "palletizer": "stopped", "onsets": [], "repairs": [], "marks": marks}

    def _record(self, i, marks, state):
        """Recorded-fault truth (never in a sample): when each mark fell and the part's quantities then."""
        for mark in marks:
            entry = self.truth[mark["id"]]
            entry["marks"].setdefault(mark["mark"], i)
            if mark["mark"] != "repaired":
                entry["quantity"][mark["mark"]] = self.quantities(mark["id"], state)
        for fid in self.faults:
            if state[fid]["begun"] and not state[fid]["repaired"]:
                self.truth[fid]["quantity"]["end"] = self.quantities(fid, state)

    def quantities(self, fid, state):
        f, part = self.faults[fid], state[fid]
        D = part["D"]
        if f["kind"] == "D":
            capacity, leak = self.air(state)
            return {"compressor_capacity": capacity, "header_leak_dm3_s_bar": round(leak / DM3, 4)}
        physical = self.physical(f["station"], state)
        out = {"damage": round(float(D), 4)} if not wear.is_event(f["spec"]) else {}
        if f["kind"] == "C":
            out["friction_factor"] = round(float(physical["friction"]), 3)
        elif f["kind"] in ("A", "U5"):
            key = "bypass" if f["kind"] == "U5" else "leakA" if f["spec"]["line"] == "cap" else "leakB"
            anr = 3600 * (wear.v("leak_test_pressure") + 1.01325)  # dm³/h ANR at the ISO test pressure
            out["leak_dm3_h_anr"] = round(float(physical[key]) / DM3 * anr, 2)
        elif f["kind"] == "E":
            delay = wear.valve_delay_factor(D, 24 * 3600)
            out["off_time_after_24h_rest"] = None if delay is None else round(delay, 3)  # × catalog; None: stuck
        elif f["kind"] == "U2":
            p1 = P_ATM + _v("header_set_point") * BAR
            q = wear.v("filter_reference_flow") / 60 * REFERENCE_LITRE
            out["filter_drop_mpa"] = round((p1 - _outlet_pressure(p1, min(q, physical["filter"] * RHO0 * p1 * 0.999),
                                                                  physical["filter"], LEAK_B, LEAK_M)) / 1e6, 4)
        elif f["kind"] == "B":
            out.update(dead=bool(physical["dead"])) if f["spec"]["mode"] == "dead" else out.update(
                shift_mm=f["spec"]["shift_mm"])
        elif f["kind"] == "U1":
            out["opening_factor"] = f["spec"]["opening"]
        return out


def play(scenario, seed=None, run_seconds=DEFAULT_RUN_SECONDS):
    """Yield every sample of a run, as `embodiq.packaging.play` does (same keys and stations, more signals). The
    same scenario, seed and run seconds always give the same samples. A healthy scenario, or a physics fault
    scenario (`embodiq.physics_faults`): parts wear from their starting ages as they are used, events begin at
    their hours, and the cell idles at one break per shift, when the leak-down tests run. A stroke over 1000 ms
    raises fault 104 and stops the cell (latched, unless the scenario sets `reset_hours`: then maintenance replaces
    the out-of-spec parts on the stopped stations and the air line, and the cell runs again).

    Each sample's `marks` lists recorded-fault events by id only ("began", "out_of_spec", "stop", "repaired");
    `onsets` and `repairs` stay empty (they carry the legacy cell's injected faults). Starting ages, drawn lives and
    the physical quantities never appear in a sample; `recorded_faults` gives them, for the truth store only."""
    yield from _Run(scenario, seed, run_seconds).samples()


# Published signals a fault's signature is judged on: every Double a real cell reports, except the line speed (a
# setting), the position at a random moment of the cycle and the receiver (its pressure-switch sawtooth shifts with
# any change in demand without saying anything on its own).
SIGNATURE_SKIP = {"LineSpeed", "Position", "ReceiverPressure"}


def _floors():
    """The smallest scatter each signal can have, from its sensor and PLC noise (derived from PARAMETERS/WEAR)."""
    pressure, hold = _v("pressure_noise"), wear.v("leak_test_hold") / 60
    cell = (P_ATM + _v("unload_pressure") * BAR) / BAR * wear.v("receiver_temperature_drift") / T0 / wear.v(
        "cell_test_hold")
    return {"StrokeTime": _v("plc_scan") / math.sqrt(12), "RetractStrokeTime": _v("plc_scan") / math.sqrt(12),
            "InletPressure": pressure, "HeaderPressure": pressure, "AirFlow": 0.05,
            "LeakDownExtended": pressure * math.sqrt(2) / hold, "LeakDownRetracted": pressure * math.sqrt(2) / hold,
            "LeakDownRate": cell}


def _live(sample):
    return sample["stations"]["infeed"]["PackMLState"] != PACKML["Aborted"]


def _scatter(twin, station, signal, floor):
    """Healthy scatter of one signal in the no-fault twin, per state (running at each line speed, or idle): the
    median absolute deviation as a standard deviation, never below the signal's noise floor."""
    groups = {}
    for sample in twin:
        if _live(sample):
            report = sample["stations"][station]
            key = (report.get("Running", True), sample["stations"]["infeed"]["LineSpeed"])
            groups.setdefault(key, []).append(report[signal])
    out = {}
    for key, values in groups.items():
        middle = float(np.median(values))
        mad = float(np.median(np.abs(np.array(values) - middle))) * 1.4826
        out[key] = max(mad, floor if signal != "AirFlow" else max(floor, 0.01 * abs(middle)))
    return out


def _shown_by(faulted, twin, start, end):
    """Signals on which the faulted run moved from its no-fault twin by more than the detection scatter (WEAR
    `detection_scatter`) between samples `start` and `end` (exclusive), while both runs stand stopped or run at
    the same samples: once one stops and the other does not, their stops and repairs no longer line up, so a later
    difference says nothing about this fault."""
    floors, limit, shown = _floors(), wear.v("detection_scatter"), {}
    end = next((k for k in range(start, end) if _live(faulted[k]) != _live(twin[k])), end)
    for station, spec in STATIONS.items():
        for signal, (kind, _) in spec["signals"].items():
            if kind != D or signal in SIGNATURE_SKIP:
                continue
            scatter = _scatter(twin, station, signal, floors[signal])
            for f, t in zip(faulted[start:end], twin[start:end]):
                if not (_live(f) and _live(t)):
                    continue
                report = t["stations"][station]
                key = (report.get("Running", True), t["stations"]["infeed"]["LineSpeed"])
                change = f["stations"][station][signal] - report[signal]
                times = abs(change) / scatter.get(key, floors[signal])
                name = f"{spec['source']}/{signal}"
                if times >= limit and times > shown.get(name, {}).get("times_scatter", 0):
                    shown[name] = {"change": round(change, 4), "times_scatter": round(times, 1),
                                   "machine_hours": f["machine_hours"]}
    return shown


def recorded_faults(scenario, seed=None, run_seconds=DEFAULT_RUN_SECONDS):
    """The recorded faults of a physics run, for the truth store only (never a model input). One dict per injected
    fault that began in the run, in the data contract's spirit (`embodiq.datasets`) with machine hours:
    id, kind, listed (a known cause A-E) or not (an unlisted fault), where, began_hours, out_of_spec_hours (②, the
    part's limit; 0 with `params.out_of_spec_before_run` when it was past it at the start), stop_hours (③, the PLC
    stop it caused; sudden faults have ② = ③), repaired_hours, and params: the starting age and this unit's drawn
    life, the conditions it wore under, the physical quantities at each mark.
    `shown_by`: the published signals and tests on which the run moved beyond healthy scatter from its no-fault
    twin (the same scenario and seed without this fault) from ② up to ③ or the run's end: the fault's physical
    signature. Out of spec in the run, shown by nothing and no stop: `not_detectable`, with `would_show` (the sensor
    or test that would)."""
    run = _Run(scenario, seed, run_seconds)
    samples = list(run.samples())
    hours = run.hours
    out = []
    for fid, f in run.faults.items():
        truth, spec = run.truth[fid], f["spec"]
        marks = truth["marks"]
        if "began" not in marks:
            continue
        at = {mark: (hours[index] if mark in marks else None) for mark, index in
              ((m, marks.get(m)) for m in ("began", "out_of_spec", "stop", "repaired"))}
        given = run.stations.get(f["station"], {})
        params = {"name": wear.FAULT_KINDS[f["kind"]]["name"],
                  "quantity": {mark: value for mark, value in truth["quantity"].items()}}
        params.update({k: v for k, v in spec.items() if k not in ("id", "kind", "station", "component")})
        if not wear.is_event(spec):
            params.update(life_multiplier=round(f["life"], 4), weibull_shape=wear.v("weibull_shape"),
                          out_of_spec_before_run=spec["starting_age"] >= 1.0)
            if f["kind"] != "U2":
                params["reference_life_cycles"] = round(wear.reference_life(f["kind"]))
            else:
                params["reference_life_nl"] = round(run.filter_life[f["station"]])
        if f["station"] != "air-line":
            params["conditions"] = {"lubrication": given.get("lubrication", "factory grease"),
                                    "temperature_c": given.get("temperature_c", 20.0),
                                    "load_kg": round(run.load[f["station"]], 3)}
        shown, sudden = {}, at["out_of_spec"] is not None and at["out_of_spec"] == at["stop"]
        if at["out_of_spec"] is not None and not sudden:
            twin_scenario = dict(scenario, faults=[g for g in scenario["faults"] if g["id"] != fid])
            twin = list(_Run(twin_scenario, seed, run_seconds).samples())
            end = marks["stop"] if "stop" in marks else marks.get("repaired", len(samples))
            shown = _shown_by(samples, twin, marks["out_of_spec"], end)
        record = {"id": fid, "kind": f["kind"], "listed": f["kind"] in wear.KNOWN_CAUSES,
                  "station": f["station"], "component": spec["component"],
                  "where": f"{f['station']} · {spec['component']}", "began_hours": at["began"],
                  "out_of_spec_hours": at["out_of_spec"], "stop_hours": at["stop"], "repaired_hours": at["repaired"],
                  "sudden": sudden, "shown_by": shown,
                  "not_detectable": at["out_of_spec"] is not None and at["stop"] is None and not shown,
                  "would_show": wear.FAULT_KINDS[f["kind"]]["would_show"], "params": params}
        out.append(record)
    return out


@asynccontextmanager
async def station_server(endpoint, station, initial):
    """One station's OPC UA server with this cell's signals, starting with the `initial` report."""
    spec = STATIONS[station]
    async with signal_server(endpoint, f"Embodiq simulated packaging cell · {spec['name']}",
                             NAMESPACE.format(station=station),
                             {name: kind for name, (kind, _) in spec["signals"].items()}, initial,
                             object_id=station) as nodes:
        yield nodes


async def write_sample(nodes, report, source_time, server_time, types=None):
    await _write_sample(nodes, report, source_time, server_time, types or SIGNAL_TYPES)
