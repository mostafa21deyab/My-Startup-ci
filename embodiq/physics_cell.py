"""The physics packaging cell: the simulated packaging cell built from published, validated physics (#69, spec #62).

It sits beside the first simulator (`embodiq.packaging`, now selectable as "legacy" through `embodiq.simulators`)
and has the same `play(scenario, seed, run_seconds)` sample stream, the same stations, sources and OPC UA layout,
so the demo, collector, evidence store, bands, TSPulse and early warning take it unchanged. It runs healthy only
here; wear and injected faults are #70.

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

from .packaging import (DEFAULT_RUN_SECONDS, LINE_SPEEDS, NAMESPACE, PALLETIZER, PERIOD, PNEUMATIC, SHIFT_HOURS,
                        TIMEOUT_MS, TRANSFER_TIMEOUT, plan, signal_server)
from .packaging import write_sample as _write_sample

__all__ = ["DEFAULT_RUN_SECONDS", "NAMESPACE", "PALLETIZER", "PERIOD", "PNEUMATIC", "TIMEOUT_MS", "TRANSFER_TIMEOUT",
           "PARAMETERS", "STATIONS", "SIGNAL_TYPES", "PACKML", "COMPRESSOR_STATES", "plan", "play", "speed_check",
           "tube", "station_server", "write_sample"]

NAME = "physics"
TITLE = "Physics packaging cell (ISO 6358 flow, chamber ODE, real part set)"


class HealthyOnly(ValueError):
    """The physics cell plays healthy scenarios only until wear and injected faults exist (#70)."""


# --- Parameter table -------------------------------------------------------------------------------------------
# name -> (value, unit, status, source). Status: claim (vendor document), paper (paper or standard), derived (our
# arithmetic from cited numbers), assumed (no source). Source keys are those of the research note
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
    "load_pressure": _p(7.0, "bar(g)", "assumed", "0.5 bar band, AC p.118 worked example"),
    "header_set_point": _p(6.0, "bar(g)", "assumed", "cell regulator (task spec)"),
    "regulator_droop": _p(0.02, "bar per Nl/s", "assumed", "header falls with mean cell flow"),
    "regulator_headroom": _p(0.3, "bar", "assumed", "receiver must exceed the set point by this to hold it"),
    "network_leak": _p(5.0, "% of delivery", "assumed", "DOE good practice < 5-10 % (Q4)"),
    # Operation, PLC and sensors
    "line_speeds": _p(LINE_SPEEDS, "packs/min", "given", "task spec 20-30; one per shift, drawn per run"),
    "shift_length": _p(float(SHIFT_HOURS), "h", "given", "task spec"),
    "plc_timeout": _p(float(TIMEOUT_MS), "ms", "given", "task spec, fault 104"),
    "plc_scan": _p(2.0, "ms", "assumed", "stroke time resolution of the PLC"),
    "ambient_temperature": _p(20.0, "°C", "assumed", "constant; air at T0"),
    "flow_filter": _p(3.0, "s", "assumed", "within the 0.05-5 s filters of real flow sensors (Q8)"),
    "flow_noise": _p(1.0, "% of reading", "assumed", "one standard deviation"),
    "pressure_noise": _p(0.002, "bar", "assumed", "station and header sensors, one standard deviation"),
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
def _flow(p1, p2, C, b, m):
    """ISO 6358 mass flow (kg/s) from p1 to p2 for p1 ≥ p2 (scalars), C in m³/(s·Pa)."""
    r = p2 / p1
    if r <= b:
        phi = 1.0
    else:
        phi = (1 - ((min(r, R_LIN) - b) / (1 - b)) ** 2) ** m
        if r > R_LIN:
            phi *= (1 - r) / (1 - R_LIN)
    return C * RHO0 * p1 * phi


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
             "s2_e", "Fs_r", "Fc_r", "vs_r", "n_r", "s2_r", "Fload", "Fg", "td", "tau", "on_ext", "on_ret", "hyst",
             "cushion", "phase") + tuple(f"{path}_{k}" for path in ("sup", "exA", "exB", "cuA", "cuB")
                                         for k in ("C", "b", "m"))


