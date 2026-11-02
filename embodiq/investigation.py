"""Present recorded evidence without converting missing coverage into a stop."""

from datetime import datetime, timedelta, timezone
import json

from .collector import HEARTBEAT_INTERVAL
from .store import live_evidence, recorded_time, recorded_window, utc_now
from .rules import command_feedback_mismatch, counter_events, downstream_history, downstream_interlock, feedback_history

LIVENESS_EXPIRY = 6


def live_assessment(path, available):
    checked_at = utc_now()
    now = parse_time(checked_at)
    sources = []
    for evidence in live_evidence(path) if available else []:
        event, heartbeat = evidence["event"], evidence["heartbeat"]
        source = {"source": evidence["source"], "endpoint": evidence["endpoint"],
                  "session_id": event.get("session_id") if event else None,
                  "collection": {"state": "unavailable", "label": "Collector status unavailable",
                                 "last_heartbeat_at": heartbeat["recorded_at"] if heartbeat else None},
                  "machine": unknown_machine("No usable monitored session", "unavailable")}
        if event and event["kind"] in ("coverage_interrupted", "collector_stopped"):
            lost = event["kind"] == "coverage_interrupted"
            source["collection"].update(state="lost" if lost else "stopped",
                                        label="Connection lost (reported)" if lost else "Collector stopped (reported)")
        elif source["session_id"]:
            age = (now - parse_time(heartbeat["recorded_at"])).total_seconds() if heartbeat else None
            event_age = (now - parse_time(event["recorded_at"])).total_seconds()
            if event["kind"] == "subscribed" and age is not None and 0 <= age <= LIVENESS_EXPIRY:
                source["collection"].update(state="connected", label="Connected (monitored)")
                source["machine"] = reported_machine(evidence["observations"], checked_at)
            elif event["kind"] in ("connection_started", "subscribed") and heartbeat is None and 0 <= event_age <= LIVENESS_EXPIRY:
                source["collection"].update(state="connecting", label="Awaiting subscription monitoring")
            else:
                source["collection"].update(state="stale", label="Collector status out of date")
        sources.append(source)
    return {"checked_at": checked_at, "heartbeat_interval_seconds": HEARTBEAT_INTERVAL,
            "expiry_seconds": LIVENESS_EXPIRY, "sources": sources}


def unknown_machine(detail, reason):
    return {"state": "unknown", "label": "Unknown", "reason": reason,
            "detail": detail, "evidence_ids": []}


def reported_machine(observations, checked_at):
    reports, conflicting = {}, False
    for name in ("Running", "FaultCode"):
        candidates = [row for row in observations if row["signal"] == name]
        if len(candidates) > 1:
            conflicting = True
        elif candidates:
            reports[name] = candidates[0]
    def usable(row):
        return row.get("status_code") is not None and row["status_code"] >> 30 == 0
    fault = json.loads(reports["FaultCode"]["value_json"]) if "FaultCode" in reports else None
    running = json.loads(reports["Running"]["value_json"]) if "Running" in reports else None
    if type(fault) is int and fault > 0 and usable(reports["FaultCode"]):
        running_state = ("running" if running else "stopped") if (
            type(running) is bool and usable(reports["Running"])) else "unknown"
        detail = "A reported fault does not identify its physical cause."
        if running_state == "unknown":
            detail += " Running state is unknown because its report is missing, ambiguous or unusable."
        return {"state": "fault", "label": "Fault reported", "fault_code": fault,
                "running_state": running_state, "detail": detail,
                "evidence_ids": [reports["FaultCode"]["id"]]}
    if conflicting:
        return unknown_machine("Multiple signal identities require review", "conflicting_evidence")
    if any(not usable(row) or json.loads(row["value_json"]) is None for row in reports.values()):
        return unknown_machine("Bad, uncertain or missing values require review", "unusable_evidence")
    if fault is not None and (type(fault) is not int or fault < 0):
        return unknown_machine("Fault code value requires review", "unusable_evidence")
    if running is None or fault is None:
        return unknown_machine("Awaiting usable machine data from this subscription", "awaiting_data")
    if type(running) is not bool:
        return unknown_machine("Running value requires review", "unusable_evidence")
    interlock = downstream_interlock(observations)
    if interlock:
        return {"state": "blocked", **{key: interlock[key] for key in ("label", "detail", "evidence_ids")}}
    mismatch = command_feedback_mismatch(observations, checked_at)
    if mismatch:
        return {"state": "mismatch", **{key: mismatch[key] for key in ("label", "detail", "evidence_ids")}}
    return {"state": "running" if running else "stopped",
            "label": "Running (reported)" if running else "Stopped (reported)",
            "detail": "Reported state; a stopped report alone does not establish failure.",
            "evidence_ids": [reports["Running"]["id"], reports["FaultCode"]["id"]]}


