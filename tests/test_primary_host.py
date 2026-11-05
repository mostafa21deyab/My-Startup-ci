"""Embodiq as the robot's Sparkplug Primary Host (STATE) and late historical data, via a real broker and public HTTP."""

import json
import signal
import time
from urllib.request import urlopen

from test_dashboard import dashboard
from test_robot_coverage import kinds, mqtt_client, recorder
from test_robot_reports import ROBOT, broker, embodiq, evidence, running, wait_until  # noqa: F401  (broker fixture)

STATE_TOPIC = "spBv1.0/STATE/embodiq-host"


def state_messages(broker_address, user="robot-sim", topic=STATE_TOPIC):
    """Subscribe as another client and collect (topic, payload, retain, qos) for every message delivered."""
    client, received, done = mqtt_client(broker_address, user), [], []
    client.on_message = lambda _c, _u, m: received.append((m.topic, m.payload, bool(m.retain), m.qos))
    client.on_subscribe = lambda *_: done.append(True)
    client.subscribe(topic, qos=1)
    wait_until(lambda: done)
    return client, received


def retained_state(broker_address):
    client, received = state_messages(broker_address)
    try:
        wait_until(lambda: received)
        time.sleep(0.2)
    finally:
        client.disconnect()
        client.loop_stop()
    [(topic, payload, retain, qos)] = received
    return json.loads(payload), retain, qos


def state_publications(url):
    return [p for p in reversed(evidence(url)["outgoing_publications"]) if p["kind"] == "state"]


def test_tck_id_operational_behavior_host_application_connect_birth_and_termination(tmp_path, broker):
    """Spec test 8. tck-id-operational-behavior-host-application-connect-birth(-topic/-payload/-qos/-retained),
    tck-id-message-flow-phid-sparkplug-state-publish-payload-timestamp and
    tck-id-operational-behavior-host-application-termination / -death-payload / -death-qos / -death-retained."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker, "--allow-publish", "state"):
        birth, retain, qos = retained_state(broker)
        assert set(birth) == {"online", "timestamp"} and birth["online"] is True
        assert isinstance(birth["timestamp"], int) and retain and qos == 1
    death, retain, qos = retained_state(broker)  # the recorder stopped on purpose (SIGTERM)
    assert death["online"] is False and retain and qos == 1
    assert death["timestamp"] >= birth["timestamp"]
    with dashboard(path) as url:
        publications = state_publications(url)
        data = evidence(url)
    # Will registration, birth and death all went through the publish gate and were recorded.
    assert [(p["topic"], p["decision"]) for p in publications] == [(STATE_TOPIC, "allowed")] * 3
    assert [p["outcome"] for p in publications] == ["registered_as_will", "sent", "sent"]
    assert [json.loads(bytes.fromhex(p["payload_hex"]))["online"] for p in publications] == [False, True, False]
    assert json.loads(bytes.fromhex(publications[0]["payload_hex"]))["timestamp"] == birth["timestamp"]
    assert "mqtt_host_stopped" in kinds(data)


def test_tck_id_operational_behavior_host_application_connect_will_on_unclean_disconnect(tmp_path, broker):
    """Spec test 8. tck-id-operational-behavior-host-application-connect-will(-topic/-payload/-qos/-retained):
    when Embodiq vanishes without a DISCONNECT, the broker publishes the registered STATE offline Will."""
    path = tmp_path / "evidence.sqlite"
    with recorder(path, broker, "--allow-publish", "state") as process:
        birth, _, _ = retained_state(broker)
        process.send_signal(signal.SIGKILL)
        process.wait(5)
    will, retain, qos = retained_state(broker)
    assert will == {"online": False, "timestamp": birth["timestamp"]} and retain and qos == 1


def test_tck_id_message_flow_edge_node_birth_publish_phid_wait(tmp_path, broker):
    """Spec test 8. tck-id-message-flow-edge-node-birth-publish-phid-wait and
    tck-id-operational-behavior-edge-node-birth-sequence-wait: a robot configured with Embodiq as Primary Host
    sends no births until Embodiq's STATE says online."""
    path = tmp_path / "evidence.sqlite"
    watcher, heard = state_messages(broker, "embodiq-host", "spBv1.0/#")
    try:
        with running(embodiq("simulate-robot", "--broker", broker, *ROBOT, "--primary-host", "embodiq-host",
                             "--period", "0.1")):
            time.sleep(1.0)
            assert [topic for topic, *_ in heard] == []  # no births while no Primary Host is online
            with recorder(path, broker, "--allow-publish", "state"):
                wait_until(lambda: any("/DDATA/" in topic for topic, *_ in heard))
    finally:
        watcher.disconnect()
        watcher.loop_stop()
    topics = [topic for topic, *_ in heard]
    assert topics[0] == STATE_TOPIC
    assert topics.index("spBv1.0/embodiq-demo/NBIRTH/robot-cell-1") > 0
