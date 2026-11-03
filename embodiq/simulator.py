"""One repeatable fictional conveyor; clients cannot write its variables."""

import asyncio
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
}
SCENARIOS = ("fault", "downstream", "no-feedback-a", "no-feedback-b")


def sample(tick, scenario="fault"):
    """A ten-step fault cycle, deliberately unrelated to real machine physics."""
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
            "ParcelCount": parcels, "RunCommand": commanded, "MotorFeedback": not blocked}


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
