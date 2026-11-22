"""Record every Sparkplug B report seen on a broker as robot evidence, and robot coverage.

The recorder tracks each edge node's births, deaths and sequence numbers. Robot
deaths, sequence holes that outlast the reorder timeout and data without a valid
birth become robot-only Collection gaps. Losing our own broker connection is a
collector interruption: reports missed meanwhile are never blamed on the robot,
because sequence tracking restarts from the robot's next report. A previous
session that ended without a recorded stop (a crash) becomes a collector gap
from its last recorded activity. The recorder may publish only through the
publish gate (ADR 0004): with `rebirth` in the allowlist it sends one Node
Control/Rebirth request per gap (and one after it resumes listening), and
recovery is recorded only when a new valid birth arrives. With `state` in the
allowlist it is the robot's Sparkplug Primary Host: it registers a retained STATE
offline Will, publishes retained STATE online once subscribed, and publishes
STATE offline before a clean stop.
"""

import signal
import threading
from uuid import uuid4

import paho.mqtt.client as mqtt
from paho.mqtt.subscribeoptions import SubscribeOptions

from . import robot_store as kinds
from .publish_gate import PublishGate
from .robot import parse_broker
from .robot_store import RobotStore
from .sparkplug import DecodeError, decode, now_ms, parse_topic
from .store import MQTT_SCHEME, utc_now

SUBSCRIPTION = "spBv1.0/#"
HOST_ID = "embodiq-host"
# Sparkplug 3.0 §5.9: how long the host waits for missing, reordered messages before it treats a sequence
# hole as a gap and requests one rebirth. Sparkplug leaves the value to the host; short so tests and the
# demo recover quickly.
REORDER_TIMEOUT = 2.0
SEQUENCED = ("NBIRTH", "NDATA", "DBIRTH", "DDATA", "DDEATH")


class Node:
    """What the recorder knows about one edge node during this session."""

    def __init__(self):
        self.born = False
        self.bd_seq = None
        self.expected_seq = None   # None: accept the next seq as the baseline (after a birth or our reconnect)
        self.missing = set()       # seq numbers of a hole still inside the reorder timeout
        self.hole = None           # facts about that hole, recorded only if it persists
        self.gap = None            # cause of the open robot gap, if any
        self.rebirth_sent = None   # outgoing publication id awaiting a new birth
        self.rebirth_tried = False  # one attempt per gap, allowed or refused
        self.timer = None

    def cancel_timer(self):
        if self.timer:
            self.timer.cancel()
            self.timer = None

    def forget_hole(self):
        self.cancel_timer()
        self.missing, self.hole = set(), None


