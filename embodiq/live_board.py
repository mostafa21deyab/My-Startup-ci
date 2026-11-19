"""Live board read model: what each machine says (Reported state) and whether we hear it (Reporting status).

Read-only over recorded evidence. One machine per source: the conveyor (OPC UA) and the robot (Sparkplug B)
map to the same machine shape. The server derives every state and label here; the page only draws them.

Reported state rules (glossary terms):
- an active (non-zero) fault code is Faulted, whatever the motion, with the motion stated as a note;
- not moving with no fault (including a robot's own `idle` or `stopped`) is Stopped, in the machine's own word;
- moving with no fault is Running;
- anything else (missing, unusable or unrecognised values) is Unknown.
Reporting status: connected with no report in the window is Quiet; connected otherwise is Reporting. Not connected
splits by side:
- collector side (Embodiq stopped, lost its broker connection or stopped heartbeating, or lost every source at once)
  is an "Embodiq not listening" interval; machines it covers are Not listening, never Silent for that reason alone;
- machine side (robot death, sequence gap, no valid birth, a lost connection to one source) is Silent on that
  machine only.
A machine that is Silent or Not listening has reported state Unknown; what it last said is kept and marked stale.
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
    now, result = machine_evidence(path, minutes)
    start = instant(now) - timedelta(minutes=minutes)
    outages = not_listening(result, start)
    for machine, spans in result:
        machine["strip"] = strip(machine, machine.pop("history"), spans, outages, start, now)
    machines = [status(machine, spans, outages) for machine, spans in result]
    ready = "ok" if any(machine["last_heard"] for machine in machines) else "no_data"
    return _board(ready, now, minutes, machines, areas, outages)


def machine_evidence(path, minutes=WINDOW_MINUTES):
    """(check time, [(machine, spans)]) for every source, read in one transaction. Each machine still carries
    its receive-ordered history and connection flag; spans are its not-connected periods with side and kind.
    Quiet is judged over the last `minutes`."""
    assessment = live_assessment(path, True)
    now = assessment["checked_at"]
    start = instant(now) - timedelta(minutes=minutes)
    collection = {(s["source"], s["endpoint"]): s["collection"]["state"] for s in assessment["sources"]}
    with closing(connect_readonly(path)) as db:
        db.execute("BEGIN")
        result = []
        for source, endpoint in db.execute(
                "SELECT source, endpoint FROM observations UNION SELECT source, endpoint FROM "
                f"collection_diagnostics WHERE {NOT_MQTT} ORDER BY source, endpoint").fetchall():
            state = collection.get((source, endpoint))
            result.append((_conveyor(db, source, endpoint, state == "connected", start),
                           _opc_spans(db, source, endpoint, state)))
        robots = _robot_sources(db)
        if robots:
            coverage = robot_coverage(path)
            for source, endpoint in robots:
                spans = [_span(gap["start"], gap["end"], "machine" if gap["scope"] == "robot" else "collector",
                               gap["cause"])
                         for gap in coverage["gaps"] if (gap["source"], gap["endpoint"]) == (source, endpoint)]
                result.append((_robot(db, source, endpoint, _robot_connected(coverage, source, endpoint), start),
                               spans))
    return now, result


def _board(status, now, minutes, machines, config, outages=()):
    start = instant(now) - timedelta(minutes=minutes)
    areas = place(machines, config)
    return {"status": status, "generated_at": now, "time_zone": TIME_ZONE,
            "window": {"start": start.isoformat(), "end": instant(now).isoformat(), "minutes": minutes},
            "not_listening": list(outages),
            "totals": _counts(machines),
            "areas": [_area(name, lines) for name, lines in areas],
            "machines": [machine for _, lines in areas for _, members in lines for machine in members]}


def _span(start, end, side, kind):
    """A period a source was not connected: "collector" (ours), "lost" (its connection) or "machine" (robot gap),
    with the kind of gap that opened it."""
    return {"start": start, "end": end, "side": side, "kind": kind}


def _opc_spans(db, source, endpoint, state):
    """Lost and collector-side spans of one OPC UA source, from its collection diagnostics in record order."""
    spans, lost, stopped, seen = [], None, None, False

    def activity_before(row_id):
        row = db.execute("SELECT recorded_at FROM collection_diagnostics WHERE source=? AND endpoint=? AND id<? "
                         "ORDER BY id DESC LIMIT 1", (source, endpoint, row_id)).fetchone()
        return row[0] if row else None

    for row in db.execute("SELECT id, kind, recorded_at FROM collection_diagnostics WHERE source=? AND endpoint=? "
                          "AND kind IN ('collector_started','connection_started','subscribed',"
                          "'coverage_interrupted','collector_stopped') ORDER BY id", (source, endpoint)).fetchall():
        kind, at = row["kind"], row["recorded_at"]
        if kind == "coverage_interrupted" and not (lost or stopped):
            lost = _span(at, None, "lost", "coverage_interrupted")
            spans.append(lost)
        elif kind == "collector_stopped":
            if lost:
                lost["end"], lost = at, None
            if not stopped:
                stopped = _span(at, None, "collector", "collector_stopped")
                spans.append(stopped)
        elif kind == "collector_started":
            if stopped:
                stopped["end"], stopped = at, None
            elif seen:  # the previous collector ended without recording a stop: unknown since its last activity
                last = activity_before(row["id"]) or at
                if lost:
                    lost["end"], lost = last, None
                spans.append(_span(last, at, "collector", "collector_stop_unrecorded"))
        elif kind == "subscribed":
            for span in (lost, stopped):
                if span:
                    span["end"] = at
            lost = stopped = None
        seen = True
    if state == "stale" and not (lost or stopped):  # Embodiq stopped heartbeating: our side, not the machine's
        last = db.execute("SELECT recorded_at FROM collection_diagnostics WHERE source=? AND endpoint=? "
                          "ORDER BY id DESC LIMIT 1", (source, endpoint)).fetchone()
        spans.append(_span(last[0], None, "collector", "heartbeat_stopped"))
    return spans


def not_listening(result, window_start):
    """Merged collector-side intervals, plus periods when every source (two or more) was unreachable at once."""
    everyone = {machine["id"] for machine, _ in result}
    pieces = [(span["start"], span["end"], {machine["id"]}) for machine, spans in result
              for span in spans if span["side"] == "collector"]
    if len(result) >= 2:
        shared = [(span["start"], span["end"]) for span in result[0][1] if span["side"] != "machine"]
        for _, spans in result[1:]:
            shared = [(max(a0, b0, key=instant), _earliest(a1, b1)) for a0, a1 in shared
                      for b0, b1 in ((span["start"], span["end"]) for span in spans if span["side"] != "machine")
                      if _before(a0, b1) and _before(b0, a1)]
        pieces += [(start, end, set(everyone)) for start, end in shared]
    merged = []
    for start, end, sources in sorted(pieces, key=lambda piece: instant(piece[0])):
        if merged and _before(start, merged[-1]["end"], strict=False):
            last = merged[-1]
            last["end"] = None if last["end"] is None or end is None else max(last["end"], end, key=instant)
            last["sources"] |= sources
        else:
            merged.append({"start": start, "end": end, "sources": set(sources)})
    outages = []
    for item in merged:
        if item["end"] is not None and instant(item["end"]) < window_start:
            continue
        scope = "" if item["sources"] == everyone else " to " + ", ".join(sorted(item["sources"]))
        until = _clock(item["end"]) if item["end"] else "now"
        outages.append({"start": item["start"], "end": item["end"], "open": item["end"] is None,
                        "sources": sorted(item["sources"]),
                        "label": f"Embodiq not listening{scope} {_clock(item['start'])}–{until}"})
    return outages


def strip(machine, history, spans, outages, window_start, now):
    """State segments over the window, in receive time. Our outage wins over a Silent period, which wins over
    what the machine last said; nothing is drawn before its first report. Each segment keeps changed_at, when
    that state began (unclipped), so a click can open that change."""
    end = instant(now)
    text = {}

    def at(moment):
        if moment is None:
            return end
        point = instant(moment)
        text.setdefault(point, moment)
        return point

    said = []  # (start, changed_at, state) per change of reported state
    for received_at, state in history:
        key = (state["reported_state"], state["fault_code"])
        if not said or said[-1][2]["key"] != key:
            said.append((at(received_at), received_at, {**state, "key": key}))
    silent = [(at(s["start"]), at(s["end"]), s["start"]) for s in spans if s["side"] != "collector"]
    ours = [(at(o["start"]), at(o["end"]), o["start"]) for o in outages if machine["id"] in o["sources"]]
    points = sorted({window_start, end, *(p for p, _, _ in said),
                     *(p for a, b, _ in silent + ours for p in (a, b))})
    points = [p for p in points if window_start <= p <= end]
    segments = []
    for a, b in zip(points, points[1:]):
        cover = lambda intervals: next((i for i in intervals if i[0] <= a < i[1]), None)
        if outage := cover(ours):
            piece = {"state": "Not listening", "fault_code": None, "label": "Embodiq not listening",
                     "changed_at": outage[2]}
        elif gap := cover(silent):
            piece = {"state": "Silent", "fault_code": None, "label": "Silent", "changed_at": gap[2]}
        elif last := next((s for s in reversed(said) if s[0] <= a), None):
            state = last[2]
            piece = {"state": state["reported_state"], "fault_code": state["fault_code"], "label": state["label"],
                     "changed_at": last[1]}
        else:
            continue
        if segments and segments[-1]["end"] == a and all(segments[-1][k] == piece[k] for k in piece):
            segments[-1]["end"] = b
        else:
            segments.append({**piece, "start": a, "end": b})
    for segment in segments:
        for edge in ("start", "end"):
            point = segment[edge]
            segment[edge] = now if point == end else text.get(point, point.isoformat())
    return segments


def _before(a, b, strict=True):
    """Whether time a is before b; None is an open end, after every time."""
    if b is None:
        return True
    return instant(a) < instant(b) if strict else instant(a) <= instant(b)


def _earliest(a, b):
    return b if a is None else a if b is None else min(a, b, key=instant)


def _clock(moment):
    return instant(moment).strftime("%H:%M:%S")


def status(machine, spans, outages):
    """A connected machine keeps its status; any other is Not listening (our outage) or Silent, and stale."""
    if machine.pop("connected"):
        return machine
    ours = next((o for o in outages if o["open"] and machine["id"] in o["sources"]), None)
    own = next((span for span in reversed(spans) if span["end"] is None), None)
    last = machine["last_reported_state"]
    word = "Embodiq not listening" if ours else "Silent"
    machine.update(reported_state="Unknown", fault_code=None, motion_note=None, own_word=None,
                   reporting_status="Not listening" if ours else "Silent", stale=last is not None,
                   since=(ours or own or {}).get("start"),
                   label=f"{word} · last said {last} · stale" if last else f"{word} · no reports yet")
    return machine


def place(machines, config):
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
    reporting = "Reporting" if last_heard and instant(last_heard) >= start else "Quiet"
    return {"id": source, "name": source, "source_kind": kind, "source_label": SOURCES[kind]["source_label"],
            **current, "since": since, "reporting_status": reporting, "last_heard": last_heard,
            "last_reported_state": current["reported_state"] if last_heard else None, "stale": False,
            "connected": connected, "history": history}
