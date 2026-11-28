"""One repeatable fictional conveyor; clients cannot write its variables."""

import asyncio
import functools
import math
import random
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from asyncua import Server, ua

ENDPOINT = "opc.tcp://127.0.0.1:4840/embodiq/"
NAMESPACE = "urn:embodiq:simulated-conveyor"
SIGNALS = {
    "Running": (ua.VariantType.Boolean, ""),
    "MotorTemperature": (ua.VariantType.Double, "°C"),
    "FaultCode": (ua.VariantType.UInt16, ""),
    "DownstreamAvailable": (ua.VariantType.Boolean, ""),
    "ParcelCount": (ua.VariantType.UInt64, "parcels"),
    "RunCommand": (ua.VariantType.Boolean, ""),
    "MotorFeedback": (ua.VariantType.Boolean, ""),
    "MotorCurrent": (ua.VariantType.Double, "A"),
}
SCENARIOS = ("fault", "downstream", "no-feedback-a", "no-feedback-b", "overheat")
# Motor parameter table: a copy of docs/conveyor-motor.md §4 (sources and labels there; a test keeps the two equal).
# Simulated, physics simplified. Units: kW, A, °C, K, s, × rated load.
MOTOR = {
    "rated_power": 0.55, "rated_current": 1.32, "thermal_class": 155, "rated_temperature_rise": 80,
    "ambient_temperature": 25, "heating_time_constant": 1050, "cooling_time_constant": 5250,
    "ptc_rated_response": 150, "trip_limit": 150, "healthy_load": 0.7, "overload_multiple": 1.5,
    "overload_start": 5, "coasting_time": 1, "temperature_noise": 0.3, "current_noise": 0.01,
    "trip_fault_code": 31, "machine_time_per_report": 60, "report_spacing": 1.0,
}
OVERHEAT_SETTINGS = ("overload_multiple", "overload_start")  # the injected fault: hidden truth, never reported


class SettingsError(ValueError):
    """Scenario settings the simulator cannot play. The one check; callers rely on it."""


def check_settings(scenario, settings):
    """Raise `SettingsError` unless `settings` are valid for `scenario`: only the overheat scenario takes settings,
    only `OVERHEAT_SETTINGS`, finite, `overload_multiple` ≥ 0 and `overload_start` > 0 (report 0 stays healthy)."""
    if not settings:
        return
    if scenario != "overheat":
        raise SettingsError("Scenario settings apply to the overheat scenario only")
    if set(settings) - set(OVERHEAT_SETTINGS) or not all(math.isfinite(value) for value in settings.values()):
        raise SettingsError(f"Overheat settings are {', '.join(OVERHEAT_SETTINGS)}: finite numbers")
    if settings.get("overload_multiple", 0) < 0:
        raise SettingsError("overload_multiple must be ≥ 0 (× rated load)")
    if settings.get("overload_start", 1) <= 0:
        raise SettingsError("overload_start must be above 0 machine min: the story needs a healthy report 0")


def motor_current(load, tick, seed=0):
    """Drive's measured current: I_rated · load plus seeded Gaussian noise (current ∝ load is assumed, §3 item 5).
    0 A when the motor is off (load 0)."""
    if not load:
        return 0.0
    noise = random.Random(f"{seed}:{tick}:MotorCurrent").gauss(0.0, MOTOR["current_noise"])
    return MOTOR["rated_current"] * load + noise


def overheat(tick, seed=0, settings=None):
    """The overheat scenario's report at `tick` (docs/conveyor-motor.md §3): a first-order thermal image advanced
    with its exact solution between reports, starting at the healthy steady state. `settings` may set only the
    injected fault: `overload_multiple` (× rated load) and `overload_start` (machine min). They never appear in a
    report. A report is a pure function of (tick, seed, settings); runs are cached so a live run stays cheap."""
    settings = settings or {}
    check_settings("overheat", settings)
    reports, steps = _overheat_run(seed, tuple(sorted(settings.items())))
    while len(reports) <= tick:
        reports.append(next(steps))
    return dict(reports[tick])


@functools.lru_cache(maxsize=64)
def _overheat_run(seed, settings):
    return [], _overheat_reports(seed, {**MOTOR, **dict(settings)})


