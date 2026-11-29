"""Scorecard: after a run ends, each injected fault is measured against what Embodiq showed.

The truth is read only through `truth.read_run`. Before any run (`LookupError`) and while the run is live
(`RunStillLive`) there is no scorecard; the dashboard then answers like an unknown route. Values are measured
only, never compared with a pass target.

The scorecard is a list of sections, one per layer. Each section is a function `section(run) -> dict` listed in
`SECTIONS`. To add a layer (healthy baseline, likely causes, early warning, case memory, writer, follow-up), write one
function and append it to `SECTIONS`. The page renders any section from this shape:

    {"id": "incident-episodes", "title": "...", "note": "..." or None,
     "measures": [{"label": "Missed", "value": 0, "unit": None}],          # whole-run values
     "columns": [{"key": "fault", "label": "Injected fault", "unit": None}],  # unit "h", "%", "time" ...
     "rows": [{"fault": "A1", ...}]}                                         # raw values; None shows as "–"

`Run` gives a section the ended run's truth, the incident episodes, and which incident episode (if any) was
opened for each injected fault, so later layers score the same incident episode.
"""

from datetime import datetime, timedelta
from functools import cached_property
from html import escape
from pathlib import Path
from statistics import median

from . import inferences
from .inferences import evaluated_up_to, read_inferences
from .packaging import PALLETIZER, PNEUMATIC, STATIONS
from .simulators import LABEL
from .truth import read_run

# Incident kinds that count as Embodiq showing a machine condition. Coverage episodes are about collection.
DETECTING_KINDS = ("fault", "rule")


def at(iso):
    return datetime.fromisoformat(iso)


def source_of(station):
    """The evidence source id of a packaging-cell station."""
    return PALLETIZER["source"] if station == "palletizer" else STATIONS[station]["source"]


def affected_sources(station):
    """Where a fault on this station can show: an air-line fault acts on every pneumatic station through the
    shared air line, so it is one fault that either station's incident episode detects."""
    stations = (station, *PNEUMATIC) if station == "air-line" else (station,)
    return {source_of(name) for name in stations}


class Run:
    """One ended run, as the sections see it."""

    def __init__(self, truth, workflow, evidence_path, inference_path=None):
        self.truth, self.workflow, self.evidence_path = truth, workflow, evidence_path
        self.inference_path = inference_path or workflow.inference_path
        self.faults = truth["injected_faults"]

    def deviations(self, model_id):
        """Deviations one model inferred during the run, oldest first."""
        start, end = at(self.truth["started_at"]), at(self.truth["ended_at"])
        return [d for d in read_inferences(self.inference_path, kind="deviation", model_id=model_id, limit=100000)
                if start <= at(d["started_at"]) <= end]

    @cached_property
    def incidents(self):
        """Incident episodes that show a machine condition and opened during the run, oldest first."""
        start, end = at(self.truth["started_at"]), at(self.truth["ended_at"])
        return sorted((i for i in self.workflow.view()["incidents"]
                       if i["kind"] in DETECTING_KINDS and start <= at(i["recorded_at"]) <= end),
                      key=lambda i: at(i["recorded_at"]))

    def explains(self, fault, incident):
        """The incident episode opened on a station the fault acts on, while it acted (from its start until
        maintenance repaired it, if it did)."""
        opened = at(incident["recorded_at"])
        return (incident["source"] in affected_sources(fault["station"]) and opened >= at(fault["began_at"])
                and (fault["repaired_at"] is None or opened <= at(fault["repaired_at"])))

    @cached_property
    def matches(self):
        """Injected fault id -> the first incident episode it explains, or None. Each incident episode is
        credited to one injected fault at most, so each fault of a multi-fault scenario keeps its own."""
        claimed, result = set(), {}
        for fault in self.faults:
            result[fault["id"]] = next((i for i in self.incidents if i["id"] not in claimed
                                        and self.explains(fault, i)), None)
            if result[fault["id"]]:
                claimed.add(result[fault["id"]]["id"])
        return result

    @cached_property
    def explained(self):
        """Incident episodes some injected fault explains: the matched ones, plus the other stations' episodes
        of a fault that stops several at once (an air-line fault)."""
        shared = [f for f in self.faults if f["station"] == "air-line" and self.matches[f["id"]]]
        return ({i["id"] for i in self.matches.values() if i}
                | {i["id"] for fault in shared for i in self.incidents if self.explains(fault, i)})

    def machine_hours(self, fault, iso):
        """Machine hours at a wall-clock time, from the fault's start and the run's time compression."""
        seconds = (at(iso) - at(fault["began_at"])).total_seconds()
        return fault["began_machine_hours"] + seconds * self.truth["compression"] / 3600


def column(key, label, unit=None):
    return {"key": key, "label": label, "unit": unit}


def measure(label, value, unit=None):
    return {"label": label, "value": value, "unit": unit}


def incident_episodes(run):
    """Was an incident episode opened for each injected fault, and how many machine hours after it began."""
    rows = []
    for fault in run.faults:
        incident = run.matches[fault["id"]]
        opened = run.machine_hours(fault, incident["recorded_at"]) if incident else None
        rows.append({"fault": fault["id"], "known_cause": fault["known_cause"], "component": fault["component"],
                     "began_machine_hours": fault["began_machine_hours"], "began_at": fault["began_at"],
                     "result": "Detected" if incident else "Missed",
                     "incident_episode": incident["id"] if incident else None,
                     "incident_title": incident["title"] if incident else None,
                     "incident_machine_hours": round(opened, 2) if incident else None,
                     "hours_to_incident": round(opened - fault["began_machine_hours"], 2) if incident else None})
    detected = sum(row["result"] == "Detected" for row in rows)
    return {"id": "incident-episodes", "title": "Injected faults vs incident episodes",
            "note": "Machine hours at an incident episode are converted from its receive time with the run's "
                    "time compression.",
            "measures": [measure("Injected faults", len(rows)), measure("Detected as an incident episode", detected),
                         measure("Missed", len(rows) - detected),
                         measure("Incident episodes with no injected fault",
                                 sum(i["id"] not in run.explained for i in run.incidents))],
            "columns": [column("fault", "Injected fault"), column("known_cause", "Known cause"),
                        column("component", "Component"), column("began_machine_hours", "Began", "h"),
                        column("began_at", "Began at", "time"), column("result", "Incident episode"),
                        column("incident_title", "Opened as"), column("incident_machine_hours", "Opened", "h"),
                        column("hours_to_incident", "Time to incident episode", "h")],
            "rows": rows}


def deviation_sources(fault):
    """Where an injected fault can show as a deviation: the stations it acts on, plus the shared air line for a
    pneumatic station."""
    air = {STATIONS["air-line"]["source"]} if fault["station"] in PNEUMATIC else set()
    return affected_sources(fault["station"]) | air


def acting(fault, iso):
    """The fault acted at this time: from its start until maintenance repaired it, if it did."""
    return at(fault["began_at"]) <= at(iso) and (fault["repaired_at"] is None or at(iso) <= at(fault["repaired_at"]))


def shown_at(deviation):
    """When a deviation could first be shown live: the receive time of the report that declared it."""
    return deviation["payload"]["declared_at"]


def baseline_section(model_id, section_id, title):
    """A section scoring one deviation model: for each injected fault, its first deviation on an affected source
    after the fault began, and the lead time to the fault's incident episode. A deviation no injected fault
    explains (on no affected source, or not while the fault acted) is a false deviation."""

    def section(run):
        deviations, credited, rows = run.deviations(model_id), set(), []
        for fault in run.faults:
            sources = deviation_sources(fault)
            mine = sorted((d for d in deviations if d["source"] in sources and acting(fault, d["started_at"])),
                          key=lambda d: at(shown_at(d)))
            credited.update(d["id"] for d in mine)
            first, incident = (mine or [None])[0], run.matches[fault["id"]]
            seen = run.machine_hours(fault, shown_at(first)) if first else None
            opened = run.machine_hours(fault, incident["recorded_at"]) if incident else None
            rows.append({"fault": fault["id"], "known_cause": fault["known_cause"],
                         "began_machine_hours": fault["began_machine_hours"],
                         "deviation_source": first["source"] if first else None,
                         "deviation_signal": first["subject"] if first else None,
                         "deviation_at": shown_at(first) if first else None,
                         "deviation_machine_hours": round(seen, 2) if first else None,
                         "hours_to_deviation": round(seen - fault["began_machine_hours"], 2) if first else None,
                         "incident_machine_hours": round(opened, 2) if incident else None,
                         "lead_hours": round(opened - seen, 2) if first and incident else None})
        early = sum(row["lead_hours"] is not None and row["lead_hours"] > 0 for row in rows)
        return {"id": section_id, "title": title,
                "note": "Lead time is machine hours from when the first deviation was declared (the report that "
                        "made it a deviation, so from when it could be shown live, not its first report outside "
                        "healthy) to the incident episode. A false "
                        "deviation is one no injected fault explains: not on the fault's station or its air line, "
                        "or not while the fault acted.",
                "measures": [measure("Deviations", len(deviations)),
                             measure("Injected faults with a deviation before their incident episode", early),
                             measure("False deviations", sum(d["id"] not in credited for d in deviations))],
                "columns": [column("fault", "Injected fault"), column("known_cause", "Known cause"),
                            column("began_machine_hours", "Began", "h"),
                            column("deviation_source", "First deviation on"),
                            column("deviation_signal", "Signal"), column("deviation_at", "Deviation at", "time"),
                            column("deviation_machine_hours", "Deviation", "h"),
                            column("hours_to_deviation", "Time to deviation", "h"),
                            column("incident_machine_hours", "Incident episode", "h"),
                            column("lead_hours", "Lead time", "h")],
                "rows": rows}

    return section


