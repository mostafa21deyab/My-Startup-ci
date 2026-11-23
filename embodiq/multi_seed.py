"""Multi-seed evaluation: each learned model beside its simple baseline over several seeds, not one run.

The scorecard shows one demo run. One run is one draw of the simulator's noise, so this command plays several:
`python -m embodiq evaluate-seeds --out FILE`. It writes a JSON report with every seed's numbers, and for each
measure the median and the spread (lowest to highest) across seeds.

1. Bands vs TSPulse, and the straight-line trend vs Chronos: each full-story seed and each healthy seed is replayed
   offline. The played samples go into a fresh evidence store as a collector would write them (change-only reports,
   the machine clock as source timestamp, receive times on the demo's schedule); then the same evaluators the
   dashboard runs (bands, TSPulse, early warning) read that evidence in order, the workflow opens the incident
   episodes, and the scorecard's own sections score the replay. The truth store is written on the replay clock and
   read only after the replay ended. Evaluators read observations in id order and keep their own state, so reading
   the whole replay at once gives what reading it live gives, without processing lag.
   - Lead time counts from when a deviation was declared (could be shown); the lead from its first report outside
     healthy is kept beside it (`first_report_lead_hours`) to show what that difference is.
   - On healthy seeds every deviation and every early warning is a false alarm (no fault was injected).
2. Case memory vs its baseline rule: calibrated and measured on generated incidents with several generation seeds.
3. Likely causes vs the nearest-centroid baseline: trained on generated incidents with several seeds (smaller than
   the shipped model, so faster), measured on each seed's held-out incidents.

All numbers come from the simulated cell, never a real factory. Seeds are disjoint from the fit seeds (1-12) and
the demo seeds (45, 47) by default.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import median
import tempfile

STORY_SEEDS = (101, 102, 103, 104, 105)
HEALTHY_SEEDS = (201, 202, 203, 204, 205)
CASE_SEEDS = (1001, 1002, 1003, 1004, 1005)
CAUSE_SEEDS = (2001, 2002, 2003, 2004, 2005)
CAUSE_INCIDENTS = 2000
START = datetime(2026, 1, 1, 6, tzinfo=timezone.utc)  # the replay clock starts here, not at wall time


def _drain(evaluator):
    try:
        while evaluator.step(limit=5000):
            pass
    finally:
        evaluator.close()


def record(directory, scenario, seed, run_seconds=60):
    """Write one played run to `directory`: evidence (as collected) and truth (on the replay clock). Returns the
    paths."""
    from asyncua import ua
    from .packaging import NAMESPACE, PERIOD, SIGNAL_TYPES, STATIONS, play
    from .store import Store
    from .truth import TruthStore
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths = {name: directory / f"{name}.sqlite" for name in ("evidence", "workflow", "inferences", "truth")}
    clock = {"now": START}
    store = Store(paths["evidence"])
    with TruthStore(paths["truth"], clock=lambda: clock["now"].isoformat()) as truth:
        run = truth.start_run(scenario, seed, run_seconds, machine_start=START)
        last, received = {}, START
        for sample in play(scenario, seed, run_seconds):
            received = START + timedelta(seconds=sample["index"] * PERIOD)
            clock["now"] = received
            for fault in sample["onsets"]:
                truth.fault_began(run, fault, sample["machine_hours"])
            for fault_id in sample["repairs"]:
                truth.fault_repaired(run, fault_id, sample["machine_hours"])
            machine, offset = START + timedelta(hours=sample["machine_hours"]), 0
            # The faulted station reports first, as in the demo's playback.
            for station in sorted(STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
                endpoint = f"opc.tcp://127.0.0.1:4840/embodiq/{station}/"
                for signal, value in sample["stations"][station].items():
                    if last.get((station, signal)) == value:
                        continue
                    last[(station, signal)] = value
                    offset += 1
                    at = received + timedelta(microseconds=10 * offset)
                    store.observe(STATIONS[station]["source"], endpoint, NAMESPACE.format(station=station), signal,
                                  signal, ua.DataValue(ua.Variant(value, SIGNAL_TYPES[signal]), SourceTimestamp=machine,
                                                       ServerTimestamp=at), at.isoformat(), session_id="replay")
        store.close()
        clock["now"] = received + timedelta(seconds=PERIOD)
        truth.end_run(run)
    return paths


def replay(directory, scenario, seed, health=None, forecaster=None, likely_causes=None, threshold=0.5,
           run_seconds=60):
    """Record one run, run the evaluators on it and score it with the scorecard's sections."""
    from .baseline import Evaluator, healthy_bands
    from .early_warning import Watcher
    from .scorecard import Run, _tspulse_section, bands_section, early_warning_section
    from .truth import read_run
    from .workflow import Workflow
    paths = record(directory, scenario, seed, run_seconds)
    _drain(Evaluator(paths["evidence"], paths["inferences"], healthy_bands()))
    if health is not None:
        from .tspulse import HealthEvaluator
        _drain(HealthEvaluator(paths["evidence"], paths["inferences"], health))
    _drain(Watcher(paths["evidence"], paths["inferences"], forecaster, threshold, likely_causes))
    workflow = Workflow(paths["evidence"], paths["workflow"], inference_path=paths["inferences"])
    while workflow.sync(2000)["sync"]["more"]:
        pass
    run = Run(read_run(paths["truth"]), workflow, paths["evidence"], paths["inferences"])
    sections = {"bands": bands_section(run), "warnings": early_warning_section(run)}
    if health is not None:
        sections["tspulse"] = _tspulse_section(run)
    return run, sections


