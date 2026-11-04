"""Record every Sparkplug B report seen on a broker as robot evidence.

This version only subscribes: it publishes nothing (no STATE, no rebirth
requests), so it is not yet a Sparkplug Primary Host Application.
"""

import signal
import sys
import threading
from uuid import uuid4

import paho.mqtt.client as mqtt

from .robot import parse_broker
from .robot_store import RobotStore
from .sparkplug import DecodeError, decode, parse_topic
from .store import utc_now

SUBSCRIPTION = "spBv1.0/#"


class Recorder:
    def __init__(self, store, source, broker):
        self.store, self.source = store, source
        self.endpoint = "mqtt://" + broker
        self.session_id = uuid4().hex
        # What each edge node / device declared in its births during this session.
        self.node_births = set()
        self.declared = {}

    def birth_status(self, kind, node, device):
        if kind in ("NBIRTH", "DBIRTH") and (kind == "NBIRTH" or node in self.node_births):
            return "birth"
        if kind == "DBIRTH":
            return "before_birth"
        if kind == "NDATA":
            return "after_birth" if node in self.node_births else "before_birth"
        if kind == "DDATA":
            return "after_birth" if (node, device) in self.declared else "before_birth"
        return "not_applicable"

    def record(self, topic, raw, qos, retain):
        received_at = utc_now()
        parts = parse_topic(topic)
        kind = parts["message_type"] if parts else None
        node = (parts["group_id"], parts["edge_node_id"]) if parts else None
        device = parts["device_id"] if parts else None
        report = {"source": self.source, "broker_endpoint": self.endpoint, "topic": topic, "message_type": kind,
                  "group_id": parts and parts["group_id"], "edge_node_id": parts and parts["edge_node_id"],
                  "device_id": device, "host_id": parts.get("host_id") if parts else None,
                  "raw_payload": bytes(raw), "decode_status": "decoded", "decode_detail": None,
                  "birth_status": self.birth_status(kind, node, device) if parts else "not_applicable",
                  "publisher_asserted_time": None, "seq": None, "bd_seq": None,
                  "mqtt_qos": qos, "mqtt_retain": int(retain), "received_at": received_at,
                  "session_id": self.session_id}
        metrics = []
        if parts is None:
            report["decode_status"] = "unrecognized_topic"
            report["decode_detail"] = "Topic does not follow the Sparkplug B namespace; payload kept undecoded."
        elif kind == "STATE":
            report["decode_status"] = "not_decoded"
            report["decode_detail"] = "STATE payloads are JSON host status, not robot reports."
        else:
            try:
                decoded = decode(raw, self.declared.get((node, device), {}))
            except DecodeError as error:
                report["decode_status"] = "undecodable"
                report["decode_detail"] = f"Not a Sparkplug B protobuf payload: {error}"
            else:
                metrics = decoded["metrics"]
                report["publisher_asserted_time"] = decoded["publisher_asserted_time"]
                report["seq"] = decoded["seq"]
                bd_seq = [item["value"] for item in metrics if item["name"] == "bdSeq"]
                report["bd_seq"] = bd_seq[0] if bd_seq and isinstance(bd_seq[0], int) else None
                if kind == "NBIRTH":
                    self.node_births.add(node)
                    self.declared = {key: value for key, value in self.declared.items() if key[0] != node}
                elif kind == "DBIRTH" and report["birth_status"] == "birth":
                    self.declared[(node, device)] = {item["name"]: item["datatype_code"] for item in metrics}
        self.store.report(report, metrics)


def record(path, broker, source, username, password, seconds=None):
    host, port = parse_broker(broker)
    store = RobotStore(path)
    recorder = Recorder(store, source, broker)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"embodiq-recorder-{recorder.session_id[:8]}",
                         protocol=mqtt.MQTTv5)
    client.username_pw_set(username, password)
    failure = []

    def on_connect(client, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            failure.append(f"Broker refused the recorder connection: {reason_code}")
            client.disconnect()
        else:
            client.subscribe(SUBSCRIPTION, qos=1)

    def on_subscribe(_client, _userdata, _mid, reason_codes, _properties):
        if any(code.is_failure for code in reason_codes):
            failure.append(f"Subscription refused: {reason_codes}")
            client.disconnect()
        else:
            print(f"Subscribed to {SUBSCRIPTION} at {recorder.endpoint} as {source}; "
                  "recording every report, publishing nothing.", flush=True)

    def on_message(_client, _userdata, message):
        recorder.record(message.topic, message.payload, message.qos, message.retain)

    client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message
    signal.signal(signal.SIGTERM, lambda *_: client.disconnect())
    timer = threading.Timer(seconds, client.disconnect) if seconds else None
    try:
        client.connect(host, port, keepalive=5, clean_start=True)
        if timer:
            timer.start()
        client.loop_forever()
    finally:
        if timer:
            timer.cancel()
        store.close()
    if failure:
        raise ConnectionError(failure[0])
