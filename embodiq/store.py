"""Append source evidence; never replace it with a diagnosis."""

import base64
import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from asyncua import ua
from asyncua.common.utils import Buffer
from asyncua.ua.ua_binary import struct_from_binary, struct_to_binary

OBSERVATION_COLUMNS = (
    "id, source, endpoint, namespace_uri, node_id, signal, value_json, value_type, "
    "status_code, source_timestamp, server_timestamp, received_at"
)


# Robot (MQTT) lifecycle events share collection_diagnostics but are read only by
# robot_store; the conveyor's coverage, live state and recorded windows exclude them.
MQTT_SCHEME = "mqtt://"
NOT_MQTT = f"endpoint NOT LIKE '{MQTT_SCHEME}%'"
MQTT_ONLY = f"endpoint LIKE '{MQTT_SCHEME}%'"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def instant(iso):
    """An ISO 8601 time (a trailing Z allowed) as an aware datetime; None for a missing or malformed value."""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None


def connect_readonly(path):
    """A read-only connection to an existing evidence file (never creates it), rows as sqlite3.Row."""
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def timestamp(value):
    return value.isoformat() if value is not None else None


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS observations (
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, endpoint TEXT NOT NULL,
                namespace_uri TEXT NOT NULL, node_id TEXT NOT NULL, signal TEXT NOT NULL,
                value_json TEXT NOT NULL, value_type TEXT NOT NULL, status_code INTEGER,
                source_timestamp TEXT, server_timestamp TEXT, received_at TEXT NOT NULL,
                raw_datavalue BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS collection_diagnostics (
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, endpoint TEXT NOT NULL,
                kind TEXT NOT NULL, recorded_at TEXT NOT NULL, detail TEXT NOT NULL
            );
        """)
        for table in ("observations", "collection_diagnostics"):
            if "session_id" not in {row[1] for row in self.db.execute(f"PRAGMA table_info({table})")}:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN session_id TEXT")
        self.db.commit()

    def close(self):
        self.db.close()

    def observe(self, source, endpoint, namespace, node_id, signal, value, received_at=None, session_id=None):
        variant = value.Value
        displayed = variant.Value if variant else None
        if isinstance(displayed, float) and not math.isfinite(displayed):
            displayed = "NaN" if math.isnan(displayed) else ("+Infinity" if displayed > 0 else "-Infinity")
        with self.db:
            self.db.execute("""INSERT INTO observations
                (source, endpoint, namespace_uri, node_id, signal, value_json, value_type,
                 status_code, source_timestamp, server_timestamp, received_at, raw_datavalue, session_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                source, endpoint, namespace, node_id, signal,
                json.dumps(displayed, allow_nan=False),
                variant.VariantType.name if variant else "Null",
                value.StatusCode.value if value.StatusCode is not None else None,
                timestamp(value.SourceTimestamp), timestamp(value.ServerTimestamp),
                received_at or utc_now(), struct_to_binary(value), session_id))

    def diagnostic(self, source, endpoint, kind, detail, session_id=None):
        with self.db:
            self.db.execute("""INSERT INTO collection_diagnostics
                (source, endpoint, kind, recorded_at, detail, session_id) VALUES (?, ?, ?, ?, ?, ?)""",
                (source, endpoint, kind, utc_now(), detail, session_id))


def observation_columns(db):
    # The dashboard can still inspect old saved databases without migrating them.
    present = {row[1] for row in db.execute("PRAGMA table_info(observations)")}
    return OBSERVATION_COLUMNS + (", session_id" if "session_id" in present else ", NULL AS session_id")


def read_rows(path, table, limit=20, latest=False, exclude_mqtt=False):
    if table not in ("observations", "collection_diagnostics"):
        raise ValueError("Unknown evidence table")
    with closing(connect_readonly(path)) as db:
        columns = "*" if table == "collection_diagnostics" else observation_columns(db)
        where = f"WHERE {NOT_MQTT}" if exclude_mqtt and table == "collection_diagnostics" else ""
        if latest and table == "observations":
            where = ("WHERE id IN (SELECT MAX(id) FROM observations "
                     "GROUP BY source, endpoint, namespace_uri, signal)")
        return [dict(row) for row in db.execute(
            f"SELECT {columns} FROM {table} {where} ORDER BY id DESC LIMIT ?", (limit,))]


