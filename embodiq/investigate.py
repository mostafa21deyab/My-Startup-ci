"""Investigate read model: one machine's change, ±10 minutes around it, in lanes.

Read-only over recorded evidence, and built from the same readers as the Live board (embodiq/live_board.py), so a
mark clicked on a strip opens the same change here. All times are Embodiq's receive time; the window is centred on
the selected change and drawn only up to the check time (later evidence has not arrived yet).

Lanes (each a list in time order, clipped to the window):
- reported_state: segments as on the Live strip (our outage > Silent > what the machine said);
- fault_code: the fault code in force while the machine's state was known (0 is no active fault);
- gaps: periods the machine was not heard, with side "machine" (Silent) or "collector" (Embodiq not listening)
  and the kind of gap. Gaps are their own lane and are never filled by anything else;
- late_reports: held robot reports at their claimed (unverified) time, with the time they arrived
  (embodiq/investigate_reports.py). They sit over a gap and never fill it.
"""

from datetime import timedelta

from .live_board import (DEMO_AREAS, TIME_ZONE, _collecting, live_assessment, machine_evidence, not_listening,
                         place, status, strip)
from .investigate_reports import late_lane, raw_reports
from .store import instant

WINDOW_MINUTES = 10
GAP_STATES = {"Silent": "machine", "Not listening": "collector"}


class NotFound(LookupError):
    """The machine or its change is not in the recorded evidence."""


def investigate(path, machine_id, at, areas=DEMO_AREAS, before=None):
    """The view of one change. before (a report id from a Load more link) picks the next, older raw page."""
    moment = instant(at)
    if not machine_id or moment is None or moment.tzinfo is None:
        raise ValueError("Investigate needs a machine and a change time with a UTC offset")
    start, end = moment - timedelta(minutes=WINDOW_MINUTES), moment + timedelta(minutes=WINDOW_MINUTES)
    if not _collecting(path):
        now = live_assessment(path, False)["checked_at"]
        return _view("starting", now, start, end, None)
    now, result = machine_evidence(path)
    found = next(((machine, spans) for machine, spans in result if machine["id"] == machine_id), None)
    if found is None:
        raise NotFound(f"Machine {machine_id} not found")
    machine, spans = found
    until = min(end, instant(now))
    outages = not_listening(result, start)
    state = strip(machine, machine.pop("history"), spans, outages, start, until.isoformat())
    selected = next((s for s in state if instant(s["changed_at"]) == moment), None)
    if selected is None:
        raise NotFound(f"No change of {machine_id} at {at}")
    status(machine, spans, outages)
    place([machine], areas)
    view = _view("ok", now, start, end, until)
    view.update(
        machine={key: machine[key] for key in (
            "id", "name", "source_kind", "source_label", "area", "line", "reported_state", "label",
            "reporting_status", "last_heard", "last_reported_state", "stale")},
        selected={"machine": machine_id, "at": selected["changed_at"], "state": selected["state"],
                  "fault_code": selected["fault_code"], "label": selected["label"]},
        lanes={
            "reported_state": state,
            "fault_code": _fault_codes(state),
            "gaps": _gaps(state, spans, outages, machine_id),
            "late_reports": late_lane(path, machine_id, start, until),
        },
        reports=raw_reports(path, machine, selected["changed_at"], start, until, before))
    return view


def _view(status_, now, start, end, until):
    return {"status": status_, "generated_at": now, "time_zone": TIME_ZONE,
            "window": {"start": start.isoformat(), "end": end.isoformat(), "minutes": WINDOW_MINUTES,
                       "received_until": until.isoformat() if until else None},
            "machine": None, "selected": None, "lanes": {}}


def _fault_codes(state):
    """Fault code segments while the reported state was known: the code when Faulted, else 0."""
    codes = []
    for segment in state:
        if segment["state"] not in ("Running", "Stopped", "Faulted"):
            continue
        code = segment["fault_code"] if segment["state"] == "Faulted" else 0
        if codes and codes[-1]["end"] == segment["start"] and codes[-1]["fault_code"] == code:
            codes[-1]["end"] = segment["end"]
        else:
            codes.append({"start": segment["start"], "end": segment["end"], "fault_code": code,
                          "changed_at": segment["changed_at"]})
    return codes


def _gaps(state, spans, outages, machine_id):
    """The Silent and Embodiq-not-listening segments of the state lane, with their side, kind and whether open."""
    gaps = []
    for segment in state:
        side = GAP_STATES.get(segment["state"])
        if side is None:
            continue
        began = instant(segment["changed_at"])
        if side == "machine":
            source = next(s for s in spans if s["side"] != "collector" and instant(s["start"]) == began)
            kind, label = source["kind"], "Silent"
        else:
            source = next(o for o in outages if machine_id in o["sources"] and instant(o["start"]) == began)
            kind, label = "not_listening", source["label"]
        gaps.append({"start": segment["start"], "end": segment["end"], "began_at": segment["changed_at"],
                     "open": source["end"] is None, "side": side, "kind": kind, "label": label})
    return gaps