def recorded_fault_section(truth, deviations, kind, section_id="recorded-faults", title=None, noun="deviation",
                           covered=None, early_hours=None):
    """One method (deviations, or early warnings with `noun` "early warning") against the recorded faults of
    one kind in a replayed public dataset (#66, #67), read after the run ended (`truth.read_run`). Times are the
    replay clock's. A deviation or warning counts from when it could be shown: a deviation when declared, a warning when opened.
    - A fault's scored window runs from when it was out of spec (else when it began) to when it stopped the machine
      (else until it was repaired, or the run's end).
    - Hit: a deviation or warning inside the window; the delay is seconds from the window's start to the first one, the lead
      seconds from it to the stop (when the source states one).
    - Miss: none inside it. Not scored: a fault the time split cut (it began before this part, or went on after it),
      or, with `covered`, one with no observations in its window (the source was silent throughout).
    - False positive: outside every window. With `early_hours`, one in the hours before a window's start is also
      counted on its own line (real wear may have been seen early); it stays a false positive.
    - Healthy hours: time with observations (`covered` (start, end) spans; default the whole run) outside every
      recorded fault of this kind (began to repaired or stop).
    Recorded faults of other kinds (other components) are context: a deviation or warning they cause counts as false here."""
    start = at(truth["machine_start"])
    end = start + timedelta(seconds=truth["run_seconds"])
    faults = [f for f in truth["recorded_faults"] if f["kind"] == kind]
    limit = lambda f: at(f["stop_at"]) if f.get("stop_at") else at(f["repaired_at"]) if f["repaired_at"] else end
    windows = [(f, at(f.get("out_of_spec_at") or f["began_at"]), limit(f)) for f in faults]
    acted = [(at(f["began_at"]), at(f["repaired_at"]) if f["repaired_at"] else limit(f)) for f in faults]
    declared = sorted(((at(d["payload"].get("declared_at") or d["started_at"]), d) for d in deviations),
                      key=lambda item: item[0])
    rows = []
    for fault, began, ended in windows:
        first = next(((when, d) for when, d in declared if began <= when < ended), None)
        cut = bool(fault["params"].get("clipped"))
        unseen = covered is not None and not any(a < ended and b > began for a, b in covered)
        scored = not (cut or unseen)
        stop = at(fault["stop_at"]) if fault.get("stop_at") else None
        outcome = "not_scored_cut" if cut else "not_scored_unseen" if unseen else "hit" if first else "miss"
        rows.append({"fault": fault["id"], "where": fault["where"], "began_at": fault["began_at"],
                     "repaired_at": fault["repaired_at"], "scored": scored, "outcome": outcome,
                     "result": RECORDED_RESULTS[outcome],
                     "deviation_at": first[0].isoformat() if first else None,
                     "deviation_signal": first[1]["subject"] if first else None,
                     "delay_seconds": round((first[0] - began).total_seconds(), 3) if first and scored else None})
        if stop is not None:
            rows[-1]["lead_seconds"] = round((stop - first[0]).total_seconds(), 3) if first and scored else None
    false = [(when, d) for when, d in declared if not any(began <= when < ended for _, began, ended in windows)]
    spans = covered if covered is not None else [(start, end)]
    observed = sum((min(b, end) - max(a, start)).total_seconds() for a, b in spans if b > a)
    in_faults = sum(max(0.0, (min(b, f_end, end) - max(a, f_began, start)).total_seconds())
                    for f_began, f_end in acted for a, b in spans)
    healthy_hours = round((observed - in_faults) / 3600, 4)
    plural = f"{noun}s"
    early = None if early_hours is None else len(
        [when for when, _ in false if any(began - timedelta(hours=early_hours) <= when < began
                                          for _, began, _ in windows)])
    # The same numbers as structured fields (review T7): callers pool these, never the display labels.
    counts = {"recorded": len(rows), "hits": sum(r["outcome"] == "hit" for r in rows),
              "misses": sum(r["outcome"] == "miss" for r in rows),
              "not_scored_cut": sum(r["outcome"] == "not_scored_cut" for r in rows),
              "not_scored_unseen": sum(r["outcome"] == "not_scored_unseen" for r in rows), "false": len(false),
              "healthy_hours": healthy_hours, "false_before_out_of_spec": early,
              "channels": sorted({d["subject"] for d in deviations})}
    measures = [measure("Recorded faults", counts["recorded"]), measure("Hits", counts["hits"]),
                measure("Misses", counts["misses"]), measure("Not scored (cut by the split)", counts["not_scored_cut"]),
                measure(f"False {plural}", counts["false"]), measure("Healthy hours", healthy_hours, "h"),
                measure(f"{noun.capitalize()} channels", counts["channels"])]
    if covered is not None:
        measures.append(measure("Not scored (no observations in it)", counts["not_scored_unseen"]))
    if early_hours is not None:
        measures.append(measure(f"False {plural} in the {early_hours:g} h before out of spec (real wear may have "
                                "been seen early)", early))
    columns = [column("fault", "Recorded fault"), column("where", "Component"),
               column("began_at", "Began at", "time"), column("result", "Result"),
               column("deviation_signal", "Signal"), column("deviation_at", f"{noun.capitalize()} at", "time"),
               column("delay_seconds", "Delay", "s")]
    if any("lead_seconds" in r for r in rows):
        columns.append(column("lead_seconds", "Lead to the stop", "s"))
    return {"id": section_id, "title": title or f"Recorded faults ({kind}) vs {plural}",
            "note": f"Real analogue (a public dataset replayed from files), not a simulated cell and not a factory. "
                    f"A {noun} counts from when it could first be shown. Recorded faults of other kinds are context "
                    "only.",
            "measures": measures, "columns": columns, "rows": rows, "counts": counts}


def pool_recorded(sections):
    """The measured part of one method's report row pooled over `recorded_fault_section`s (one per run), from their
    structured counts: one rule for the dataset benchmark and the fair setup (review T6). Times in seconds; false
    positives here are openings (the fair setup adds its renewal count beside them)."""
    from .multi_seed import spread
    from .unfamiliar import wilson
    counts = [s["counts"] for s in sections]
    scored = [r for s in sections for r in s["rows"] if r["scored"]]
    hits, false = sum(c["hits"] for c in counts), sum(c["false"] for c in counts)
    healthy = round(sum(c["healthy_hours"] for c in counts), 4)
    row = {"time_unit": "s", "episodes": len(scored), "hits": hits, "misses": sum(c["misses"] for c in counts),
           "hit_share_ci_95": wilson(hits, len(scored)),
           "not_scored": sum(c["not_scored_cut"] + c["not_scored_unseen"] for c in counts),
           "detection_delay": spread([r["delay_seconds"] for r in scored]),
           "false_positives": false, "healthy_hours": healthy,
           "false_positives_per_healthy_hour": round(false / healthy, 4) if healthy else None,
           "channels_shown": sorted({c for x in counts for c in x["channels"]})}
    if any("lead_seconds" in r for r in scored):
        row["lead_to_stop"] = spread([r.get("lead_seconds") for r in scored])
    early = [c["false_before_out_of_spec"] for c in counts if c["false_before_out_of_spec"] is not None]
    if early:
        row["false_positives_before_out_of_spec"] = sum(early)
    return row


RECORDED_RESULTS = {"hit": "Hit", "miss": "Miss", "not_scored_cut": "Not scored (cut by the split)",
                    "not_scored_unseen": "Not scored (no observations in it)"}
STOP_RESULTS = {"hit": "Hit", "miss": "Miss", "miss_sudden": "Miss (sudden: ② = ③, no window)",
                "not_detectable": "Not detectable", "not_out_of_spec": "Not out of spec in the run",
                "out_of_spec_no_stop": "Out of spec, no stop in the run"}
SCORED_STOPS = ("hit", "miss", "miss_sudden")


SPEED_BANDS = ("sudden (② = ③)", "under 8 h", "8 to 24 h", "over 24 h")