class Recorder:
    def __init__(self, store, source, broker, allow=(), reorder_timeout=REORDER_TIMEOUT, host_id=HOST_ID):
        self.store, self.source, self.host_id = store, source, host_id
        self.endpoint = MQTT_SCHEME + broker
        self.session_id = uuid4().hex
        self.reorder_timeout = reorder_timeout
        self.lock = threading.RLock()
        self.gate = None
        self.allow = allow
        self.nodes = {}
        # What each device declared in its births during this session.
        self.declared = {}

    def attach(self, client):
        self.gate = PublishGate(client, self.store, self.source, self.endpoint, self.session_id, self.allow,
                                self.host_id)

    def diagnostic(self, kind, message, **facts):
        self.store.diagnostic(self.source, self.endpoint, kind, message, self.session_id, **facts)

    def node(self, key):
        return self.nodes.setdefault(key, Node())

    def birth_status(self, kind, node, device):
        born = node in self.nodes and self.nodes[node].born
        if kind == "NBIRTH" or (kind == "DBIRTH" and born):
            return "birth"
        if kind == "DBIRTH":
            return "before_birth"
        if kind == "NDATA":
            return "after_birth" if born else "before_birth"
        if kind == "DDATA":
            return "after_birth" if born and (node, device) in self.declared else "before_birth"
        return "not_applicable"

    def record(self, topic, raw, qos, retain):
        with self.lock:
            self._record(topic, raw, qos, retain)

    def _record(self, topic, raw, qos, retain):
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
                    self.declared = {key: value for key, value in self.declared.items() if key[0] != node}
                elif kind == "DBIRTH" and report["birth_status"] == "birth":
                    self.declared[(node, device)] = {item["name"]: item["datatype_code"] for item in metrics}
        report_id = self.store.report(report, metrics)
        if parts and kind not in ("STATE", "NCMD", "DCMD"):
            self.track(kind, node, device, report, report_id)

    def track(self, kind, key, device, report, report_id):
        """Coverage bookkeeping for one robot report (reports are stored first, whatever happens here)."""
        node = self.node(key)
        name = "/".join(key)
        decoded = report["decode_status"] == "decoded"
        if kind == "NBIRTH" and decoded:
            node.forget_hole()
            node.born, node.bd_seq = True, report["bd_seq"]
            node.expected_seq = ((report["seq"] or 0) + 1) % 256
            self.diagnostic(kinds.ROBOT_BIRTH, "Robot announced its metrics (NBIRTH).", edge_node=name,
                            report_id=report_id, bd_seq=report["bd_seq"])
            if node.rebirth_sent is not None:
                self.store.confirm(node.rebirth_sent, report_id)
            if node.gap:
                self.diagnostic(kinds.OBSERVED_RECOVERY, "A new valid birth arrived; robot coverage resumed. "
                                "Reports during the gap remain missing.", edge_node=name, report_id=report_id,
                                gap_cause=node.gap, rebirth_publication_id=node.rebirth_sent)
            node.gap, node.rebirth_sent, node.rebirth_tried = None, None, False
            return
        if kind == "NDEATH":
            if not node.born or (decoded and node.bd_seq is not None and report["bd_seq"] != node.bd_seq):
                return  # A death for a birth we did not see, or an old session's Will: nothing to close.
            node.forget_hole()
            node.born, node.expected_seq = False, None
            self.diagnostic(kinds.ROBOT_DEATH, "Robot reports became unavailable (NDEATH). This is not a "
                            "robot fault or stop.", edge_node=name, report_id=report_id, bd_seq=report["bd_seq"])
            self.mark_stale(key, None)
            self.open_gap(node, "robot_death")
            for declared in [item for item in self.declared if item[0] == key]:
                self.declared.pop(declared)
            return
        if report["birth_status"] == "before_birth":
            if not node.gap:
                self.diagnostic(kinds.DATA_WITHOUT_BIRTH, f"{kind} arrived without a valid birth; its metrics "
                                "cannot be interpreted.", edge_node=name, report_id=report_id)
                self.open_gap(node, "no_valid_birth")
            self.request_rebirth(key, f"{kind} arrived without a valid birth")
            return
        seq = report["seq"]
        if kind in SEQUENCED and seq is not None:
            self.sequence(key, node, seq, report)
        if kind == "DDEATH":
            self.diagnostic(kinds.ROBOT_DEATH, "Robot device reports became unavailable (DDEATH). This is not "
                            "a robot fault or stop.", edge_node=name, device=device, report_id=report_id)
            self.mark_stale(key, device)
            self.declared.pop((key, device), None)
            self.open_gap(node, "robot_death")

    def sequence(self, key, node, seq, report):
        """Sparkplug §5.9: a hole waits for the reorder timeout; only a hole that persists is a gap."""
        if seq in node.missing:
            # A late, reordered message filled (part of) the hole: nothing was lost for it.
            node.missing.discard(seq)
            if not node.missing:
                node.forget_hole()
            return
        if node.expected_seq is not None and seq != node.expected_seq:
            if not node.missing:
                node.hole = {"expected_seq": node.expected_seq, "received_seq": seq,
                             "noticed_at": report["received_at"]}
            node.missing.update((node.expected_seq + step) % 256 for step in range((seq - node.expected_seq) % 256))
            if not node.timer:
                node.timer = threading.Timer(self.reorder_timeout, self.reorder_expired, (key,))
                node.timer.daemon = True
                node.timer.start()
        node.expected_seq = (seq + 1) % 256

    def mark_stale(self, key, device):
        names = sorted({metric for (node, dev), declared in self.declared.items()
                        if node == key and (device is None or dev == device) for metric in declared})
        self.diagnostic(kinds.STALE_MARKED, "Last reported robot values are stale as of the collector's time.",
                        edge_node="/".join(key), device=device, metrics=names)

    @staticmethod
    def open_gap(node, cause):
        if not node.gap:
            node.gap = cause

    def reorder_expired(self, key):
        with self.lock:
            node = self.node(key)
            node.timer = None
            if not node.missing:
                return
            hole, missing = node.hole, sorted(node.missing)
            node.forget_hole()
            self.diagnostic(kinds.SEQUENCE_GAP, f"Expected seq {hole['expected_seq']}, received "
                            f"{hole['received_seq']}; seq {missing} still missing after the "
                            f"{self.reorder_timeout:g}s reorder timeout: robot reports were missed.",
                            edge_node="/".join(key), missing_seqs=missing, **hole)
            self.open_gap(node, "sequence_gap")
            self.request_rebirth(key, f"Sequence gap persisted past the {self.reorder_timeout:g}s reorder timeout")

    def request_rebirth(self, key, reason):
        node = self.node(key)
        if node.rebirth_tried or self.gate is None:
            return
        node.rebirth_tried = True
        node.cancel_timer()
        record = self.gate.request_rebirth(key[0], key[1], reason)
        if record["decision"] == "allowed":
            node.rebirth_sent = record["id"] if record["outcome"] == "unconfirmed" else None
            self.diagnostic(kinds.REBIRTH_REQUESTED, "One Node Control/Rebirth request sent; unconfirmed until a "
                            "new birth arrives.", edge_node="/".join(key), publication_id=record["id"], reason=reason)
        else:
            self.diagnostic(kinds.REBIRTH_REFUSED, "Rebirth was needed but the publish gate refused it.",
                            edge_node="/".join(key), publication_id=record["id"], reason=record["refusal_reason"])

    def connected(self, resumed):
        with self.lock:
            if not resumed:
                unrecorded = self.store.unrecorded_stop(self.source, self.endpoint)
                if unrecorded:
                    self.diagnostic(kinds.HOST_STOP_UNRECORDED, "Embodiq's previous session ended without a "
                                    "recorded stop; coverage is unknown since its last recorded activity.",
                                    **unrecorded)
            self.diagnostic(kinds.HOST_CONNECTED, "Embodiq resumed listening to the broker." if resumed else
                            "Embodiq started listening to the broker.", subscription=SUBSCRIPTION)
            if resumed:
                self.resync()

    def resync(self):
        """After our own interruption: what we missed is the collector gap, not a robot sequence gap."""
        for key, node in self.nodes.items():
            node.forget_hole()
            node.expected_seq = None
            if node.born and not node.gap and "rebirth" in self.gate.allowed:
                node.rebirth_tried = False
                self.request_rebirth(key, "Embodiq resumed listening after its own broker interruption; "
                                     "re-establishing robot state")

    def interrupted(self, reason):
        with self.lock:
            for node in self.nodes.values():
                node.forget_hole()
            self.diagnostic(kinds.HOST_INTERRUPTED, "Embodiq lost its broker connection and stopped listening. "
                            "This is a collector interruption (Embodiq not listening), not a robot state.", reason=reason)

    def stopped(self):
        with self.lock:
            for node in self.nodes.values():
                node.cancel_timer()
            self.diagnostic(kinds.HOST_STOPPED, "Embodiq stopped listening (collector stopped on purpose).")


