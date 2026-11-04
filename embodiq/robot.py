"""A fictional pick-and-place robot reporting as a Sparkplug B 3.0 Edge Node.

Experimental input only: its scripted values are not real machine evidence.
In this version it does not wait for a Primary Host and ignores commands.
"""

import signal
import sys
import time

import paho.mqtt.client as mqtt

from .sparkplug import NAMESPACE, DataType, Payload, metric, now_ms

GROUP, EDGE_NODE, DEVICE = "embodiq-demo", "robot-cell-1", "robot-1"
SCENARIOS = ("normal",)
METRICS = {"Mode": DataType.String, "FaultCode": DataType.UInt16, "PickCount": DataType.UInt64}


def sample(tick, scenario="normal"):
    """Scripted, deliberately unrelated to real robot physics."""
    if scenario not in SCENARIOS:
        raise ValueError("Unknown robot scenario")
    return {"Mode": "picking" if tick else "idle", "FaultCode": 0, "PickCount": tick}


def parse_broker(address):
    host, _, port = address.rpartition(":")
    if host != "127.0.0.1" or not port.isdecimal() or not 0 < int(port) < 65536:
        raise ValueError("This simulation-only experiment requires a 127.0.0.1:PORT broker")
    return host, int(port)


class EdgeNode:
    def __init__(self, broker, username, password, group=GROUP, edge_node=EDGE_NODE, device=DEVICE, bd_seq=0):
        self.host, self.port = parse_broker(broker)
        self.group, self.edge_node, self.device = group, edge_node, device
        self.bd_seq = bd_seq % 256
        self.seq = 0
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{group}-{edge_node}",
                                  protocol=mqtt.MQTTv5)
        self.client.username_pw_set(username, password)
        # Sparkplug §5.4: NDEATH is the Will, QoS 1, not retained, carrying only bdSeq.
        self.client.will_set(self.topic("NDEATH"), self.death(), qos=1, retain=False)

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

    def birth(self, values):
        self.seq = 0
        node = self.payload()
        metric(node, "bdSeq", DataType.Int64, self.bd_seq, node.timestamp)
        metric(node, "Node Control/Rebirth", DataType.Boolean, False, node.timestamp)
        self.publish(self.topic("NBIRTH"), node)
        self.publish(self.topic("DBIRTH", self.device), self.metrics(values))

    def metrics(self, values):
        payload = self.payload()
        for name, value in values.items():
            metric(payload, name, METRICS[name], value, payload.timestamp)
        return payload

    def data(self, values):
        self.publish(self.topic("DDATA", self.device), self.metrics(values))

    def stop(self):
        # Intentional disconnect: publish NDEATH first, then a normal DISCONNECT (no Will).
        if self.client.is_connected():
            self.publish(self.topic("NDEATH"), self.death(), qos=1)
            self.client.disconnect()
        self.client.loop_stop()


def simulate(broker, username, password, scenario="normal", period=1.0, ticks=None,
             group=GROUP, edge_node=EDGE_NODE, device=DEVICE):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    node = EdgeNode(broker, username, password, group, edge_node, device)
    node.connect()
    try:
        print(f"Simulated robot ({scenario}; experimental input, not machine evidence) "
              f"reporting as {group}/{edge_node}/{device} via mqtt://{broker}", flush=True)
        node.birth(sample(0, scenario))
        tick = 0
        while ticks is None or tick < ticks:
            time.sleep(period)
            tick += 1
            node.data(sample(tick, scenario))
    finally:
        node.stop()