def speed_band(spec_hours, stop_hours):
    """A recorded fault's wear-speed band: how long it stayed out of spec (②) before it stopped the machine (③),
    against the 8 h warning horizon. None when there was no stop."""
    if spec_hours is None or stop_hours is None:
        return None
    gap = stop_hours - spec_hours
    return SPEED_BANDS[0] if gap <= 0 else SPEED_BANDS[1] if gap < 8 else SPEED_BANDS[2] if gap <= 24 else \
        SPEED_BANDS[3]


def onset_type(fault):
    """How a physics recorded fault came on: an event that begins at a set hour (a mis-set after maintenance, a
    slipped sensor, a compressor losing capacity) or wear from the part's starting age."""
    return "event at a set hour" if "begins_hours" in fault["params"] else "wear from a starting age"


def stop_episode_section(truth, shown, kind, section_id="stop-episodes", title=None):
    """One method's deviations (`kind` "deviation") or early warnings ("early_warning") against a physics run's
    recorded faults, by the final scoring rules (owner Q14, #73), read after the run ended. Times are the replay
    clock's; hours are machine hours from the run's start. Each warning counts from when it could be shown (a
    deviation when declared), on the sources a recorded fault acts on (a deviation also on its station's air line).
    - Scored: every detectable recorded fault that stopped the machine (③) in the run. Its window is ② out of spec
      to ③ stop. Hit: a warning inside it; lead = ③ minus the first one, delay = the first one minus ②. Miss: none
      inside it. A sudden fault (② = ③) leaves no window: a miss, counted on its own line too.
    - Not scored: out of spec with no stop in the run (neither hit nor miss); not detectable with these sensors
      (out of spec, no stop, shown by no signal or test: counted apart, with what would show it); never out of
      spec in the run.
    - False: a warning in no scored window. Two lines count some of them again: before a recorded fault's ② on its
      sources (real wear may have been seen early), and while a part was out of spec with no stop following.
    - Shared: a hit whose first warning also falls in another recorded fault's out-of-spec time on that source
      (the credit cannot say which part it was for).
    - Per wear-speed band (`speed_band`, ② to ③) and onset type (`onset_type`): stops, hits, misses."""
    hours = lambda iso: None if iso is None else round(  # noqa: E731
        (at(iso) - at(truth["machine_start"])).total_seconds() * truth["compression"] / 3600, 2)
    end = at(truth["machine_start"]) + timedelta(seconds=truth["run_seconds"])
    noun = "deviation" if kind == "deviation" else "early warning"
    when = sorted(((at(w["payload"].get("declared_at") or w["started_at"]), w) for w in shown),
                  key=lambda item: item[0])
    faults = []
    for fault in truth["recorded_faults"]:
        station = fault["where"].split(" · ")[0]
        sources = deviation_sources({"station": station}) if kind == "deviation" else affected_sources(station)
        spec = at(fault["out_of_spec_at"]) if fault["out_of_spec_at"] else None
        stop = at(fault["stop_at"]) if fault["stop_at"] else None
        until = stop or (at(fault["repaired_at"]) if fault["repaired_at"] else end)
        faults.append({"fault": fault, "sources": sources, "began": at(fault["began_at"]), "spec": spec,
                       "stop": stop, "until": until, "hidden": bool(fault["params"].get("not_detectable"))})

    def inside(item, w, start, finish):
        return item[1]["source"] in w["sources"] and start <= item[0] < finish

    rows, credited = [], set()
    for f in faults:
        fault, params = f["fault"], f["fault"]["params"]
        spec_h, stop_h = hours(fault["out_of_spec_at"]), hours(fault["stop_at"])
        row = {"fault": fault["id"], "kind": fault["kind"], "listed": params.get("listed"), "where": fault["where"],
               "onset": onset_type(fault), "speed_band": speed_band(spec_h, stop_h), "out_of_spec_hours": spec_h,
               "stop_hours": stop_h, "outcome": None, "result": None, "first_hours": None, "delay_hours": None, "lead_hours": None,
               "shared": None, "would_show": params.get("would_show") if f["hidden"] else None}
        if f["hidden"]:
            row["outcome"] = "not_detectable"
        elif f["spec"] is None:
            row["outcome"] = "not_out_of_spec"
        elif f["stop"] is None:
            row["outcome"] = "out_of_spec_no_stop"
        else:
            mine = [item for item in when if inside(item, f, f["spec"], f["stop"])]
            credited.update(id(item[1]) for item in mine)
            if not mine:
                row["outcome"] = "miss_sudden" if f["spec"] >= f["stop"] else "miss"
            else:
                first = mine[0]
                row.update(outcome="hit", first_hours=hours(first[1]["payload"].get("declared_at")
                                                           or first[1]["started_at"]),
                           delay_hours=round((first[0] - f["spec"]).total_seconds() * truth["compression"] / 3600,
                                             2),
                           lead_hours=round((f["stop"] - first[0]).total_seconds() * truth["compression"] / 3600,
                                            2),
                           shared=any(inside(first, o, o["spec"], o["until"]) for o in faults
                                      if o is not f and o["spec"] and not o["hidden"]))
        row["result"] = STOP_RESULTS[row["outcome"]]
        rows.append(row)
    false = [item for item in when if id(item[1]) not in credited]
    early = [item for item in false if any(inside(item, f, f["began"], f["spec"] or f["until"]) for f in faults
                                           if not f["hidden"])]
    lingering = [item for item in false if any(inside(item, f, f["spec"], f["until"]) for f in faults
                                               if f["spec"] and not f["stop"] and not f["hidden"])]
    scored = [r for r in rows if r["outcome"] in SCORED_STOPS]
    groups = {}
    for key, order in (("speed_band", SPEED_BANDS), ("onset", ("wear from a starting age", "event at a set hour"))):
        groups[key] = {name: {"stops": sum(r[key] == name for r in scored),
                              "hits": sum(r[key] == name and r["outcome"] == "hit" for r in scored),
                              "misses": sum(r[key] == name and r["outcome"] != "hit" for r in scored)}
                       for name in order if any(r[key] == name for r in scored)}
    leads = [r["lead_hours"] for r in scored if r["lead_hours"] is not None]
    plural = f"{noun}s"
    counts = {"recorded": len(rows), "scored": len(scored), "hits": sum(r["outcome"] == "hit" for r in scored),
              "misses": sum(r["outcome"] != "hit" for r in scored),
              "misses_sudden": sum(r["outcome"] == "miss_sudden" for r in scored),
              "hits_shared": sum(bool(r["shared"]) for r in scored), "shown": len(when), "false": len(false),
              "false_before_out_of_spec": len(early), "false_while_out_of_spec_no_stop": len(lingering),
              "out_of_spec_no_stop": sum(r["outcome"] == "out_of_spec_no_stop" for r in rows),
              "not_detectable": sum(r["outcome"] == "not_detectable" for r in rows)}
    return {"id": section_id, "title": title or f"Recorded faults vs {plural} (② out of spec → ③ stop)",
            "note": f"Simulated physics cell, not a real machine. A {noun} counts from when it could first be shown, "
                    "on the sources the recorded fault acts on. Hit: inside ② out of spec → ③ stop (lead to ③). "
                    "Miss: a stop with none inside; a sudden fault (② = ③) is a miss with no lead possible. Every "
                    f"{noun} in no stop window is false, also one before a part's ② (real wear seen early). Not "
                    "detectable and out-of-spec-without-a-stop faults are counted apart, never scored.",
            "measures": [measure("Recorded faults", counts["recorded"]),
                         measure("Stops scored (② out of spec → ③ stop)", counts["scored"]),
                         measure("Hits", counts["hits"]), measure("Misses", counts["misses"]),
                         measure("Misses · sudden (② = ③, no lead possible)", counts["misses_sudden"]),
                         measure("Hits another recorded fault's time also holds", counts["hits_shared"]),
                         measure("Median lead to the stop", round(median(leads), 2) if leads else None, "h"),
                         measure(f"{plural.capitalize()}", counts["shown"]), measure(f"False {plural}", counts["false"]),
                         measure(f"False {plural} before ② out of spec (real wear seen early)",
                                 counts["false_before_out_of_spec"]),
                         measure(f"False {plural} while a part was out of spec, no stop following",
                                 counts["false_while_out_of_spec_no_stop"]),
                         measure("Out of spec, no stop in the run", counts["out_of_spec_no_stop"]),
                         measure("Not detectable with these sensors", counts["not_detectable"])],
            "columns": [column("fault", "Recorded fault"), column("kind", "Kind"), column("where", "Component"),
                        column("onset", "Onset"), column("speed_band", "② → ③ band"),
                        column("out_of_spec_hours", "② out of spec", "h"), column("stop_hours", "③ stop", "h"),
                        column("result", "Result"), column("first_hours", f"First {noun}", "h"),
                        column("lead_hours", "Lead to the stop", "h"), column("shared", "Shared credit"),
                        column("would_show", "Would show it")],
            "rows": rows, "groups": groups, "counts": counts}


