"""The simulated packaging cell: infeed conveyor, pneumatic pusher, pneumatic case sealer, the simulated robot as
palletizer, and one shared air line.

`play(scenario)` is a pure, seeded playback of a fault scenario: a list-like stream of samples, each what every
station reports at one moment of machine time. The demo writes them to one OPC UA server per station (the robot
stays on Sparkplug B); later tickets can call it offline to generate simulated incidents.

The physics is deliberately small and fictional (experimental input, not evidence about a real machine):
- the compressor header sits near 6.2 bar; each pneumatic station sees a little less at its inlet;
- stroke time grows as cylinder pressure falls toward the 2.6 bar the cylinder needs to move its load;
- the healthy stroke depends on line speed (set per 8 h shift), so a healthy baseline must too;
- PLC fault 104 (transfer timeout) is raised on the first stroke over 1000 ms. It stops the station and the cell
  around it (a downstream stop cascades); the air line keeps running. It stays latched to the end of the run,
  unless the scenario sets `reset_hours` (then maintenance fixes its cause and resets it, and the cell runs again).
Injected faults change the physical conditions; their effect on what stations report comes only through those
conditions, never through a label. Each known cause has its own pattern:
- A fitting leak: cylinder pressure falls slowly; the inlet and header dip a little; strokes slow down;
- B end sensor: dead, the PLC never sees "extended" and times out on the next stroke; shifted, it switches late
  and the stroke reads long at once. Pressure is normal; no advance warning;
- C guide friction: the load needs more pressure to move; strokes slow down and scatter (stick-slip) while
  pressure stays normal;
- D compressor drop: the shared header falls, fast or slow, so both pneumatic stations slow down together;
- E valve sticking: now and then a stroke starts late, more often and longer as it worsens; pressure is normal;
  when it times out the rod never left its retracted end.
"""

from contextlib import asynccontextmanager
import math
import random

from asyncua import Server, ua

TRANSFER_TIMEOUT = 104
TIMEOUT_MS = 1000
PERIOD = 0.25  # real seconds between samples
DEFAULT_RUN_SECONDS = 60
SHIFT_HOURS = 8
LINE_SPEEDS = (20, 25, 30)  # packs per minute
HEADER_BAR = 6.2
NOMINAL_BAR, MOVE_BAR = 6.05, 2.6  # cylinder pressure a healthy stroke sees; pressure the load needs to move
STROKE_NOISE_MS = 6  # healthy stroke-time scatter (one standard deviation)
# Full-severity effects of each known cause.
LEAK_BAR = 2.4  # A: cylinder pressure lost to a leak
SHIFT_MS = 800  # B shifted: how late the extended end sensor switches
FRICTION_BAR = 2.4  # C: extra pressure guide friction needs to move the load
STICK_SLIP_MS = 40  # C: extra stroke-time scatter
DROP_BAR = 2.6  # D: compressor header pressure lost
STICK_RATE = 6.0  # E: valve sticks per machine hour
STICK_MS = (100, 1500)  # E: how much later a stuck stroke starts
PNEUMATIC = ("pusher", "sealer")

B, D, U16, U64 = ua.VariantType.Boolean, ua.VariantType.Double, ua.VariantType.UInt16, ua.VariantType.UInt64
PNEUMATIC_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "ValveCommand": (B, ""),
                     "ExtendedSensor": (B, ""), "RetractedSensor": (B, ""), "StrokeTime": (D, "ms"),
                     "InletPressure": (D, "bar"), "LineSpeed": (D, "packs/min"), "CycleCount": (U64, "cycles")}
INFEED_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "LineSpeed": (D, "packs/min"),
                  "CycleCount": (U64, "packs")}
AIR_LINE_SIGNALS = {"Running": (B, ""), "FaultCode": (U16, ""), "HeaderPressure": (D, "bar")}
# OPC UA stations, in cell order. `base_ms` is a healthy stroke at zero line speed, `per_speed_ms` what each
# pack per minute adds. The sealer has no inlet pressure sensor fitted.
STATIONS = {
    "infeed": {"source": "infeed-sim", "name": "Infeed conveyor C1", "signals": INFEED_SIGNALS},
    "pusher": {"source": "pusher-sim", "name": "Pusher P1", "signals": PNEUMATIC_SIGNALS,
               "base_ms": 360, "per_speed_ms": 3},
    "sealer": {"source": "sealer-sim", "name": "Case sealer S1",
               "signals": {k: v for k, v in PNEUMATIC_SIGNALS.items() if k != "InletPressure"},
               "base_ms": 300, "per_speed_ms": 2},
    "air-line": {"source": "air-line-sim", "name": "Air line · compressor header", "signals": AIR_LINE_SIGNALS},
}
PALLETIZER = {"source": "palletizer-sim", "name": "Palletizer robot R1"}
NAMESPACE = "urn:embodiq:simulated-packaging-cell:{station}"