def record(path, broker, source, username, password, seconds=None, allow=(), reorder_timeout=REORDER_TIMEOUT,
           host_id=HOST_ID):
    host, port = parse_broker(broker)
    store = RobotStore(path)
    recorder = Recorder(store, source, broker, allow, reorder_timeout, host_id)
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"embodiq-recorder-{recorder.session_id[:8]}",
                         protocol=mqtt.MQTTv5)
    client.username_pw_set(username, password)
    client.reconnect_delay_set(1, 2)
    recorder.attach(client)
    failure = []
    session = {"subscribed": 0, "stopping": False, "stop_recorded": False}
    # Primary Host only when STATE publishing is explicitly allowed (ADR 0004: default publishes nothing).
    primary = "state" in recorder.gate.allowed
    # One STATE timestamp per connection: the Will and the birth must carry the same one (§5.3).
    state_timestamp = now_ms()
    if primary:
        recorder.gate.state(False, state_timestamp, "STATE offline Will: the broker announces Embodiq offline "
                            "if it vanishes without a clean stop", will=True)

    def stop():
        if session["stopping"]:
            return
        session["stopping"] = True
        if session["subscribed"]:
            recorder.stopped()
            session["stop_recorded"] = True
        if primary and client.is_connected():
            recorder.gate.state(False, now_ms(), "Clean stop: Embodiq is no longer the robot's Primary Host")
        client.disconnect()

    def on_connect(client, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            failure.append(f"Broker refused the recorder connection: {reason_code}")
            stop()
        else:
            # No Local: never receive (and record as robot evidence) our own publications.
            client.subscribe(SUBSCRIPTION, options=SubscribeOptions(qos=1, noLocal=True))

    def on_subscribe(_client, _userdata, _mid, reason_codes, _properties):
        if any(code.is_failure for code in reason_codes):
            failure.append(f"Subscription refused: {reason_codes}")
            stop()
            return
        recorder.connected(resumed=session["subscribed"] > 0)
        if primary:
            # Subscribed first, then the retained STATE birth (tck-id-message-flow-phid-sparkplug-subscription).
            recorder.gate.state(True, state_timestamp, "STATE online: Embodiq is listening as Primary Host")
        if not session["subscribed"]:
            allowed = ", ".join(sorted(recorder.gate.allowed)) or "nothing (empty allowlist)"
            role = f"Primary Host {host_id}" if primary else "not a Primary Host"
            print(f"Subscribed to {SUBSCRIPTION} at {recorder.endpoint} as {source}; "
                  f"recording every report; may publish: {allowed}; {role}.", flush=True)
        session["subscribed"] += 1

    def on_disconnect(_client, _userdata, _flags, reason_code, _properties):
        if not session["stopping"] and session["subscribed"]:
            recorder.interrupted(str(reason_code))

    def on_message(_client, _userdata, message):
        recorder.record(message.topic, message.payload, message.qos, message.retain)

    client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message
    client.on_disconnect = on_disconnect
    signal.signal(signal.SIGTERM, lambda *_: stop())
    timer = threading.Timer(seconds, stop) if seconds else None
    try:
        client.connect(host, port, keepalive=5, clean_start=True)
        if timer:
            timer.start()
        client.loop_forever()
    finally:
        if timer:
            timer.cancel()
        if session["subscribed"] and not session["stop_recorded"]:
            recorder.stopped()
        store.close()
    if failure:
        raise ConnectionError(failure[0])
