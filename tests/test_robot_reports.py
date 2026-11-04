"""Simulated robot reports through a real Mosquitto broker, read via the public dashboard API."""

from contextlib import contextmanager
import json
import os
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from test_dashboard import dashboard

ROBOT = ("--username", "robot-sim", "--password", "robot-sim-demo")
HOST = ("--username", "embodiq-host", "--password", "embodiq-host-demo")


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def embodiq(*args, env=None):
    return subprocess.Popen([sys.executable, "-m", "embodiq", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env)


def wait_until(predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


@contextmanager
def running(process):
    try:
        yield process
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(10)


@pytest.fixture
def broker():
    """A real Mosquitto with the checked-in example configuration on a free loopback port."""
    port = free_port()
    with running(embodiq("broker", "--port", str(port))) as process:
        def accepting():
            assert process.poll() is None, process.stderr.read()
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                return True
            except OSError:
                return False
        wait_until(accepting)
        yield f"127.0.0.1:{port}"


@contextmanager
def recorder(path, broker_address):
    with running(embodiq("collect-mqtt", "--broker", broker_address, "--source", "robot-sim",
                         "--db", str(path), *HOST)) as process:
        # The recorder announces its subscription before any robot publishes.
        line = process.stdout.readline()
        assert "Subscribed" in line, line + process.stderr.read()
        yield process


def robot(broker_address, *args):
    process = embodiq("simulate-robot", "--broker", broker_address, *ROBOT, *args)
    out, err = process.communicate(timeout=20)
    assert process.returncode == 0, err
    return out


def evidence(url):
    with urlopen(url + "/api/evidence") as response:
        return json.load(response)


def inspect(url, report_id):
    with urlopen(f"{url}/api/robot-reports/{report_id}") as response:
        return json.load(response)


def test_robot_reports_are_received_with_topic_type_raw_payload_and_decoded_metrics(tmp_path, broker):
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        robot(broker, "--scenario", "normal", "--ticks", "3", "--period", "0.05")
        with dashboard(path) as url:
            reports = wait_until(lambda: len(evidence(url)["robot_reports"]) >= 6 and evidence(url)["robot_reports"])
    by_type = {}
    for report in reversed(reports):
        by_type.setdefault(report["message_type"], []).append(report)
    # An intentional stop publishes NDEATH before disconnecting (Sparkplug 3.0 §5.5).
    assert [r["message_type"] for r in reversed(reports)] == ["NBIRTH", "DBIRTH", "DDATA", "DDATA", "DDATA", "NDEATH"]
    assert [r["seq"] for r in reversed(reports)] == [0, 1, 2, 3, 4, None]
    assert by_type["NBIRTH"][0]["bd_seq"] == by_type["NDEATH"][0]["bd_seq"] == 0
    birth = by_type["DBIRTH"][0]
    assert birth["topic"] == "spBv1.0/embodiq-demo/DBIRTH/robot-cell-1/robot-1"
    assert (birth["group_id"], birth["edge_node_id"], birth["device_id"]) == ("embodiq-demo", "robot-cell-1", "robot-1")
    assert birth["source"] == "robot-sim"
    assert birth["broker_endpoint"] == "mqtt://" + broker
    assert birth["decode_status"] == "decoded"
    assert birth["received_at"] and birth["session_id"]
    with dashboard(path) as url:
        detail = inspect(url, birth["id"])
    assert bytes.fromhex(detail["raw_payload_hex"])
    metrics = {metric["name"]: metric for metric in detail["metrics"]}
    assert set(metrics) == {"Mode", "FaultCode", "PickCount"}
    assert metrics["Mode"]["datatype"] == "String" and metrics["Mode"]["value"] == "idle"
    assert metrics["FaultCode"]["datatype"] == "UInt16" and metrics["FaultCode"]["value"] == 0
    assert metrics["PickCount"]["datatype"] == "UInt64"
