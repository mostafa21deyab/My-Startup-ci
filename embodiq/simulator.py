"""One repeatable fictional conveyor; clients cannot write its variables."""

import asyncio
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
SCENARIOS = ("fault", "downstream", "no-feedback-a", "no-feedback-b")
# Motor parameter table: a copy of docs/conveyor-motor.md §4 (sources and labels there; a test keeps the two equal).
# Simulated, physics simplified. Units: kW, A, °C, K, s, × rated load.
MOTOR = {
    "rated_power": 0.55, "rated_current": 1.32, "thermal_class": 155, "rated_temperature_rise": 80,
    "ambient_temperature": 25, "heating_time_constant": 1050, "cooling_time_constant": 5250,
    "ptc_rated_response": 150, "trip_limit": 150, "healthy_load": 0.7, "overload_multiple": 1.5,
    "overload_start": 5, "coast_down_time": 1, "temperature_noise": 0.3, "current_noise": 0.01,
    "trip_fault_code": 31, "machine_time_per_report": 60, "report_spacing": 1.0,
}


def motor_current(load, tick, seed=0):
    """Drive's measured current: I_rated · load plus seeded Gaussian noise (current ∝ load is assumed, §3 item 5).
    0 A when the motor is off (load 0)."""
    if not load:
        return 0.0
    noise = random.Random(f"{seed}:{tick}:MotorCurrent").gauss(0.0, MOTOR["current_noise"])
    return MOTOR["rated_current"] * load + noise


def sample(tick, scenario="fault"):
    """A ten-step fault cycle, deliberately unrelated to real machine physics. Only MotorCurrent uses the motor
    table: the healthy current while the motor feedback is true, 0 A while it is false."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown simulated scenario")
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
            "MotorCurrent": motor_current(0 if blocked else MOTOR["healthy_load"], tick)}


async def update(nodes, tick, scenario="fault"):
    now = datetime.now(timezone.utc)
    for name, value in sample(tick, scenario).items():
        await nodes[name].write_value(ua.DataValue(
            ua.Variant(value, SIGNALS[name][0]), SourceTimestamp=now, ServerTimestamp=now))


@asynccontextmanager
async def conveyor(endpoint=ENDPOINT, scenario="fault"):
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
                                                ua.Variant(sample(0, scenario)[name], kind))
        # Do not call set_writable(): internal updates need no client write permission.
    await update(nodes, 0, scenario)
    async with server:
        yield nodes


async def simulate(endpoint=ENDPOINT, period=1.0, scenario="fault"):
    async with conveyor(endpoint, scenario) as nodes:
        print(f"Simulated conveyor ({scenario}) listening at {endpoint}", flush=True)
        tick = 0
        while True:
            await asyncio.sleep(period)
            tick += 1
            await update(nodes, tick, scenario)
