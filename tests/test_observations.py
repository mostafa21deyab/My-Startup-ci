import asyncio
import json
import math
import socket
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone

import pytest
from asyncua import Client, ua
from asyncua.common.utils import Buffer
from asyncua.ua.ua_binary import struct_from_binary

from embodiq.collector import collect
from embodiq.simulator import NAMESPACE, SIGNALS, conveyor, update
from embodiq.store import Store, read_rows


@pytest.fixture
def endpoint():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"opc.tcp://127.0.0.1:{port}/embodiq/"


async def eventually(check, timeout=10):
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        if check():
            return
        await asyncio.sleep(0.05)
    assert check(), "Condition did not become true before deadline"


def rows(path, table="observations"):
    if not path.exists():
        return []
    return read_rows(path, table, 1000)


@pytest.mark.parametrize("status,missing", [
    (ua.StatusCodes.Good, False),
    (ua.StatusCodes.UncertainDataSubNormal, True),
    (ua.StatusCodes.BadSensorFailure, True),
    (ua.StatusCodes.BadSensorFailure, False),
    (ua.StatusCodes.Good | 0x480, False),  # Preserve DataValue overflow info bits.
])
def test_preserves_decoded_evidence(tmp_path, status, missing):
    path = tmp_path / "evidence.sqlite"
    time = datetime(2026, 10, 30, 12, 0, 0, 123456, tzinfo=timezone.utc)
    value = ua.DataValue(ua.Variant(None if missing else 31.25,
                                   ua.VariantType.Null if missing else ua.VariantType.Double),
                         StatusCode=ua.StatusCode(status),
                         SourceTimestamp=None if missing else time,
                         ServerTimestamp=None if missing else time,
                         SourcePicoseconds=None if missing else 17)
    store = Store(path)
    store.observe("line-a", "opc.tcp://127.0.0.1:4840/", NAMESPACE,
                  "ns=2;s=MotorTemperature", "MotorTemperature", value, time.isoformat())
    store.close()
    row = read_rows(path, "observations")[0]
    assert row["source"] == "line-a"
    assert row["namespace_uri"] == NAMESPACE
    assert row["value_type"] == ("Null" if missing else "Double")
    assert row["status_code"] == status
    assert json.loads(row["value_json"]) == (None if missing else 31.25)
    assert row["source_timestamp"] == (None if missing else time.isoformat())
    assert row["server_timestamp"] == (None if missing else time.isoformat())
    assert row["received_at"] == time.isoformat()
    with sqlite3.connect(path) as db:
        raw = db.execute("SELECT raw_datavalue FROM observations").fetchone()[0]
    assert struct_from_binary(ua.DataValue, Buffer(raw)) == value


async def test_real_subscription_changes_cli_and_read_only_nodes(tmp_path, endpoint):
    path = tmp_path / "evidence.sqlite"
    stop = asyncio.Event()
    async with conveyor(endpoint) as nodes:
        task = asyncio.create_task(collect(path, endpoint, stop=stop))
        try:
            await eventually(lambda: len(rows(path)) >= len(SIGNALS))
            initial = rows(path)
            assert {r["signal"] for r in initial} == set(SIGNALS)
            initial_max = max(r["id"] for r in initial)
            await update(nodes, 6)
            await eventually(lambda: any(r["signal"] == "FaultCode" and
                                        json.loads(r["value_json"]) == 42 for r in rows(path)))
            assert any(r["id"] > initial_max for r in rows(path))
            await nodes["MotorTemperature"].write_value(ua.DataValue(
                ua.Variant(999.0, ua.VariantType.Double),
                StatusCode=ua.StatusCode(ua.StatusCodes.BadSensorFailure)))
            await eventually(lambda: any(r["signal"] == "MotorTemperature" and
                                        r["status_code"] == ua.StatusCodes.BadSensorFailure
                                        for r in rows(path)))
            await nodes["MotorTemperature"].write_value(ua.DataValue(
                ua.Variant(40.0, ua.VariantType.Double), StatusCode=ua.StatusCode(0x480)))
            await eventually(lambda: any(r["kind"] == "queue_overflow"
                                        for r in rows(path, "collection_diagnostics")))
            async with Client(endpoint) as client:
                namespace = await client.get_namespace_index(NAMESPACE)
                for name, (kind, _) in SIGNALS.items():
                    node = client.get_node(ua.NodeId(name, namespace))
                    with pytest.raises(ua.UaStatusCodeError):
                        await node.write_value(ua.Variant(False if name == "Running" else 0, kind))
        finally:
            stop.set()
            await asyncio.wait_for(task, 8)
    result = subprocess.run([sys.executable, "-m", "embodiq", "recent", "--db", str(path),
                             "--limit", "2"], check=True, text=True, capture_output=True)
    recent = json.loads(result.stdout)
    assert len(recent) == 2
    assert recent[0]["id"] > recent[1]["id"]
    assert "raw_datavalue" not in recent[0]  # Binary remains in storage, not JSON output.
    assert rows(path, "collection_diagnostics")[0]["kind"] == "collector_stopped"


async def test_server_restart_exposes_gap_and_restores_observations(tmp_path, endpoint):
    path = tmp_path / "evidence.sqlite"
    stop = asyncio.Event()
    task = asyncio.create_task(collect(path, endpoint, stop=stop))
    try:
        async with conveyor(endpoint):
            await eventually(lambda: len(rows(path)) >= len(SIGNALS))
        await eventually(lambda: any(r["kind"] == "coverage_interrupted"
                                    for r in rows(path, "collection_diagnostics")))
        count = len(rows(path))
        await asyncio.sleep(0.3)
        assert len(rows(path)) == count  # No invented machine reports during downtime.
        async with conveyor(endpoint) as nodes:
            await eventually(lambda: len(rows(path)) >= count + len(SIGNALS))
            await update(nodes, 6)
            await eventually(lambda: any(r["signal"] == "FaultCode" and r["value_json"] == "42"
                                        for r in rows(path)))
            assert sum(r["kind"] == "subscribed" for r in rows(path, "collection_diagnostics")) == 2
    finally:
        stop.set()
        await asyncio.wait_for(task, 8)


@pytest.mark.parametrize("number,label", [(float("nan"), "NaN"),
                                         (float("inf"), "+Infinity"),
                                         (-float("inf"), "-Infinity")])
def test_nonfinite_report_keeps_binary_evidence_and_json_is_valid(tmp_path, number, label):
    path = tmp_path / "evidence.sqlite"
    store = Store(path)
    value = ua.DataValue(ua.Variant(number, ua.VariantType.Double))
    store.observe("sim", "local", NAMESPACE, "ns=2;s=MotorTemperature", "MotorTemperature", value)
    assert json.loads(read_rows(path, "observations")[0]["value_json"]) == label
    raw = store.db.execute("SELECT raw_datavalue FROM observations").fetchone()[0]
    decoded = struct_from_binary(ua.DataValue, Buffer(raw)).Value.Value
    assert math.isnan(decoded) if math.isnan(number) else decoded == number
    store.close()


async def test_storage_failure_stops_collector_visibly(tmp_path, endpoint, monkeypatch):
    def fail(*_args, **_kwargs):
        raise sqlite3.OperationalError("simulated disk failure")
    monkeypatch.setattr(Store, "observe", fail)
    async with conveyor(endpoint):
        with pytest.raises(sqlite3.OperationalError, match="simulated disk failure"):
            await asyncio.wait_for(collect(tmp_path / "fail.sqlite", endpoint), timeout=8)
