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
  around it (a downstream stop cascades); the air line keeps running. A fault stays latched to the end of the run.
Injected faults change the physical conditions (for cause A, an air leak lowers the pusher's cylinder pressure).
Their effect on what stations report comes only through those conditions, never through a label.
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
LEAK_BAR = 2.4  # cylinder pressure lost to a full-severity leak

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


def conditions(scenario, hours):
    """Physical conditions at a machine hour: what the injected faults have done to the cell so far."""
    leak = {"pusher": 0.0, "sealer": 0.0}
    for fault in scenario["faults"]:
        if fault["cause"] == "A":
            leak[fault["station"]] += LEAK_BAR * fault["severity"] * _progress(fault, hours) ** 1.5
    return {"leak_bar": leak}


def play(scenario, seed=None, run_seconds=DEFAULT_RUN_SECONDS):
    """Yield every sample of a run. The same scenario, seed and run seconds always give the same samples."""
    steps = plan(scenario, run_seconds)
    rng = random.Random(scenario["seed"] if seed is None else seed)
    speeds = [rng.choice(LINE_SPEEDS) for _ in range(math.ceil(scenario["machine_hours"] / SHIFT_HOURS) + 1)]
    counts = {name: 0.0 for name in ("infeed", "pusher", "sealer")}
    started, faulted, last = set(), None, {}
    for index in range(steps["samples"] + 1):
        hours = round(index * steps["step_hours"], 9)
        onsets = [dict(fault) for fault in scenario["faults"]
                  if fault["id"] not in started and hours >= fault["onset_hours"]]
        started.update(fault["id"] for fault in onsets)
        state = conditions(scenario, hours)
        speed = speeds[int(hours // SHIFT_HOURS)]
        header = HEADER_BAR - 0.03 * sum(state["leak_bar"].values()) + rng.gauss(0, 0.02)
        noise = {name: (rng.gauss(0, 6), rng.gauss(0, 0.01)) for name in ("pusher", "sealer")}
        running = faulted is None
        stations = {}
        for name in ("pusher", "sealer"):
            spec, leak = STATIONS[name], state["leak_bar"][name]
            inlet = header - 0.15 - 0.1 * leak + noise[name][1]
            if running:
                pressure = inlet - leak
                healthy = spec["base_ms"] + spec["per_speed_ms"] * speed
                stroke = healthy * (NOMINAL_BAR - MOVE_BAR) / max(pressure - MOVE_BAR, 0.05) + noise[name][0]
                last[name] = round(stroke, 1)
                if last[name] > TIMEOUT_MS and faulted is None:
                    faulted = name
            stations[name] = {"Running": True, "FaultCode": 0, "StrokeTime": last[name],
                              "InletPressure": round(inlet, 3), "LineSpeed": float(speed)}
        if faulted and running:
            running = False  # the station that just timed out stops the cell on this sample
        extended = index % 2 == 0
        for name in ("pusher", "sealer"):
            report = stations[name]
            if running:
                report.update(ValveCommand=extended, ExtendedSensor=extended, RetractedSensor=not extended)
            elif name == faulted:  # timed out part-way: commanded out, neither end sensor reached
                report.update(Running=False, FaultCode=TRANSFER_TIMEOUT, ValveCommand=True,
                              ExtendedSensor=False, RetractedSensor=False)
            else:
                report.update(Running=False, ValveCommand=False, ExtendedSensor=False, RetractedSensor=True)
            if "InletPressure" not in STATIONS[name]["signals"]:
                del report["InletPressure"]
        if running and index:
            for name in counts:
                counts[name] += speed * steps["step_hours"] * 60
        for name in ("pusher", "sealer"):
            stations[name]["CycleCount"] = int(counts[name])
        stations["infeed"] = {"Running": running, "FaultCode": 0, "LineSpeed": float(speed),
                              "CycleCount": int(counts["infeed"])}
        stations["air-line"] = {"Running": True, "FaultCode": 0, "HeaderPressure": round(header, 3)}
        yield {"index": index, "machine_hours": hours, "stations": stations,
               "palletizer": "picking" if running else "stopped", "onsets": onsets}


@asynccontextmanager
async def station_server(endpoint, station, initial):
    """One station's OPC UA server, starting with the `initial` report. Clients cannot write its variables."""
    spec = STATIONS[station]
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    server.set_server_name(f"Embodiq simulated packaging cell · {spec['name']}")
    server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    server.set_identity_tokens([ua.AnonymousIdentityToken])
    namespace = await server.register_namespace(NAMESPACE.format(station=station))
    machine = await server.nodes.objects.add_object(ua.NodeId(station, namespace), spec["name"])
    nodes = {}
    for name, (kind, _) in spec["signals"].items():
        nodes[name] = await machine.add_variable(ua.NodeId(name, namespace), name, ua.Variant(initial[name], kind))
        # Do not call set_writable(): internal updates need no client write permission.
    async with server:
        yield nodes


async def write_sample(nodes, report, source_time, server_time):
    """Write one station's report. The source timestamp is the station's own (simulated, fast) machine clock;
    Embodiq orders evidence by its own receive time, never by this claim."""
    for name, value in report.items():
        await nodes[name].write_value(ua.DataValue(ua.Variant(value, SIGNAL_TYPES[name]),
                                                   SourceTimestamp=source_time, ServerTimestamp=server_time))


SIGNAL_TYPES = {name: kind for spec in STATIONS.values() for name, (kind, _) in spec["signals"].items()}

