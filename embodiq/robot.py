"""A fictional pick-and-place robot reporting as a Sparkplug B 3.0 Edge Node.

Experimental input only: its scripted values are not real machine evidence.
It answers a Node Control/Rebirth command with new births and ignores every
other command. Configured with a Primary Host, it sends no births until that
host's STATE says online, holds its reports in memory while the host is offline,
and sends them after its next births as historical (is_historical) metrics at
their original capture time.
"""

import json
import signal
import sys
import threading
import time

import paho.mqtt.client as mqtt

from .sparkplug import NAMESPACE, DataType, DecodeError, Payload, metric, now_ms

GROUP, EDGE_NODE, DEVICE = "embodiq-demo", "robot-cell-1", "robot-1"
# dropout: the network connection drops abruptly mid-run (the broker sends the
# NDEATH Will), then the robot reconnects with the next bdSeq and births again.
# skip_seq: one data report's seq number is skipped, as if a message were lost.
SCENARIOS = ("normal", "dropout", "skip_seq")
INCIDENT_TICK = 2
METRICS = {"Mode": DataType.String, "FaultCode": DataType.UInt16, "PickCount": DataType.UInt64}


def sample(tick):
    """Scripted, deliberately unrelated to real robot physics."""
    return {"Mode": "picking" if tick else "idle", "FaultCode": 0, "PickCount": tick}


def parse_broker(address):
    host, _, port = address.rpartition(":")
    if host != "127.0.0.1" or not port.isdecimal() or not 0 < int(port) < 65536:
        raise ValueError("This simulation-only experiment requires a 127.0.0.1:PORT broker")
    return host, int(port)


class EdgeNode:
    def __init__(self, broker, username, password, group=GROUP, edge_node=EDGE_NODE, device=DEVICE, bd_seq=0,
                 primary_host=None, state_timestamp=None):
        self.args = (broker, username, password, group, edge_node, device)
        self.primary_host = primary_host
        # The newest STATE timestamp seen from the Primary Host; older STATE messages are ignored.
        self.state_timestamp = state_timestamp
        self.host_online = False
        self.born = False
        self.host, self.port = parse_broker(broker)
        self.group, self.edge_node, self.device = group, edge_node, device
        self.bd_seq = bd_seq % 256
        self.seq = 0
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{group}-{edge_node}",
                                  protocol=mqtt.MQTTv5)
        self.client.username_pw_set(username, password)
        # Sparkplug §5.4: NDEATH is the Will, QoS 1, not retained, carrying only bdSeq.
        self.client.will_set(self.topic("NDEATH"), self.death(), qos=1, retain=False)
        self.rebirth_requested = threading.Event()
        self.client.on_message = self.on_command

    def on_command(self, _client, _userdata, message):
        """Only Node Control/Rebirth=true is acted on; every other command is ignored."""
        if message.topic == self.state_topic():
            self.on_state(message.payload)
            return
        payload = Payload()
        try:
            payload.ParseFromString(message.payload)
        except DecodeError:
            return
        if any(item.name == "Node Control/Rebirth" and item.boolean_value for item in payload.metrics):
            self.rebirth_requested.set()

    def state_topic(self):
        return f"{NAMESPACE}/STATE/{self.primary_host}" if self.primary_host else None

    def on_state(self, raw):
        """Sparkplug §5.3/§5.4: follow the Primary Host's STATE unless its timestamp is older than the last one."""
        try:
            body = json.loads(raw)
            online, timestamp = body["online"], body["timestamp"]
        except (ValueError, TypeError, KeyError):
            return
        if type(online) is not bool or type(timestamp) is not int:
            return
        if self.state_timestamp is None or timestamp >= self.state_timestamp:
            self.state_timestamp, self.host_online = timestamp, online

    def restart(self):
        """Primary Host went offline: NDEATH, disconnect, reconnect with the next bdSeq and wait for STATE online."""
        self.stop()
        node = EdgeNode(*self.args, bd_seq=self.bd_seq + 1, primary_host=self.primary_host,
                        state_timestamp=self.state_timestamp)
        node.connect()
        return node

    def topic(self, kind, device=None):
        return "/".join([NAMESPACE, self.group, kind, self.edge_node] + ([device] if device else []))

    def death(self):
        payload = Payload(timestamp=now_ms())
        metric(payload, "bdSeq", DataType.Int64, self.bd_seq, payload.timestamp)
        return payload.SerializeToString()

    def payload(self):
        payload = Payload(timestamp=now_ms(), seq=self.seq)
        self.seq = (self.seq + 1) % 256
        return payload

    def publish(self, topic, payload, qos=0):
        info = self.client.publish(topic, payload.SerializeToString() if isinstance(payload, Payload) else payload,
                                   qos=qos, retain=False)
        info.wait_for_publish(5)

    def connect(self):
        # MQTT 5 Clean Start=1 with Session Expiry 0 (paho's default when absent), per Sparkplug §2.5.
        result = self.client.connect(self.host, self.port, keepalive=5, clean_start=True)
        if result != mqtt.MQTT_ERR_SUCCESS:
            raise ConnectionError(mqtt.error_string(result))
        self.client.loop_start()
        deadline = time.monotonic() + 5
        while not self.client.is_connected():
            if time.monotonic() > deadline:
                raise ConnectionError("Broker did not accept the robot connection (check credentials)")
            time.sleep(0.02)
        self.client.subscribe(self.topic("NCMD"), qos=1)
        if self.primary_host:
            self.client.subscribe(self.state_topic(), qos=1)

    def drop(self):
        """Lose the network abruptly: no DISCONNECT, so the broker publishes the NDEATH Will."""
        self.client.loop_stop()
        self.client.socket().close()

    def birth(self, values):
        self.seq = 0
        node = self.payload()
        metric(node, "bdSeq", DataType.Int64, self.bd_seq, node.timestamp)
        metric(node, "Node Control/Rebirth", DataType.Boolean, False, node.timestamp)
        self.publish(self.topic("NBIRTH"), node)
        self.publish(self.topic("DBIRTH", self.device), self.metrics(values))
        self.born = True

    def metrics(self, values, captured=None):
        payload = self.payload()
        for name, value in values.items():
            item = metric(payload, name, METRICS[name], value, captured or payload.timestamp)
            # Store-and-forward: a held value, not a current one, stamped with its capture time.
            item.is_historical = captured is not None
        return payload

    def data(self, values, captured=None):
        self.publish(self.topic("DDATA", self.device), self.metrics(values, captured))

    def stop(self):
        # Intentional disconnect: publish NDEATH first, then a normal DISCONNECT (no Will).
        if self.client.is_connected():
            self.publish(self.topic("NDEATH"), self.death(), qos=1)
            self.client.disconnect()
        self.client.loop_stop()


