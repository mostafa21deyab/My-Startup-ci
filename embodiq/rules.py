"""Declared simulator-rule interpretations, kept separate from source reports."""

import json

from .simulator import NAMESPACE


def usable_value(row):
    if row.get("status_code") is None or row["status_code"] >> 30 != 0:
        return None
    return json.loads(row["value_json"])


def downstream_interlock(observations):
    reports = {}
    for signal in ("Running", "DownstreamAvailable", "FaultCode"):
        candidates = [row for row in observations if row["signal"] == signal]
        if len(candidates) != 1:
            return None
        reports[signal] = candidates[0]
    sessions = {row.get("session_id") for row in reports.values()}
    if len(sessions) != 1 or None in sessions or any(row["namespace_uri"] != NAMESPACE for row in reports.values()):
        return None
    running, downstream, fault = (usable_value(reports[name]) for name in
                                  ("Running", "DownstreamAvailable", "FaultCode"))
    if running is not False or downstream is not False or type(fault) is not int or fault != 0:
        return None
    return {"kind": "downstream_interlock", "label": "Downstream blocked (simulator rule)",
            "detail": "Reported downstream unavailability and stopped state are consistent with the declared "
                      "simulator interlock. These are separate reports, not an atomic snapshot or a physical-cause diagnosis.",
            "evidence_ids": [row["id"] for row in reports.values()]}


def downstream_history(observations, gaps, truncated):
    if truncated:
        return []
    reports, explanations = {}, []
    session, previous_time, was_blocked = None, None, False
    for row in observations:
        time = row["received_at"]
        crosses_gap = any((previous_time is None or previous_time <= gap["start"]) and
                          gap["start"] <= time for gap in gaps)
        inside_gap = any(gap["start"] <= time and (gap["end"] is None or time < gap["end"]) for gap in gaps)
        if row.get("session_id") != session or crosses_gap:
            reports.clear()
            was_blocked = False
        session, previous_time = row.get("session_id"), time
        reports[(row["namespace_uri"], row["node_id"])] = row
        if inside_gap:
            continue
        explanation = downstream_interlock(list(reports.values()))
        if explanation and not was_blocked:
            explanations.append({**explanation, "recorded_at": time})
        was_blocked = explanation is not None
    return explanations


def counter_events(observations):
    previous, events = {}, []
    for row in observations:
        if row["signal"] != "ParcelCount":
            continue
        key = (row["namespace_uri"], row["node_id"])
        value, prior = usable_value(row), previous.get(key)
        if type(value) is not int or value < 0:
            previous.pop(key, None)
            continue
        if prior:
            if row.get("session_id") != prior.get("session_id"):
                kind, label = "counter_session", "Subscription session changed; counter continuity unverified"
            elif value < usable_value(prior):
                kind, label = "counter_reset", "Parcel counter decreased/reset; no negative throughput inferred"
            else:
                kind = None
            if kind:
                events.append({"kind": kind, "label": label, "recorded_at": row["received_at"],
                               "evidence_ids": [prior["id"], row["id"]]})
        previous[key] = row
    return events