def _overheat_reports(seed, parameters):
    """Reports 0, 1, 2, ... in order: the trip depends on every earlier measured temperature."""
    step = parameters["machine_time_per_report"]

    def steady(load):
        return parameters["ambient_temperature"] + parameters["rated_temperature_rise"] * load ** 2

    def load_at(k):
        overloaded = k * step >= parameters["overload_start"] * 60
        return parameters["overload_multiple"] if overloaded else parameters["healthy_load"]

    temperature, trip, parcels, k = steady(parameters["healthy_load"]), None, 0, 0
    while True:
        if k:
            if trip is None:  # energised: losses ∝ L², shaft fan turning
                target, tau = steady(load_at(k - 1)), parameters["heating_time_constant"]
            else:  # tripped: no losses, the stopped fan no longer cools (§3 item 3)
                target, tau = parameters["ambient_temperature"], parameters["cooling_time_constant"]
            temperature = target + (temperature - target) * math.exp(-step / tau)
        noise = random.Random(f"{seed}:{k}:MotorTemperature").gauss(0.0, parameters["temperature_noise"])
        reading = temperature + noise
        if trip is None and reading >= parameters["trip_limit"]:
            trip = k
        moving = trip is None or (k - trip) * step < parameters["coasting_time"]
        parcels += bool(k and moving)
        # Written in this order (current, temperature, fault code, command, motion), so within one report the
        # collector receives the current first: a noisy temperature on the overload's first report never arrives
        # ahead of the current step. The trip report still reads the running current: measured at the limit.
        yield {"MotorCurrent": motor_current(load_at(k) if trip in (None, k) else 0, k, seed),
               "MotorTemperature": reading, "FaultCode": 0 if trip is None else parameters["trip_fault_code"],
               "RunCommand": trip is None, "Running": moving, "MotorFeedback": moving,
               "DownstreamAvailable": True, "ParcelCount": parcels}
        k += 1


def sample(tick, scenario="fault", seed=0, settings=None):
    """The fault, downstream and no-feedback scenarios: a ten-step fault cycle, deliberately unrelated to real
    machine physics. Only their MotorCurrent uses the motor table: the healthy current while the motor feedback
    is true, 0 A while it is false. The overheat scenario is physics: see `overheat`."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown simulated scenario")
    if scenario == "overheat":
        return overheat(tick, seed, settings)
    check_settings(scenario, settings)
    no_feedback = scenario in ("no-feedback-a", "no-feedback-b")
    # The two modes represent different hidden physical causes, but deliberately
    # emit identical evidence. Nothing names a cause in the machine reports.
    blocked_steps = (0, 3, 4, 5, 6, 7) if no_feedback else (4, 5, 6) if scenario == "downstream" else (6, 7)
    blocked = tick % 10 in blocked_steps
    commanded = tick % 10 not in (0, 3) if no_feedback else True
    fault = scenario == "fault" and blocked
    parcels = (tick // 10) * (10 - len(blocked_steps)) + sum(
        step not in blocked_steps for step in range(1, tick % 10 + 1))
    return {"Running": not blocked, "MotorTemperature": 80.0 if fault else 35.0 + tick % 6,
            "FaultCode": 42 if fault else 0,
            "DownstreamAvailable": not blocked if scenario == "downstream" else True,
            "ParcelCount": parcels, "RunCommand": commanded, "MotorFeedback": not blocked,
            "MotorCurrent": motor_current(0 if blocked else MOTOR["healthy_load"], tick, seed)}


async def update(nodes, tick, scenario="fault", seed=0, settings=None):
    now = datetime.now(timezone.utc)
    for name, value in sample(tick, scenario, seed, settings).items():
        await nodes[name].write_value(ua.DataValue(
            ua.Variant(value, SIGNALS[name][0]), SourceTimestamp=now, ServerTimestamp=now))


@asynccontextmanager
async def conveyor(endpoint=ENDPOINT, scenario="fault", seed=0, settings=None):
    server = Server()
    await server.init()
    server.set_endpoint(endpoint)
    server.set_server_name("Embodiq fictional conveyor")
    server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
    server.set_identity_tokens([ua.AnonymousIdentityToken])
    namespace = await server.register_namespace(NAMESPACE)
    machine = await server.nodes.objects.add_object(ua.NodeId("Conveyor", namespace), "Conveyor")
    nodes = {}
    for name, (kind, _) in SIGNALS.items():
        nodes[name] = await machine.add_variable(ua.NodeId(name, namespace), name,
                                                ua.Variant(sample(0, scenario, seed, settings)[name], kind))
        # Do not call set_writable(): internal updates need no client write permission.
    await update(nodes, 0, scenario, seed, settings)
    async with server:
        yield nodes


async def simulate(endpoint=ENDPOINT, period=1.0, scenario="fault", seed=0, settings=None):
    async with conveyor(endpoint, scenario, seed, settings) as nodes:
        label = ", simulated, physics simplified" if scenario == "overheat" else ""
        print(f"Simulated conveyor ({scenario}{label}) listening at {endpoint}", flush=True)
        tick = 0
        while True:
            await asyncio.sleep(period)
            tick += 1
            await update(nodes, tick, scenario, seed, settings)
