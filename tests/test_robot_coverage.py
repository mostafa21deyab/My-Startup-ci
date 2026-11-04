"""Robot coverage gaps, safe rebirth recovery and the publish gate, through a real broker and the public API."""

import json
import subprocess
import time
from urllib.request import Request, urlopen

from asyncua import ua

from embodiq.simulator import NAMESPACE
from embodiq.store import Store
from test_dashboard import dashboard
from test_robot_reports import (HOST, ROBOT, broker, embodiq, evidence, free_port, publish_as_robot, robot, running,
                                wait_until)  # noqa: F401  (broker is a fixture)


def recorder(path, broker_address, *args):
    process = embodiq("collect-mqtt", "--broker", broker_address, "--source", "robot-sim", "--db", str(path),
                      "--reorder-timeout", "0.5", *HOST, *args)
    line = process.stdout.readline()
    assert "Subscribed" in line, line + process.stderr.read()
    return running(process)


def kinds(data):
    return [row["kind"] for row in data["robot_coverage"]["diagnostics"]]


def test_robot_death_is_a_robot_only_gap_not_a_fault_and_conveyor_coverage_is_unaffected(tmp_path, broker):
    """Spec tests 2 and 6. tck-id-operational-behavior-edge-node-intentional-offline / host death handling:
    an NDEATH (here the broker-sent Will after an abrupt dropout) closes the robot's coverage."""
    path = tmp_path / "evidence.sqlite"
    conveyor = Store(path)
    conveyor.observe("conveyor-sim", "opc.tcp://127.0.0.1:4840/embodiq/conveyor", NAMESPACE, "Running", "Running",
                     ua.DataValue(ua.Variant(True), ua.StatusCode(0)))
    conveyor.diagnostic("conveyor-sim", "opc.tcp://127.0.0.1:4840/embodiq/conveyor", "subscribed", "Subscribed")
    conveyor.close()
    with recorder(path, broker):
        robot(broker, "--scenario", "dropout", "--ticks", "4", "--period", "0.1")
        with dashboard(path) as url:
            data = wait_until(lambda: (lambda d: len(d["robot_coverage"]["gaps"]) == 2 and d)(evidence(url)))
            with urlopen(Request(url + "/api/incidents")) as response:
                token = json.load(response)["write_token"]
            sync = Request(url + "/api/incidents/sync", data=b"{}", method="POST",
                           headers={"Content-Type": "application/json", "X-Embodiq-Token": token})
            with urlopen(sync) as response:
                incidents = json.load(response)["incidents"]
    found = list(reversed(kinds(data)))  # oldest first
    assert found[:6] == ["mqtt_host_connected", "mqtt_robot_birth", "mqtt_robot_death", "mqtt_stale_marked",
                         "mqtt_robot_birth", "mqtt_observed_recovery"]
    # The dropout gap closed on the new birth; the robot's final intentional NDEATH opens another.
    dropout, final = data["robot_coverage"]["gaps"]
    for gap in (dropout, final):
        assert gap["scope"] == "robot" and gap["cause"] == "robot_death"
        assert gap["edge_node"] == "embodiq-demo/robot-cell-1"
        assert gap["machine_state"] == "unknown"
    assert not dropout["open"] and dropout["closed_by"] == "mqtt_observed_recovery"
    assert final["open"] and final["end"] is None
    stale = next(row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == "mqtt_stale_marked")
    assert set(stale["facts"]["metrics"]) == {"Mode", "FaultCode", "PickCount"}
    # Offline is not broken: no fault or stopped assessment, and no robot rows leak into conveyor coverage.
    assert all(row["endpoint"].startswith("opc.tcp://") for row in data["diagnostics"])
    assert [s["source"] for s in data["investigation"]["sources"]] == ["conveyor-sim"]
    assert data["investigation"]["sources"][0]["gaps"] == []
    assert [s["source"] for s in data["live"]["sources"]] == ["conveyor-sim"]
    assert incidents == []
    assert data["outgoing_publications"] == []