def cycles(lanes, count=2, window=None):
    """Integrate `count` machine cycles of every lane (one cylinder each) in lockstep and measure the last one.

    A cycle starts with the valve energised (extend), de-energises at `half` (retract) and ends at 2·`half`. One
    cycle starts from rest (retracted, rod side at supply); more start at the first retract from rest (extended,
    cap side at supply), and the cycles before the last bring the chambers to their periodic state.
    Returns per lane: extend and retract times (s, from command to end sensor; nan if never reached), header air
    used in the last cycle (kg), and at the moment `phase` (s into the last cycle): position, valve command, end
    sensors, instantaneous header flow and its mean over the `window` (s, default the flow filter) before it
    (kg/s; the cycles are periodic, so a window longer than a cycle repeats the last one)."""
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
    used = np.zeros(n)
    ext_t, ret_t = np.full(n, np.nan), np.full(n, np.nan)
    ext_on, ret_on = np.full(n, warm), np.full(n, not warm)
    snap = {k: np.full(n, np.nan) for k in ("x", "command", "extended", "retracted", "flow", "total", "before")}
    while True:
        active = t < finish
        if not active.any():
            break
        k = np.floor(t / T)
        phase = t - k * T
        on = phase < half
        since = np.where(on, phase, phase - half)
        opening = np.where(since < g["td"], 0.0, 1 - np.exp(-(since - g["td"]) / g["tau"]))
        s = np.where(on, opening, 1 - opening)  # 1: P→A and B→exhaust open
        settled = (v == 0) & (since > 0.1) & ((on & (x >= L)) | (~on & (x <= 0)))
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
        # End sensors: on at the switch point, off past it by the hysteresis.
        ext_on = np.where(x >= L - g["on_ext"], True, np.where(x < L - g["on_ext"] - g["hyst"], False, ext_on))
        ret_on = np.where(x <= g["on_ret"], True, np.where(x > g["on_ret"] + g["hyst"], False, ret_on))
        mine = (k == count - 1) & active
        ext_t = np.where(np.isnan(ext_t) & mine & on & ext_on, since + dt, ext_t)
        ret_t = np.where(np.isnan(ret_t) & mine & ~on & ret_on, since + dt, ret_t)
        before = np.isnan(snap["before"]) & (t >= window_at)
        snap["before"] = np.where(before, used, snap["before"])
        now = np.isnan(snap["x"]) & (t >= snap_at)
        for key, value in (("x", x), ("command", on), ("extended", ext_on), ("retracted", ret_on),
                           ("flow", header), ("total", used)):
            snap[key] = np.where(now, value, snap[key])
    return {"extend": ext_t, "retract": ret_t, "used": used, "x": snap["x"], "command": snap["command"] > 0,
            "extended": snap["extended"] > 0, "retracted": snap["retracted"] > 0, "flow": snap["flow"],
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


def _paths(valve, meter_out, line, supply_line=None, cushion=False):
    """Lane flow paths: supply (into either chamber), exhaust through each meter-out (A: retract, B: extend), and
    through each cushion needle then the meter-out over the cushion length."""
    supply = [valve["supply"], line, _element(_v("speed_controller_free_C"), _v("speed_controller_free_b"))]
    if supply_line:
        supply.insert(0, supply_line)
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
            "td": valve["td"], "tau": valve["tau"], "on_ext": 0.0, "on_ret": 0.0, "hyst": 0.0, "cushion": 0.0,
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
            "td": valve["td"], "tau": valve["tau"], "hyst": _v("sensor_hysteresis") * MM,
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

    def advance(self, seconds, demand):
        """Run `seconds` with the cell drawing `demand` kg/s (the network leak is added here)."""
        demand += self.leak
        while seconds > 0:
            rate = RT / self.volume * ((self.delivery if self.loaded else 0.0) - demand)
            goal = self.high if self.loaded else self.low
            to_switch = (goal - self.p) / rate if rate and (goal - self.p) * rate > 0 else math.inf
            step = min(seconds, to_switch)
            self.p += rate * step
            self.loaded_seconds += step if self.loaded else 0.0
            seconds -= step
            if step == to_switch:
                self.loaded = not self.loaded


# --- Stations and signals ------------------------------------------------------------------------------------------
B, D, U16, U64 = ua.VariantType.Boolean, ua.VariantType.Double, ua.VariantType.UInt16, ua.VariantType.UInt64
# PackML unit states, ISA-TR88.00.02 / OPC 30050 numbering; only these two occur here.
PACKML = {"Execute": 6, "Aborted": 9}
# OPC 40250-1 compressor states, in the order the spec lists them (the numbering is ours, assumed).
COMPRESSOR_STATES = {"Stopped": 0, "Starting": 1, "Stopping": 2, "Unloaded": 3, "Loading": 4, "Unloading": 5,
                     "Loaded": 6}
PNEUMATIC_SIGNALS = {
    "Running": (B, ""), "FaultCode": (U16, ""), "PackMLState": (U16, "PackML state"),
    "ValveCommand": (B, ""), "ExtendedSensor": (B, ""), "RetractedSensor": (B, ""),
    "StrokeTime": (D, "ms"),  # extend: valve command to extended end sensor, as the PLC measures it
    "RetractStrokeTime": (D, "ms"), "ValveSwitchCount": (U64, "switches"), "CoilFault": (B, ""),
    "InletPressure": (D, "bar"), "AirFlow": (D, "l/min"), "AirUsed": (U64, "l"),
    "LineSpeed": (D, "packs/min"), "CycleCount": (U64, "cycles")}
INFEED_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "PackMLState": (U16, "PackML state"),
                  "LineSpeed": (D, "packs/min"), "CycleCount": (U64, "packs")}