def _first_report_leads(run, section, model_id):
    """Per fault: the lead time had it counted from the first deviation's first report outside healthy."""
    from .scorecard import acting, at, deviation_sources
    deviations = run.deviations(model_id)
    leads = {}
    for fault, row in zip(run.faults, section["rows"]):
        mine = [d for d in deviations if d["source"] in deviation_sources(fault) and acting(fault, d["started_at"])]
        first = min(mine, key=lambda d: at(d["started_at"]), default=None)
        incident = run.matches[fault["id"]]
        leads[fault["id"]] = (round(run.machine_hours(fault, incident["recorded_at"])
                                    - run.machine_hours(fault, first["started_at"]), 2)
                              if first and incident else None)
    return leads


def _value(section, label):
    return next(m["value"] for m in section["measures"] if m["label"] == label)


def deviation_result(run, section, model_id):
    """One method's deviations on one replayed run: lead per fault (declared and first report), false ones."""
    first = _first_report_leads(run, section, model_id)
    return {"deviations": _value(section, "Deviations"), "false_deviations": _value(section, "False deviations"),
            "faults": {row["fault"]: {"known_cause": row["known_cause"], "lead_hours": row["lead_hours"],
                                      "first_report_lead_hours": first[row["fault"]]} for row in section["rows"]}}


def warning_result(section):
    """Both early-warning methods on one replayed run: lead per gradual fault, false warnings."""
    if section is None:
        return None
    measures = {m["label"]: m["value"] for m in section["measures"]}
    out = {}
    for method, name in (("trend", "straight-line trend"), ("chronos", "Chronos")):
        out[method] = {"false_warnings": measures.get(f"False warnings · {name}"),
                       "faults": {row["fault"]: row[f"{method}_lead_hours"] for row in section["rows"]
                                  if row["development"] == "gradual"}}
    out["chronos_ran"] = measures.get("Chronos") is not None and not str(measures["Chronos"]).startswith("not run")
    return out


def spread(values):
    """Median and range of the values that exist; `n` counts them, `missing` the seeds without one."""
    present = [v for v in values if v is not None]
    return {"median": round(median(present), 2) if present else None,
            "low": min(present) if present else None, "high": max(present) if present else None,
            "n": len(present), "missing": len(values) - len(present), "values": list(values)}


def _faults(per_seed, method, key="lead_hours"):
    """Per fault id: the spread of one deviation result across seeds."""
    ids = sorted({fault for seed in per_seed for fault in seed[method]["faults"]})
    return {fault: spread([seed[method]["faults"].get(fault, {}).get(key) for seed in per_seed]) for fault in ids}