def test_persisting_sequence_gap_gets_exactly_one_rebirth_confirmed_by_a_new_birth(tmp_path, broker):
    """Spec test 3. tck-id-operational-behavior-edge-node-birth-sequence-reorder and
    tck-id-operational-behavior-host-reordering-rebirth: a seq gap past the reorder timeout -> one NCMD rebirth."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker, "--allow-publish", "rebirth"):
        robot(broker, "--scenario", "skip_seq", "--ticks", "14", "--period", "0.1")
        with dashboard(path) as url:
            data = wait_until(lambda: (lambda d: "mqtt_observed_recovery" in kinds(d) and d)(evidence(url)))
    found = list(reversed(kinds(data)))
    assert found[:5] == ["mqtt_host_connected", "mqtt_robot_birth", "mqtt_sequence_gap", "mqtt_rebirth_requested",
                         "mqtt_robot_birth"]
    assert found[5] == "mqtt_observed_recovery"
    seq_gap = next(row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == "mqtt_sequence_gap")
    assert (seq_gap["facts"]["expected_seq"], seq_gap["facts"]["received_seq"]) == (3, 4)
    [publication] = data["outgoing_publications"]
    assert publication["topic"] == "spBv1.0/embodiq-demo/NCMD/robot-cell-1"
    assert publication["kind"] == "rebirth" and publication["decision"] == "allowed"
    assert publication["reason"].startswith("Sequence gap persisted")
    assert publication["outcome"] == "confirmed" and publication["confirmed_at"]
    births = [r for r in data["robot_reports"] if r["message_type"] == "NBIRTH"]
    assert publication["confirmed_by_report_id"] == births[0]["id"]  # the newest birth
    assert publication["attempted_at"] < publication["confirmed_at"]
    gap = data["robot_coverage"]["gaps"][0]
    assert (gap["cause"], gap["open"], gap["closed_by"]) == ("sequence_gap", False, "mqtt_observed_recovery")
    # Our own NCMD is not recorded as a robot report (MQTT 5 No Local subscription).
    assert not [r for r in data["robot_reports"] if r["message_type"] == "NCMD"]


def test_rebirth_is_refused_and_recorded_when_the_allowlist_is_empty_by_default(tmp_path, broker):
    """Spec test 7 (default-deny): without configuration nothing is published, but the attempt is recorded."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker):
        robot(broker, "--scenario", "skip_seq", "--ticks", "10", "--period", "0.1")
        with dashboard(path) as url:
            data = wait_until(lambda: (lambda d: d["outgoing_publications"] and d)(evidence(url)))
            time.sleep(0.5)
            data = evidence(url)
    [publication] = data["outgoing_publications"]
    assert publication["decision"] == "refused" and publication["outcome"] == "not_sent"
    assert "allowlist" in publication["refusal_reason"]
    assert "mqtt_rebirth_refused" in kinds(data) and "mqtt_observed_recovery" not in kinds(data)
    assert data["robot_coverage"]["gaps"][0]["cause"] == "sequence_gap"


def mqtt_client(broker_address, user):
    import paho.mqtt.client as mqtt
    host, port = broker_address.split(":")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    client.username_pw_set(user, user + "-demo")
    client.connect(host, int(port))
    client.loop_start()
    wait_until(client.is_connected)
    return client


def listen(broker_address, user, topic):
    client, received = mqtt_client(broker_address, user), []
    client.on_message = lambda _c, _u, message: received.append(message.topic)
    done = []
    client.on_subscribe = lambda *_: done.append(True)
    client.subscribe(topic, qos=1)
    wait_until(lambda: done)
    return client, received


