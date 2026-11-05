"""Embodiq as the robot's Sparkplug Primary Host (STATE) and late historical data, via a real broker and public HTTP."""

import json
import signal
import time
from urllib.request import urlopen

from embodiq.mqtt_recorder import HOST_ID
from embodiq.robot_store import HOST_CONNECTED, HOST_STOPPED
from test_dashboard import dashboard
from test_robot_coverage import kinds, mqtt_client, recorder
from test_robot_reports import ROBOT, broker, embodiq, evidence, running, wait_until  # noqa: F401  (broker fixture)

STATE_TOPIC = "spBv1.0/STATE/" + HOST_ID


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
    assert HOST_STOPPED in kinds(data)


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
    watcher, heard = state_messages(broker, HOST_ID, "spBv1.0/#")
    try:
        with running(embodiq("simulate-robot", "--broker", broker, *ROBOT, "--primary-host", HOST_ID,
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


def parse(iso):
    from datetime import datetime
    return datetime.fromisoformat(iso)


def test_held_reports_arrive_late_as_historical_and_never_close_the_live_gap(tmp_path, broker):
    """Spec test 9. While Embodiq is stopped the robot holds its reports; after Embodiq restarts they arrive
    as historical (is_historical) reports, shown only as late data at their claimed time, and the recorded gap
    for that period stays. (The TCK host profile has no store-and-forward assertion; see CONNECTIVITY-023.)"""
    path = tmp_path / "evidence.sqlite"
    host = ("--allow-publish", "state", "--allow-publish", "rebirth")
    with running(embodiq("simulate-robot", "--broker", broker, *ROBOT, "--primary-host", HOST_ID,
                         "--period", "0.1")), dashboard(path) as url:
        with recorder(path, broker, *host):
            wait_until(lambda: any(r["message_type"] == "DDATA" for r in evidence(url)["robot_reports"]))
        time.sleep(1.0)  # Embodiq is not listening; the robot holds about ten reports
        with recorder(path, broker, *host):
            data = wait_until(lambda: (lambda d: len(d["late_reports"]) >= 5 and d)(evidence(url)))
            with urlopen(url + "/api/timeline") as response:
                timeline = json.load(response)
            with urlopen(url + "/evidence") as response:
                page = response.read().decode()
    [gap] = [g for g in data["robot_coverage"]["gaps"] if g["scope"] == "collector"]
    assert gap["cause"] == "collector_stopped" and not gap["open"] and gap["closed_by"] == HOST_CONNECTED
    late = data["late_reports"]
    claimed = [parse(r["claimed_time"]) for r in late]
    assert claimed == sorted(claimed)  # placed at their publisher-asserted time
    for report in late:
        assert report["message_type"] == "DDATA" and report["label"] == "arrived late"
        assert report["time_label"] == "time not verified"
        assert all(m["is_historical"] for m in report["metrics"])
        assert {m["name"] for m in report["metrics"]} == {"Mode", "FaultCode", "PickCount"}
        assert parse(gap["start"]) <= parse(report["claimed_time"]) <= parse(gap["end"])
        assert parse(report["claimed_time"]) < parse(report["received_at"])
        assert report["during_recorded_gap"] is True
    # Late data is not live: it is not in the receive-ordered timeline, and the gap above was not closed by it.
    assert not {r["id"] for r in late} & {e["id"] for e in timeline["entries"] if e["source_kind"] == "sparkplug"}
    assert 'id="late-strip"' in page and "Arrived late" in page and "time not verified" in page


def test_a_recorder_that_died_without_recording_a_stop_leaves_a_gap_from_its_last_activity(tmp_path, broker):
    """An unclean stop (SIGKILL: no stop recorded) is found at the next start. Coverage is unknown from the
    dead session's last recorded activity until that start; the robot's held reports from that period arrive
    late, show during the recorded gap, and never fill it."""
    path = tmp_path / "evidence.sqlite"
    host = ("--allow-publish", "state", "--allow-publish", "rebirth")
    with running(embodiq("simulate-robot", "--broker", broker, *ROBOT, "--primary-host", HOST_ID,
                         "--period", "0.1")), dashboard(path) as url:
        with recorder(path, broker, *host) as process:
            wait_until(lambda: any(r["message_type"] == "DDATA" for r in evidence(url)["robot_reports"]))
            process.send_signal(signal.SIGKILL)
            process.wait(5)
        first = evidence(url)
        time.sleep(1.0)  # nobody is listening; the robot holds its reports (the broker sent our STATE offline Will)
        with recorder(path, broker, *host):
            data = wait_until(lambda: (lambda d: len(d["late_reports"]) >= 5 and d)(evidence(url)))
    last_activity = max([r["received_at"] for r in first["robot_reports"]] +
                        [row["recorded_at"] for row in first["robot_coverage"]["diagnostics"]], key=parse)
    [gap] = [g for g in data["robot_coverage"]["gaps"] if g["scope"] == "collector"]
    assert gap["cause"] == "collector_stop_unrecorded"
    assert "coverage unknown since last activity" in gap["label"]
    assert gap["start"] == last_activity
    started = [row for row in data["robot_coverage"]["diagnostics"] if row["kind"] == HOST_CONNECTED][0]
    assert (gap["end"], gap["closed_by"], gap["open"]) == (started["recorded_at"], HOST_CONNECTED, False)
    assert all(r["during_recorded_gap"] for r in data["late_reports"])
