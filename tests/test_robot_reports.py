"""Simulated robot reports through a real Mosquitto broker, read via the public dashboard API."""

from contextlib import contextmanager
import json
import os
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from embodiq.broker import accepting, free_port
from embodiq.mqtt_recorder import HOST_ID
from test_dashboard import dashboard

ROBOT = ("--username", "robot-sim", "--password", "robot-sim-demo")
HOST = ("--username", HOST_ID, "--password", HOST_ID + "-demo")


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


def start_broker(port):
    """A real Mosquitto with the checked-in example configuration on a loopback port, once it accepts."""
    process = embodiq("broker", "--port", str(port))

    def up():
        assert process.poll() is None, process.stderr.read()
        return accepting(port)
    wait_until(up)
    return process


@pytest.fixture
def broker():
    port = free_port()
    with running(start_broker(port)):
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


def test_reception_tck_id_topics_dbirth_metrics(tmp_path, broker):
    """Spec test 1. Also tck-id-topics-nbirth-seq-num, tck-id-topics-ddata-seq-num,
    tck-id-topics-nbirth-bdseq-included and tck-id-topics-ndeath-payload, as seen by the recorder."""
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


def publish_as_robot(broker_address, topic, payload):
    """A misbehaving or hand-written robot message, sent through the real broker with robot credentials."""
    import paho.mqtt.client as mqtt
    host, port = broker_address.split(":")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    client.username_pw_set("robot-sim", "robot-sim-demo")
    client.connect(host, int(port))
    client.loop_start()
    try:
        client.publish(topic, payload, qos=1).wait_for_publish(5)
    finally:
        client.disconnect()
        client.loop_stop()


def keys(value):
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in keys(item)}
    return set()


def test_no_invented_facts_robot_reports_have_no_opc_ua_metadata_and_unknown_quality(tmp_path, broker):
    """Spec test 4. tck-id-topics-ddata-timestamp: the DDATA timestamp is the robot's claim."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        robot(broker, "--ticks", "1", "--period", "0.05")
        with dashboard(path) as url:
            data = wait_until(lambda: [r for r in evidence(url)["robot_reports"] if r["message_type"] == "DDATA"])[0]
            detail = inspect(url, data["id"])
    assert not {"status_code", "source_timestamp", "server_timestamp"} & (keys(data) | keys(detail))
    assert detail["publisher_asserted_time"]
    assert "not verified" in detail["time_basis"]["publisher_asserted_time"]
    for metric in detail["metrics"]:
        assert metric["quality"] is None and metric["quality_label"] == "not reported"
        assert metric["publisher_asserted_time"]
        assert metric["is_historical"] is False
    assert {m["name"]: m["value"] for m in detail["metrics"]} == {"Mode": "picking", "FaultCode": 0, "PickCount": 1}


def test_sparkplug_quality_is_shown_only_when_the_robot_sends_it(tmp_path, broker):
    from embodiq.sparkplug import DataType, Payload
    payload = Payload(timestamp=1_700_000_000_000, seq=5)
    item = payload.metrics.add(name="FaultCode", datatype=DataType.UInt16, timestamp=1_700_000_000_000, int_value=3)
    item.properties.keys.append("Quality")
    item.properties.values.add(type=DataType.Int32, int_value=500)
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        publish_as_robot(broker, "spBv1.0/embodiq-demo/DDATA/robot-cell-1/robot-1", payload.SerializeToString())
        with dashboard(path) as url:
            report = wait_until(lambda: evidence(url)["robot_reports"])[0]
            detail = inspect(url, report["id"])
    assert detail["metrics"][0]["quality"] == 500
    assert detail["metrics"][0]["quality_label"] == "STALE"
    assert detail["publisher_asserted_time"] == "2023-11-14T22:13:20.000+00:00"


def test_undecodable_reports_and_data_before_any_birth_are_recorded_not_dropped(tmp_path, broker):
    from embodiq.sparkplug import DataType, Payload
    early = Payload(timestamp=1_700_000_000_000, seq=7)
    early.metrics.add(name="PickCount", datatype=DataType.UInt64, timestamp=1_700_000_000_000, long_value=9)
    garbage = b"not a sparkplug payload \xff"
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        publish_as_robot(broker, "spBv1.0/embodiq-demo/DDATA/robot-cell-1/robot-1", early.SerializeToString())
        publish_as_robot(broker, "spBv1.0/embodiq-demo/NDATA/robot-cell-1", garbage)
        with dashboard(path) as url:
            early_report, bad_report = reversed(wait_until(lambda: len(evidence(url)["robot_reports"]) == 2
                                                          and evidence(url)["robot_reports"]))
            bad = inspect(url, bad_report["id"])
    assert early_report["birth_status"] == "before_birth"
    assert early_report["decode_status"] == "decoded"
    assert early_report["metrics"][0]["value"] == 9
    assert bad_report["decode_status"] == "undecodable"
    assert bad["metrics"] == [] and bad["seq"] is None
    assert bytes.fromhex(bad["raw_payload_hex"]) == garbage


def test_broker_acl_stops_the_robot_publishing_outside_its_own_topics(tmp_path, broker):
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        publish_as_robot(broker, "spBv1.0/embodiq-demo/DDATA/other-node/robot-1", b"spoofed")
        publish_as_robot(broker, "spBv1.0/STATE/embodiq-host", b'{"online":true}')
        publish_as_robot(broker, "spBv1.0/embodiq-demo/NDATA/robot-cell-1", b"own topic")
        with dashboard(path) as url:
            wait_until(lambda: evidence(url)["robot_reports"])
            time.sleep(0.3)
            reports = evidence(url)["robot_reports"]
    assert [report["topic"] for report in reports] == ["spBv1.0/embodiq-demo/NDATA/robot-cell-1"]


def data_values(url, count):
    reports = wait_until(lambda: (lambda r: len(r) >= count and r)(
        [r for r in reversed(evidence(url)["robot_reports"]) if r["message_type"] == "DDATA"]))
    return [{m["name"]: m["value"] for m in r["metrics"]} for r in reports]


def test_simulated_robot_fault_scenario_faults_then_clears(tmp_path, broker):
    """Experimental input: Mode faulted with a nonzero FaultCode at tick 2, cleared at tick 4."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        robot(broker, "--scenario", "fault", "--ticks", "5", "--period", "0.05")
        with dashboard(path) as url:
            values = data_values(url, 5)
    assert [(v["Mode"], v["FaultCode"]) for v in values] == [
        ("picking", 0), ("faulted", 17), ("faulted", 17), ("picking", 0), ("picking", 0)]
    assert [v["PickCount"] for v in values] == [1, 1, 1, 2, 3]  # no picks while faulted