def simulate(broker, username, password, scenario="normal", period=1.0, ticks=None,
             group=GROUP, edge_node=EDGE_NODE, device=DEVICE, primary_host=None):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if scenario not in SCENARIOS:
        raise ValueError("Unknown robot scenario")
    node = EdgeNode(broker, username, password, group, edge_node, device, primary_host=primary_host)
    node.connect()
    held = []  # (values, capture time ms) produced while the Primary Host was offline; in memory only
    try:
        waits = f"; waits for Primary Host {primary_host}" if primary_host else ""
        print(f"Simulated robot ({scenario}; experimental input, not machine evidence) "
              f"reporting as {group}/{edge_node}/{device} via mqtt://{broker}{waits}", flush=True)
        if not primary_host:
            node.birth(sample(0))
        tick = 0
        while ticks is None or tick < ticks:
            time.sleep(period)
            tick += 1
            if primary_host:
                if not node.host_online:
                    if node.born:
                        node = node.restart()
                    held.append((sample(tick), now_ms()))
                    continue
                if not node.born:
                    node.birth(sample(tick))
                    for values, captured in held:
                        node.data(values, captured)
                    held.clear()
                    continue
            if scenario == "dropout" and tick == INCIDENT_TICK:
                node.drop()
                time.sleep(period)
                node = EdgeNode(broker, username, password, group, edge_node, device, node.bd_seq + 1,
                                primary_host, node.state_timestamp)
                node.connect()
                node.birth(sample(tick))
                continue
            if node.rebirth_requested.is_set():
                node.rebirth_requested.clear()
                node.birth(sample(tick))
                continue
            if scenario == "skip_seq" and tick == INCIDENT_TICK:
                node.seq = (node.seq + 1) % 256
            node.data(sample(tick))
    finally:
        node.stop()
        if held:
            print(f"{len(held)} held reports were never sent (Primary Host did not come back online).",
                  file=sys.stderr, flush=True)
