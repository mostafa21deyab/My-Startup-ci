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
from .store import MQTT_ONLY, Store, connect_readonly, has_table, instant, utc_now

# Robot coverage and lifecycle diagnostic kinds, MQTT-scoped, in the shared collection_diagnostics table.
HOST_CONNECTED = "mqtt_host_connected"
HOST_INTERRUPTED = "mqtt_host_interrupted"
HOST_STOPPED = "mqtt_host_stopped"
HOST_STOP_UNRECORDED = "mqtt_host_stop_unrecorded"
ROBOT_BIRTH = "mqtt_robot_birth"
ROBOT_DEATH = "mqtt_robot_death"
STALE_MARKED = "mqtt_stale_marked"
SEQUENCE_GAP = "mqtt_sequence_gap"
DATA_WITHOUT_BIRTH = "mqtt_data_without_birth"
REBIRTH_REQUESTED = "mqtt_rebirth_requested"
REBIRTH_REFUSED = "mqtt_rebirth_refused"
OBSERVED_RECOVERY = "mqtt_observed_recovery"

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
CREATE TABLE IF NOT EXISTS outgoing_publications (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, broker_endpoint TEXT NOT NULL, attempted_at TEXT NOT NULL,
    topic TEXT NOT NULL, kind TEXT NOT NULL, reason TEXT NOT NULL, edge_node TEXT, payload BLOB NOT NULL,
    decision TEXT NOT NULL, refusal_reason TEXT, outcome TEXT NOT NULL, confirmed_at TEXT,
    confirmed_by_report_id INTEGER REFERENCES sparkplug_reports(id), session_id TEXT NOT NULL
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
        # The recorder writes from the MQTT network thread and its reorder timers, under its own lock.
        self.db = sqlite3.connect(path, check_same_thread=False)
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


    def diagnostic(self, source, endpoint, kind, message, session_id, **facts):
        """A robot coverage/lifecycle event in the shared collection_diagnostics table (MQTT-scoped kind)."""
        with self.db:
            self.db.execute("INSERT INTO collection_diagnostics (source, endpoint, kind, recorded_at, detail, session_id) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (source, endpoint, kind, utc_now(), json.dumps({"message": message, **facts}), session_id))

    def outgoing(self, record):
        with self.db:
            return self.db.execute(
                "INSERT INTO outgoing_publications (source, broker_endpoint, attempted_at, topic, kind, reason, "
                "edge_node, payload, decision, refusal_reason, outcome, session_id) VALUES (:source, "
                ":broker_endpoint, :attempted_at, :topic, :kind, :reason, :edge_node, :payload, :decision, "
                ":refusal_reason, :outcome, :session_id)", {"attempted_at": utc_now(), **record}).lastrowid

    def confirm(self, publication_id, report_id):
        """A new birth is the only evidence that a rebirth request worked."""
        with self.db:
            self.db.execute("UPDATE outgoing_publications SET outcome='confirmed', confirmed_at=?, "
                            "confirmed_by_report_id=? WHERE id=? AND outcome='unconfirmed'",
                            (utc_now(), report_id, publication_id))

    def unrecorded_stop(self, source, endpoint):
        """The previous MQTT session for this source if it ended without a recorded stop, with its last activity.

        None when there was no previous session or it stopped cleanly. Its last activity is the latest time it
        recorded anything (a report or a diagnostic); what happened after that is unknown.
        """
        previous = self.db.execute(
            f"SELECT session_id FROM collection_diagnostics WHERE source=? AND endpoint=? AND {MQTT_ONLY} "
            "AND kind=? ORDER BY id DESC LIMIT 1", (source, endpoint, HOST_CONNECTED)).fetchone()
        if previous is None or self.db.execute(
                "SELECT 1 FROM collection_diagnostics WHERE session_id=? AND kind=?",
                (previous[0], HOST_STOPPED)).fetchone():
            return None
        last = self.db.execute(
            "SELECT time FROM (SELECT recorded_at AS time FROM collection_diagnostics WHERE session_id=:s "
            "UNION ALL SELECT received_at AS time FROM sparkplug_reports WHERE session_id=:s) "
            # julianday() has millisecond precision; these UTC strings break ties within a millisecond.
            "ORDER BY julianday(time) DESC, time DESC LIMIT 1", {"s": previous[0]}).fetchone()
        return {"previous_session_id": previous[0], "last_activity_at": last[0]}


def _present(db):
    return has_table(db, "sparkplug_reports")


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
    with closing(connect_readonly(path)) as db:
        if not _present(db):
            return []
        return [_shape(db, row) for row in db.execute(
            f"SELECT {REPORT_COLUMNS} FROM sparkplug_reports ORDER BY id DESC LIMIT ?", (limit,))]


def read_robot_report(path, report_id):
    if not Path(path).exists():
        return None
    with closing(connect_readonly(path)) as db:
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


MQTT_DIAGNOSTICS = f"{MQTT_ONLY} AND kind LIKE 'mqtt\\_%' ESCAPE '\\'"
GAP_OPENERS = {ROBOT_DEATH: "robot_death", SEQUENCE_GAP: "sequence_gap", DATA_WITHOUT_BIRTH: "no_valid_birth"}
COLLECTOR_OPENERS = {HOST_INTERRUPTED: "collector_interrupted", HOST_STOPPED: "collector_stopped",
                     HOST_STOP_UNRECORDED: "collector_stop_unrecorded"}
GAP_LABELS = {"robot_death": "Robot collection gap: reports unavailable (robot death reported)",
              "sequence_gap": "Robot collection gap: reports missed (Sparkplug sequence gap)",
              "no_valid_birth": "Robot collection gap: reports not interpretable (no valid birth)",
              "collector_interrupted": "Collection gap: Embodiq stopped listening (collector interruption, "
                                       "not a robot event)",
              "collector_stopped": "Collection gap: Embodiq was not listening (collector stopped on purpose, "
                                   "not a robot event)",
              "collector_stop_unrecorded": "Collection gap: coverage unknown since last activity (Embodiq "
                                           "stopped without recording a stop; not a robot event)"}
COLLECTOR_DETAIL = {
    "collector_interrupted": "Embodiq's own broker connection was lost; the robot may have kept reporting. "
                             "This is Embodiq not listening, not a robot state.",
    "collector_stopped": "Embodiq was stopped; the robot may have kept reporting. Reports it held and sent "
                         "later arrive late and do not fill this gap.",
    "collector_stop_unrecorded": "Embodiq's previous session ended without recording a stop (for example a "
                                 "crash). Coverage is unknown from its last recorded activity until this start; "
                                 "late reports do not fill this gap."}


def _diagnostic(row):
    item = dict(row)
    try:
        item["facts"] = json.loads(item["detail"])
    except ValueError:
        item["facts"] = {"message": item["detail"]}
    return item


def _gaps(rows):
    """Collection gaps derived only from MQTT diagnostics; historical reports never close one."""
    gaps, robot_open, collector_open = [], {}, {}

    def close(gap, row):
        gap.update(end=row["recorded_at"], open=False, closed_by=row["kind"])

    for row in rows:
        scope = (row["source"], row["endpoint"])
        node = row["facts"].get("edge_node")
        if row["kind"] in GAP_OPENERS and (scope, node) not in robot_open:
            cause = GAP_OPENERS[row["kind"]]
            robot_open[(scope, node)] = gap = {
                "scope": "robot", "source": row["source"], "endpoint": row["endpoint"], "edge_node": node,
                "cause": cause, "label": GAP_LABELS[cause],
                # A sequence gap is recorded once the reorder timeout confirms it; it began when first noticed.
                "start": row["facts"].get("noticed_at", row["recorded_at"]), "end": None,
                "open": True, "closed_by": None, "machine_state": "unknown",
                "detail": "Missing robot reports do not establish a robot fault or stop."}
            gaps.append(gap)
        elif row["kind"] == OBSERVED_RECOVERY and (scope, node) in robot_open:
            close(robot_open.pop((scope, node)), row)
        elif row["kind"] in (HOST_CONNECTED, HOST_STOPPED) and scope in collector_open:
            close(collector_open.pop(scope), row)
        if row["kind"] in COLLECTOR_OPENERS and scope not in collector_open:
            # A stop also ends listening: the period until the next session starts is a collector gap. A stop
            # that was never recorded is found at the next start; that gap runs from the last recorded activity.
            cause = COLLECTOR_OPENERS[row["kind"]]
            collector_open[scope] = gap = {
                "scope": "collector", "source": row["source"], "endpoint": row["endpoint"], "edge_node": None,
                "cause": cause, "label": GAP_LABELS[cause],
                "start": row["facts"].get("last_activity_at", row["recorded_at"]), "end": None,
                "open": True, "closed_by": None, "machine_state": "unknown", "detail": COLLECTOR_DETAIL[cause]}
            gaps.append(gap)
    return gaps


def robot_coverage(path, limit=200):
    """Robot lifecycle diagnostics (newest first) and the robot/collector gaps derived from them."""
    if not Path(path).exists():
        return {"diagnostics": [], "gaps": []}
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "collection_diagnostics"):
            return {"diagnostics": [], "gaps": []}
        rows = [_diagnostic(row) for row in db.execute(
            f"SELECT * FROM collection_diagnostics WHERE {MQTT_DIAGNOSTICS} ORDER BY id")]
    return {"diagnostics": list(reversed(rows))[:limit], "gaps": _gaps(rows)}


def _inside(gap, moment):
    start, end = instant(gap["start"]), instant(gap["end"]) if gap["end"] else None
    return start is not None and start <= moment and (end is None or moment <= end)


def late_reports(path, limit=200, source=None):
    """Store-and-forward (is_historical) robot reports, the newest `limit` by record order (of one source when
    given), ordered by their claimed time.

    They are late observations of their claimed period, kept apart from live reports: their times are the
    robot's unverified claim, and they never close or fill a Collection gap (ADR 0002).
    """
    if not Path(path).exists():
        return []
    with closing(connect_readonly(path)) as db:
        if not _present(db):
            return []
        rows = db.execute(f"SELECT {REPORT_COLUMNS} FROM sparkplug_reports r WHERE EXISTS (SELECT 1 FROM "
                          "sparkplug_metrics m WHERE m.report_id = r.id AND m.is_historical = 1) "
                          "AND (? IS NULL OR r.source = ?) ORDER BY id DESC LIMIT ?",
                          (source, source, limit)).fetchall()
        reports = [_shape(db, row) for row in rows]
    gaps = robot_coverage(path)["gaps"]
    for report in reports:
        report["metrics"] = [m for m in report["metrics"] if m["is_historical"]]
        times = sorted(t for t in (instant(m["publisher_asserted_time"]) for m in report["metrics"]) if t)
        node = f"{report['group_id']}/{report['edge_node_id']}"
        report.update(label="arrived late", time_label="time not verified",
                      claimed_time=times[0].isoformat(timespec="milliseconds") if times else None,
                      claimed_until=times[-1].isoformat(timespec="milliseconds") if times else None,
                      inspect=f"/api/robot-reports/{report['id']}")
        report["during_recorded_gap"] = bool(times) and any(
            _inside(gap, times[0]) for gap in gaps
            if (gap["source"], gap["endpoint"]) == (report["source"], report["broker_endpoint"])
            and gap["edge_node"] in (None, node))
    return sorted(reports, key=lambda r: (r["claimed_time"] is None, r["claimed_time"] or "", r["id"]))


def outgoing_publications(path, limit=200):
    """Every publication Embodiq attempted, allowed or refused, newest first."""
    if not Path(path).exists():
        return []
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "outgoing_publications"):
            return []
        result = []
        for row in db.execute("SELECT * FROM outgoing_publications ORDER BY id DESC LIMIT ?", (limit,)):
            item = dict(row)
            item["payload_hex"] = item.pop("payload").hex()
            result.append(item)
        return result
