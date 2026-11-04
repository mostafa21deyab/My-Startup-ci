"""Read-only combined timeline: conveyor (OPC UA) and robot (Sparkplug) reports ordered by receive time.

Only the collector's own receive time is comparable across sources, so that is
the order. Each entry keeps its own source's timestamp semantics. Entries from
different sources received close together carry a caveat label; nothing else
is derived across sources (no conclusion, incident or assessment).
"""

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

NEARBY_SECONDS = 5.0
CAVEAT = "No causal link established; robot times are publisher-asserted."
ORDER = "Ordered by Embodiq collector receive time (the only clock shared by both sources)."
SOURCES = {
    "opc_ua": {"source_label": "Conveyor · OPC UA",
               "time_semantics": "Received: Embodiq collector clock. Source/server timestamps: as reported by "
                                 "the OPC UA server, when provided."},
    "sparkplug": {"source_label": "Robot · Sparkplug B over MQTT",
                  "time_semantics": "Received: Embodiq collector clock. Payload time: publisher-asserted, "
                                    "the robot's own claim, not verified."},
}


def _time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _window(start, end):
    clauses, args = [], []
    if start:
        clauses.append("julianday(received_at) >= julianday(?)")
        args.append(_time(start).isoformat())
    if end:
        clauses.append("julianday(received_at) <= julianday(?)")
        args.append(_time(end).isoformat())
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", args


def _conveyor(db, where, args, limit):
    rows = db.execute("SELECT id, source, endpoint, signal, value_json, status_code, source_timestamp, "
                      f"server_timestamp, received_at FROM observations{where} "
                      "ORDER BY julianday(received_at) DESC, id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    return [{"source_kind": "opc_ua", "id": row["id"], "source": row["source"], "endpoint": row["endpoint"],
             "received_at": row["received_at"], "summary": f"{row['signal']} = {row['value_json']}",
             "status_code": row["status_code"],
             "own_times": {"source_timestamp": row["source_timestamp"],
                           "server_timestamp": row["server_timestamp"]},
             "inspect": f"/api/observations/{row['id']}"} for row in rows]


def _robot(db, where, args, limit):
    present = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sparkplug_reports'").fetchone()
    if not present:
        return []
    # Reports made only of historical (store-and-forward) metrics are late data with
    # a claimed period of their own; they are not placed among live receive-ordered reports.
    live = ("NOT EXISTS (SELECT 1 FROM sparkplug_metrics m WHERE m.report_id = r.id) OR EXISTS "
            "(SELECT 1 FROM sparkplug_metrics m WHERE m.report_id = r.id AND m.is_historical = 0)")
    where = (where + " AND " if where else " WHERE ") + "(" + live + ")"
    rows = db.execute("SELECT id, source, broker_endpoint, message_type, decode_status, publisher_asserted_time, "
                      f"received_at FROM sparkplug_reports r{where} "
                      "ORDER BY julianday(received_at) DESC, id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    entries = []
    for row in rows:
        metrics = db.execute("SELECT name, alias, value_json FROM sparkplug_metrics WHERE report_id = ? "
                             "AND is_historical = 0 ORDER BY position", (row["id"],)).fetchall()
        values = ", ".join(f"{m['name'] if m['name'] is not None else '(alias %s)' % m['alias']} = {m['value_json']}"
                           for m in metrics)
        summary = values or ("undecodable payload" if row["decode_status"] != "decoded" else "no metrics")
        entries.append({"source_kind": "sparkplug", "id": row["id"], "source": row["source"],
                        "endpoint": row["broker_endpoint"], "received_at": row["received_at"],
                        "message_type": row["message_type"], "summary": summary,
                        "own_times": {"publisher_asserted_time": row["publisher_asserted_time"]},
                        "inspect": f"/api/robot-reports/{row['id']}"})
    return entries


def combined_timeline(path, start=None, end=None, limit=200):
    if not 1 <= limit <= 2000:
        raise ValueError("Timeline limit must be between 1 and 2000")
    if start and end and _time(start) > _time(end):
        raise ValueError("Timeline start must not be after its end")
    result = {"order": ORDER, "nearby_seconds": NEARBY_SECONDS, "caveat": CAVEAT,
              "window": {"start": start, "end": end, "limit": limit}, "truncated": False, "entries": []}
    if not Path(path).exists():
        return result
    where, args = _window(start, end)
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        conveyor = _conveyor(db, where, args, limit)
        robot = _robot(db, where, args, limit)
    result["truncated"] = len(conveyor) > limit or len(robot) > limit
    entries = conveyor[:limit] + robot[:limit]
    for entry in entries:
        entry.update(SOURCES[entry["source_kind"]])
        entry["_t"] = _time(entry["received_at"])
    entries.sort(key=lambda e: (e["_t"], e["source_kind"], e["id"]))
    for index, entry in enumerate(entries):
        nearby = []
        for other in entries[:index][::-1] + entries[index + 1:]:
            if abs((other["_t"] - entry["_t"]).total_seconds()) <= NEARBY_SECONDS \
                    and other["source_kind"] != entry["source_kind"]:
                nearby.append({"source_kind": other["source_kind"], "id": other["id"]})
        entry["nearby_other_source"] = nearby
        entry["caveat"] = CAVEAT if nearby else None
    for entry in entries:
        del entry["_t"]
    result["entries"] = entries
    return result