def likely_causes_section(run):
    """For each injected fault, the likely causes named for its incident episode and whether they held its known
    cause, and whether the unfamiliar-pattern check flagged it. Known-cause listed, single-cause and two-or-fewer
    shares and misses count the trained known causes only. The unfamiliar one (E) is never trained: it counts as an
    unfamiliar catch when flagged. A trained cause flagged unfamiliar is a false unfamiliar flag (and a miss).
    Held-out measures come from the model."""
    from .known_causes import KNOWN_CAUSES
    from .inferences import read_model
    from .likely_causes import MODEL_ID, for_incident
    rows, named, unseen, unseen_views, centroids = [], [], [], [], []
    for fault in run.faults:
        incident = run.matches[fault["id"]]
        view = for_incident(run.inference_path, incident["id"]) if incident else None
        trained = KNOWN_CAUSES[fault["cause"]].trained
        flagged = bool(view and view["unfamiliar"] and view["unfamiliar"]["flag"])
        letters = [c["cause"] for c in view["causes"]] if view else None
        in_list = fault["cause"] in letters if view and trained else None
        centroid = (view.get("baseline_causes") or {}).get("causes") if view else None
        centroid_in_list = fault["cause"] in centroid if centroid is not None and trained else None
        if view and trained:
            named.append((view, in_list, flagged))
            if centroid is not None:
                centroids.append((centroid, centroid_in_list))
        elif view:
            unseen.append(flagged)
            unseen_views.append(view)
        result = (None if not view else ("Unfamiliar pattern caught" if flagged else "Named a known cause")
                  if not trained else "Listed" if in_list else "Flagged unfamiliar" if flagged else "Missed")
        rows.append({"fault": fault["id"], "known_cause": fault["known_cause"],
                     "trained": "Yes" if trained else "No (unfamiliar)",
                     "incident_episode": incident["id"] if incident else None,
                     "likely_causes": None if not view else "Unfamiliar pattern" if flagged else
                     "; ".join(c["name"] for c in view["causes"]) or "None reach the confidence level",
                     "set_size": len(letters) if view else None,
                     "unfamiliar": None if not view else "Yes" if flagged else "No",
                     "baseline": None if not view else "Yes" if baseline_flag(view) else "No",
                     "result": result,
                     "centroid_causes": None if centroid is None else ", ".join(centroid) or "None (unfamiliar)",
                     "centroid_result": None if centroid_in_list is None else
                     "Listed" if centroid_in_list else "Missed"})
    count = len(named)
    share = (lambda n: round(100 * n / count, 1)) if count else (lambda n: None)
    views = [v for v, *_ in named]
    level = views[0]["confidence_level"] if views else None
    any_view = next((v for v, *_ in named), None)
    model = read_model(run.inference_path, MODEL_ID, any_view["model"]["version"]) if any_view else None
    params = (model or {}).get("params", {})
    held, check = params.get("measures") or {}, (params.get("unfamiliar") or {}).get("measures") or {}
    simple = ((params.get("unfamiliar") or {}).get("baseline") or {}).get("measures") or {}
    centroid = (params.get("cause_baseline") or {}).get("measures") or {}
    centroid_share = (lambda n: round(100 * n / len(centroids), 1)) if centroids else (lambda n: None)
    span = lambda ci: f"{ci[0]:g}–{ci[1]:g}%" if ci else None  # noqa: E731
    return {"id": "likely-causes", "title": "Likely causes: known cause listed for each incident episode",
            "note": "The confidence level is a setting (configured); the held-out values are measured on the "
                    "model's own simulated test incidents (generated, never trained or calibrated on), at the "
                    "configured confidence level, with 95% intervals. Known-cause shares count trained known causes "
                    "only (A-D). Unfamiliar catches count the untrained one (E); an E episode given a known cause "
                    "instead counts as confident wrong. The baseline is a simpler "
                    "unfamiliar rule scored on the same incidents: unfamiliar if the top cause probability is below "
                    "a threshold. The nearest-centroid baseline is a simpler cause model on the same features, the "
                    "same played-run split and the same conformal wrapper, scored on the same episodes and held-out "
                    "incidents. Both baselines are shown only; they never change what is listed.",
            "measures": [measure("Confidence level (configured)", round(level * 100) if level else None, "%"),
                         measure("Incident episodes named (trained causes)", count),
                         measure("Known cause listed", share(sum(c for _, c, _ in named)), "%"),
                         measure("Single cause", share(sum(v["set_size"] == 1 for v in views)), "%"),
                         measure("Two or fewer", share(sum(1 <= v["set_size"] <= 2 for v in views)), "%"),
                         measure("Misses", sum(not c for _, c, _ in named)),
                         measure("Incident episodes of the unfamiliar cause", len(unseen)),
                         measure("Unfamiliar catches", sum(unseen)),
                         measure("Unfamiliar episodes given a known cause (confident wrong)",
                                 sum(not flagged and bool(v["causes"]) for flagged, v in zip(unseen, unseen_views))),
                         measure("False unfamiliar flags", sum(f for *_, f in named)),
                         measure("Baseline unfamiliar catches", sum(baseline_flag(v) for v in unseen_views)),
                         measure("Baseline false unfamiliar flags", sum(baseline_flag(v) for v in views)),
                         measure("Baseline: unfamiliar episodes given a known cause",
                                 sum(not baseline_flag(v) for v in unseen_views)),
                         measure("Held-out incidents (measured)", held.get("incidents")),
                         measure("Held-out known cause listed (measured)", held.get("listed"), "%"),
                         measure("Held-out known cause listed, 95% interval", span(held.get("listed_ci"))),
                         measure("Held-out single cause", held.get("single"), "%"),
                         measure("Held-out single cause, 95% interval", span(held.get("single_ci"))),
                         measure("Held-out two or fewer", held.get("two_or_fewer"), "%"),
                         measure("Held-out top pick (measured)", held.get("top_pick"), "%"),
                         measure("Held-out top pick, 95% interval", span(held.get("top_pick_ci"))),
                         measure("Held-out unfamiliar incidents (measured)", check.get("unfamiliar_incidents")),
                         measure("Held-out unfamiliar catches", check.get("caught"), "%"),
                         measure("Held-out unfamiliar catches, 95% interval", span(check.get("caught_ci"))),
                         measure("Held-out unfamiliar given a known cause (confident wrong)",
                                 round(100 - check["caught"], 1) if check.get("caught") is not None else None, "%"),
                         measure("Held-out false unfamiliar flags", check.get("false_flags"), "%"),
                         measure("Held-out false unfamiliar flags, 95% interval", span(check.get("false_flags_ci"))),
                         measure("Baseline held-out unfamiliar catches", simple.get("caught"), "%"),
                         measure("Baseline held-out false unfamiliar flags", simple.get("false_flags"), "%"),
                         measure("Nearest-centroid baseline known cause listed",
                                 centroid_share(sum(c for _, c in centroids)), "%"),
                         measure("Nearest-centroid baseline single cause",
                                 centroid_share(sum(len(c) == 1 for c, _ in centroids)), "%"),
                         measure("Nearest-centroid baseline misses", sum(not c for _, c in centroids)),
                         measure("Nearest-centroid baseline held-out incidents", centroid.get("incidents")),
                         *(m for label, key in (("listed", "listed"), ("single cause", "single"),
                                                ("top pick", "top_pick"))
                           for m in (measure(f"Nearest-centroid baseline held-out {label}", centroid.get(key), "%"),
                                     measure(f"Nearest-centroid baseline held-out {label}, 95% interval",
                                             span(centroid.get(f"{key}_ci")))))],
            "columns": [column("fault", "Injected fault"), column("known_cause", "Known cause"),
                        column("trained", "Trained"), column("likely_causes", "Likely causes"),
                        column("set_size", "Causes listed"), column("unfamiliar", "Unfamiliar pattern"),
                        column("baseline", "Baseline: unfamiliar"), column("result", "Result"),
                        column("centroid_causes", "Nearest-centroid baseline"),
                        column("centroid_result", "Nearest-centroid result")],
            "rows": rows}


def baseline_flag(view):
    """Whether the simple baseline (top cause probability below a threshold) would flag this episode unfamiliar."""
    return bool(((view.get("unfamiliar") or {}).get("baseline") or {}).get("flag"))


bands_section = baseline_section("healthy-bands", "healthy-baseline",
                                 "Healthy baseline: deviations before incident episodes")
_tspulse_section = baseline_section("tspulse", "tspulse-health",
                                    "TSPulse health score: deviations before incident episodes")


def scored_by_tspulse(run):
    return evaluated_up_to(run.inference_path, "tspulse") > 0


def tspulse_section(run):
    """TSPulse's deviations scored like the bands; no section when TSPulse did not score this run."""
    return _tspulse_section(run) if scored_by_tspulse(run) else None


