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
}


def sample(tick):
    """A ten-step fault cycle, deliberately unrelated to real machine physics."""
    fault = tick % 10 in (6, 7)
    return {"Running": not fault, "MotorTemperature": 80.0 if fault else 35.0 + tick % 6,
            "FaultCode": 42 if fault else 0}


async def update(nodes, tick):
    now = datetime.now(timezone.utc)
    for name, value in sample(tick).items():
        await nodes[name].write_value(ua.DataValue(
            ua.Variant(value, SIGNALS[name][0]), SourceTimestamp=now, ServerTimestamp=now))


@asynccontextmanager
async def conveyor(endpoint=ENDPOINT):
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
                                                ua.Variant(sample(0)[name], kind))
        # Do not call set_writable(): internal updates need no client write permission.
    await update(nodes, 0)
    async with server:
        yield nodes


async def simulate(endpoint=ENDPOINT, period=1.0):
    async with conveyor(endpoint) as nodes:
        print(f"Simulated conveyor listening at {endpoint}", flush=True)
        tick = 0
        while True:
            await asyncio.sleep(period)
            tick += 1
            await update(nodes, tick)