def parse_time(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise ValueError("Use an ISO timestamp with a timezone") from None
    if parsed.tzinfo is None:
        raise ValueError("Use an ISO timestamp with a timezone")
    return parsed.astimezone(timezone.utc)


def recorded_investigation(path, available, start=None, end=None, limit=500):
    if not 1 <= limit <= 2000:
        raise ValueError("Evidence limit must be between 1 and 2000")
    end_time = parse_time(end or (recorded_time(path) if available else None) or utc_now())
    start_time = parse_time(start) if start else end_time - timedelta(minutes=15)
    if not start and available:
        earliest = recorded_time(path, latest=False)
        if earliest and parse_time(earliest) <= end_time:
            start_time = max(start_time, parse_time(earliest))
    if start_time > end_time:
        raise ValueError("Evidence window start must not be after its end")
    start, end = start_time.isoformat(), end_time.isoformat()
    rows = recorded_window(path, start, end, limit) if available else {
        "observations": [], "collection_diagnostics": [], "context": [], "truncated": False}
    sources = {}

    def source_for(row):
        key = (row["source"], row["endpoint"])
        return sources.setdefault(key, {"source": key[0], "endpoint": key[1],
                                       "observations": [], "diagnostics": [], "gaps": []})

    for row in rows["observations"]:
        source_for(row)["observations"].append(row)
    for row in rows["collection_diagnostics"]:
        source_for(row)["diagnostics"].append(row)
    for row in rows["context"]:
        source_for(row)
    for source in sources.values():
        events = [row for row in rows["context"] + source["diagnostics"]
                  if (row["source"], row["endpoint"]) == (source["source"], source["endpoint"])]
        opened = None
        for event in sorted(events, key=lambda row: (parse_time(row["recorded_at"]), row["id"])):
            if event["kind"] in ("coverage_interrupted", "collector_stopped", "collector_started"):
                if opened is None:
                    opened = event["recorded_at"]
            elif event["kind"] == "subscribed" and opened is not None:
                source["gaps"].append(gap(opened, event["recorded_at"], start, end))
                opened = None
        if opened is not None:
            source["gaps"].append(gap(opened, None, start, end))
        source["explanations"] = downstream_history(source["observations"], source["gaps"], rows["truncated"])
        source["explanations"] += feedback_history(source["observations"], source["gaps"], rows["truncated"],
                                                   source["diagnostics"], LIVENESS_EXPIRY)
        source["explanations"].sort(key=lambda item: parse_time(item["recorded_at"]))
        source["counter_events"] = counter_events(source["observations"])
    return {"mode": "recorded", "window": {"start": start, "end": end, "limit": limit,
            "truncated": rows["truncated"], "clock": "collector receive / diagnostic time"},
            "sources": list(sources.values()),
            "limitations": ["Recorded evidence does not establish current collector or machine health.",
                            "Interruption boundaries are detection times, not exact physical event times.",
                            "Subscription restoration is not proof of complete observation coverage."]}


def gap(start, end, window_start, window_end):
    return {"start": start, "end": end, "machine_state": "unknown",
            "visible_start": max(start, window_start), "visible_end": min(end or window_end, window_end),
            "clipped_start": parse_time(start) < parse_time(window_start), "open": end is None}
