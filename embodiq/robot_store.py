"""Sparkplug robot reports in the evidence SQLite file, beside (never inside) the OPC UA tables.

Fields a report did not provide stay NULL, meaning unknown. There are no OPC UA
status-code or source/server-timestamp columns: payload and metric times are
the publisher's own claims (Publisher-asserted time).
"""

import base64
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .sparkplug import quality_label
from .store import Store

SCHEMA = """
CREATE TABLE IF NOT EXISTS sparkplug_reports (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, broker_endpoint TEXT NOT NULL, topic TEXT NOT NULL,
    message_type TEXT, group_id TEXT, edge_node_id TEXT, device_id TEXT, host_id TEXT,
    raw_payload BLOB NOT NULL, decode_status TEXT NOT NULL, decode_detail TEXT,
    birth_status TEXT NOT NULL, publisher_asserted_time TEXT, seq INTEGER, bd_seq INTEGER,
    mqtt_qos INTEGER NOT NULL, mqtt_retain INTEGER NOT NULL, received_at TEXT NOT NULL, session_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sparkplug_metrics (
    id INTEGER PRIMARY KEY, report_id INTEGER NOT NULL REFERENCES sparkplug_reports(id), position INTEGER NOT NULL,
    name TEXT, alias INTEGER, datatype TEXT, value_json TEXT NOT NULL, is_null INTEGER NOT NULL,
    is_historical INTEGER NOT NULL, is_transient INTEGER NOT NULL, publisher_asserted_time TEXT, quality INTEGER
);
"""
REPORT_COLUMNS = ("id, source, broker_endpoint, topic, message_type, group_id, edge_node_id, device_id, host_id, "
                  "decode_status, decode_detail, birth_status, publisher_asserted_time, seq, bd_seq, "
                  "mqtt_qos, mqtt_retain, received_at, session_id")
EVIDENCE_KIND = ("MQTT application payload as delivered by the broker; not original network packets. "
                 "Identity is the configured broker plus the Sparkplug topic, not an authenticated machine.")
TIME_BASIS = {"received_at": "Embodiq collector clock when the message arrived",
              "publisher_asserted_time": "Publisher-asserted time: the robot's own claim, not verified"}


class RobotStore:
    def __init__(self, path):
        # The same evidence file also holds the (unchanged) OPC UA tables that the
        # existing readers expect, even when only the robot is being recorded.
        Store(path).close()
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        self.db.close()

    def report(self, report, metrics):
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO sparkplug_reports (source, broker_endpoint, topic, message_type, group_id, "
                "edge_node_id, device_id, host_id, raw_payload, decode_status, decode_detail, birth_status, "
                "publisher_asserted_time, seq, bd_seq, mqtt_qos, mqtt_retain, received_at, session_id) "
                "VALUES (:source, :broker_endpoint, :topic, :message_type, :group_id, :edge_node_id, :device_id, "
                ":host_id, :raw_payload, :decode_status, :decode_detail, :birth_status, :publisher_asserted_time, "
                ":seq, :bd_seq, :mqtt_qos, :mqtt_retain, :received_at, :session_id)", report)
            self.db.executemany(
                "INSERT INTO sparkplug_metrics (report_id, position, name, alias, datatype, value_json, is_null, "
                "is_historical, is_transient, publisher_asserted_time, quality) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [(cursor.lastrowid, position, item["name"], item["alias"], item["datatype"],
                  json.dumps(item["value"]), item["is_null"], item["is_historical"], item["is_transient"],
                  item["publisher_asserted_time"], item["quality"]) for position, item in enumerate(metrics)])
            return cursor.lastrowid


def _connect(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    return db


def _present(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sparkplug_reports'").fetchone()


def _metrics(db, report_id):
    result = []
    for row in db.execute("SELECT * FROM sparkplug_metrics WHERE report_id=? ORDER BY position", (report_id,)):
        item = dict(row)
        item.pop("report_id")
        item["value"] = json.loads(item.pop("value_json"))
        for flag in ("is_null", "is_historical", "is_transient"):
            item[flag] = bool(item[flag])
        item["quality_label"] = quality_label(item["quality"])
        result.append(item)
    return result


def _shape(db, row):
    report = dict(row)
    report["mqtt_retain"] = bool(report["mqtt_retain"])
    report["metrics"] = _metrics(db, report["id"])
    return report


def robot_reports(path, limit=100):
    """Recent robot reports, newest first. Empty for databases without robot tables."""
    if not Path(path).exists():
        return []
    with closing(_connect(path)) as db:
        if not _present(db):
            return []
        return [_shape(db, row) for row in db.execute(
            f"SELECT {REPORT_COLUMNS} FROM sparkplug_reports ORDER BY id DESC LIMIT ?", (limit,))]


def read_robot_report(path, report_id):
    if not Path(path).exists():
        return None
    with closing(_connect(path)) as db:
        if not _present(db):
            return None
        row = db.execute(f"SELECT {REPORT_COLUMNS}, raw_payload FROM sparkplug_reports WHERE id=?",
                         (report_id,)).fetchone()
        if row is None:
            return None
        report = dict(row)
        raw = report.pop("raw_payload")
        report = _shape(db, {**report}) | {
            "evidence_kind": EVIDENCE_KIND,
            "time_basis": TIME_BASIS,
            "raw_payload_hex": raw.hex(),
            "raw_payload_base64": base64.b64encode(raw).decode("ascii"),
        }
        return report