def test_simulated_robot_stopped_scenario_reports_a_stopped_mode(tmp_path, broker):
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        robot(broker, "--scenario", "stopped", "--ticks", "4", "--period", "0.05")
        with dashboard(path) as url:
            values = data_values(url, 4)
    assert [(v["Mode"], v["FaultCode"], v["PickCount"]) for v in values] == [
        ("picking", 0, 1), ("stopped", 0, 1), ("stopped", 0, 1), ("stopped", 0, 1)]


def test_simulated_robot_held_scenario_needs_a_primary_host(tmp_path):
    process = embodiq("simulate-robot", "--broker", "127.0.0.1:1", *ROBOT, "--scenario", "held")
    _, err = process.communicate(timeout=20)
    assert process.returncode == 2 and "scenario held needs --primary-host" in err


def test_robot_report_ids_are_guarded_like_observation_ids(tmp_path):
    from urllib.error import HTTPError
    from embodiq.robot_store import RobotStore
    RobotStore(tmp_path / "evidence.sqlite").close()

    def answer(route):
        try:
            with urlopen(url + route) as response:
                return response.status, response.headers["Content-Type"]
        except HTTPError as error:
            return error.code, error.headers["Content-Type"]
    with dashboard(tmp_path / "evidence.sqlite") as url:
        for identifier in ("0", "x", "-1", str(2**63 - 1), str(2**63), "1" * 20):
            assert answer("/api/robot-reports/" + identifier) == answer("/api/observations/" + identifier), identifier


def test_missing_mosquitto_fails_with_install_hint(tmp_path):
    process = embodiq("broker", "--port", str(free_port()), env={**os.environ, "MOSQUITTO": str(tmp_path / "none")})
    _, err = process.communicate(timeout=20)
    assert process.returncode == 1
    assert "brew install mosquitto" in err and "apt install mosquitto" in err


def test_evidence_page_labels_robot_quality_and_publisher_asserted_times(tmp_path):
    with dashboard(tmp_path / "none.sqlite") as url:
        with urlopen(url + "/evidence") as response:
            page = response.read().decode()
        with urlopen(url + "/api/evidence") as response:
            assert json.load(response)["robot_reports"] == []
    assert "Robot reports" in page
    assert "quality: not reported" in page
    assert "publisher-asserted" in page