def baseline_comparison(run):
    """Bands and TSPulse side by side: per injected fault, each one's first deviation and lead time to the
    incident episode, and each one's false deviations."""
    if not scored_by_tspulse(run):
        return None
    methods = {"bands": bands_section(run), "tspulse": _tspulse_section(run)}
    names = {"bands": "bands", "tspulse": "TSPulse"}
    rows = []
    for i, fault in enumerate(run.faults):
        row = {key: methods["bands"]["rows"][i][key] for key in ("fault", "known_cause", "incident_machine_hours")}
        for method, section in methods.items():
            row[f"{method}_deviation_machine_hours"] = section["rows"][i]["deviation_machine_hours"]
            row[f"{method}_lead_hours"] = section["rows"][i]["lead_hours"]
        rows.append(row)
    measures = []
    for label in ("Injected faults with a deviation before their incident episode", "False deviations"):
        measures.extend(measure(f"{label} · {names[method]}",
                                next(m["value"] for m in section["measures"] if m["label"] == label))
                        for method, section in methods.items())
    return {"id": "baseline-comparison", "title": "Healthy baseline bands and TSPulse side by side",
            "note": "Same injected faults, same incident episodes, same rules for lead time and false deviations.",
            "measures": measures,
            "columns": [column("fault", "Injected fault"), column("known_cause", "Known cause"),
                        column("incident_machine_hours", "Incident episode", "h"),
                        *(c for method in methods for c in (
                            column(f"{method}_deviation_machine_hours", f"Deviation · {names[method]}", "h"),
                            column(f"{method}_lead_hours", f"Lead time · {names[method]}", "h")))],
            "rows": rows}


def early_warning_section(run):
    """The straight-line trend and Chronos scored on the same run: per injected fault, each method's first early
    warning on a station it acts on and the lead time to its incident episode, and each method's false warnings.
    Only a gradual fault can be warned of; a warning no gradual fault explains is false. No section when the early
    warning did not run."""
    from .early_warning import TREND_ID, watcher_state
    from .fault_scenarios import development
    ran = watcher_state(run.inference_path)
    if ran is None:
        return None
    start, end = at(run.truth["started_at"]), at(run.truth["ended_at"])
    warnings = [w for w in read_inferences(run.inference_path, kind="early_warning", limit=100000)
                if start <= at(w["started_at"]) <= end]
    chronos = ran["forecaster"]
    methods = {"trend": [w for w in warnings if w["model"]["id"] == TREND_ID],
               "chronos": [w for w in warnings if chronos and w["model"]["id"] == chronos["id"]]}
    names = {"trend": "straight-line trend", "chronos": "Chronos"}
    credited, rows = {method: set() for method in methods}, []
    gradual_faults = [f for f in run.faults if development(f["params"]) == "gradual"]
    for fault in run.faults:
        kind, incident = development(fault["params"]), run.matches[fault["id"]]
        opened = run.machine_hours(fault, incident["recorded_at"]) if incident else None
        row = {"fault": fault["id"], "known_cause": fault["known_cause"], "development": kind,
               "expected": "Advance warning possible (gradual)" if kind == "gradual"
               else f"No advance warning possible ({kind})",
               "incident_machine_hours": round(opened, 2) if incident else None}
        for method, found in methods.items():
            mine = [w for w in found if kind == "gradual" and w["source"] in affected_sources(fault["station"])
                    and acting(fault, w["started_at"])]
            credited[method].update(w["id"] for w in mine)
            first = (mine or [None])[0]
            seen = run.machine_hours(fault, first["started_at"]) if first else None
            row[f"{method}_warning_machine_hours"] = round(seen, 2) if first else None
            row[f"{method}_lead_hours"] = round(opened - seen, 2) if first and incident else None
        rows.append(row)
    measures = [measure("Chance threshold (configured)", round(ran["threshold"] * 100), "%"),
                measure("Chronos", chronos["title"] if chronos else "not run: not set up, straight-line trend only")]
    for method in methods:
        leads = [r[f"{method}_lead_hours"] for r in rows if (r[f"{method}_lead_hours"] or 0) > 0]
        off = method == "chronos" and not chronos
        measures += [
            measure(f"Gradual faults warned before their incident episode · {names[method]}",
                    None if off else f"{len(leads)} of {len(gradual_faults)}"),
            measure(f"False warnings · {names[method]}",
                    None if off else sum(w["id"] not in credited[method] for w in methods[method])),
            measure(f"Median lead time · {names[method]}", round(median(leads), 2) if leads else None, "h")]
    return {"id": "early-warning", "title": "Early warning: straight-line trend and Chronos side by side",
            "note": "Same run, same incident episodes, same rules. Lead time is machine hours from a method's first "
                    "early warning on a station the fault acts on to the incident episode. Only a gradual fault "
                    "(A, C, a slow D) can be warned of; B and E give no advance warning. A warning no gradual "
                    "fault explains is a false warning. The chance threshold is the configured setting, not a "
                    "measured calibration.",
            "measures": measures,
            "columns": [column("fault", "Injected fault"), column("known_cause", "Known cause"),
                        column("expected", "Early warning"),
                        column("incident_machine_hours", "Incident episode", "h"),
                        *(c for method in methods for c in (
                            column(f"{method}_warning_machine_hours", f"Warning · {names[method]}", "h"),
                            column(f"{method}_lead_hours", f"Lead time · {names[method]}", "h")))],
            "rows": rows}


def writer_path(record, language="en"):
    """Which path showed an explanation, by the exact name the page shows (`writer.path`, owner decision J8): the
    model's text; the template with the model's text rejected, the model not answering (in time), or the model not
    asked (queue full, from the record's typed outcome); or the template alone (no run for that language)."""
    from .writer import path
    if not record:
        return {"code": "template", "label": path({"writer": "template"}, language)["label"]}
    return path(record["explanation"], language, record.get("missed"))


def writer_section(run):
    """The incident explanation of each fault incident episode: which path was shown (the local model's text, or
    the template as a fallback, or the template alone when the model was not asked), and the model's text and the
    template scored with the same checks (`explanation.score`) on the same evidence pack. No section when no
    evidence pack was built."""
    from .explanation import score, template
    from .language import LANGUAGES
    from .writer import scored
    faults = {i["id"]: f["id"] for f in run.faults for i in run.incidents if run.explains(f, i)}
    rows, models = [], set()
    for incident, language in ((i, language) for i in run.incidents for language in LANGUAGES):
        if incident["kind"] != "fault":
            continue
        pack = inferences.evidence_pack(run.inference_path, incident["id"])
        if pack is None:
            continue
        record = inferences.written_explanation(run.inference_path, incident["id"], language)
        if record and record["pack_id"] != pack["id"]:
            record = None
        base = score(template(pack, language), pack, language)
        mine = record and record["score"]
        if record:
            models.add(record["model"]["title"])
        shown = writer_path(record, language)
        rows.append({"fault": faults.get(incident["id"]), "machine": pack["machine"], "language": language,
                     "recorded_at": incident["recorded_at"], "path": shown["label"], "_path": shown["code"],
                     "model_score": scored(mine),
                     "template_score": scored(base), "seconds": record and record.get("seconds"),
                     "_scores": (mine and mine["passed"], base["passed"], base["total"])})
    if not rows:
        return None
    answered = [r for r in rows if r["model_score"]]
    measures = [
        measure("Local model", ", ".join(sorted(models)) or "not run: the template wrote every explanation"),
        measure("Incident explanations · episodes × languages", len(rows)),
        *(measure(f"Shown: {name}", sum(r["_path"] == code for r in rows)) for code, name in WRITER_PATHS),
        measure("Checks met · local model text",
                f"{sum(r['_scores'][0] for r in answered)} of {sum(r['_scores'][2] for r in answered)}"
                if answered else None),
        measure("Checks met · template, same episodes",
                f"{sum(r['_scores'][1] for r in answered)} of {sum(r['_scores'][2] for r in answered)}"
                if answered else None),
        measure("Explanations where the template scored higher",
                sum(r["_scores"][0] < r["_scores"][1] for r in answered) if answered else None)]
    for row in rows:
        row.pop("_scores")
        row.pop("_path")
    return {"id": "writer", "title": "Incident explanation: local model vs template",
            "note": "Same evidence packs, same checks (#53's score: sections, citations, nothing unsupported, no "
                    "causal wording, likely causes, confidence labelled, where to fix, SOP, steps verbatim). The "
                    "template meets them by construction; it is the yardstick. A model text rejected by the "
                    "check is scored but never shown. A real model answering is not evidence of quality. One row "
                    "per episode and language (English, German): the same checks in each language. The checks "
                    "are rules, not a reading: no person has rated the text in either language.",
            "measures": measures,
            "columns": [column("fault", "Injected fault"), column("machine", "Machine"), column("language", "Language"),
                        column("recorded_at", "Incident episode", "time"), column("path", "Shown"),
                        column("model_score", "Checks · local model"), column("template_score", "Checks · template"),
                        column("seconds", "Model time", "s")],
            "rows": rows}


