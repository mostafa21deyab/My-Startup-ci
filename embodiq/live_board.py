"""Live board read model: what each machine says (Reported state) and whether we hear it (Reporting status).

Read-only over recorded evidence. One machine per source: the conveyor (OPC UA) and the robot (Sparkplug B)
map to the same machine shape. The server derives every state and label here; the page only draws them.

Reported state rules (glossary terms):
- an active (non-zero) fault code is Faulted, whatever the motion, with the motion stated as a note;
- not moving with no fault (including a robot's own `idle` or `stopped`) is Stopped, in the machine's own word;
- moving with no fault is Running;
- anything else (missing, unusable or unrecognised values) is Unknown.
Reporting status: not connected is Silent; connected with no report in the window is Quiet; otherwise Reporting.
"Since" and "last heard" use Embodiq's receive time, the only clock shared by both sources.

Areas: machines are placed by a small static config (area, then line, then machine), never by state, so a tile
never moves when its state changes. A machine the config does not name goes to an "Unassigned" area at the end;
a configured machine with no evidence is left out. Totals and each area count both axes from the same machines.
"""

from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path

from .investigation import live_assessment
from .robot_store import HOST_CONNECTED, robot_coverage
from .store import NOT_MQTT, MQTT_ONLY, connect_readonly, has_table, instant
from .timeline import SOURCES

WINDOW_MINUTES = 15
MAX_WINDOW_MINUTES = 60
TIME_ZONE = "UTC"
ROBOT_MOTION = {"picking": True, "idle": False, "stopped": False}
REPORTED_STATES = ("Faulted", "Stopped", "Running", "Unknown")
REPORTING_STATUSES = ("Reporting", "Quiet", "Silent")
# Area header order, worst first. A Silent machine is listed as Silent, whatever it last said.
SUMMARY_ORDER = ("Faulted", "Silent", "Unknown", "Stopped", "Running")
UNASSIGNED = "Unassigned"
# The two demo machines. Tests pass their own config to the dashboard server.
DEMO_AREAS = ({"name": "Inbound", "lines": ({"name": "Line A", "machines": ("conveyor-sim", "robot-sim")},)},)


def live_board(path, minutes=WINDOW_MINUTES, areas=DEMO_AREAS):
    if type(minutes) is not int or not 1 <= minutes <= MAX_WINDOW_MINUTES:
        raise ValueError(f"Live window minutes must be between 1 and {MAX_WINDOW_MINUTES}")
    if not _collecting(path):
        return _board("starting", live_assessment(path, False)["checked_at"], minutes, [], areas)
    assessment = live_assessment(path, True)
    now = assessment["checked_at"]
    start = instant(now) - timedelta(minutes=minutes)
    connected = {(s["source"], s["endpoint"]) for s in assessment["sources"]
                 if s["collection"]["state"] == "connected"}
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        result = [_conveyor(db, source, endpoint, (source, endpoint) in connected, start)
                  for source, endpoint in db.execute(
                      "SELECT source, endpoint FROM observations UNION SELECT source, endpoint FROM "
                      f"collection_diagnostics WHERE {NOT_MQTT} ORDER BY source, endpoint")]
        robots = _robot_sources(db)
        if robots:
            coverage = robot_coverage(path)
            result += [_robot(db, source, endpoint, _robot_connected(coverage, source, endpoint), start)
                       for source, endpoint in robots]
    status = "ok" if any(machine["last_heard"] for machine in result) else "no_data"
    return _board(status, now, minutes, result, areas)


def _board(status, now, minutes, machines, config):
    start = instant(now) - timedelta(minutes=minutes)
    areas = _areas(machines, config)
    return {"status": status, "generated_at": now, "time_zone": TIME_ZONE,
            "window": {"start": start.isoformat(), "end": instant(now).isoformat(), "minutes": minutes},
            "totals": _counts(machines),
            "areas": [_area(name, lines) for name, lines in areas],
            "machines": [machine for _, lines in areas for _, members in lines for machine in members]}


def _areas(machines, config):
    """(area, [(line, machines)]) in config order, then an Unassigned area by id. Sets each machine's area and line."""
    by_id = {machine["id"]: machine for machine in machines}
    placed, areas = set(), []
    for area in config:
        lines = []
        for line in area["lines"]:
            members = [by_id[name] for name in line["machines"] if name in by_id and name not in placed]
            placed.update(machine["id"] for machine in members)
            if members:
                lines.append((line["name"], members))
        if lines:
            areas.append((area["name"], lines))
    rest = sorted((machine for machine in machines if machine["id"] not in placed), key=lambda m: m["id"])
    if rest:
        areas.append((UNASSIGNED, [(None, rest)]))
    for area, lines in areas:
        for line, members in lines:
            for machine in members:
                machine.update(area=area, line=line)
    return areas


def _area(name, lines):
    members = [machine for _, line_members in lines for machine in line_members]
    worst = dict.fromkeys(SUMMARY_ORDER, 0)
    for machine in members:
        worst["Silent" if machine["reporting_status"] == "Silent" else machine["reported_state"]] += 1
    summary = " · ".join(f"{worst[key]} {key}" for key in SUMMARY_ORDER if worst[key])
    return {"name": name, "summary": f"{name} {summary}", "machine_count": len(members), "counts": _counts(members),
            "lines": [{"name": line, "machines": [machine["id"] for machine in line_members]}
                      for line, line_members in lines]}