AIR_LINE_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "HeaderPressure": (D, "bar"),
                    "ReceiverPressure": (D, "bar"), "CompressorState": (U16, "OPC 40250-1 state"),
                    "CompressorRunHours": (U64, "h"), "CompressorLoadedHours": (U64, "h")}
# Same stations, sources and names as the legacy cell. Both pneumatic stations have a station air-management unit
# (flow, used air, pressure); the pusher also has an IO-Link position sensor. `unbanded`: Doubles that get no
# healthy band (the position at a random moment of the cycle says nothing about health on its own).
STATIONS = {
    "infeed": {"source": "infeed-sim", "name": "Infeed conveyor C1", "signals": INFEED_SIGNALS},
    "pusher": {"source": "pusher-sim", "name": "Pusher P1",
               "signals": {**PNEUMATIC_SIGNALS, "Position": (D, "mm")}, "unbanded": ("Position",)},
    "sealer": {"source": "sealer-sim", "name": "Case sealer S1", "signals": PNEUMATIC_SIGNALS},
    "air-line": {"source": "air-line-sim", "name": "Air line · compressor header", "signals": AIR_LINE_SIGNALS},
}
SIGNAL_TYPES = {name: kind for spec in STATIONS.values() for name, (kind, _) in spec["signals"].items()}
BLOCK = 512  # samples integrated together


def header_pressure(cell_flow_nl_s):
    """The regulated cell header (bar g) at a mean cell flow, before ripple: the set point less the droop."""
    return _v("header_set_point") - _v("regulator_droop") * cell_flow_nl_s


def _bar_g(pa):
    return (pa - P_ATM) / BAR


def _inlet(header_abs, flow):
    """Station pressure (Pa abs) behind its supply line while it draws `flow` kg/s from the header."""
    if flow <= 0:
        return header_abs
    C, b, m = SUPPLY_LINE
    return _outlet_pressure(header_abs, min(flow, C * RHO0 * header_abs), C, b, m)