# Each path's exact name (owner decision J8) as the scorecard counts it; <reason> varies per row.
WRITER_PATHS = (("model_text", "Model text"), ("template_rejected", "Template (model text rejected: <reason>)"),
                ("template_no_answer", "Template (model did not answer: <reason>)"),
                ("template_not_asked", "Template (model not asked: <reason>)"),
                ("template", "Template (no run in this language)"))
FOLLOW_UP_PATHS = (("model_answer", "Model answer"),
                   ("evidence_lines_rejected", "Evidence lines (model answer rejected: <reason>)"),
                   ("evidence_lines_no_answer", "Evidence lines (model did not answer: <reason>)"),
                   ("not_in_evidence", "Not in the evidence"))


def follow_up_section(run):
    """Each follow-up answer asked on a fault incident episode (#56): which path was shown, by its exact name
    (`follow_up.path`, owner decision J8), with the reason. No section when no question was asked."""
    from .follow_up import path
    faults = {i["id"]: f["id"] for f in run.faults for i in run.incidents if run.explains(f, i)}
    rows = []
    for incident in run.incidents:
        if incident["kind"] != "fault":
            continue
        for record in inferences.follow_up_records(run.inference_path, incident["id"]):
            shown = record["shown"]
            named = path(shown)
            rows.append({"fault": faults.get(incident["id"]), "machine": incident["asset_name"],
                         "asked_at": record["asked_at"], "question": shown["question"], "shown": named["label"],
                         "_path": named["code"], "answerer": "Local model" if shown["answerer"] == "model" else
                         "Evidence lines (retrieval)", "seconds": record.get("seconds")})
    if not rows:
        return None
    counts = {code: sum(r["_path"] == code for r in rows) for code, _ in FOLLOW_UP_PATHS}
    for row in rows:
        row.pop("_path")
    return {"id": "follow-up", "title": "Follow-up answers: local model vs retrieval",
            "note": "Each answer is checked like the incident explanation. A rejected model answer is never shown; "
                    "the retrieval baseline (the evidence pack's own lines that share words with the question) is "
                    "shown instead. Model vs retrieval on a fixed question set: scripts/follow-up-bench.py.",
            "measures": [measure("Follow-up answers", len(rows)),
                         *(measure(f"Shown: {name}", counts[code]) for code, name in FOLLOW_UP_PATHS)],
            "columns": [column("fault", "Injected fault"), column("machine", "Machine"),
                        column("asked_at", "Asked", "time"), column("question", "Question"),
                        column("shown", "Shown"), column("answerer", "Written by"), column("seconds", "Time", "s")],
            "rows": rows}


def case_memory_level(view):
    """Whether the case memory that ran reached its wrong-match level on calibration (`case_memory.below_level`)."""
    short = view.get("below_level_short")
    return measure("Wrong-match level reached on calibration", f"No: {short}" if short else "Yes")


def case_memory_section(run):
    """For each injected fault, the case match shown for its incident episode and whether the matched case's
    injected fault had the same cause (Hit), another cause (Wrong match), no match although an earlier episode on
    the station with the same cause had a confirmed cause before it opened (Missed), or no such case (No earlier
    case); the baseline rule scored the same way on the same episodes. No section when case memory did not run."""
    from .case_memory import MODEL_ID, as_of, for_incident
    from .inferences import read_model
    views = {f["id"]: run.matches[f["id"]] and for_incident(run.inference_path, run.matches[f["id"]]["id"])
             for f in run.faults}
    compared = [v for v in views.values() if v]
    if not compared:
        return None
    fault_of = {incident["id"]: fault for fault in run.faults if (incident := run.matches[fault["id"]])}

    def result(fault, incident, case):
        if case:
            return "Hit" if (fault_of.get(case["incident_id"]) or {}).get("cause") == fault["cause"] \
                else "Wrong match"
        for other in run.faults:
            theirs = run.matches[other["id"]]
            if theirs and theirs["id"] != incident["id"] and theirs["source"] == incident["source"] \
                    and other["cause"] == fault["cause"] and at(theirs["recorded_at"]) < at(incident["recorded_at"]) \
                    and as_of(run.workflow.team_record(theirs["id"]), incident["recorded_at"])[0] is not None:
                return "Missed"
        return "No earlier case"

    def named(case):
        return case and f"Case #{case['case']} · " + "; ".join(case["causes"])

    rows, results, rules = [], [], []
    for fault in run.faults:
        incident, view = run.matches[fault["id"]], views[fault["id"]]
        case = view["cases"][0] if view and view["cases"] else None
        rule = view["baseline"]["case"] if view else None
        mine = result(fault, incident, case) if view else None
        theirs = result(fault, incident, rule) if view else None
        if view:
            results.append(mine)
            rules.append(theirs)
        rows.append({"fault": fault["id"], "known_cause": fault["known_cause"],
                     "incident_episode": incident["id"] if incident else None, "case_match": named(case),
                     "matched_fault": case and (fault_of.get(case["incident_id"]) or {}).get("id"),
                     "similar_episodes": len(view["similar_episodes"]) if view else None,
                     "recurrence_hours": view["recurrence"]["hours"] if view and view["recurrence"] else None,
                     "result": mine, "baseline_case": named(rule), "baseline_result": theirs})
    view = compared[0]
    params = (read_model(run.inference_path, MODEL_ID, view["model"]["version"]) or {}).get("params", {})
    held = params.get("measured") or {}
    model, rule = held.get("model") or {}, held.get("baseline") or {}
    count = lambda values, key: sum(v == key for v in values)  # noqa: E731
    failed = params.get("failed")
    fallback = [measure("Backend fallback", view["fallback_reason"])] if view.get("fallback_reason") else []
    if failed:  # the backend that did not calibrate: its measured numbers stay
        mine = (failed.get("measured") or {}).get("model") or {}
        fallback += [measure(f"Uncalibrated backend: {failed['backend']['title']}", "did not calibrate"),
                     measure("Uncalibrated backend best calibration wrong share", failed["calibration"]["best_wrong_share"],
                             "%"),
                     measure("Uncalibrated backend calibration pairs", failed["calibration"]["pairs"]),
                     measure("Uncalibrated backend distance threshold", failed["threshold"]),
                     measure("Uncalibrated backend held-out case matches shown (measured)", mine.get("shown")),
                     measure("Uncalibrated backend held-out wrong among shown (measured)", mine.get("wrong_share"), "%"),
                     measure("Uncalibrated backend held-out findable cases found (measured)", mine.get("found_share"),
                             "%")]
    return {"id": "case-memory", "title": "Case memory: case match for each incident episode",
            "note": "The distance threshold, its wrong-match level and the recurrence window are settings "
                    "(calibrated or configured). The held-out values are measured on the backend's own generated "
                    "test incidents, not on this run, each against 8 random earlier episodes on its station. A Hit "
                    "means the matched case's injected fault had the same cause; the case's confirmed cause is what "
                    "the team recorded. The baseline rule is scored on the same episodes and is shown only.",
            "measures": [measure("Backend", view["backend"]["title"]), *fallback,
                         measure("Distance threshold (calibrated setting)", view["threshold"]),
                         measure("Wrong-match level (setting)", round(view["level"] * 100), "%"),
                         case_memory_level(view),
                         measure("Recurrence window (setting)", view["recurrence_hours"], "h"),
                         measure("Incident episodes compared", len(results)),
                         measure("Hits", count(results, "Hit")),
                         measure("Wrong matches", count(results, "Wrong match")),
                         measure("Missed", count(results, "Missed")),
                         measure("Baseline hits", count(rules, "Hit")),
                         measure("Baseline wrong matches", count(rules, "Wrong match")),
                         measure("Baseline missed", count(rules, "Missed")),
                         measure("Held-out incidents (measured)", model.get("incidents")),
                         measure("Held-out case matches shown (measured)", model.get("shown")),
                         measure("Held-out wrong among shown (measured)", model.get("wrong_share"), "%"),
                         measure("Held-out findable cases found (measured)", model.get("found_share"), "%"),
                         measure("Baseline held-out case matches shown", rule.get("shown")),
                         measure("Baseline held-out wrong among shown", rule.get("wrong_share"), "%"),
                         measure("Baseline held-out findable cases found", rule.get("found_share"), "%")],
            "columns": [column("fault", "Injected fault"), column("known_cause", "Known cause"),
                        column("case_match", "Case match"), column("matched_fault", "Matched case's fault"),
                        column("similar_episodes", "Similar episodes"),
                        column("recurrence_hours", "Recurrence", "h"), column("result", "Result"),
                        column("baseline_case", "Baseline case"), column("baseline_result", "Baseline result")],
            "rows": rows}


