"""Declared simulator-rule interpretations, kept separate from source reports."""

import json
from datetime import datetime

from .simulator import NAMESPACE

FEEDBACK_SETTLING_SECONDS = 2


def usable_value(row):
    if row.get("status_code") is None or row["status_code"] >> 30 != 0:
        return None
    return json.loads(row["value_json"])


def same_session_reports(observations, signals):
    """Select one report per required signal from one known simulator session."""
    reports = {}
    for signal in signals:
        candidates = [row for row in observations if row["signal"] == signal]
        if len(candidates) != 1:
            return None
        reports[signal] = candidates[0]
    sessions = {row.get("session_id") for row in reports.values()}
    if len(sessions) != 1 or None in sessions or any(row["namespace_uri"] != NAMESPACE for row in reports.values()):
        return None
    return reports


def downstream_interlock(observations):
    reports = same_session_reports(observations, ("Running", "DownstreamAvailable", "FaultCode"))
    if reports is None:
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
    return recorded_explanations(observations, gaps, truncated,
                                 lambda reports, at: downstream_interlock(reports))


def recorded_explanations(observations, gaps, truncated, evaluate, diagnostics=(), monitoring_expiry=None):
    """Replay contiguous reports and optional actual collector monitoring records."""
    if truncated:
        return []
    reports, explanations = {}, []
    session, previous_time, last_heartbeat, was_matching = None, None, None, False
    events = [(row["received_at"], 0, row["id"], row) for row in observations]
    events += [(row["recorded_at"], 1, row["id"], row) for row in diagnostics
               if row["kind"] == "collector_heartbeat"]
    for time, is_heartbeat, _, row in sorted(events):
        crosses_gap = any((previous_time is None or previous_time <= gap["start"]) and
                          gap["start"] <= time for gap in gaps)
        inside_gap = any(gap["start"] <= time and (gap["end"] is None or time < gap["end"]) for gap in gaps)
        monitoring_expired = (monitoring_expiry is not None and last_heartbeat is not None and
                              (datetime.fromisoformat(time) - datetime.fromisoformat(last_heartbeat)).total_seconds()
                              > monitoring_expiry)
        if row.get("session_id") != session or crosses_gap or monitoring_expired:
            reports.clear()
            was_matching, last_heartbeat = False, None
        session, previous_time = row.get("session_id"), time
        if not is_heartbeat:
            reports[(row["namespace_uri"], row["node_id"])] = row
        if inside_gap:
            continue
        if is_heartbeat:
            last_heartbeat = time
        if monitoring_expiry is not None and last_heartbeat is None:
            continue
        explanation = evaluate(list(reports.values()), time)
        if explanation and not was_matching:
            explanation = {**explanation, "recorded_at": time}
            if monitoring_expiry is not None:
                if is_heartbeat:
                    explanation["diagnostic_ids"] = [row["id"]]
                    explanation["timing_basis"] = "Collector monitoring record; not an additional machine observation."
                else:
                    explanation["evidence_ids"] = list(dict.fromkeys([*explanation["evidence_ids"], row["id"]]))
            explanations.append(explanation)
        was_matching = explanation is not None
    return explanations


def command_feedback_mismatch(observations, at):
    """Interpret delivered reports after a conservative receive-time settling window."""
    reports = same_session_reports(observations, ("RunCommand", "MotorFeedback", "Running", "FaultCode", "DownstreamAvailable"))
    if reports is None:
        return None
    values = {name: usable_value(row) for name, row in reports.items()}
    if (values["RunCommand"] is not True or values["MotorFeedback"] is not False
            or values["Running"] is not False or values["DownstreamAvailable"] is not True
            or type(values["FaultCode"]) is not int or values["FaultCode"] != 0):
        return None
    delivered = max(datetime.fromisoformat(reports[name]["received_at"])
                    for name in ("RunCommand", "MotorFeedback", "Running"))
    if (datetime.fromisoformat(at) - delivered).total_seconds() < FEEDBACK_SETTLING_SECONDS:
        return None
    return {"kind": "command_feedback_mismatch", "label": "Command / feedback mismatch (simulator rule)",
            "detail": "A run command is reported with MotorFeedback=false and Running=false after the "
                      "declared two-second receive-time settling window. The exact physical cause is unknown; "
                      "these separate reports do not establish an atomic snapshot or a mechanical failure.",
            "settling_seconds": FEEDBACK_SETTLING_SECONDS,
            "evidence_ids": [row["id"] for row in reports.values()]}


def feedback_history(observations, gaps, truncated, diagnostics, monitoring_expiry):
    return recorded_explanations(observations, gaps, truncated, command_feedback_mismatch,
                                 diagnostics, monitoring_expiry)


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