def play(scenario, seed=None, run_seconds=DEFAULT_RUN_SECONDS):
    """Yield every sample of a run, as `embodiq.packaging.play` does (same keys and stations, more signals). The
    same scenario, seed and run seconds always give the same samples. Healthy scenarios only (#70 adds faults);
    a stroke over 1000 ms would still raise fault 104 and stop the cell (latched)."""
    if scenario["faults"]:
        raise HealthyOnly("The physics cell plays healthy scenarios only until wear and injected faults exist "
                          "(#70); play this scenario on the legacy simulator")
    steps = plan(scenario, run_seconds)
    seed = scenario["seed"] if seed is None else seed
    rng = random.Random(f"physics:{seed}")
    shifts = math.ceil(scenario["machine_hours"] / SHIFT_HOURS) + 1
    speeds = [rng.choice(LINE_SPEEDS) for _ in range(shifts)]
    pack_mass = rng.uniform(*_v("pack_mass"))
    units = commission([_unit(name, rng, pack_mass) for name in PNEUMATIC], _v("header_set_point"))
    supply = AirSupply(rng.uniform(_v("load_pressure"), _v("unload_pressure")), rng.random() < 0.5)
    noise = np.random.default_rng([seed, 69])  # sample moments, sensor and regulator noise
    strokes = {name: np.random.default_rng([seed, 69, i]) for i, name in enumerate(PNEUMATIC)}
    n = steps["samples"] + 1
    hours = [round(i * steps["step_hours"], 9) for i in range(n)]
    speed = np.array([speeds[int(h // SHIFT_HOURS)] for h in hours], dtype=float)
    half = 30 / speed
    phase = noise.uniform(0, 2 * half)
    nominal_flow = sum(u["air_per_cycle_nl"] for u in units) * speed / 60  # Nl/s, for the regulator droop
    header = header_pressure(nominal_flow) + noise.normal(0, _v("regulator_ripple"), n)
    operate, scan = _v("sensor_operate_time"), _v("plc_scan")
    counts = dict.fromkeys(("infeed", *PNEUMATIC), 0.0)
    used = dict.fromkeys(PNEUMATIC, 0.0)
    faulted, results = {}, {}
    for index in range(n):
        if index % BLOCK == 0 and not faulted:
            block = slice(index, min(n, index + BLOCK))
            size = block.stop - block.start
            results = {}
            for unit in units:
                draw = strokes[unit["station"]]
                factor = np.exp(draw.normal(0, _v("stroke_friction_spread"), size))
                mass = 1 + draw.normal(0, _v("stroke_pack_mass_spread"), size)
                lanes = _lanes([unit] * size, ps=P_ATM + header[block] * BAR, half=half[block],
                               phase=phase[block], M_ext=unit["M_ret"] + (unit["M_ext"] - unit["M_ret"]) * mass,
                               Fload=unit["Fload"] * mass,
                               **{k: np.array([unit[k]] * size) * factor for k in ("Fs_e", "Fc_e", "Fs_r", "Fc_r")})
                out = cycles(lanes)
                out["jitter"] = draw.uniform(0, scan, (size, 2))
                results[unit["station"]] = (block.start, out)
        h = hours[index]
        running = not faulted
        step_seconds = steps["step_hours"] * 3600 if index else 0.0
        stations, timed_out = {}, {}
        demand = 0.0
        for unit in units:
            name = unit["station"]
            start, out = results[name]
            i = index - start
            report = {"Running": running, "FaultCode": 0, "PackMLState": PACKML["Execute"]}
            if running:
                extend = float(out["extend"][i] * 1e3 + operate + out["jitter"][i][0])
                retract = float(out["retract"][i] * 1e3 + operate + out["jitter"][i][1])
                extend, retract = (TIMEOUT_MS + 1.0 if math.isnan(t) else t for t in (extend, retract))
                if max(extend, retract) > TIMEOUT_MS:
                    timed_out[name] = extend
                if index:
                    cycles_done = speed[index] * steps["step_hours"] * 60
                    counts[name] += cycles_done
                    used[name] += cycles_done * float(out["used"][i]) / REFERENCE_LITRE
                    demand += float(out["used"][i]) * speed[index] / 60
                flow = float(out["mean_flow"][i]) / REFERENCE_LITRE * 60 * (1 + noise.normal(0, _v("flow_noise") / 100))
                inlet = _bar_g(_inlet(P_ATM + header[index] * BAR, float(out["flow"][i])))
                report.update(ValveCommand=bool(out["command"][i]), ExtendedSensor=bool(out["extended"][i]),
                              RetractedSensor=bool(out["retracted"][i]), StrokeTime=round(min(extend, 9999.0), 1),
                              RetractStrokeTime=round(min(retract, 9999.0), 1), AirFlow=round(float(max(flow, 0.0)), 1))
                if name == "pusher":
                    report["Position"] = round(float(out["x"][i]) / MM * 20) / 20  # 0.05 mm resolution
                unit["last"] = report
            else:
                inlet = float(header[index])
                last = unit.get("last", {})
                report.update({k: last[k] for k in ("StrokeTime", "RetractStrokeTime", "Position") if k in last},
                              ValveCommand=False, ExtendedSensor=False, RetractedSensor=True, AirFlow=0.0)
                if name in faulted:  # commanded out; the PLC gave up before the extended sensor switched
                    report.update(FaultCode=TRANSFER_TIMEOUT, ValveCommand=True, RetractedSensor=False)
                report["PackMLState"] = PACKML["Aborted"]
            report.update(InletPressure=round(float(inlet + noise.normal(0, _v("pressure_noise"))), 3), CoilFault=False,
                          ValveSwitchCount=int(counts[name]), AirUsed=int(used[name]),
                          LineSpeed=float(speed[index]), CycleCount=int(counts[name]))
            stations[name] = report
        if timed_out:  # the stations that just timed out stop the cell on this sample
            faulted = timed_out
            for name in PNEUMATIC:
                report = stations[name]
                report.update(Running=False, PackMLState=PACKML["Aborted"])
                if name in faulted:
                    report.update(FaultCode=TRANSFER_TIMEOUT, ValveCommand=True, ExtendedSensor=False)
        running = not faulted
        if running and index:
            counts["infeed"] += speed[index] * steps["step_hours"] * 60
        supply.advance(step_seconds, demand)
        stations = {"infeed": {"Running": running, "FaultCode": 0,
                               "PackMLState": PACKML["Execute" if running else "Aborted"],
                               "LineSpeed": float(speed[index]), "CycleCount": int(counts["infeed"])},
                    "pusher": stations["pusher"], "sealer": stations["sealer"],
                    "air-line": {"Running": True, "FaultCode": 0,
                                 "HeaderPressure": round(float(header[index] + noise.normal(
                                     0, _v("pressure_noise"))), 3),
                                 "ReceiverPressure": round(float(_bar_g(supply.p + P_ATM) + noise.normal(
                                     0, _v("pressure_noise"))), 3),
                                 "CompressorState": COMPRESSOR_STATES["Loaded" if supply.loaded else "Unloaded"],
                                 "CompressorRunHours": int(h), "CompressorLoadedHours":
                                     int(supply.loaded_seconds // 3600)}}
        yield {"index": index, "machine_hours": h, "stations": stations,
               "palletizer": "picking" if running else "stopped", "onsets": [], "repairs": []}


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