def test_safe_publishing_gate_refuses_machine_commands_and_the_broker_acl_rejects_them_too(tmp_path, broker):
    """Spec test 7. tck-id-operational-behavior-host-application-... : the host may send only rebirth/STATE.
    Layer 2 (app gate) refuses before sending; layer 1 (broker ACL) rejects independently of the app."""
    from embodiq.publish_gate import PublishGate
    from embodiq.robot_store import RobotStore
    from embodiq.sparkplug import DataType, Payload, metric
    path = tmp_path / "evidence.sqlite"
    robot_side, robot_heard = listen(broker, "robot-sim", "spBv1.0/embodiq-demo/NCMD/robot-cell-1")
    host_side, host_heard = listen(broker, "embodiq-host", "spBv1.0/#")
    sender = mqtt_client(broker, "embodiq-host")
    store = RobotStore(path)
    try:
        # Even with every permissible kind allowed, machine commands are refused before sending.
        gate = PublishGate(sender, store, "robot-sim", "mqtt://" + broker, "test", allow=("rebirth", "state"))
        command = Payload(timestamp=1)
        metric(command, "Mode", DataType.String, "stopped", 1)
        not_rebirth = Payload(timestamp=1)
        metric(not_rebirth, "Node Control/Rebirth", DataType.Boolean, False, 1)
        attempts = [("spBv1.0/embodiq-demo/DCMD/robot-cell-1/robot-1", command, "write a device metric"),
                    ("spBv1.0/embodiq-demo/NCMD/robot-cell-1", command, "write a node metric"),
                    ("spBv1.0/embodiq-demo/NCMD/robot-cell-1", not_rebirth, "rebirth=false"),
                    ("spBv1.0/embodiq-demo/NDATA/robot-cell-1", command, "impersonate the robot")]
        for topic, payload, reason in attempts:
            gate.publish(topic, payload.SerializeToString(), reason)
        # Layer 1 on its own: a host client that bypasses the gate is still stopped by the broker ACL.
        for topic in ("spBv1.0/embodiq-demo/DCMD/robot-cell-1/robot-1", "spBv1.0/embodiq-demo/NCMD/other-node"):
            sender.publish(topic, command.SerializeToString(), qos=1).wait_for_publish(5)
        time.sleep(0.5)
    finally:
        store.close()
        for client in (robot_side, host_side, sender):
            client.disconnect()
            client.loop_stop()
    assert robot_heard == [] and host_heard == []
    with dashboard(path) as url:
        publications = evidence(url)["outgoing_publications"]
    assert [p["reason"] for p in reversed(publications)] == [reason for _, _, reason in attempts]
    for publication in publications:
        assert (publication["decision"], publication["outcome"], publication["kind"]) == (
            "refused", "not_sent", "not_permitted")
        assert publication["refusal_reason"] and publication["attempted_at"]
    assert "DCMD" in publications[-1]["refusal_reason"]


def test_our_broker_disconnect_is_a_collector_interruption_not_robot_offline(tmp_path):
    """Spec test 5. Embodiq losing the broker is recorded as 'stopped listening', never as a robot death."""
    path = tmp_path / "evidence.sqlite"
    port = free_port()
    address = f"127.0.0.1:{port}"

    def start_broker():
        process = embodiq("broker", "--port", str(port))
        def accepting():
            assert process.poll() is None, process.stderr.read()
            try:
                import socket
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                return True
            except OSError:
                return False
        wait_until(accepting)
        return process

    first = start_broker()
    try:
        with recorder(path, address):
            with dashboard(path) as url, running(embodiq("simulate-robot", "--broker", address, *ROBOT,
                                                         "--period", "0.1")):
                wait_until(lambda: "mqtt_robot_birth" in kinds(evidence(url)))
                # Crash the broker (SIGKILL: a graceful shutdown would deliver the robot's NDEATH Will,
                # which is genuine robot evidence). Embodiq and the robot both lose their connections.
                subprocess.run(["pkill", "-KILL", "-P", str(first.pid), "mosquitto"], check=True)
                first.wait(10)
                wait_until(lambda: "mqtt_host_interrupted" in kinds(evidence(url)))
                with running(start_broker()):
                    data = wait_until(lambda: (lambda d: kinds(d)[0] == "mqtt_host_connected" and d)(evidence(url)),
                                      timeout=10)
    finally:
        if first.poll() is None:
            first.terminate()
    found = list(reversed(kinds(data)))
    assert found == ["mqtt_host_connected", "mqtt_robot_birth", "mqtt_host_interrupted", "mqtt_host_connected"]
    [gap] = data["robot_coverage"]["gaps"]
    assert gap["scope"] == "collector" and gap["cause"] == "collector_interrupted"
    assert "not robot offline" in gap["detail"] and not gap["open"]
    assert gap["edge_node"] is None


def test_evidence_page_shows_robot_gaps_and_outgoing_publications(tmp_path):
    with dashboard(tmp_path / "none.sqlite") as url:
        with urlopen(url + "/evidence") as response:
            page = response.read().decode()
        data = evidence(url)
    assert data["robot_coverage"] == {"diagnostics": [], "gaps": []} and data["outgoing_publications"] == []
    assert 'id="robot-coverage"' in page and 'id="outgoing-publications"' in page
    assert "Robot coverage gaps" in page and "Outgoing publications" in page
    assert "not a robot fault or stop" in page
    assert "data.robot_coverage" in page and "data.outgoing_publications" in page