def recorded_window(path, start, end, limit):
    """Read a bounded evidence window and its preceding collection state."""
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        result = {}
        truncated = False
        for table, column in (("observations", "received_at"), ("collection_diagnostics", "recorded_at")):
            columns = observation_columns(db) if table == "observations" else "*"
            rows = [dict(row) for row in db.execute(
                f"SELECT {columns} FROM {table} WHERE {NOT_MQTT} AND julianday({column}) BETWEEN julianday(?) AND julianday(?) "
                f"ORDER BY julianday({column}) DESC, id DESC LIMIT ?", (start, end, limit + 1))]
            truncated = truncated or len(rows) > limit
            result[table] = list(reversed(rows[:limit]))
        kinds = "'coverage_interrupted','collector_stopped','collector_started','subscribed'"
        context = [dict(row) for row in db.execute(
            f"SELECT d.* FROM collection_diagnostics d WHERE d.kind IN ({kinds}) AND d.{NOT_MQTT} "
            "AND julianday(d.recorded_at) < julianday(?) AND d.id = ("
            f"SELECT p.id FROM collection_diagnostics p WHERE p.kind IN ({kinds}) "
            "AND p.source=d.source AND p.endpoint=d.endpoint AND julianday(p.recorded_at)<julianday(?) "
            "ORDER BY julianday(p.recorded_at) DESC,p.id DESC LIMIT 1) ORDER BY d.id DESC LIMIT ?",
            (start, start, limit + 1))]
        result["context"] = context[:limit]
        # Retried connection attempts can emit several interruption records. Keep
        # the first known boundary of an already-open gap, not its latest retry.
        for index, row in enumerate(result["context"]):
            if row["kind"] != "subscribed":
                opened = db.execute(
                    f"SELECT * FROM collection_diagnostics WHERE kind IN ({kinds}) AND kind!='subscribed' "
                    "AND source=? AND endpoint=? AND julianday(recorded_at)<julianday(?) "
                    "AND id>COALESCE((SELECT id FROM collection_diagnostics WHERE kind='subscribed' "
                    "AND source=? AND endpoint=? AND julianday(recorded_at)<julianday(?) "
                    "ORDER BY julianday(recorded_at) DESC,id DESC LIMIT 1),0) "
                    "ORDER BY julianday(recorded_at),id LIMIT 1",
                    (row["source"], row["endpoint"], start, row["source"], row["endpoint"], start)).fetchone()
                if opened is not None:
                    result["context"][index] = dict(opened)
        result["truncated"] = truncated or len(context) > limit
        return result


def live_evidence(path):
    """A consistent latest session and its reports, independent of history caps."""
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        session_columns = all("session_id" in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                              for table in ("observations", "collection_diagnostics"))
        identities = db.execute("SELECT source, endpoint FROM observations UNION "
                                f"SELECT source, endpoint FROM collection_diagnostics WHERE {NOT_MQTT} ORDER BY source, endpoint").fetchall()
        result = []
        for identity in identities:
            source, endpoint = identity
            event = db.execute("SELECT * FROM collection_diagnostics WHERE source=? AND endpoint=? "
                               "AND kind IN ('collector_started','connection_started','subscribed',"
                               "'coverage_interrupted','collector_stopped') ORDER BY id DESC LIMIT 1",
                               (source, endpoint)).fetchone()
            item = {"source": source, "endpoint": endpoint, "event": dict(event) if event else None,
                    "heartbeat": None, "observations": []}
            session = item["event"].get("session_id") if item["event"] else None
            if session_columns and session:
                heartbeat = db.execute("SELECT * FROM collection_diagnostics WHERE source=? AND endpoint=? "
                                       "AND session_id=? AND kind='collector_heartbeat' ORDER BY id DESC LIMIT 1",
                                       (source, endpoint, session)).fetchone()
                item["heartbeat"] = dict(heartbeat) if heartbeat else None
                item["observations"] = [dict(row) for row in db.execute(
                    f"SELECT {observation_columns(db)} FROM observations WHERE id IN ("
                    "SELECT MAX(id) FROM observations WHERE source=? AND endpoint=? AND session_id=? "
                    "GROUP BY namespace_uri,node_id)", (source, endpoint, session))]
            result.append(item)
        return result


def recorded_time(path, latest=True):
    with closing(connect_readonly(path)) as db:
        order = "DESC" if latest else "ASC"
        row = db.execute("SELECT time FROM (SELECT received_at AS time FROM observations UNION ALL "
                         f"SELECT recorded_at AS time FROM collection_diagnostics WHERE {NOT_MQTT}) "
                         f"ORDER BY julianday(time) {order} LIMIT 1").fetchone()
        return row[0] if row else None


def read_observation(path, observation_id):
    with closing(connect_readonly(path)) as db:
        row = db.execute("SELECT * FROM observations WHERE id=?", (observation_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        raw = result.pop("raw_datavalue")
        value = struct_from_binary(ua.DataValue, Buffer(raw))
        decoded_value = value.Value.Value if value.Value else None
        if isinstance(decoded_value, float) and not math.isfinite(decoded_value):
            decoded_value = "NaN" if math.isnan(decoded_value) else ("+Infinity" if decoded_value > 0 else "-Infinity")
        result["evidence_kind"] = "decoded OPC UA DataValue; not original network packets"
        result["raw_datavalue_base64"] = base64.b64encode(raw).decode("ascii")
        result["decoded_datavalue"] = {
            "value": decoded_value,
            "value_type": value.Value.VariantType.name if value.Value else "Null",
            "status_code": value.StatusCode.value if value.StatusCode is not None else None,
            "source_timestamp": timestamp(value.SourceTimestamp),
            "server_timestamp": timestamp(value.ServerTimestamp),
            "source_picoseconds": value.SourcePicoseconds,
            "server_picoseconds": value.ServerPicoseconds,
        }
        return result


def machine_time(path, observation_id):
    """An observation's machine time: the source's own timestamp, else when the collector received it. None when
    there is no such observation (or no evidence file yet)."""
    found = observation_id and Path(path).exists() and read_observation(path, observation_id)
    return (found["source_timestamp"] or found["received_at"]) if found else None
