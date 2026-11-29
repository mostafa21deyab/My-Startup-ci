"""Read-only combined timeline: conveyor (OPC UA) and robot (Sparkplug) reports ordered by receive time.

Only the collector's own receive time is comparable across sources, so that is
the order. Each entry keeps its own source's timestamp semantics. Nothing is
derived across sources (no conclusion, incident or assessment), except one
caveat label on nearby changes.

A *change* (`state_change`) is a report that carries a new value of a state
signal (Running, FaultCode or Mode) compared with the same source's previous
report of that signal, or its first report; robot births and deaths (coverage
starting and ending) are changes too. Periodic reports that repeat a state, and
continuous readings such as MotorTemperature or PickCount, are not. A change
received within NEARBY_SECONDS of a change from the *other* source carries the
caveat; nothing else does.
"""

from contextlib import closing
from pathlib import Path

from .store import connect_readonly, has_table, instant

NEARBY_SECONDS = 5.0
STATE_SIGNALS = ("Running", "FaultCode", "Mode")
LIFECYCLE = ("NBIRTH", "DBIRTH", "NDEATH", "DDEATH")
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
SIGNALS = ",".join("?" * len(STATE_SIGNALS))


def _time(value):
    moment = instant(value)
    if moment is None:
        raise ValueError(f"Not an ISO 8601 time: {value!r}")
    return moment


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
                      "server_timestamp, received_at, (SELECT p.value_json FROM observations p WHERE "
                      "p.source = o.source AND p.endpoint = o.endpoint AND p.signal = o.signal AND p.id < o.id "
                      f"ORDER BY p.id DESC LIMIT 1) AS previous_json FROM observations o{where} "
                      "ORDER BY julianday(received_at) DESC, id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    return [{"source_kind": "opc_ua", "id": row["id"], "source": row["source"], "endpoint": row["endpoint"],
             "received_at": row["received_at"], "summary": f"{row['signal']} = {row['value_json']}",
             "status_code": row["status_code"],
             "own_times": {"source_timestamp": row["source_timestamp"],
                           "server_timestamp": row["server_timestamp"]},
             "state_change": row["signal"] in STATE_SIGNALS and row["previous_json"] != row["value_json"],
             "inspect": f"/api/observations/{row['id']}"} for row in rows]


def _robot_change(db, row, metrics):
    if row["message_type"] in LIFECYCLE:
        return True
    for metric in metrics:
        if metric["name"] not in STATE_SIGNALS:
            continue
        previous = db.execute(
            "SELECT m.value_json FROM sparkplug_metrics m JOIN sparkplug_reports r ON r.id = m.report_id "
            "WHERE r.source = ? AND r.broker_endpoint = ? AND r.group_id IS ? AND r.edge_node_id IS ? "
            "AND r.device_id IS ? AND m.name = ? AND m.is_historical = 0 AND r.id < ? ORDER BY r.id DESC LIMIT 1",
            (row["source"], row["broker_endpoint"], row["group_id"], row["edge_node_id"], row["device_id"],
             metric["name"], row["id"])).fetchone()
        if previous is None or previous[0] != metric["value_json"]:
            return True
    return False


def _robot(db, where, args, limit):
    if not has_table(db, "sparkplug_reports"):
        return []
    # Reports made only of historical (store-and-forward) metrics are late data with
    # a claimed period of their own; they are not placed among live receive-ordered reports.
    live = ("NOT EXISTS (SELECT 1 FROM sparkplug_metrics m WHERE m.report_id = r.id) OR EXISTS "
            "(SELECT 1 FROM sparkplug_metrics m WHERE m.report_id = r.id AND m.is_historical = 0)")
    where = (where + " AND " if where else " WHERE ") + "(" + live + ")"
    rows = db.execute("SELECT id, source, broker_endpoint, message_type, group_id, edge_node_id, device_id, "
                      f"decode_status, publisher_asserted_time, received_at FROM sparkplug_reports r{where} "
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
                        "state_change": _robot_change(db, row, metrics),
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
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        conveyor = _conveyor(db, where, args, limit)
        robot = _robot(db, where, args, limit)
    result["truncated"] = len(conveyor) > limit or len(robot) > limit
    entries = conveyor[:limit] + robot[:limit]
    for entry in entries:
        entry.update(SOURCES[entry["source_kind"]])
        entry["_t"] = _time(entry["received_at"])
    entries.sort(key=lambda e: (e["_t"], e["source_kind"], e["id"]))
    for entry in entries:
        entry["nearby_other_source"] = [
            {"source_kind": other["source_kind"], "id": other["id"]} for other in entries
            if entry["state_change"] and other["state_change"] and other["source_kind"] != entry["source_kind"]
            and abs((other["_t"] - entry["_t"]).total_seconds()) <= NEARBY_SECONDS]
        entry["caveat"] = CAVEAT if entry["nearby_other_source"] else None
    for entry in entries:
        del entry["_t"]
    result["entries"] = entries
    return result