def plan(scenario, run_seconds=DEFAULT_RUN_SECONDS):
    """How a scenario maps onto real time: `compression` machine seconds per real second."""
    if not 1 <= run_seconds <= 3600:
        raise ValueError("Run seconds must be between 1 and 3600")
    samples = max(1, round(run_seconds / PERIOD))
    hours = scenario["machine_hours"]
    return {"machine_hours": hours, "run_seconds": run_seconds, "period_seconds": PERIOD, "samples": samples,
            "step_hours": hours / samples, "compression": hours * 3600 / run_seconds}


def _progress(fault, hours):
    if hours < fault["onset_hours"]:
        return 0.0
    if not fault["ramp_hours"]:
        return 1.0
    return min(1.0, (hours - fault["onset_hours"]) / fault["ramp_hours"])


def conditions(scenario, hours, repaired=()):
    """Physical conditions at a machine hour: what the injected faults that began and were not yet repaired have
    done to the cell. Per pneumatic station: bar lost to a leak (A), extra bar guide friction needs to move the
    load (C), how badly the valve sticks (E, 0 to severity) and the extended end sensor's state (B: None, or mode
    and how far it has gone). For the air line: bar the compressor header lost (D)."""
    cell = {"leak_bar": dict.fromkeys(PNEUMATIC, 0.0), "friction_bar": dict.fromkeys(PNEUMATIC, 0.0),
            "sticking": dict.fromkeys(PNEUMATIC, 0.0), "sensor": dict.fromkeys(PNEUMATIC), "header_drop_bar": 0.0}
    for fault in scenario["faults"]:
        if fault["id"] in repaired or hours < fault["onset_hours"]:
            continue
        station, grown = fault["station"], fault["severity"] * _progress(fault, hours)
        if fault["cause"] == "A":
            cell["leak_bar"][station] += LEAK_BAR * fault["severity"] * _progress(fault, hours) ** 1.5
        elif fault["cause"] == "B":
            cell["sensor"][station] = (fault["mode"], grown)
        elif fault["cause"] == "C":
            cell["friction_bar"][station] += FRICTION_BAR * fault["severity"] * _progress(fault, hours) ** 1.5
        elif fault["cause"] == "D":
            cell["header_drop_bar"] += DROP_BAR * grown
        elif fault["cause"] == "E":
            cell["sticking"][station] = max(cell["sticking"][station], grown)
    return cell


def _stroke(name, speed, pressure, cell, scatter, effects, step_hours):
    """One stroke on a running pneumatic station: (stroke time the PLC measures, how a timeout would leave it)."""
    spec, friction = STATIONS[name], cell["friction_bar"][name]
    healthy = spec["base_ms"] + spec["per_speed_ms"] * speed
    need = MOVE_BAR + friction
    # Guide friction also makes the rod stick and slip, so its strokes scatter more.
    stroke = (healthy * (NOMINAL_BAR - MOVE_BAR) / max(pressure - need, 0.05)
              + scatter * (1 + STICK_SLIP_MS / STROKE_NOISE_MS * friction / FRICTION_BAR))
    ending = "part-way"  # commanded out, neither end sensor reached when the PLC gave up
    sticking = cell["sticking"][name]
    if sticking and effects.random() < 1 - math.exp(-STICK_RATE * sticking * step_hours):
        low, high = STICK_MS
        stroke += effects.uniform(low, low + (high - low) * min(sticking, 1.0))
        ending = "stuck"  # the spool stuck: the rod never left its retracted end
    sensor = cell["sensor"][name]
    if sensor and sensor[0] == "shifted":
        stroke += SHIFT_MS * sensor[1]  # the sensor switches late, so the PLC measures a longer stroke
    elif sensor:
        stroke = TIMEOUT_MS + effects.uniform(2, 20)  # dead: the PLC timer simply runs out
    return round(stroke, 1), ending


