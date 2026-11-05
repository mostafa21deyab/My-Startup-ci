"""The only code path through which Embodiq may publish to a broker (ADR 0004).

Every attempt is classified from its topic and payload, checked against an
explicit allowlist (empty by default) before anything is sent, and recorded
as an outgoing publication whether it was allowed or refused. Only two kinds
can ever be allowed: the host's own STATE and a Node Control/Rebirth request.
Device commands (DCMD) and any other NCMD metric are always refused.
"""

import json

from .sparkplug import DataType, DecodeError, Payload, metric, now_ms, parse_topic

KINDS = ("state", "rebirth")
REBIRTH = "Node Control/Rebirth"


def parse_allowlist(kinds):
    allowed = frozenset(kinds or ())
    unknown = allowed - set(KINDS)
    if unknown:
        raise ValueError(f"Unknown publish kinds {sorted(unknown)}; only {', '.join(KINDS)} can be allowed")
    return allowed


def classify(topic, payload, host_id=None):
    """(kind, why) where kind is 'state', 'rebirth' or None for anything that cannot be allowed."""
    parts = parse_topic(topic)
    if parts is None:
        return None, "Not a Sparkplug topic"
    kind = parts["message_type"]
    if kind == "STATE":
        if host_id is not None and parts["host_id"] != host_id:
            return None, "STATE for another host application"
        try:
            body = json.loads(payload)
        except (ValueError, UnicodeDecodeError):
            return None, "STATE payload is not JSON"
        if not isinstance(body, dict) or set(body) != {"online", "timestamp"} or type(body["online"]) is not bool:
            return None, "STATE payload must be exactly {online, timestamp}"
        return "state", "Host STATE"
    if kind == "DCMD":
        return None, "Device command (DCMD) could control machinery"
    if kind != "NCMD":
        return None, f"{kind} is an edge node message, not a host publication"
    try:
        decoded = Payload()
        decoded.ParseFromString(payload)
    except DecodeError:
        return None, "NCMD payload is not Sparkplug B"
    items = list(decoded.metrics)
    if (len(items) == 1 and items[0].name == REBIRTH and items[0].datatype == DataType.Boolean
            and items[0].WhichOneof("value") == "boolean_value" and items[0].boolean_value):
        return "rebirth", "Node Control/Rebirth request"
    return None, "NCMD other than a single Node Control/Rebirth=true could control machinery"


class PublishGate:
    def __init__(self, client, store, source, endpoint, session_id, allow=(), host_id=None):
        self.client, self.store = client, store
        self.source, self.endpoint, self.session_id = source, endpoint, session_id
        self.allowed = parse_allowlist(allow)
        self.host_id = host_id

    def publish(self, topic, payload, reason, qos=0, retain=False, will=False):
        """Check, then send (or register as the MQTT Will) or refuse; always record. Returns the record."""
        kind, why = classify(topic, payload, self.host_id)
        parts = parse_topic(topic) or {}
        record = {"source": self.source, "broker_endpoint": self.endpoint, "topic": topic,
                  "kind": kind or "not_permitted", "reason": reason,
                  "edge_node": "/".join([parts["group_id"], parts["edge_node_id"]]) if parts.get("edge_node_id") else None,
                  "payload": bytes(payload), "session_id": self.session_id}
        if kind is None or kind not in self.allowed:
            record.update(decision="refused", outcome="not_sent",
                          refusal_reason=why if kind is None else f"{why} is not in the configured publish allowlist")
            record["id"] = self.store.outgoing(record)
            return record
        if will:
            # The broker, not Embodiq, sends a Will, and only if we vanish without a DISCONNECT.
            self.client.will_set(topic, payload, qos=qos, retain=retain)
            record.update(decision="allowed", refusal_reason=None, outcome="registered_as_will")
            record["id"] = self.store.outgoing(record)
            return record
        info = self.client.publish(topic, payload, qos=qos, retain=retain)
        sent = info.rc == 0
        record.update(decision="allowed", refusal_reason=None,
                      outcome=("unconfirmed" if kind == "rebirth" else "sent") if sent else "send_failed")
        record["id"] = self.store.outgoing(record)
        return record

    def request_rebirth(self, group, edge_node, reason):
        payload = Payload(timestamp=now_ms())
        metric(payload, REBIRTH, DataType.Boolean, True, payload.timestamp)
        return self.publish(f"spBv1.0/{group}/NCMD/{edge_node}", payload.SerializeToString(), reason)

    def state(self, online, timestamp, reason, will=False):
        """The host's own Sparkplug STATE (§5.3): JSON {online, timestamp}, QoS 1, retained."""
        payload = json.dumps({"online": online, "timestamp": timestamp}, separators=(",", ":")).encode()
        return self.publish(f"spBv1.0/STATE/{self.host_id}", payload, reason, qos=1, retain=True, will=will)
