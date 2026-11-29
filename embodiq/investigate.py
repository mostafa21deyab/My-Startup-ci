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

Close in time: other machines' changes received within ±NEARBY_SECONDS of the selected change, each with a signed
offset by arrival (Embodiq receive time only; publisher-asserted times are never used to order), a time-unverified
flag when a robot is involved, and the fixed caveat. Embodiq's own outage is not a machine's change, so it is not
listed. A ±NEARBY_SECONDS zoom gives the state segments of the selected and listed machines.
"""

from datetime import timedelta
from urllib.parse import urlencode

from .live_board import (DEMO_AREAS, FAULTED, GAP_WORDS, NOT_LISTENING, RUNNING, SILENT, STOPPED, TIME_ZONE, clock,
                         collecting, live_assessment, machine_evidence, not_listening, place, status, strip)
from .investigate_reports import late_lane, machine_late_reports, raw_reports
from .store import instant
from .timeline import NEARBY_SECONDS

WINDOW_MINUTES = 10
GAP_STATES = {SILENT: "machine", NOT_LISTENING: "collector"}
CLOSE_CAVEAT = "Close in time; cause not established."
UNVERIFIED_KINDS = {"sparkplug": "robot time unverified"}


class NotFound(LookupError):
    """The machine or its change is not in the recorded evidence."""


def investigate(path, machine_id, at, areas=DEMO_AREAS, before=None):
    """The view of one change. before (a report id from a Load more link) picks the next, older raw page."""
    moment = instant(at)
    if not machine_id or moment is None or moment.tzinfo is None:
        raise ValueError("Investigate needs a machine and a change time with a UTC offset")
    start, end = moment - timedelta(minutes=WINDOW_MINUTES), moment + timedelta(minutes=WINDOW_MINUTES)
    if not collecting(path):
        now = live_assessment(path, False)["checked_at"]
        return _view("starting", now, start, end, None)
    now, evidence = machine_evidence(path)
    found = next(((machine, spans) for machine, spans in evidence if machine["id"] == machine_id), None)
    if found is None:
        raise NotFound(f"Machine {machine_id} not found")
    machine, spans = found
    until = min(end, instant(now))
    outages = not_listening(evidence, start)
    history = machine.pop("history")
    state = strip(machine, history, spans, outages, start, until.isoformat())
    selected = next((s for s in state if instant(s["changed_at"]) == moment), None)
    if selected is None:
        raise NotFound(f"No change of {machine_id} at {at}")
    others = [(other, other.pop("history"), other_spans) for other, other_spans in evidence
              if other["id"] != machine_id]
    close = _close_in_time(machine, history, spans, others, outages, moment, start, until, areas)
    status(machine, spans, outages)
    place([machine], areas)
    late, late_page = machine_late_reports(path, machine)  # read once, for the lane and the raw rows
    lane = late_lane(late, start, until)
    view = _view("ok", now, start, end, until)
    view.update(
        machine={key: machine[key] for key in (
            "id", "name", "source_kind", "source_label", "area", "line", "place", "reported_state", "label",
            "reporting_status", "reporting_label", "last_heard", "last_reported_state", "stale")},
        selected={"machine": machine_id, "at": selected["changed_at"], "state": selected["state"],
                  "fault_code": selected["fault_code"], "label": selected["label"]},
        lanes={
            "reported_state": state,
            "fault_code": _fault_codes(state),
            "gaps": gap_lane(state, spans, outages, machine_id),
            "late_reports": lane,
        },
        late_reports=late_page,
        reports=raw_reports(path, machine, selected["changed_at"], start, until, late, lane, before),
        close_in_time=close)
    return view


def _view(status_, now, start, end, until):
    return {"status": status_, "generated_at": now, "time_zone": TIME_ZONE,
            "window": {"start": start.isoformat(), "end": end.isoformat(), "minutes": WINDOW_MINUTES,
                       "received_until": until.isoformat() if until else None},
            "machine": None, "selected": None, "lanes": {}, "close_in_time": None}


def _close_in_time(machine, history, spans, others, outages, moment, start, until, areas):
    """Other machines' changes within ±NEARBY_SECONDS by arrival, and the zoom strip around the cursor."""
    near = timedelta(seconds=NEARBY_SECONDS)
    neighbours = []
    for other, other_history, other_spans in others:
        seen = set()
        for segment in strip(other, other_history, other_spans, outages, start, until.isoformat()):
            changed = instant(segment["changed_at"])
            if segment["state"] == NOT_LISTENING or changed < start or abs(changed - moment) > near:
                continue
            if (changed, segment["state"]) in seen:
                continue
            seen.add((changed, segment["state"]))
            offset = round((changed - moment).total_seconds(), 3)
            note = next((UNVERIFIED_KINDS[k] for k in (machine["source_kind"], other["source_kind"])
                         if k in UNVERIFIED_KINDS), None)
            neighbours.append({
                "machine": other["id"], "name": other["name"], "source_label": other["source_label"],
                "at": segment["changed_at"], "state": segment["state"], "fault_code": segment["fault_code"],
                "label": segment["label"], "offset_seconds": offset, "offset": _offset(changed - moment),
                "time_unverified": note is not None, "time_note": note,
                "raw": "/investigate?" + urlencode({"machine": other["id"], "at": segment["changed_at"],
                                                     "tab": "raw"}),
                "_t": changed})
    neighbours.sort(key=lambda n: (n["_t"], n["machine"]))
    for neighbour in neighbours:
        del neighbour["_t"]
    listed = [m for m, _, _ in others if any(n["machine"] == m["id"] for n in neighbours)]
    place(listed, areas)
    areas_by_id = {m["id"]: m["area"] for m in listed}
    for neighbour in neighbours:
        neighbour["area"] = areas_by_id[neighbour["machine"]]
    zoom_start, zoom_end = moment - near, moment + near
    zoom_until = min(zoom_end, until)
    zoom = [{"id": machine["id"], "name": machine["name"], "selected": True,
             "segments": strip(machine, history, spans, outages, zoom_start, zoom_until.isoformat())}]
    zoom += [{"id": m["id"], "name": m["name"], "selected": False,
              "segments": strip(m, h, s, outages, zoom_start, zoom_until.isoformat())}
             for m, h, s in others if m in listed]
    return {"seconds": NEARBY_SECONDS, "caveat": CLOSE_CAVEAT, "order": "by arrival (Embodiq receive time)",
            "neighbours": neighbours,
            "zoom": {"start": zoom_start.isoformat(), "end": zoom_end.isoformat(),
                     "received_until": zoom_until.isoformat(), "machines": zoom}}