def evaluate_streams(story_seeds=STORY_SEEDS, healthy_seeds=HEALTHY_SEEDS, health=None, forecaster=None,
                     likely_causes=None, threshold=0.5, run_seconds=60, workdir=None, log=None):
    """Bands vs TSPulse and trend vs Chronos over the story and healthy seeds."""
    from .fault_scenarios import load_scenario
    say = log or (lambda message: None)
    workdir = Path(workdir or tempfile.mkdtemp(prefix="embodiq-seeds-"))
    story, healthy = [], []
    for kind, name, seeds, into in (("story", "full-story", story_seeds, story),
                                    ("healthy", "healthy", healthy_seeds, healthy)):
        scenario = load_scenario(name)
        for seed in seeds:
            say(f"Replaying {name} seed {seed}...")
            run, sections = replay(workdir / f"{kind}-{seed}", scenario, seed, health, forecaster, likely_causes,
                                   threshold, run_seconds)
            entry = {"seed": seed, "bands": deviation_result(run, sections["bands"], "healthy-bands"),
                     "warnings": warning_result(sections["warnings"])}
            if "tspulse" in sections:
                entry["tspulse"] = deviation_result(run, sections["tspulse"], "tspulse")
            into.append(entry)
    methods = ["bands"] + (["tspulse"] if health is not None else [])
    summary = {"deviations": {}, "early_warning": {}}
    for method in methods:
        summary["deviations"][method] = {
            "lead_hours": _faults(story, method), "first_report_lead_hours": _faults(story, method,
                                                                                     "first_report_lead_hours"),
            "false_deviations_story": spread([s[method]["false_deviations"] for s in story]),
            "false_alarms_healthy": spread([s[method]["deviations"] for s in healthy])}
    chronos_ran = any((s["warnings"] or {}).get("chronos_ran") for s in story + healthy)
    for method in ("trend", "chronos") if chronos_ran else ("trend",):
        runs = [s for s in story if s["warnings"]]
        summary["early_warning"][method] = {
            "lead_hours": {fault: spread([s["warnings"][method]["faults"].get(fault) for s in runs])
                           for fault in sorted({f for s in runs for f in s["warnings"][method]["faults"]})},
            "false_warnings_story": spread([s["warnings"][method]["false_warnings"] for s in runs]),
            "false_warnings_healthy": spread([s["warnings"][method]["false_warnings"] for s in healthy
                                              if s["warnings"]])}
    return {"story_seeds": list(story_seeds), "healthy_seeds": list(healthy_seeds),
            "tspulse": health.model["title"] if health is not None else None,
            "chronos": getattr(forecaster, "title", None), "likely_causes_gate": likely_causes is not None,
            "per_seed": {"story": story, "healthy": healthy}, "summary": summary,
            "baseline_wins": streams_baseline_wins(summary)}


def _better(a, b, higher):
    if a is None or b is None or a == b:
        return False
    return a > b if higher else a < b


def streams_baseline_wins(summary):
    """Plain statements of where the simple baseline's median beats the learned model's."""
    wins = []
    pairs = (("deviations", "bands", "tspulse", "bands", "TSPulse"),
             ("early_warning", "trend", "chronos", "straight-line trend", "Chronos"))
    for group, simple, learned, simple_name, learned_name in pairs:
        if learned not in summary[group]:
            continue
        a, b = summary[group][simple], summary[group][learned]
        for fault, lead in a["lead_hours"].items():
            other = b["lead_hours"].get(fault, {})
            if _better(lead["median"], other.get("median"), True) or (lead["n"] > other.get("n", 0)):
                wins.append(f"{fault}: {simple_name} median lead {lead['median']} h on {lead['n']} seeds vs "
                            f"{learned_name} {other.get('median')} h on {other.get('n')}")
        for key in [k for k in a if k.startswith("false_")]:
            if _better(a[key]["median"], b[key]["median"], False):
                wins.append(f"{key}: {simple_name} median {a[key]['median']} vs {learned_name} {b[key]['median']}")
    return wins


def evaluate_case_memory(seeds=CASE_SEEDS, health=None, log=None):
    """Case memory vs its baseline rule over several generation seeds (calibration and held-out per seed)."""
    from .case_memory import backend, remember
    say, per_seed = log or (lambda message: None), []
    for seed in seeds:
        say(f"Calibrating case memory, seed {seed}...")
        card = remember(backend(health), seed=seed).card
        row = {"seed": seed, "backend": card["backend"]["title"], "fallback": card.get("fallback_reason"),
               "threshold_method": card.get("threshold_method"), "threshold": card["threshold"]}
        for side in ("model", "baseline"):
            m = card["measured"][side]
            row[side] = {k: m[k] for k in ("incidents", "shown", "wrong_share", "found_share", "hit_share")}
            row[side]["unfamiliar_wrong"] = card["measured"]["unfamiliar"][side]["wrong"]
        per_seed.append(row)
    summary = {side: {key: spread([r[side][key] for r in per_seed])
                      for key in ("shown", "wrong_share", "found_share", "hit_share", "unfamiliar_wrong")}
               for side in ("model", "baseline")}
    wins = [f"{key}: baseline median {summary['baseline'][key]['median']} vs model {summary['model'][key]['median']}"
            for key, higher in (("wrong_share", False), ("found_share", True), ("hit_share", True),
                                ("unfamiliar_wrong", False))
            if _better(summary["baseline"][key]["median"], summary["model"][key]["median"], higher)]
    return {"seeds": list(seeds), "per_seed": per_seed, "summary": summary, "baseline_wins": wins}


