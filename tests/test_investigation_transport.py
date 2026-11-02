"""Public HTTP investigation checks using a real, interruptible TCP connection."""

import asyncio
from contextlib import asynccontextmanager
import json
import socket
from urllib.request import urlopen

from asyncua import ua

from embodiq.collector import collect
from embodiq.simulator import SIGNALS, conveyor, update
from test_dashboard import dashboard
from test_observations import eventually


@asynccontextmanager
async def interruptible_link(upstream_port):
    """A test-owned network boundary; the simulated machine keeps operating."""
    connections = set()
    handlers = set()
    enabled = True

    async def forward(reader, writer):
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()

    async def accept(reader, writer):
        handlers.add(asyncio.current_task())
        other = None
        tasks = []
        try:
            if not enabled:
                return
            upstream, other = await asyncio.open_connection("127.0.0.1", upstream_port)
            connections.update((writer, other))
            tasks = [asyncio.create_task(forward(reader, other)), asyncio.create_task(forward(upstream, writer))]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for connection in (writer, other):
                if connection is not None:
                    connections.discard(connection)
                    connection.close()
            handlers.discard(asyncio.current_task())

    def set_enabled(value):
        nonlocal enabled
        enabled = value
        if not value:
            for writer in list(connections):
                writer.close()

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1], set_enabled
    finally:
        set_enabled(False)
        server.close()
        await server.wait_closed()
        for handler in list(handlers):
            handler.cancel()
        await asyncio.gather(*handlers, return_exceptions=True)


async def test_http_gap_survives_transport_recovery_while_machine_keeps_operating(tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        upstream_port = sock.getsockname()[1]
    path = tmp_path / "transport.sqlite"
    stop = asyncio.Event()
    async with conveyor(f"opc.tcp://127.0.0.1:{upstream_port}/embodiq/") as nodes:
        async with interruptible_link(upstream_port) as (proxy_port, enable):
            task = asyncio.create_task(collect(path, f"opc.tcp://127.0.0.1:{proxy_port}/embodiq/", stop=stop))
            try:
                with dashboard(path) as url:
                    def evidence():
                        with urlopen(url + "/api/evidence") as response:
                            return json.load(response)
                    await eventually(lambda: {row["signal"] for row in evidence()["latest"]} == set(SIGNALS))
                    await eventually(lambda: evidence()["live"]["sources"][0]["machine"]["state"] == "running")
                    initial_session = evidence()["live"]["sources"][0]["session_id"]
                    enable(False)
                    await eventually(lambda: any(row["kind"] == "coverage_interrupted" for row in evidence()["diagnostics"]))
                    assert evidence()["live"]["sources"][0]["machine"]["state"] == "unknown"
                    # Internal machine updates remain possible while its collection link is cut.
                    await nodes["MotorTemperature"].write_value(ua.DataValue(ua.Variant(777.0, ua.VariantType.Double)))
                    await asyncio.sleep(0.2)
                    gap_data = evidence()["investigation"]
                    source = gap_data["sources"][0]
                    assert source["gaps"][-1]["machine_state"] == "unknown"
                    assert source["gaps"][-1]["open"] is True
                    assert all(row["value_json"] != "777.0" for row in source["observations"])
                    await update(nodes, 2)
                    previous = max(row["id"] for row in source["observations"])
                    enable(True)
                    await eventually(lambda: any(row["id"] > previous for row in evidence()["latest"]))
                    await eventually(lambda: evidence()["live"]["sources"][0]["machine"]["state"] == "running")
                    assert evidence()["live"]["sources"][0]["session_id"] != initial_session
                    await eventually(lambda: any(row["end"] is not None for row in evidence()["investigation"]["sources"][0]["gaps"]))
            finally:
                stop.set()
                await asyncio.wait_for(task, 8)
    # A new HTTP server reopens the persisted database after collection and transport close.
    with dashboard(path) as url:
        with urlopen(url + "/api/evidence") as response:
            source = json.load(response)["investigation"]["sources"][0]
    assert source["gaps"][0]["machine_state"] == "unknown"
    assert any(row["signal"] == "Running" and row["value_json"] == "true" for row in source["observations"])