def _counts(machines):
    """Both axes counted over the same machines; every value present, zero included."""
    return {"reported_state": {key: sum(m["reported_state"] == key for m in machines) for key in REPORTED_STATES},
            "reporting_status": {key: sum(m["reporting_status"] == key for m in machines)
                                 for key in REPORTING_STATUSES}}


def _collecting(path):
    """Whether a collector has recorded anything yet; before that Embodiq is starting up."""
    if not Path(path).exists():
        return False
    with closing(connect_readonly(path)) as db:
        return (has_table(db, "observations") and has_table(db, "collection_diagnostics")
                and db.execute("SELECT 1 FROM collection_diagnostics LIMIT 1").fetchone() is not None)


def _conveyor(db, source, endpoint, connected, start):
    values, history = {}, []
    for row in db.execute("SELECT signal, value_json, status_code, received_at FROM observations WHERE source=? "
                          "AND endpoint=? AND signal IN ('Running','FaultCode') "
                          "ORDER BY julianday(received_at), id", (source, endpoint)):
        usable = row["status_code"] is not None and row["status_code"] >> 30 == 0
        values[row["signal"]] = json.loads(row["value_json"]) if usable else None
        running, fault = values.get("Running"), values.get("FaultCode")
        history.append((row["received_at"], _reported(
            fault if type(fault) is int and fault >= 0 else None,
            running if type(running) is bool else None, None, "conveyor")))
    last = db.execute("SELECT received_at FROM observations WHERE source=? AND endpoint=? "
                      "ORDER BY julianday(received_at) DESC, id DESC LIMIT 1", (source, endpoint)).fetchone()
    return _machine("opc_ua", source, history, last[0] if last else None, connected, start)


def _robot_sources(db):
    if not has_table(db, "sparkplug_reports"):
        return []
    return db.execute("SELECT source, broker_endpoint FROM sparkplug_reports UNION SELECT source, endpoint FROM "
                      f"collection_diagnostics WHERE {MQTT_ONLY} ORDER BY 1, 2").fetchall()


def _robot(db, source, endpoint, connected, start):
    values, history = {}, []
    # Historical (store-and-forward) metrics are late reports of a claimed past, never the current state.
    for row in db.execute("SELECT m.name, m.value_json, m.is_null, r.received_at FROM sparkplug_metrics m "
                          "JOIN sparkplug_reports r ON r.id = m.report_id WHERE r.source=? AND r.broker_endpoint=? "
                          "AND m.is_historical=0 AND m.name IN ('Mode','FaultCode') "
                          "ORDER BY julianday(r.received_at), r.id, m.position", (source, endpoint)):
        values[row["name"]] = None if row["is_null"] else json.loads(row["value_json"])
        mode, fault = values.get("Mode"), values.get("FaultCode")
        word = mode if type(mode) is str else None
        history.append((row["received_at"], _reported(
            fault if type(fault) is int and fault >= 0 else None, ROBOT_MOTION.get(word), word, "robot")))
    last = db.execute("SELECT received_at FROM sparkplug_reports r WHERE source=? AND broker_endpoint=? AND ("
                      "NOT EXISTS (SELECT 1 FROM sparkplug_metrics m WHERE m.report_id=r.id) OR EXISTS ("
                      "SELECT 1 FROM sparkplug_metrics m WHERE m.report_id=r.id AND m.is_historical=0)) "
                      "ORDER BY julianday(received_at) DESC, id DESC LIMIT 1", (source, endpoint)).fetchone()
    return _machine("sparkplug", source, history, last[0] if last else None, connected, start)


def _robot_connected(coverage, source, endpoint):
    """Listening to the robot's broker with no open robot or collector gap for it."""
    scoped = lambda item: (item["source"], item["endpoint"]) == (source, endpoint)
    return (any(scoped(d) and d["kind"] == HOST_CONNECTED for d in coverage["diagnostics"])
            and not any(scoped(gap) and gap["open"] for gap in coverage["gaps"]))


def _reported(fault, moving, word, noun):
    """The reported state, fault code, motion note and display label from one machine's latest values."""
    if fault:
        state, code = "Faulted", fault
        note = {True: "still reports running", False: "reports stopped"}.get(moving)
        label = f"Faulted {fault}" + (f" · {note}" if note else "")
    else:
        state = {True: "Running", False: "Stopped"}.get(moving) if fault == 0 else None
        state, code, note = state or "Unknown", None, None
        label = state
    if word and word.lower() != state.lower() and not note:
        label += f" ({noun} says {word})"
    return {"reported_state": state, "fault_code": code, "motion_note": note, "own_word": word, "label": label}


def _machine(kind, source, history, last_heard, connected, start):
    current = history[-1][1] if history else _reported(None, None, None, "")
    since = None
    for received_at, state in reversed(history):
        if (state["reported_state"], state["fault_code"]) != (current["reported_state"], current["fault_code"]):
            break
        since = received_at
    if not connected:
        reporting = "Silent"
    elif last_heard and instant(last_heard) >= start:
        reporting = "Reporting"
    else:
        reporting = "Quiet"
    return {"id": source, "name": source, "source_kind": kind, "source_label": SOURCES[kind]["source_label"],
            **current, "since": since, "reporting_status": reporting, "last_heard": last_heard}