def evaluate_likely_causes(seeds=CAUSE_SEEDS, incidents=CAUSE_INCIDENTS, log=None):
    """The likely-causes model vs the nearest-centroid baseline, each seed its own generated incidents and split."""
    from .likely_causes import LikelyCauses, train
    say, per_seed = log or (lambda message: None), []
    for seed in seeds:
        say(f"Training likely causes on {incidents} incidents, seed {seed}...")
        with tempfile.TemporaryDirectory() as out:
            train(incidents, seed, out)
            model = LikelyCauses(out)
            per_seed.append({"seed": seed, "model": _cause_row(model.held_out()),
                             "baseline": _cause_row(model.held_out_baseline())})
    summary = {side: {key: spread([r[side][key] for r in per_seed]) for key in ("listed", "single", "top_pick")}
               for side in ("model", "baseline")}
    wins = [f"{key}: baseline median {summary['baseline'][key]['median']}% vs model {summary['model'][key]['median']}%"
            for key in ("listed", "single", "top_pick")
            if _better(summary["baseline"][key]["median"], summary["model"][key]["median"], True)]
    return {"seeds": list(seeds), "incidents": incidents, "per_seed": per_seed, "summary": summary,
            "baseline_wins": wins}


def _cause_row(held):
    return {key: held[key] for key in ("incidents", "listed", "listed_ci", "single", "single_ci", "top_pick",
                                       "top_pick_ci")}


def evaluate(out, story_seeds=STORY_SEEDS, healthy_seeds=HEALTHY_SEEDS, case_seeds=CASE_SEEDS,
             cause_seeds=CAUSE_SEEDS, health=None, forecaster=None, likely_causes=None, threshold=0.5, log=None,
             workdir=None):
    """Run every comparison and write the report to `out` (JSON). Returns the report."""
    report = {"note": "Simulated packaging cell only: not evidence about a real machine. Median and range across "
                      "seeds; per-seed values kept. Thresholds and levels are settings, not measured calibration.",
              "streams": evaluate_streams(story_seeds, healthy_seeds, health, forecaster, likely_causes, threshold,
                                          workdir=workdir, log=log)}
    if case_seeds:
        report["case_memory"] = evaluate_case_memory(case_seeds, health, log)
    if cause_seeds:
        report["likely_causes"] = evaluate_likely_causes(cause_seeds, log=log)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    return report


def _seeds(text):
    return tuple(int(part) for part in text.split(",") if part.strip()) if text else ()


def main(args, say=print):
    """The `evaluate-seeds` command: real TSPulse and Chronos when set up (else says which runs without them)."""
    health = forecaster = model = None
    if not args.no_tspulse:
        from . import tspulse
        try:
            health = tspulse.load()
            say(f"TSPulse on: {health.model['title']}")
        except tspulse.Unavailable as error:
            say(f"TSPulse off (bands only): {error}")
    if not args.no_chronos:
        from .early_warning import ChronosForecaster, Unavailable, model_dir
        try:
            forecaster = ChronosForecaster(model_dir())
            say(f"Chronos on: {forecaster.title}")
        except Unavailable as error:
            say(f"Chronos off (straight-line trend only): {error}")
    if args.likely_causes_model:
        from .likely_causes import LikelyCauses, ModelMissing
        try:
            model = LikelyCauses(args.likely_causes_model)
            say(f"Early-warning likely-causes gate on: model {model.version}")
        except ModelMissing as error:
            say(f"Early-warning likely-causes gate off: {error}")
    report = evaluate(args.out, _seeds(args.story_seeds), _seeds(args.healthy_seeds), _seeds(args.case_seeds),
                      _seeds(args.cause_seeds), health, forecaster, model, log=lambda m: say(m))
    say(f"Report written to {args.out}")
    for section in ("streams", "case_memory", "likely_causes"):
        for line in (report.get(section) or {}).get("baseline_wins", ()):
            say(f"Baseline wins ({section}): {line}")
    return report
