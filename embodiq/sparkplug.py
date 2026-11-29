"""Minimal Sparkplug B 3.0 topic and payload handling on the official .proto (no third-party library).

sparkplug_b_pb2.py is generated from sparkplug_b.proto (Eclipse Tahu, commit 46f25e7):
    uvx --from grpcio-tools python -m grpc_tools.protoc -I embodiq --python_out=embodiq embodiq/sparkplug_b.proto
"""

import math
from datetime import datetime, timezone

from google.protobuf.message import DecodeError

from .sparkplug_b_pb2 import DataType, Payload

NAMESPACE = "spBv1.0"
NODE_TYPES = ("NBIRTH", "NDEATH", "NDATA", "NCMD")
DEVICE_TYPES = ("DBIRTH", "DDEATH", "DDATA", "DCMD")
QUALITY = {0: "BAD", 192: "GOOD", 500: "STALE"}
SIGNED_BITS = {DataType.Int8: 8, DataType.Int16: 16, DataType.Int32: 32, DataType.Int64: 64}

__all__ = ["DecodeError", "DataType", "Payload", "parse_topic", "metric", "decode", "now_ms"]


def parse_topic(topic):
    """Sparkplug topic parts, or None when the topic does not follow §4.1."""
    parts = topic.split("/")
    if len(parts) == 3 and parts[:2] == [NAMESPACE, "STATE"]:
        return {"message_type": "STATE", "group_id": None, "edge_node_id": None, "device_id": None,
                "host_id": parts[2]}
    if len(parts) not in (4, 5) or parts[0] != NAMESPACE:
        return None
    _, group, kind, node, *device = parts
    if (kind in NODE_TYPES and device) or (kind in DEVICE_TYPES and not device) or kind not in NODE_TYPES + DEVICE_TYPES:
        return None
    return {"message_type": kind, "group_id": group, "edge_node_id": node,
            "device_id": device[0] if device else None}


def now_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def iso_ms(value):
    try:
        return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat(timespec="milliseconds")
    except (OverflowError, ValueError, OSError):
        return f"unrepresentable ({value} ms)"


def metric(payload, name, datatype, value, timestamp):
    """Append one metric with an explicit capture timestamp (never an import-time default)."""
    item = payload.metrics.add(name=name, datatype=datatype, timestamp=timestamp)
    if datatype == DataType.Boolean:
        item.boolean_value = value
    elif datatype in (DataType.String, DataType.Text):
        item.string_value = value
    elif datatype in (DataType.Int64, DataType.UInt64, DataType.DateTime):
        item.long_value = value % 2**64
    elif datatype in (DataType.Float,):
        item.float_value = value
    elif datatype in (DataType.Double,):
        item.double_value = value
    else:
        item.int_value = value % 2**32
    return item


def metric_value(item, datatype):
    which = item.WhichOneof("value")
    if item.is_null or which is None:
        return None
    value = getattr(item, which)
    if which in ("int_value", "long_value") and datatype in SIGNED_BITS:
        bits = SIGNED_BITS[datatype]
        value &= 2**bits - 1
        value = value - 2**bits if value >= 2**(bits - 1) else value
    if isinstance(value, float) and not math.isfinite(value):
        return "NaN" if math.isnan(value) else ("+Infinity" if value > 0 else "-Infinity")
    if isinstance(value, bytes):
        return value.hex()
    if which in ("dataset_value", "template_value", "extension_value"):
        return f"<{which.removesuffix('_value')}: not decoded>"
    return value


def quality(item):
    """The Sparkplug Quality property if the publisher sent one; None means not reported."""
    if not item.HasField("properties"):
        return None
    for key, value in zip(item.properties.keys, item.properties.values):
        if key == "Quality" and value.WhichOneof("value") in ("int_value", "long_value"):
            return getattr(value, value.WhichOneof("value"))
    return None


def decode(raw, declared=None):
    """Decode a Sparkplug B protobuf payload. Raises DecodeError for bytes that do not parse."""
    payload = Payload()
    payload.ParseFromString(raw)
    declared = declared or {}
    metrics = []
    for item in payload.metrics:
        name = item.name if item.HasField("name") else None
        datatype = item.datatype if item.HasField("datatype") else declared.get(name)
        metrics.append({
            "name": name,
            "alias": item.alias if item.HasField("alias") else None,
            "datatype": DataType.Name(datatype) if datatype in DataType.values() else (
                None if datatype is None else f"unrecognized ({datatype})"),
            "datatype_code": datatype,
            "value": metric_value(item, datatype),
            "is_null": item.is_null,
            "is_historical": item.is_historical,
            "is_transient": item.is_transient,
            "publisher_asserted_time": iso_ms(item.timestamp) if item.HasField("timestamp") else None,
            "quality": quality(item),
        })
    return {
        "publisher_asserted_time": iso_ms(payload.timestamp) if payload.HasField("timestamp") else None,
        "seq": payload.seq if payload.HasField("seq") else None,
        "metrics": metrics,
    }


def quality_label(code):
    if code is None:
        return "not reported"
    return QUALITY.get(code, f"unrecognized ({code})")