def _offset(delta):
    """Signed offset by arrival, rounded half away from zero to 0.1 s (exact microseconds, no float ties)."""
    micro = delta // timedelta(microseconds=1)
    tenths = (abs(micro) + 50_000) // 100_000
    if tenths == 0:
        return "0.0 s by arrival"
    return ("+" if micro > 0 else "\u2212") + f"{tenths / 10:.1f} s by arrival"


def _fault_codes(state):
    """Fault code segments while the reported state was known: the code when Faulted, else 0."""
    codes = []
    for segment in state:
        if segment["state"] not in (RUNNING, STOPPED, FAULTED):
            continue
        code = segment["fault_code"] if segment["state"] == FAULTED else 0
        if codes and codes[-1]["end"] == segment["start"] and codes[-1]["fault_code"] == code:
            codes[-1]["end"] = segment["end"]
        else:
            codes.append({"start": segment["start"], "end": segment["end"], "fault_code": code,
                          "changed_at": segment["changed_at"]})
    return codes


def gap_lane(state, spans, outages, machine_id):
    """The Silent and Embodiq-not-listening segments of the state lane, with their side, kind, whether open, and the
    words the page shows for them."""
    gaps = []
    for segment in state:
        side = GAP_STATES.get(segment["state"])
        if side is None:
            continue
        began = instant(segment["changed_at"])
        if side == "machine":
            source = next(s for s in spans if s["side"] != "collector" and instant(s["start"]) == began)
            kind = source["kind"]
            until = "now" if source["end"] is None else clock(segment["end"])
            label = f"{SILENT} · {GAP_WORDS.get(kind, kind)} {clock(segment['changed_at'])}–{until}"
        else:
            source = next(o for o in outages if machine_id in o["sources"] and instant(o["start"]) == began)
            kind, label = "not_listening", source["label"]
        gaps.append({"start": segment["start"], "end": segment["end"], "began_at": segment["changed_at"],
                     "open": source["end"] is None, "side": side, "kind": kind, "label": label})
    return gaps