def play(scenario, seed=None, run_seconds=DEFAULT_RUN_SECONDS):
    """Yield every sample of a run. The same scenario, seed and run seconds always give the same samples.

    A station whose stroke exceeds 1000 ms reports fault 104 and stops the cell. With the scenario's
    `reset_hours`, maintenance then fixes every injected fault acting on the timed-out stations (the air line's
    act on all of them) and resets the PLC: the fault code returns to 0 and the cell runs again. Each sample lists
    the injected faults that began (`onsets`) and were repaired (`repairs`) at it."""
    steps = plan(scenario, run_seconds)
    seed = scenario["seed"] if seed is None else seed
    rng = random.Random(seed)
    # Random fault effects draw from their own streams, so adding a fault never reshuffles the healthy noise.
    effects = {name: random.Random(f"{seed}:{name}") for name in PNEUMATIC}
    speeds = [rng.choice(LINE_SPEEDS) for _ in range(math.ceil(scenario["machine_hours"] / SHIFT_HOURS) + 1)]
    counts = {name: 0.0 for name in ("infeed", *PNEUMATIC)}
    reset = scenario.get("reset_hours")
    started, repaired, last = set(), set(), {}
    faulted, stopped_at, to_repair = {}, None, set()  # timed-out station -> how it was left
    for index in range(steps["samples"] + 1):
        hours = round(index * steps["step_hours"], 9)
        repairs = []
        if faulted and reset is not None and hours >= stopped_at + reset - 1e-9:
            repairs = sorted(to_repair)
            repaired |= to_repair
            faulted, stopped_at, to_repair = {}, None, set()
        onsets = [dict(fault) for fault in scenario["faults"]
                  if fault["id"] not in started and hours >= fault["onset_hours"]]
        started.update(fault["id"] for fault in onsets)
        state = conditions(scenario, hours, repaired)
        speed = speeds[int(hours // SHIFT_HOURS)]
        header = (HEADER_BAR - state["header_drop_bar"] - 0.03 * sum(state["leak_bar"].values())
                  + rng.gauss(0, 0.02))
        noise = {name: (rng.gauss(0, STROKE_NOISE_MS), rng.gauss(0, 0.01)) for name in PNEUMATIC}
        running = not faulted
        stations, timed_out = {}, {}
        for name in PNEUMATIC:
            leak = state["leak_bar"][name]
            inlet = header - 0.15 - 0.1 * leak + noise[name][1]
            if running:
                last[name], ending = _stroke(name, speed, inlet - leak, state, noise[name][0], effects[name],
                                             steps["step_hours"])
                if last[name] > TIMEOUT_MS:
                    timed_out[name] = ending
            stations[name] = {"Running": True, "FaultCode": 0, "StrokeTime": last[name],
                              "InletPressure": round(inlet, 3), "LineSpeed": float(speed)}
        if timed_out:  # the stations that just timed out stop the cell on this sample
            faulted, stopped_at, running = timed_out, hours, False
            to_repair = {fault["id"] for fault in scenario["faults"] if fault["id"] in started - repaired
                         and fault["station"] in (*timed_out, "air-line")}
        extended = index % 2 == 0
        for name in PNEUMATIC:
            report = stations[name]
            if running:
                report.update(ValveCommand=extended, ExtendedSensor=extended, RetractedSensor=not extended)
            elif name in faulted:  # commanded out; the end sensors show where the rod was left
                report.update(Running=False, FaultCode=TRANSFER_TIMEOUT, ValveCommand=True,
                              ExtendedSensor=False, RetractedSensor=faulted[name] == "stuck")
            else:
                report.update(Running=False, ValveCommand=False, ExtendedSensor=False, RetractedSensor=True)
            if "InletPressure" not in STATIONS[name]["signals"]:
                del report["InletPressure"]
        if running and index:
            for name in counts:
                counts[name] += speed * steps["step_hours"] * 60
        for name in PNEUMATIC:
            stations[name]["CycleCount"] = int(counts[name])
        stations["infeed"] = {"Running": running, "FaultCode": 0, "LineSpeed": float(speed),
                              "CycleCount": int(counts["infeed"])}
        stations["air-line"] = {"Running": True, "FaultCode": 0, "HeaderPressure": round(header, 3)}
        yield {"index": index, "machine_hours": hours, "stations": stations,
               "palletizer": "picking" if running else "stopped", "onsets": onsets, "repairs": repairs}


@asynccontextmanager
async def signal_server(endpoint, title, namespace_uri, signals, initial, object_id=None):
    """An OPC UA server with one read-only variable per signal ({name: VariantType}), starting with the `initial`
    values: a packaging-cell station, or a public dataset replayed over the network (`multi_seed.network_smoke`)."""
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    server.set_server_name(title)
    server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    server.set_identity_tokens([ua.AnonymousIdentityToken])
    namespace = await server.register_namespace(namespace_uri)
    machine = await server.nodes.objects.add_object(ua.NodeId(object_id or "machine", namespace), title)
    nodes = {}
    for name, kind in signals.items():
        nodes[name] = await machine.add_variable(ua.NodeId(name, namespace), name, ua.Variant(initial[name], kind))
        # Do not call set_writable(): internal updates need no client write permission.
    async with server:
        yield nodes


@asynccontextmanager
async def station_server(endpoint, station, initial):
    """One station's OPC UA server, starting with the `initial` report. Clients cannot write its variables."""
    spec = STATIONS[station]
    async with signal_server(endpoint, f"Embodiq simulated packaging cell · {spec['name']}",
                             NAMESPACE.format(station=station),
                             {name: kind for name, (kind, _) in spec["signals"].items()}, initial,
                             object_id=station) as nodes:
        yield nodes


async def write_sample(nodes, report, source_time, server_time, types=None):
    """Write one station's report. The source timestamp is the station's own (simulated, fast) machine clock;
    Embodiq orders evidence by its own receive time, never by this claim."""
    for name, value in report.items():
        await nodes[name].write_value(ua.DataValue(ua.Variant(value, (types or SIGNAL_TYPES)[name]),
                                                   SourceTimestamp=source_time, ServerTimestamp=server_time))


SIGNAL_TYPES = {name: kind for spec in STATIONS.values() for name, (kind, _) in spec["signals"].items()}