def _recorded_section(model_ids, kind, section_id, title):
    """A run that records its faults with ② out of spec and ③ stop (the physics cell, #70) scored by the final rules
    (`stop_episode_section`), for the inferences of `kind` by `model_ids` (None: every model). None on a run with
    injected faults (the legacy cell's sections score those) or with no recorded fault."""

    def section(run):
        if run.faults or not run.truth.get("recorded_faults"):
            return None
        start, end = at(run.truth["started_at"]), at(run.truth["ended_at"])
        shown = [w for w in read_inferences(run.inference_path, kind=kind, limit=100000)
                 if start <= at(w["started_at"]) <= end and (model_ids is None or w["model"]["id"] in model_ids)]
        return stop_episode_section(run.truth, shown, kind, section_id, title)
    return section


recorded_bands_section = _recorded_section(("healthy-bands",), "deviation", "recorded-faults-bands",
                                           "Recorded faults vs healthy-bands deviations (② out of spec → ③ stop)")
recorded_warning_section = _recorded_section(None, "early_warning", "recorded-faults-early-warning",
                                             "Recorded faults vs early warnings, every method (② out of spec → ③ "
                                             "stop)")


def fault_spans(run):
    """When some fault acted in the run: each injected fault from its start until repaired, each recorded fault
    until repaired or its stop (else the run's end), merged; times as datetimes."""
    end = at(run.truth["ended_at"])
    spans = sorted((at(f["began_at"]), at(f["repaired_at"] or f.get("stop_at")) if (f["repaired_at"] or f.get(
        "stop_at")) else end) for f in run.faults + (run.truth.get("recorded_faults") or []))
    merged = []
    for began, ended in spans:
        if merged and began <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], ended)
        else:
            merged.append([began, ended])
    return merged


def simulated_false_rate(run):
    """The simulated false-warning rate per healthy hour on this run, per early-warning method, with the settings it
    runs at: healthy hours are machine hours of the run outside every fault's time (`fault_spans`); a false early
    warning is one that opened (could first be shown) in healthy time. Uses the truth, so only after the run."""
    from .early_warning import KIND, TREND_ID, opened_time, watcher_state
    from .inferences import read_model
    ran = watcher_state(run.inference_path)
    if ran is None:
        return []
    start, end = at(run.truth["started_at"]), at(run.truth["ended_at"])
    spans = fault_spans(run)
    seconds = (end - start).total_seconds() - sum(
        max(0.0, (min(b, end) - max(a, start)).total_seconds()) for a, b in spans)
    hours = seconds * run.truth["compression"] / 3600
    warnings = [w for w in read_inferences(run.inference_path, kind=KIND, limit=100000)
                if start <= at(w["started_at"]) <= end]
    chronos = ran["forecaster"]
    methods = {"straight-line trend": TREND_ID, **({"Chronos": chronos["id"]} if chronos else {})}
    measures, budget = [measure("Healthy hours (simulated, this run)", round(hours, 2), "h")], None
    for name, model_id in methods.items():
        mine = [w for w in warnings if w["model"]["id"] == model_id]
        false = sum(not any(a <= at(opened_time(w)) < b for a, b in spans) for w in mine)
        params = (read_model(run.inference_path, model_id, mine[0]["model"]["version"]) or {}).get(
            "params", {}) if mine else {}
        budget = budget or params.get("budget_per_hour")
        measures += [measure(f"False early warnings · {name} (simulated, this run)", false),
                     measure(f"False early warnings per healthy hour · {name} (simulated, this run)",
                             round(false / hours, 4) if hours > 0 else None),
                     measure(f"Early-warning level · {name} (configured)", params.get("level"))]
    return measures + [measure("False-warning budget per healthy hour (configured)", budget)]


def stop_rows(run):
    """Each stop in the run, from its fault report (a fault incident episode): whether it was warned, and the lead
    time the record shows ("Warned N h ahead": machine hours from its first early warning to the fault report).
    A record that took over its open warning episode (ADR 0008) is one stop."""
    from .early_warning import lead_hours
    from .store import read_observation
    from .workflow import OUTCOMES
    rows = []
    for stop in (i for i in run.incidents if i["kind"] == "fault"):
        warned, prior, lead = stop.get("warned_by"), stop.get("prior_warning"), None
        if warned:
            report = read_observation(run.evidence_path, stop["references"][0]["row_id"])
            lead = lead_hours(run.inference_path, warned["warnings"],
                              report and (report["source_timestamp"] or report["received_at"]))
            taken = any(a["action"] == "stopped" for a in run.workflow.team_record(stop["id"])["activity"])
            state = "open" if taken else "late"
        else:
            state = "closed" if prior else "none"
        outcome = prior and (run.workflow.team_record(prior).get("outcome") or {}).get("code")
        rows.append({"incident_episode": stop["id"], "station": stop["source"], "stopped_at": stop["recorded_at"],
                     "state": state, "warning": STOP_WARNING[state] + (f" · {OUTCOMES[outcome]}" if outcome else ""),
                     "lead_hours": lead, "prior_warning": prior})
    return rows


STOP_WARNING = {"open": "Warning episode open at the stop (the same record)",
                "late": "Early warning read only after the stop (no warning episode was open)",
                "closed": "Warning episode closed before the stop", "none": "No early warning"}


def warning_outcomes_section(run):
    """Warning episodes (#88, spec #83) counted by how a person closed them, or still open, read when the scorecard
    is read (people close them after the run too), beside the simulated false-warning rate per healthy hour
    (`simulated_false_rate`). A record that took over a warning episode (ADR 0008) is an incident episode now: it
    counts with the stops, not here. Nothing is retuned from these counts."""
    from .workflow import OUTCOMES
    start, end = at(run.truth["started_at"]), at(run.truth["ended_at"])
    episodes = [w for w in run.workflow.view()["warnings"] if start <= at(w["recorded_at"]) <= end]
    closed = [w["outcome"]["code"] for w in episodes if w["status"] == "resolved" and w.get("outcome")]
    stops = stop_rows(run)
    warned = [r for r in stops if r["state"] == "open"]
    leads = [r["lead_hours"] for r in warned if r["lead_hours"] is not None]
    return {"id": "warning-outcomes", "title": "Warning episodes: close outcomes beside the simulated false-warning "
                                               "rate",
            "note": "Close outcomes are recorded by people, counted when this page is read; a warning episode that "
                    "became the incident episode when its station stopped counts with the stops, once. The false "
                    "early warnings per healthy hour are simulated, measured on this run against its injected or "
                    "recorded faults: healthy hours are machine hours outside every fault's time, a false warning "
                    "one that opened in them. The level and the budget are settings (configured); nothing is "
                    "retuned from the outcomes.",
            "measures": [measure("Warning episodes", len(episodes))]
            + [measure(f"Closed · {label}", closed.count(code)) for code, label in OUTCOMES.items()]
            + [measure("Still open", sum(w["status"] != "resolved" for w in episodes))]
            + [measure("Stops (fault reports)", len(stops)),
               measure("Warned stops (a warning episode was open at the stop)", len(warned)),
               measure("Stops warned only after the stop (early warning read late)",
                       sum(r["state"] == "late" for r in stops)),
               measure("Stops after a closed warning episode", sum(r["state"] == "closed" for r in stops)),
               measure("Median warning lead to the stop (from fault reports)",
                       round(median(leads), 2) if leads else None, "h")]
            + simulated_false_rate(run),
            "columns": [column("incident_episode", "Incident episode"), column("station", "Station"),
                        column("stopped_at", "Fault report", "time"), column("warning", "Early warning"),
                        column("lead_hours", "Warned ahead", "h")],
            "rows": stops}


# A section may return None when its layer did not run; the scorecard then leaves it out.
SECTIONS = [incident_episodes, bands_section, tspulse_section, baseline_comparison,
            likely_causes_section, early_warning_section, case_memory_section, writer_section,
            follow_up_section, recorded_bands_section, recorded_warning_section, warning_outcomes_section]


def workers_section(workers):
    """Whether each model layer's worker ran without error: a layer that stopped on an error shows here, so a
    missing result is never silent."""
    return {"id": "model-workers", "title": "Model workers: did each layer run without error?",
            "note": "One server thread per layer. An error is also logged with its traceback; the worker keeps "
                    "trying, so an error that cleared shows its count and last time.",
            "measures": [measure("Workers", len(workers)),
                         measure("Workers in error now", sum(w["state"] == "error" for w in workers)),
                         measure("Errors seen", sum(w["errors"] for w in workers))],
            "columns": [column("worker", "Layer"), column("state", "State"), column("errors", "Errors seen"),
                        column("since", "Last error", "time"), column("error", "Last error text")],
            "rows": workers}


