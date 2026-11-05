"""Robot coverage gaps, safe rebirth recovery and the publish gate, through a real broker and the public API."""

import json
import socket
import subprocess
import threading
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


def send_sequence(broker_address, seqs):
    """A hand-written robot session through the real broker: NBIRTH (seq 0), DBIRTH (seq 1), then DDATA by seq."""
    from embodiq.sparkplug import DataType, Payload, metric
    birth = Payload(timestamp=1, seq=0)
    metric(birth, "bdSeq", DataType.Int64, 0, 1)
    device = Payload(timestamp=1, seq=1)
    metric(device, "PickCount", DataType.UInt64, 0, 1)
    publish_as_robot(broker_address, "spBv1.0/embodiq-demo/NBIRTH/robot-cell-1", birth.SerializeToString())
    publish_as_robot(broker_address, "spBv1.0/embodiq-demo/DBIRTH/robot-cell-1/robot-1", device.SerializeToString())
    for seq in seqs:
        data = Payload(timestamp=1, seq=seq)
        metric(data, "PickCount", DataType.UInt64, seq, 1)
        publish_as_robot(broker_address, "spBv1.0/embodiq-demo/DDATA/robot-cell-1/robot-1", data.SerializeToString())


def test_tck_id_operational_behavior_host_reordering_success_a_reordered_message_inside_the_timeout_is_no_gap(
        tmp_path, broker):
    """Sparkplug §5.9: seq 3 arrives before seq 2, and seq 2 follows within the reorder timeout. Nothing was
    lost, so there is no Collection gap and no rebirth request."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker, "--allow-publish", "rebirth"), dashboard(path) as url:
        send_sequence(broker, [3, 2, 4])
        wait_until(lambda: len(evidence(url)["robot_reports"]) == 5)
        time.sleep(1.2)  # well past the 0.5 s reorder timeout
        data = evidence(url)
    assert kinds(data) == ["mqtt_robot_birth", "mqtt_host_connected"]
    assert data["robot_coverage"]["gaps"] == [] and data["outgoing_publications"] == []


def test_tck_id_operational_behavior_host_reordering_rebirth_only_a_hole_that_persists_is_a_gap(tmp_path, broker):
    """Sparkplug §5.9: seq 2 never arrives. Only after the reorder timeout is the Collection gap recorded
    (starting when the hole was first noticed) and one rebirth requested."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker, "--allow-publish", "rebirth"), dashboard(path) as url:
        send_sequence(broker, [3, 4])
        reports = wait_until(lambda: len(evidence(url)["robot_reports"]) == 4 and evidence(url)["robot_reports"])
        assert "mqtt_sequence_gap" not in kinds(evidence(url))  # still waiting inside the reorder timeout
        data = wait_until(lambda: (lambda d: d["outgoing_publications"] and d)(evidence(url)))
        time.sleep(0.6)
        data = evidence(url)
    [gap_event] = [row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == "mqtt_sequence_gap"]
    assert gap_event["facts"]["missing_seqs"] == [2]
    [gap] = data["robot_coverage"]["gaps"]
    noticed = next(r for r in reports if r["seq"] == 3)
    assert gap["cause"] == "sequence_gap" and gap["start"] == noticed["received_at"] < gap_event["recorded_at"]
    [publication] = data["outgoing_publications"]
    assert publication["kind"] == "rebirth" and publication["reason"].startswith("Sequence gap persisted")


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


class Link:
    """A real TCP link between Embodiq's recorder and the broker that the test can cut (our outage only)."""

    def __init__(self, target):
        self.target = ("127.0.0.1", int(target.split(":")[1]))
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.address = f"127.0.0.1:{self.listener.getsockname()[1]}"
        self.up, self.sockets = True, []
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            if not self.up:
                client.close()
                continue
            upstream = socket.create_connection(self.target)
            self.sockets += [client, upstream]
            for source, sink in ((client, upstream), (upstream, client)):
                threading.Thread(target=self.pipe, args=(source, sink), daemon=True).start()

    @staticmethod
    def pipe(source, sink):
        try:
            while data := source.recv(65536):
                sink.sendall(data)
        except OSError:
            pass
        finally:
            for end in (source, sink):
                end.close()

    def cut(self):
        self.up = False
        for end in self.sockets:
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.sockets = []

    def close(self):
        self.cut()
        self.listener.close()


def test_reports_missed_during_our_own_interruption_are_not_attributed_to_the_robot(tmp_path, broker):
    """Spec test 5 (user story 16). Only Embodiq's link to the broker drops; the robot stays connected and keeps
    reporting, so Embodiq misses some of its sequence numbers. That loss is the collector interruption, not a
    robot sequence gap: tracking restarts from the robot's next report, and (rebirth allowed) one rebirth
    re-establishes its state without opening a robot gap."""
    path = tmp_path / "evidence.sqlite"
    link = Link(broker)
    try:
        with recorder(path, link.address, "--allow-publish", "rebirth"), dashboard(path) as url, \
                running(embodiq("simulate-robot", "--broker", broker, *ROBOT, "--period", "0.1")):
            wait_until(lambda: any(r["message_type"] == "DDATA" for r in evidence(url)["robot_reports"]))
            link.cut()
            wait_until(lambda: "mqtt_host_interrupted" in kinds(evidence(url)))
            time.sleep(0.6)  # the robot keeps reporting; Embodiq is not listening
            link.up = True

            def after_reconnect(data):
                resumed = [row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == "mqtt_host_connected"]
                later = [r for r in data["robot_reports"] if r["message_type"] == "DDATA"
                         and len(resumed) == 2 and r["received_at"] > resumed[0]["recorded_at"]]
                return len(later) >= 5 and data
            data = wait_until(lambda: after_reconnect(evidence(url)), timeout=15)
    finally:
        link.close()
    found = kinds(data)
    assert not {"mqtt_sequence_gap", "mqtt_data_without_birth", "mqtt_robot_death"} & set(found)
    [gap] = data["robot_coverage"]["gaps"]
    assert (gap["scope"], gap["cause"], gap["open"]) == ("collector", "collector_interrupted", False)
    [rebirth] = [p for p in data["outgoing_publications"] if p["kind"] == "rebirth"]
    assert "Embodiq resumed listening" in rebirth["reason"]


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