def warning_causes_section(status):
    """The warning-time likely-causes model's gate (`embodiq.warning_causes.gate`): who names the likely cause at
    warning time (the model when its gate is on, else the nearest-match rule, or nobody without a model file), and
    why, with the model's held-out numbers beside the rule's on the same incidents."""
    model, rule, paired = status.get("model") or {}, status.get("rule") or {}, status.get("paired") or {}
    span = lambda ci: f"{ci[0]:g}–{ci[1]:g}%" if ci else None  # noqa: E731
    level = status.get("confidence_level")
    named_by = {"model": "Warning-time model", "nearest-match-rule": "Nearest-match rule (the simple rule)"}.get(
        status.get("named_by"), "None: no model file, so no rule either")
    return {"id": "warning-likely-causes", "title": "Warning-time likely causes: the nearest-match rule names them "
                                                     "until the model clearly beats it",
            "note": status["text"] + " The model is measured on its own held-out generated incidents, each snapshot "
                    "taken when its early warning opened; the rule is scored on the same incidents with the same "
                    "conformal wrapper.",
            "measures": [measure("Likely cause at warning time named by", named_by),
                         measure("Warning-time model shown", "On" if status["on"] else "Off"),
                         measure("Confidence level (configured)", round(level * 100) if level else None, "%"),
                         measure("Held-out incidents (measured)", status.get("incidents")),
                         measure("Held-out share listed (measured)", model.get("listed"), "%"),
                         measure("Held-out share listed, 95% interval", span(model.get("listed_ci"))),
                         measure("Held-out top pick · model", model.get("top_pick"), "%"),
                         measure("Held-out top pick · model, 95% interval", span(model.get("top_pick_ci"))),
                         measure("Held-out top pick · nearest-match rule", rule.get("top_pick"), "%"),
                         measure("Held-out top pick · nearest-match rule, 95% interval",
                                 span(rule.get("top_pick_ci"))),
                         measure("Held-out share listed · nearest-match rule (measured)", rule.get("listed"), "%"),
                         measure("Right by the model only", paired.get("model_only")),
                         measure("Right by the rule only", paired.get("rule_only")),
                         measure("Paired sign test p", paired.get("p_value"))],
            "columns": [], "rows": []}


def scorecard(truth_path, workflow, evidence_path, inference_path=None, workers=None, warning_causes=None):
    """The scorecard of the latest ended run. Raises LookupError (no run) or RunStillLive (run not ended).
    `workers`: the model workers' statuses (`workers.Loop.status`), shown as their own section. `warning_causes`:
    the warning-time likely-causes gate as the dashboard shows it (`warning_causes.load`), its own section."""
    if not Path(truth_path).exists():
        raise LookupError("No recorded run")
    truth = read_run(truth_path)
    run = Run(truth, workflow, evidence_path, inference_path)
    scenario = truth["scenario"]
    return {"run": {"id": truth["id"], "fault_scenario": scenario["name"], "title": scenario.get("title"),
                    "seed": truth["seed"], "machine_hours": scenario["machine_hours"],
                    "run_seconds": truth["run_seconds"], "started_at": truth["started_at"],
                    "ended_at": truth["ended_at"]},
            "sections": [shown for section in SECTIONS if (shown := section(run)) is not None]
            + ([warning_causes_section(warning_causes)] if warning_causes is not None else [])
            + ([workers_section(workers)] if workers is not None else [])}


def shown(value, unit):
    if value is None:
        return "–"
    if unit == "time":
        return at(value).strftime("%H:%M:%S")
    if isinstance(value, float):
        value = f"{round(value, 2):g}"
    return f"{value} {unit}" if unit and unit != "%" else f"{value}{unit or ''}"


def render(card, standalone=False):
    """The scorecard page in the concept design (#102): the shared header, tokens and EN/DE switch (ui.js), the page's
    own words in both languages (scorecard.js); section labels are the card's own. Served, it links /concept.css and
    /ui.js; `standalone` (a file opened on its own, the benchmark report) carries them inline. Nothing leaves the
    machine either way. A card with "benchmark" in place of "run" is the benchmark report
    (`embodiq.benchmark_report`): the same sections over both tracks."""
    fact = lambda key, word, value: f"<div><dt data-t=\"{key}\">{word}</dt><dd>{value}</dd></div>"
    if "benchmark" in card:
        head = card["benchmark"]
        parts = [f"<h1><span data-t=\"scorecard\">Scorecard</span> · {escape(head['title'])}</h1>"
                 f"<dl id=\"run-facts\" class=\"facts\">{fact('tracks', 'Tracks', escape(', '.join(head['tracks'])))}</dl>"
                 f"<p class=\"note\">{escape(head['note'])}</p>"]
    else:
        run = card["run"]
        scenario = escape(run["fault_scenario"]) + (" · " + escape(run["title"]) if run["title"] else "")
        parts = ["<h1 data-t=\"scorecard\">Scorecard</h1><dl id=\"run-facts\" class=\"facts\">"
                 + fact("faultScenario", "Fault scenario", f"<b>{scenario}</b>") + fact("seed", "Seed", run["seed"])
                 + fact("machineTime", "Machine time", f"{run['machine_hours']:g} h")
                 + fact("runTime", "Run time", f"{run['run_seconds']:g} s")
                 + fact("ended", "Ended", escape(shown(run["ended_at"], "time"))) + "</dl>"
                 "<p class=\"note\"><span data-t=\"measuredOnly\">Measured values only.</span> "
                 f"<span data-t=\"simulatedCell\">Simulated packaging cell</span> ({escape(LABEL)}): "
                 "<span data-t=\"notEvidence\">experimental input, not evidence about a real machine.</span></p>"]
    for section in card["sections"]:
        parts.append(f"<section class=\"panel\" aria-labelledby=\"{escape(section['id'])}\">"
                     f"<h2 id=\"{escape(section['id'])}\">{escape(section['title'])}</h2>")
        if section["measures"]:
            parts.append("<dl class=\"measures\">")
            parts.extend(f"<div><dt>{escape(m['label'])}</dt><dd>{escape(shown(m['value'], m['unit']))}</dd></div>"
                         for m in section["measures"])
            parts.append("</dl>")
        if section["columns"]:  # a section of whole-run values only has no table
            parts.append("<div class=\"scroll\"><table><thead><tr>")
            parts.extend(f"<th scope=\"col\">{escape(c['label'])}</th>" for c in section["columns"])
            parts.append("</tr></thead><tbody>")
            for row in section["rows"]:
                parts.append("<tr>" + "".join(f"<td>{escape(shown(row.get(c['key']), c['unit']))}</td>"
                                              for c in section["columns"]) + "</tr>")
            if not section["rows"]:
                parts.append(f"<tr><td class=\"none\" data-t=\"none\" colspan=\"{len(section['columns'])}\">"
                             "None in this run</td></tr>")
            parts.append("</tbody></table></div>")
        if section.get("note"):
            parts.append(f"<p class=\"note\">{escape(section['note'])}</p>")
        parts.append("</section>")
    here = Path(__file__).parent
    words = (here / "scorecard.js").read_text()
    if standalone:
        assets = (f"<style>\n{(here / 'concept.css').read_text()}</style>\n"
                  f"<script>\n{(here / 'ui.js').read_text()}</script>\n")
    else:
        assets = "<link rel=\"stylesheet\" href=\"/concept.css\">\n<script src=\"/ui.js\"></script>\n"
    # Served, the page says which language its labels are in, so a language switch reloads it in another (#104); a
    # standalone file has one language and nothing to reload.
    worded = "" if standalone else f" data-card-language=\"{escape(card.get('language') or 'en')}\""
    return (PAGE.replace("{assets}", assets).replace("{words}", words).replace("{body}", "".join(parts))
            .replace("{worded}", worded)).encode()


PAGE = """<!doctype html>
<html lang="en" data-theme="dark" data-languages{worded}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Embodiq Scorecard</title>
{assets}<script>
{words}</script>
<style>
/* the scorecard in the concept design (#102): the run's facts as chips, each section a panel with its whole-run
   values as figures and its rows as a table that scrolls inside the panel. Tokens: /concept.css. */
main{padding:16px 16px 40px;max-width:1200px;margin:0 auto}
h1{font:600 24px/1.2 var(--display);letter-spacing:-.02em;margin:4px 0 10px}
.facts{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 8px}
.facts div{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:6px 10px;min-width:0}
.facts dt{font:500 11px/1.3 var(--mono);letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.facts dd{margin:0;font:500 14px var(--mono);color:var(--ink);overflow-wrap:anywhere}
.facts b{font-weight:600}
.note{color:var(--muted);font-size:13.5px;margin:8px 0 0}
main>.note{max-width:80ch}
.panel{margin-top:14px}
.measures{display:flex;flex-wrap:wrap;gap:10px 28px;margin:0 0 12px}
.measures div{min-width:0}
.measures dt{font-size:12.5px;color:var(--muted)}
.measures dd{margin:0;font:600 20px var(--mono);color:var(--ink)}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:7px 10px;border-bottom:1px solid var(--line);white-space:nowrap;font-size:13.5px}
th{font:600 12px var(--sans);color:var(--muted)}
td{font-family:var(--mono);font-size:12.5px}
tbody tr:last-child td{border-bottom:0}
td.none{font-family:var(--sans);color:var(--muted)}
</style>
</head>
<body>
<header class="top" data-page="scorecard"></header>
<main>{body}</main>
</body>
</html>
"""
