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
   - On healthy seeds every deviation and every early warning is a false positive (no fault was injected).
2. Case memory vs its baseline rule: calibrated and measured on generated incidents with several generation seeds.
3. Likely causes vs the nearest-centroid baseline: trained on generated incidents with several seeds (smaller than
   the shipped model, so faster), measured on each seed's held-out incidents.

4. Public datasets (#66, spec #62 Track 2; `--dataset NAME`): the benchmark on real analogues, through the data
   contract (`embodiq.datasets`). Bands and TSPulse are fitted on the dataset's training split (by time) only; its
   held-out split is replayed offline into a fresh evidence store exactly as above, its recorded faults written to
   the truth store first and readable only after the evaluators ran (`evaluate_dataset`); the scorecard's
   `recorded_fault_section` scores each method. Every learned model's row has its baseline's row on the same runs,
   or the benchmark fails (`MissingBaseline`). `network_smoke` sends a slice over the real OPC UA path into the
   collector and checks it gives the same evidence as the offline replay. A dataset of separate sessions (SKAB, #68)
   is one such run per session; its rows pool them, and its own `summarise` adds per-onset results and its
   leaderboard's metric.

Numbers of 1-3 come from the simulated cell, of 4 from real analogues; never from a real factory. Seeds are
disjoint from the fit seeds (1-12) and the demo seeds (45, 47) by default.
"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from statistics import median
import tempfile

from .datasets import DatasetMissing  # noqa: F401  (raised by evaluate_dataset; callers catch it from here)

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


class Collected:
    """Writes reports into an evidence store as the collector would: changed values only, the source's own clock as
    source timestamp, receive times on the replay clock (10 µs apart within one sample)."""

    def __init__(self, store, session_id="replay"):
        self.store, self.session_id, self.last, self.count = store, session_id, {}, 0

    def write(self, source, endpoint, namespace, values, types, machine, received, offset=0):
        """Write one source's values of one sample; returns the sample's offset so far (for the next source)."""
        from asyncua import ua
        for signal, value in values.items():
            if self.last.get((source, signal)) == value:
                continue
            self.last[(source, signal)] = value
            offset += 1
            at = received + timedelta(microseconds=10 * offset)
            self.store.observe(source, endpoint, namespace, signal, signal,
                               ua.DataValue(ua.Variant(value, types[signal]), SourceTimestamp=machine,
                                            ServerTimestamp=at), at.isoformat(), session_id=self.session_id)
            self.count += 1
        return offset


def _paths(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    return {name: directory / f"{name}.sqlite" for name in ("evidence", "workflow", "inferences", "truth")}


def record(directory, scenario, seed, run_seconds=60, cell="legacy"):
    """Write one played run to `directory`: evidence (as collected) and truth (on the replay clock). Returns the
    paths. `cell` names the simulator that plays it (`embodiq.simulators`)."""
    from .simulators import simulator
    from .store import Store
    played = simulator(cell)
    NAMESPACE, PERIOD, SIGNAL_TYPES, STATIONS, play = (played.NAMESPACE, played.PERIOD, played.SIGNAL_TYPES,
                                                        played.STATIONS, played.play)
    from .truth import TruthStore
    paths = _paths(directory)
    clock = {"now": START}
    store = Store(paths["evidence"])
    collected = Collected(store)
    # A physics run's recorded faults (starting ages, drawn lives, signatures) go only to the truth store.
    recorded = ({f["id"]: f for f in played.recorded_faults(scenario, seed, run_seconds)}
                if scenario["faults"] and hasattr(played, "recorded_faults") else None)
    with TruthStore(paths["truth"], clock=lambda: clock["now"].isoformat()) as truth:
        run = truth.start_run(scenario if cell == "legacy" else dict(scenario, simulator=cell), seed, run_seconds,
                              machine_start=START)
        received = START
        for sample in play(scenario, seed, run_seconds):
            received = START + timedelta(seconds=sample["index"] * PERIOD)
            clock["now"] = received
            truth.write_sample(run, sample, recorded)
            machine, offset = START + timedelta(hours=sample["machine_hours"]), 0
            # The faulted station reports first, as in the demo's playback.
            for station in sorted(STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
                offset = collected.write(STATIONS[station]["source"], f"opc.tcp://127.0.0.1:4840/embodiq/{station}/",
                                         NAMESPACE.format(station=station), sample["stations"][station],
                                         SIGNAL_TYPES, machine, received, offset)
        store.close()
        clock["now"] = received + timedelta(seconds=PERIOD)
        truth.end_run(run)
    return paths


def replay(directory, scenario, seed, health=None, forecaster=None, likely_causes=None, threshold=0.5,
           run_seconds=60, cell="legacy"):
    """Record one run, run the evaluators on it and score it with the scorecard's sections."""
    from .baseline import Evaluator, healthy_bands
    from .early_warning import Watcher
    from .scorecard import Run, _tspulse_section, bands_section, early_warning_section
    from .truth import read_run
    from .workflow import Workflow
    paths = record(directory, scenario, seed, run_seconds, cell)
    _drain(Evaluator(paths["evidence"], paths["inferences"], healthy_bands(cell)))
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


PHYSICS_STORY = "physics-story"  # the physics cell's story: worn parts at starting ages, events, conditions (#70)


def evaluate_streams(story_seeds=STORY_SEEDS, healthy_seeds=HEALTHY_SEEDS, health=None, forecaster=None,
                     likely_causes=None, threshold=0.5, run_seconds=60, workdir=None, log=None, cell="legacy",
                     story_scenario=None, methods=None):
    """Bands vs TSPulse and trend vs Chronos over the story and healthy seeds, on the named simulated cell. On the
    legacy cell the story is `full-story`, scored against its injected faults; on the physics cell (#70) it is
    `physics-story` (or `story_scenario`), scored against its recorded faults (`physics_story_result`). `methods`
    limits the reported methods (keys of STREAM_BASELINES); a learned one without its baseline fails before any run
    (MissingBaseline, owner rule: always a baseline)."""
    from .fault_scenarios import load_scenario
    methods = tuple(methods or STREAM_BASELINES)
    require_stream_baselines(methods)
    if health is None or "tspulse" not in methods:
        health = None
    if forecaster is None or "chronos" not in methods:
        forecaster = None
    say = log or (lambda message: None)
    workdir = Path(workdir or tempfile.mkdtemp(prefix="embodiq-seeds-"))
    story, healthy = [], []
    story_name = story_scenario or ("full-story" if cell == "legacy" else PHYSICS_STORY)
    for kind, name, seeds, into in (("story", story_name, story_seeds, story),
                                    ("healthy", "healthy", healthy_seeds, healthy)):
        scenario = load_scenario(name)
        for seed in seeds:
            say(f"Replaying {name} seed {seed}...")
            run, sections = replay(workdir / f"{kind}-{seed}", scenario, seed, health, forecaster, likely_causes,
                                   threshold, run_seconds, cell)
            if scenario.get("format") == "physics" and scenario["faults"]:
                into.append(physics_story_result(run, seed, health is not None, forecaster))
                continue
            entry = {"seed": seed, "bands": deviation_result(run, sections["bands"], "healthy-bands"),
                     "warnings": warning_result(sections["warnings"])}
            if "tspulse" in sections:
                entry["tspulse"] = deviation_result(run, sections["tspulse"], "tspulse")
            into.append(entry)
    methods = ["bands"] + (["tspulse"] if health is not None else [])
    summary = {"deviations": {}, "early_warning": {}}
    legacy_story = [s for s in story if "bands" in s]
    for method in methods:
        summary["deviations"][method] = {
            "lead_hours": _faults(legacy_story, method), "first_report_lead_hours": _faults(
                legacy_story, method, "first_report_lead_hours"),
            "false_deviations_story": spread([s[method]["false_deviations"] for s in legacy_story]),
            "false_positives_healthy": spread([s[method]["deviations"] for s in healthy])}
    chronos_ran = any((s.get("warnings") or {}).get("chronos_ran") for s in legacy_story + healthy)
    for method in ("trend", "chronos") if chronos_ran else ("trend",):
        runs = [s for s in legacy_story if s["warnings"]]
        summary["early_warning"][method] = {
            "lead_hours": {fault: spread([s["warnings"][method]["faults"].get(fault) for s in runs])
                           for fault in sorted({f for s in runs for f in s["warnings"][method]["faults"]})},
            "false_warnings_story": spread([s["warnings"][method]["false_warnings"] for s in runs]),
            "false_warnings_healthy": spread([s["warnings"][method]["false_warnings"] for s in healthy
                                              if s["warnings"]])}
    require_stream_baselines((*summary["deviations"], *summary["early_warning"]))
    report = {"simulator": cell, "story_scenario": story_name, "story_seeds": list(story_seeds),
              "healthy_seeds": list(healthy_seeds),
              "tspulse": health.model["title"] if health is not None else None,
              "chronos": getattr(forecaster, "title", None), "likely_causes_gate": likely_causes is not None,
              "per_seed": {"story": story, "healthy": healthy}, "summary": summary,
              "baseline_wins": streams_baseline_wins(summary)}
    if cell == "physics":
        from .air_bridge import air_supply
        report["air_supply"] = air_supply()  # calibrated from MetroPT-3's training split (#71), claims, assumed
    if story and not legacy_story:
        report["recorded_faults"] = physics_story_summary(story)
        report["baseline_wins"] += physics_baseline_wins(report["recorded_faults"])
    return report


# The simulated streams' methods and each learned one's simple baseline (None: it is a baseline).
STREAM_BASELINES = {"bands": None, "tspulse": "bands", "trend": None, "chronos": "trend"}


def require_stream_baselines(methods):
    """Raise MissingBaseline when a learned stream method is chosen without its simple baseline."""
    for method in methods:
        baseline = STREAM_BASELINES[method]
        if baseline and baseline not in methods:
            raise MissingBaseline(f"{method} is chosen without its baseline {baseline}; every learned model is "
                                  "reported beside its simple baseline on the same runs")


# Each method on a physics story run: (report key, model id or None for the Chronos forecaster, inference kind, its
# baseline's key). Bands and the straight-line trend are the simple baselines.
SUDDEN = "Not scored (sudden: out of spec at the stop, ② = ③)"  # no window a warning could fall in
PHYSICS_METHODS = (("bands", "healthy-bands", "deviation", None), ("tspulse", "tspulse", "deviation", "bands"),
                   ("trend", "straight-line-trend", "early_warning", None),
                   ("chronos", None, "early_warning", "trend"))


def _machine_hours(truth, iso):
    """Machine hours since the run began at a replay-clock time."""
    from .scorecard import at
    return None if iso is None else round((at(iso) - at(truth["machine_start"])).total_seconds()
                                          * truth["compression"] / 3600, 2)


def physics_story_result(run, seed, tspulse_on, forecaster):
    """One physics story run against its recorded faults (#70), read after the run ended: when each went out of
    spec (②) and stopped the cell (③), the ones no signal or test could show (not detectable, listed apart, not
    scored), and per method the scorecard's `recorded_fault_section` for each scored fault on the sources it acts
    on: hit (a deviation or warning inside ②→③, or ② to its repair or the run's end), its delay from ② and lead to ③ in
    machine hours. A deviation or warning before a part's ② on its sources is a false positive, also counted on its own line (real
    wear may have been seen early); every deviation or warning in no fault's window on its sources is a false positive."""
    from .inferences import read_inferences
    truth = run.truth
    faults = truth["recorded_faults"]
    recorded = [{"id": f["id"], "kind": f["kind"], "listed": f["params"]["listed"], "where": f["where"],
                 "began_hours": _machine_hours(truth, f["began_at"]),
                 "out_of_spec_hours": _machine_hours(truth, f["out_of_spec_at"]),
                 "stop_hours": _machine_hours(truth, f["stop_at"]),
                 "repaired_hours": _machine_hours(truth, f["repaired_at"]), "sudden": f["params"]["sudden"],
                 "not_detectable": f["params"]["not_detectable"], "would_show": f["params"]["would_show"],
                 "shown_by": sorted(f["params"]["shown_by"]),
                 "starting_age": f["params"].get("starting_age")} for f in faults]
    entry = {"seed": seed, "recorded_faults": recorded,
             "not_detectable": [f["id"] for f in faults if f["params"]["not_detectable"]],
             "not_out_of_spec": [f["id"] for f in faults if not f["out_of_spec_at"]], "methods": {}}
    for key, model_id, kind, baseline in PHYSICS_METHODS:
        if (key == "tspulse" and not tspulse_on) or (key == "chronos" and forecaster is None):
            continue
        wanted = model_id or forecaster.id
        raised = [a for a in read_inferences(run.inference_path, kind=kind, limit=10 ** 7)
                  if a["model"]["id"] == wanted]
        entry["methods"][key] = {"model_id": wanted, "baseline": baseline} | physics_method(truth, raised, kind)
    require_stream_baselines(tuple(entry["methods"]))
    return entry


def physics_method(truth, raised, kind):
    """One method's deviations or warnings (deviations, or early warnings with `kind` "early_warning") against a physics run's
    scored recorded faults, on the sources each acts on: per fault its result, signal, delay from ② and lead to ③
    in machine hours; the deviations or warnings, the false ones, and the false ones before a part's ② (real wear seen early)."""
    from .scorecard import affected_sources, at, deviation_sources, recorded_fault_section
    scored = [f for f in truth["recorded_faults"] if f["out_of_spec_at"] and not f["params"]["not_detectable"]]
    end = at(truth["machine_start"]) + timedelta(seconds=truth["run_seconds"])
    hours = truth["compression"] / 3600
    rows, inside, early = {}, set(), set()
    for fault in scored:
        station = fault["where"].split(" · ")[0]
        sources = deviation_sources({"station": station}) if kind == "deviation" else affected_sources(station)
        mine = [a for a in raised if a["source"] in sources]
        row = recorded_fault_section(dict(truth, recorded_faults=[fault]), mine, fault["kind"])["rows"][0]
        began, spec = at(fault["began_at"]), at(fault["out_of_spec_at"])
        stop = at(fault["stop_at"] or fault["repaired_at"]) if fault["stop_at"] or fault["repaired_at"] else end
        for shown in mine:
            when = at(shown["payload"].get("declared_at") or shown["started_at"])
            if spec <= when < stop:
                inside.add(shown["id"])
            elif began <= when < spec:
                early.add(shown["id"])
        result = SUDDEN if fault["params"]["sudden"] else row["result"]
        rows[fault["id"]] = {"result": result, "signal": row["deviation_signal"],
                             "delay_hours": None if row["delay_seconds"] is None else round(
                                 row["delay_seconds"] * hours, 2),
                             "lead_hours": None if row.get("lead_seconds") is None else round(
                                 row["lead_seconds"] * hours, 2)}
    return {"faults": rows, "raised": len(raised), "false_positives": sum(a["id"] not in inside for a in raised),
            "false_positives_before_out_of_spec": len(early - inside)}


def physics_story_summary(story):
    """Per method across the physics story seeds: hits and misses of the scored recorded faults, the spread of
    lead to the stop per fault, false positives; and the not-detectable recorded faults, counted apart."""
    methods = {}
    for key, _, _, baseline in PHYSICS_METHODS:
        runs = [s["methods"][key] for s in story if key in s["methods"]]
        if not runs:
            continue
        results = [r for run in runs for r in run["faults"].values()]
        ids = sorted({fid for run in runs for fid in run["faults"]})
        methods[key] = {"baseline": baseline, "hits": sum(r["result"] == "Hit" for r in results),
                        "misses": sum(r["result"] == "Miss" for r in results),
                        "sudden": sum(r["result"] == SUDDEN for r in results),
                        "lead_hours": {fid: spread([run["faults"].get(fid, {}).get("lead_hours") for run in runs])
                                       for fid in ids},
                        "false_positives": spread([run["false_positives"] for run in runs]),
                        "false_positives_before_out_of_spec": spread([run["false_positives_before_out_of_spec"]
                                                                   for run in runs])}
    return {"label": "simulated (physics cell)", "methods": methods,
            "out_of_spec_and_stop": {str(s["seed"]): {f["id"]: [f["out_of_spec_hours"], f["stop_hours"]]
                                                      for f in s["recorded_faults"]} for s in story},
            "not_detectable": {str(s["seed"]): [{"id": f["id"], "would_show": f["would_show"]}
                                                for f in s["recorded_faults"] if f["not_detectable"]]
                               for s in story}}


def physics_baseline_wins(summary):
    """Where the simple baseline beats the learned model on the physics story runs (hits, false positives)."""
    wins = []
    for key, row in summary["methods"].items():
        base = summary["methods"].get(row["baseline"]) if row["baseline"] else None
        if base is None:
            continue
        if base["hits"] > row["hits"]:
            wins.append(f"physics story hits: {row['baseline']} {base['hits']} vs {key} {row['hits']}")
        if _better(base["false_positives"]["median"], row["false_positives"]["median"], False):
            wins.append(f"physics story false positives (median): {row['baseline']} {base['false_positives']['median']} "
                        f"vs {key} {row['false_positives']['median']}")
    return wins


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


class MissingBaseline(ValueError):
    """A learned model's report row has no row of its simple baseline on the same runs (owner rule: always a
    baseline). The benchmark fails rather than report it alone."""


# Methods on a dataset's channels: simple baselines, each learned model naming its baseline. `kind`: what it writes
# (a deviation, or an early warning from the Watcher). Which run on a dataset: its adapter's `methods`.
METHODS = {"healthy-bands": {"role": "baseline", "baseline": None, "title": "Healthy bands · median ± 3·MAD per "
                                                                            "second of the cycle",
                             "kind": "deviation"},
           "tspulse": {"role": "learned", "baseline": "healthy-bands", "title": "TSPulse health score",
                       "kind": "deviation"},
           "fixed-threshold": {"role": "baseline", "baseline": None, "title": "Fixed pressure threshold",
                               "kind": "deviation"},
           "rolling-z": {"role": "baseline", "baseline": None, "title": "Rolling z-score", "kind": "deviation"},
           "duty-change": {"role": "baseline", "baseline": None, "title": "Compressor duty-cycle change",
                           "kind": "deviation"},
           "straight-line-trend": {"role": "baseline", "baseline": None, "title": "Straight-line trend · Theil-Sen "
                                                                                  "over the last 4 h",
                                   "kind": "early_warning"},
           "chronos": {"role": "learned", "baseline": "straight-line-trend", "title": "Chronos quantile forecast",
                       "kind": "early_warning"}}
RULES = {"fixed-threshold": "Evaluator", "rolling-z": "RollingZ", "duty-change": "DutyChange"}


def require_baselines(rows):
    """Raise MissingBaseline unless every learned row has its baseline's row on the same runs."""
    for row in rows:
        if row["role"] == "learned" and not any(other["method"] == row["baseline"] and other["runs"] == row["runs"]
                                                for other in rows):
            raise MissingBaseline(f"{row['method']} has no {row['baseline']} row on the same runs ({row['runs']}); "
                                  "every learned model is reported beside its simple baseline")


def _windows_of(faults, kind):
    from .store import instant
    return [(instant(f["began_at"]), instant(f["repaired_at"]) if f["repaired_at"] else None) for f in faults
            if f["kind"] == kind]


def _inside(when, windows):
    return any(began <= when and (ended is None or when < ended) for began, ended in windows)


def healthy_rows(adapter, channels, kind):
    """The training split's healthy reports: (rows, stretches). Rows are (source, signal, condition value, value) of
    every sample outside every recorded fault of `kind` (the training split's own truth says which were healthy);
    stretches are (source, [(report, condition value), ...]) of each unbroken healthy run."""
    from .baseline import Condition
    windows = _windows_of(adapter.recorded_faults("train"), kind)
    # A source with no operating condition or running state (MetroPT-3): one group per signal, every report judged.
    condition = Condition({"condition": getattr(adapter, "condition", "line_speed"), "gate": getattr(adapter, "gate", None)})
    machine, rows, stretches, stretch = {}, [], [], []
    for sample in adapter.samples("train", channels):
        for signal, value in sample.values.items():
            condition.note(machine, signal, value, sample.time.isoformat())
        if _inside(sample.time, windows):
            if stretch:
                stretches.append((adapter.name, stretch))
                stretch = []
            continue
        key = condition.value(machine, sample.time.isoformat())
        report = {name: sample.values[name] for name in channels if name in sample.values}
        rows += [(adapter.name, name, key, value) for name, value in report.items()]
        stretch.append((report, key))
    if stretch:
        stretches.append((adapter.name, stretch))
    return rows, stretches


def fit_dataset(adapter, channels, kind, scorer=None):
    """The bands and, with a TSPulse scorer, its health model, fitted on the training split only, on its samples
    outside every recorded fault of `kind` (the training split's own truth says which were healthy)."""
    from .baseline import fit
    rows, stretches = healthy_rows(adapter, channels, kind)
    units = {(adapter.name, name): adapter.channels[name].unit for name in channels}
    fitted_on = f"training split, {adapter.split()['train_label']}, outside every recorded {kind}"
    bands = fit(rows, units, condition=adapter.condition, gate=adapter.gate,
                title=f"{_bands_title(adapter)} ({adapter.name})")
    bands["model"]["fitted_on"] = fitted_on
    health = None
    banded = [name for name in channels if any(b["signal"] == name for b in bands["bands"])]
    if scorer is not None and banded:
        from . import tspulse
        scored = {adapter.name: banded}  # a channel with no band (no healthy spread) cannot be put in its units
        limits = tspulse.calibrate_on(scorer, bands, scored, stretches)
        health = tspulse.Health(scorer, bands, limits, scored=scored, calibration=fitted_on)
    return bands, health


def record_source(directory, adapter, part, channels):
    """Replay one part of a dataset's split into a fresh evidence store as the collector would write it, after its
    recorded faults went into the truth store (the run stays live: they stay hidden). Returns (paths, truth store,
    run id, observations written, covered spans). Covered: (start, end) stretches whose samples are no more than the
    adapter's `gap_seconds` apart (None without one: the source has no gaps)."""
    from .store import Store, instant
    from .truth import TruthStore
    paths = _paths(directory)
    for path in paths.values():
        path.unlink(missing_ok=True)  # a fresh replay every time
    begin, finish = (instant(t) for t in adapter.split()[part])
    seconds = (finish - begin).total_seconds()
    clock = {"now": begin}
    truth = TruthStore(paths["truth"], clock=lambda: clock["now"].isoformat())
    run = truth.start_run({"name": f"{getattr(adapter, 'run_label', adapter.name)} {part}", "source": adapter.name, "part": part,
                           "machine_hours": seconds / 3600, "faults": []}, 0, seconds, machine_start=begin)
    for fault in adapter.recorded_faults(part):
        truth.record_fault(run, fault)
    store = Store(paths["evidence"])
    collected = Collected(store)
    endpoint, namespace = _endpoint(adapter.name), _namespace(adapter.name)
    types = _types(adapter, channels)
    gap = getattr(adapter, "gap_seconds", None)
    period = timedelta(seconds=getattr(adapter, "period_seconds", 1))
    covered = [] if gap else None
    for sample in adapter.samples(part, channels):
        clock["now"] = sample.time
        collected.write(adapter.name, endpoint, namespace, sample.values, types, sample.time, sample.time)
        if gap:  # each sample covers one period; a longer silence than `gap` ends the stretch
            if covered and (sample.time - covered[-1][1]).total_seconds() <= gap - period.total_seconds():
                covered[-1][1] = sample.time + period
            else:
                covered.append([sample.time, sample.time + period])
    store.close()
    clock["now"] = finish
    return paths, truth, run, collected.count, covered and [tuple(span) for span in covered]


def _endpoint(name, port=4840):
    return f"opc.tcp://127.0.0.1:{port}/embodiq/{name}/"


def _namespace(name):
    return f"urn:embodiq:dataset:{name}"


def _types(adapter, channels):
    from asyncua import ua
    return {name: getattr(ua.VariantType, adapter.channels[name].kind) for name in ("CycleCount", *channels)
            if name in adapter.channels}


def _bands_title(adapter):
    return getattr(adapter, "bands_title", METHODS["healthy-bands"]["title"])


def _rig(adapter):
    return getattr(adapter, "rig", "a hydraulic test rig")


def _system(adapter):
    """What the source is, as the report's labels say it."""
    return getattr(adapter, "system", None) or f"{_rig(adapter)} (not a pneumatic cell)"


def _noun(method, spec=None):
    return "early warning" if (spec or METHODS[method])["kind"] == "early_warning" else "deviation"


def _row(method, sections, runs, channels, kind, adapter, model_id=None, spec=None):
    """One method's report row, pooled over the sections of every run of the dataset (one for most datasets).
    `spec` (role, baseline, title, kind) defaults to the method's entry in METHODS."""
    from .unfamiliar import wilson
    spec = spec or METHODS[method]
    noun = _noun(method, spec)
    measures = [{m["label"]: m["value"] for m in section["measures"]} for section in sections]
    scored = [r for section in sections for r in section["rows"] if r["scored"]]
    total = (lambda label: sum(m.get(label, 0) for m in measures))
    healthy, false, episodes = round(total("Healthy hours"), 4), total(f"False {noun}s"), len(scored)
    row = {"method": method, "title": _bands_title(adapter) if method == "healthy-bands" else spec["title"],
           "role": spec["role"], "baseline": spec["baseline"], "kind": spec["kind"], "model_id": model_id or method,
           "runs": runs, "recorded_fault": kind, "channels": list(channels),
           "label": f"real analogue · measured on {episodes} held-out recorded faults of {_system(adapter)}",
           "episodes": episodes, "hits": total("Hits"), "misses": total("Misses"),
           "hit_share_ci_95": wilson(total("Hits"), episodes),
           "not_scored": total("Not scored (cut by the split)") + total("Not scored (no observations in it)"),
           "detection_delay_s": spread([r["delay_seconds"] for r in scored]),
           "false_positives": false, "healthy_hours": healthy,
           "false_positives_per_healthy_hour": round(false / healthy, 3) if healthy else None,
           f"{noun.replace(' ', '_')}_channels": sorted({c for m in measures for c in m[f"{noun.capitalize()} channels"]})}
    if any("lead_seconds" in r for r in scored):
        row["lead_to_stop_s"] = spread([r.get("lead_seconds") for r in scored])
    early = [value for m in measures for label, value in m.items() if label.startswith(f"False {noun}s in the ")]
    if early:
        row["false_positives_before_out_of_spec"] = sum(early)
    return row


def dataset_baseline_wins(rows):
    """Plain statements of where a simple baseline beats a learned model on the same runs: its own baseline first,
    then every other baseline row on those runs."""
    wins = []
    for row in (r for r in rows if r["role"] == "learned"):
        bases = sorted((r for r in rows if r["role"] == "baseline" and r["runs"] == row["runs"]),
                       key=lambda r: r["method"] != row["baseline"])
        for base in bases:
            wins += _wins(base, row)
    return wins


def _wins(base, row):
    """Where one baseline row beats one learned row."""
    wins = []
    if base["hits"] > row["hits"]:
        wins.append(f"hits: {base['method']} {base['hits']} vs {row['method']} {row['hits']} of {row['episodes']}")
    if _better(base["detection_delay_s"]["median"], row["detection_delay_s"]["median"], False):
        wins.append(f"median detection delay: {base['method']} {base['detection_delay_s']['median']} s vs "
                    f"{row['method']} {row['detection_delay_s']['median']} s")
    if "lead_to_stop_s" in base and _better(base["lead_to_stop_s"]["median"],
                                            row.get("lead_to_stop_s", {}).get("median"), True):
        wins.append(f"median lead to the stop: {base['method']} {base['lead_to_stop_s']['median']} s vs "
                    f"{row['method']} {row['lead_to_stop_s']['median']} s")
    if base["false_positives"] < row["false_positives"]:
        wins.append(f"false positives: {base['method']} {base['false_positives']} vs {row['method']} "
                    f"{row['false_positives']} in {row['healthy_hours']} healthy h")
    return wins


def _runs(adapter):
    """The independent runs of a dataset: one for a continuous recording (UCI Hydraulic, MetroPT-3), one per
    experiment when its files are separate sessions of the rig (SKAB: `runs()`), each with its own split, fit and
    replay."""
    return adapter.runs() if hasattr(adapter, "runs") else [adapter]


def _fitted(result, methods, forecaster):
    bands, health = result["bands"], result["health"]
    fitted = {"bands": {"version": bands["model"]["version"], "fitted_on": bands["model"]["fitted_on"],
                        "bands": len(bands["bands"]), "unbanded": result["unbanded"]} if bands is not None else None,
              "tspulse": {"version": health.model["version"], "limits": health.limits,
                          "scorer": health.scorer.title} if health is not None else None}
    if result["rules"]:
        fitted["rules"] = {method: result["rules"][method]["model"] for method in methods if method in result["rules"]}
    if result["series"] is not None:
        from dataclasses import asdict
        series = asdict(result["series"])
        fitted["early_warning"] = {"series": series | {"sources": list(series["sources"])},
                                   "chronos": getattr(forecaster, "title", None) if "chronos" in methods else None}
    return fitted


def _replay_run(part, name, methods, channels, where, scorer, forecaster, say, off):
    """One run of a dataset: fit on its training split, replay its held-out split, run the evaluators in order, end
    the run, read its recorded faults and score each method."""
    from .baseline import Evaluator
    from .inferences import read_inferences
    from .scorecard import recorded_fault_section
    from .truth import read_run
    kind, label = part.scored["kind"], part.split()["held_out_label"]
    say(f"Fitting on the {name} training split ({part.split()['train_label']})...")
    bands = health = None
    if {"healthy-bands", "tspulse"} & set(methods):
        bands, health = fit_dataset(part, channels, kind, scorer if "tspulse" in methods else None)
        if "tspulse" in methods and scorer is not None and health is None:
            off.append(f"TSPulse off on {label}: no scored channel has a healthy band")
    rules = part.rules() if set(RULES) & set(methods) else {}
    series = part.series() if {"straight-line-trend", "chronos"} & set(methods) else None
    say(f"Replaying the {name} held-out split from files ({label})...")
    paths, truth, run, observations, covered = record_source(where, part, "held-out", channels)
    try:
        say("Running the evaluators...")
        if bands is not None:
            _drain(Evaluator(paths["evidence"], paths["inferences"], bands))
        if health is not None:
            from .tspulse import HealthEvaluator
            _drain(HealthEvaluator(paths["evidence"], paths["inferences"], health))
        if rules:
            from . import rule_baselines
            for method in (m for m in methods if m in RULES):
                evaluator = Evaluator if RULES[method] == "Evaluator" else getattr(rule_baselines, RULES[method])
                _drain(evaluator(paths["evidence"], paths["inferences"], rules[method]))
        if series is not None:
            from .early_warning import Watcher
            _drain(Watcher(paths["evidence"], paths["inferences"], forecaster if "chronos" in methods else None,
                           series=series))
        truth.end_run(run)  # only now can the recorded faults be read
    finally:
        truth.close()
    recorded = read_run(paths["truth"], run)
    raised = {"deviation": read_inferences(paths["inferences"], kind="deviation", limit=10 ** 7),
              "early_warning": read_inferences(paths["inferences"], kind="early_warning", limit=10 ** 7)}
    mine, sections, ids = {}, {}, {}
    for method in methods:
        if (method == "tspulse" and health is None) or (method == "chronos" and forecaster is None):
            continue
        spec = METHODS[method]
        ids[method] = forecaster.id if method == "chronos" else method
        mine[method] = [a for a in raised[spec["kind"]] if a["model"]["id"] == ids[method]]
        sections[method] = recorded_fault_section(recorded, mine[method], kind, f"{name}-{method}",
                                                  f"{spec['title']} · {kind}", noun=_noun(method), covered=covered,
                                                  early_hours=getattr(part, "early_hours", None))
    unbanded = [c for c in channels if not any(b["signal"] == c for b in bands["bands"])] if bands else []
    return {"run": part, "label": label, "kind": kind, "bands": bands, "health": health, "rules": rules,
            "series": series, "recorded": recorded, "deviations": mine, "sections": sections, "ids": ids,
            "observations": observations, "covered": covered, "unbanded": unbanded}


def evaluate_dataset(name, directory=None, scorer=None, methods=None, workdir=None, log=None, scorer_off=None,
                     forecaster=None, forecaster_off=None):
    """The benchmark on one public dataset: for each of its runs, fit on its training split, replay its held-out
    split offline into a fresh evidence store, run the dashboard's evaluators in order (`methods`, default the
    adapter's: healthy bands, TSPulse when `scorer` (its seam) is given, rule baselines, the early warning's
    straight-line trend and Chronos when `forecaster` (its seam) is given), end the run, then score each method
    against the recorded faults. Rows pool every run. Raises MissingBaseline before anything runs when a learned
    method's baseline is not selected, DatasetMissing when the files are not here."""
    from .datasets import load
    say = log or (lambda message: None)
    adapter = load(name, directory)
    methods = tuple(methods or getattr(adapter, "methods", ("healthy-bands", "tspulse")))
    for method in methods:
        baseline = METHODS[method]["baseline"]
        if baseline and baseline not in methods:
            raise MissingBaseline(f"{method} is selected without its baseline {baseline}; every learned model is "
                                  "reported beside its simple baseline on the same runs")
    channels = adapter.scored["channels"]
    used = getattr(adapter, "method_channels", {})
    off = []
    if "tspulse" in methods and scorer is None:
        off.append(f"TSPulse off (healthy bands only): {scorer_off or 'no TSPulse scorer given'}")
    if "chronos" in methods and forecaster is None:
        off.append(f"Chronos off (straight-line trend only): {forecaster_off or 'no Chronos forecaster given'}")
    workdir = Path(workdir or tempfile.mkdtemp(prefix=f"embodiq-{name}-"))
    parts = _runs(adapter)
    results = []
    for part in parts:
        where = workdir if len(parts) == 1 else workdir / part.slug
        where.mkdir(parents=True, exist_ok=True)
        results.append(_replay_run(part, name, methods, channels, where, scorer, forecaster, say, off))
    one = len(results) == 1
    runs = f"{name} held-out {results[0]['label']}" if one else f"{name} held-out rows of {len(parts)} experiments"
    kind = adapter.scored["kind"]
    scored = [m for m in methods if all(m in r["sections"] for r in results)]
    rows = [_row(m, [r["sections"][m] for r in results], runs, used.get(m, channels), kind, adapter,
                 results[0]["ids"][m]) for m in scored]
    require_baselines(rows)
    dataset = {"name": name, "title": adapter.title, "licence": adapter.licence, "citation": adapter.citation,
               "scored": adapter.scored, "assumed": list(adapter.assumed),
               "channels": {c: adapter.channels[c].describe() for c in ("CycleCount", *channels)
                            if c in adapter.channels}}
    if hasattr(adapter, "measured_rate"):
        dataset["measured_rate"] = adapter.measured_rate()
    covered = [span for r in results if r["covered"] is not None for span in r["covered"]]
    report = {"note": f"Real analogue: a public dataset ({_system(adapter)}) replayed from files through the data "
                      "contract; not evidence about a real factory. Median and range across the held-out recorded "
                      "faults; with few of them every share has a wide interval. Thresholds and persistence are "
                      "settings, not tuned here.",
              "dataset": dataset, "split": adapter.split(),
              "replay": {"evidence_observations": sum(r["observations"] for r in results),
                         "held_out_seconds": round(sum(r["recorded"]["run_seconds"] for r in results)),
                         "workdir": str(workdir),
                         "covered_hours": round(sum((b - a).total_seconds() for a, b in covered) / 3600, 2)
                         if any(r["covered"] is not None for r in results) else None},
              # One run: its fit and its sections. Several: per run, keyed by its held-out label.
              "fitted": _fitted(results[0], methods, forecaster) if one else
              {r["label"]: _fitted(r, methods, forecaster) for r in results},
              "rows": rows, "baseline_wins": dataset_baseline_wins(rows), "off": off,
              "sections": results[0]["sections"] if one else {r["label"]: r["sections"] for r in results}}
    if hasattr(adapter, "summarise"):  # a dataset's own views of the same runs (SKAB: per onset, its leaderboard)
        report |= adapter.summarise(results, scored)
    return report


def network_smoke(name, directory=None, seconds=600, workdir=None, log=None):
    """The first `seconds` of the held-out split over the real OPC UA path into the collector (`collector.collect`,
    as the demo runs it), beside the same slice replayed offline: are they the same evidence (signal, source time,
    value)? Each sample is written only after the collector stored the one before, so none is skipped."""
    import asyncio
    return asyncio.run(_network_smoke(name, directory, seconds, workdir, log or (lambda message: None)))


async def _network_smoke(name, directory, seconds, workdir, say):
    import asyncio
    from contextlib import closing
    from itertools import takewhile
    import time
    from .broker import free_port
    from .collector import collect
    from .datasets import load
    from .packaging import signal_server, write_sample
    from .store import Store, connect_readonly
    adapter = _runs(load(name, directory))[0]  # a dataset of several runs: the slice comes from its first
    channels = adapter.scored["channels"]
    stream = adapter.samples("held-out", channels)
    first = next(stream)
    samples = [first, *takewhile(lambda s: (s.time - first.time).total_seconds() < seconds, stream)]
    types = _types(adapter, channels)
    workdir = Path(workdir or tempfile.mkdtemp(prefix=f"embodiq-{name}-smoke-"))
    workdir.mkdir(parents=True, exist_ok=True)
    replayed, network = workdir / "replayed.sqlite", workdir / "network.sqlite"
    for path in (replayed, network):
        path.unlink(missing_ok=True)
    store = Store(replayed)
    collected, expected = Collected(store), []
    for sample in samples:
        collected.write(name, _endpoint(name), _namespace(name), sample.values, types, sample.time, sample.time)
        expected.append(collected.count)
    store.close()
    missing = set(types) - set(samples[0].values)
    if missing:
        raise ValueError(f"The slice's first sample lacks {', '.join(sorted(missing))}; the OPC UA server needs a "
                         "first value of every signal")
    endpoint = _endpoint(name, free_port())
    say(f"Network smoke test: {seconds:g} s of {name} ({len(samples)} samples) over OPC UA at {endpoint}...")

    def stored():
        if not network.exists():
            return 0
        with closing(connect_readonly(network)) as db:
            return db.execute("SELECT COUNT(*) FROM observations").fetchone()[0]

    async def until(count, timeout=15):
        deadline = time.monotonic() + timeout
        while stored() < count:
            if time.monotonic() > deadline:
                raise TimeoutError(f"The collector stored {stored()} of {count} reports in time")
            await asyncio.sleep(0.02)

    started = time.monotonic()
    first = samples[0]
    async with signal_server(endpoint, adapter.title, _namespace(name), types, first.values) as nodes:
        await write_sample(nodes, first.values, first.time, first.time, types)
        stop = asyncio.Event()
        task = asyncio.create_task(collect(network, endpoint, name, stop, _namespace(name), list(types)))
        try:
            await until(expected[0])
            last = dict(first.values)
            for sample, count in zip(samples[1:], expected[1:]):
                changed = {k: v for k, v in sample.values.items() if last.get(k) != v}
                last.update(changed)
                await write_sample(nodes, changed, sample.time, sample.time, types)
                await until(count)
        finally:
            stop.set()
            await task

    def evidence(path):
        from .store import instant
        with closing(connect_readonly(path)) as db:
            rows = db.execute("SELECT signal, source_timestamp, value_json FROM observations").fetchall()
        return sorted((r[0], _utc(instant(r[1])), r[2]) for r in rows)

    a, b = evidence(replayed), evidence(network)
    return {"dataset": name, "slice": f"the first {seconds:g} s of {adapter.split()['held_out_label']}",
            "seconds": seconds, "samples": len(samples), "channels": list(types), "endpoint": endpoint,
            "observations": {"replayed": len(a), "network": len(b)}, "same_evidence": a == b,
            "only_replayed": [list(x) for x in sorted(set(a) - set(b))[:5]],
            "only_network": [list(x) for x in sorted(set(b) - set(a))[:5]],
            "wall_seconds": round(time.monotonic() - started, 1),
            "note": "Compared: signal, source timestamp and value. Endpoint port and receive times differ by "
                    "design."}


def _utc(moment):
    """An ISO time in UTC (a naive time is UTC, as OPC UA DateTime is)."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat()


def evaluate(out, story_seeds=STORY_SEEDS, healthy_seeds=HEALTHY_SEEDS, case_seeds=CASE_SEEDS,
             cause_seeds=CAUSE_SEEDS, health=None, forecaster=None, likely_causes=None, threshold=0.5, log=None,
             workdir=None, datasets=(), dataset_dir=None, scorer=None, simulator=True, smoke_seconds=0,
             scorer_off=None, forecaster_off=None, cell="legacy", story_scenario=None, run_seconds=60):
    """Run every comparison and write the report to `out` (JSON). Returns the report. `datasets` adds one section
    per public dataset (`evaluate_dataset`, with `scorer` at the TSPulse seam and `forecaster` at the Chronos seam);
    `simulator=False` leaves out the simulated cell's sections; `cell` names the simulator that plays them
    (`embodiq.simulators`)."""
    report = {"note": "Simulated packaging cell only: not evidence about a real machine. Median and range across "
                      "seeds; per-seed values kept. Thresholds and levels are settings, not measured calibration."}
    if simulator:
        report["streams"] = evaluate_streams(story_seeds, healthy_seeds, health, forecaster, likely_causes,
                                             threshold, run_seconds, workdir=workdir, log=log, cell=cell,
                                             story_scenario=story_scenario)
        if case_seeds:
            report["case_memory"] = evaluate_case_memory(case_seeds, health, log)
        if cause_seeds:
            report["likely_causes"] = evaluate_likely_causes(cause_seeds, log=log)
    if datasets:
        report["note"] = ("Simulated sections: the simulated packaging cell, not evidence about a real machine. "
                          "Dataset sections: real analogues (public datasets), not a pneumatic cell and not a "
                          "factory. Thresholds and levels are settings, not measured calibration.")
        report["datasets"] = {}
        for name in datasets:
            where = Path(workdir) / name if workdir else None
            section = evaluate_dataset(name, dataset_dir, scorer, workdir=where, log=log, scorer_off=scorer_off,
                                       forecaster=forecaster, forecaster_off=forecaster_off)
            if smoke_seconds:
                section["network_smoke"] = network_smoke(name, dataset_dir, smoke_seconds,
                                                         where / "smoke" if where else None, log)
            report["datasets"][name] = section
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1))
    return report


def _seeds(text):
    return tuple(int(part) for part in text.split(",") if part.strip()) if text else ()


def main(args, say=print):
    """The `evaluate-seeds` command: real TSPulse and Chronos when set up (else says which runs without them).
    With `--dataset`, one benchmark section per public dataset; `--skip-simulator` runs only those. With `--fair`,
    only the fair setup (`embodiq.fair_setup`, #72)."""
    if getattr(args, "report", False):
        from .benchmark_report import main as one_report
        return one_report(args, say)
    if getattr(args, "fair", False):
        from .fair_setup import main as fair
        return fair(args, say)
    health = forecaster = model = scorer = None
    scorer_off = "--no-tspulse" if args.no_tspulse else None
    simulator, datasets = not args.skip_simulator, tuple(args.dataset or ())
    cell = getattr(args, "simulator", "legacy")
    story_seeds, case_seeds, cause_seeds = _seeds(args.story_seeds), _seeds(args.case_seeds), _seeds(args.cause_seeds)
    if simulator and cell != "legacy":
        # Case memory and likely causes are trained on incidents the legacy cell generates (P26), so they are not
        # this simulator's results; its story seeds play the physics story against its recorded faults (#70).
        say(f"Simulator {cell}: story seeds play {PHYSICS_STORY} (scored against recorded faults); case-memory and "
            f"likely-causes sections skipped (they learn from legacy-cell incidents)")
        case_seeds = cause_seeds = ()
    if not args.no_tspulse:
        from . import tspulse
        try:
            if simulator:
                health = tspulse.load(simulator=cell)
                scorer = health.scorer
                say(f"TSPulse on: {health.model['title']}")
            elif datasets:
                scorer = tspulse.TSPulseScorer()
                say(f"TSPulse on: {scorer.title}")
        except tspulse.Unavailable as error:
            scorer_off = str(error)
            say(f"TSPulse off (bands only): {error}")
    forecaster_off = "--no-chronos" if args.no_chronos else None
    if (simulator or datasets) and not args.no_chronos:
        from .early_warning import ChronosForecaster, Unavailable, model_dir
        try:
            forecaster = ChronosForecaster(model_dir())
            say(f"Chronos on: {forecaster.title}")
        except Unavailable as error:
            forecaster_off = str(error)
            say(f"Chronos off (straight-line trend only): {error}")
    if simulator and args.likely_causes_model:
        from .likely_causes import LikelyCauses, ModelMissing
        try:
            model = LikelyCauses(args.likely_causes_model)
            say(f"Early-warning likely-causes gate on: model {model.version}")
        except ModelMissing as error:
            say(f"Early-warning likely-causes gate off: {error}")
    report = evaluate(args.out, story_seeds, _seeds(args.healthy_seeds), case_seeds, cause_seeds, health, forecaster,
                      model, log=lambda m: say(m), datasets=datasets, dataset_dir=args.dataset_dir, scorer=scorer,
                      simulator=simulator, smoke_seconds=args.network_smoke_seconds, scorer_off=scorer_off,
                      forecaster_off=forecaster_off, cell=cell, story_scenario=getattr(args, "story_scenario", None))
    say(f"Report written to {args.out}")
    for section in ("streams", "case_memory", "likely_causes"):
        for line in (report.get(section) or {}).get("baseline_wins", ()):
            say(f"Baseline wins ({section}): {line}")
    for name, section in (report.get("datasets") or {}).items():
        for line in section["off"]:
            say(f"{name}: {line}")
        rate = section["dataset"].get("measured_rate") or {}
        if "median_seconds" in rate:
            say(f"{name}: measured sample spacing median {rate['median_seconds']} s (p1-p99 {rate['p1_seconds']}-"
                f"{rate['p99_seconds']} s); stated {rate['stated']}")
        for row in section["rows"]:
            delay, lead = row["detection_delay_s"], row.get("lead_to_stop_s")
            lead_text = f", median lead to the stop {lead['median']} s" if lead else ""
            say(f"{name} · {row['method']} on {', '.join(row['channels'])}: {row['hits']} of {row['episodes']} "
                f"recorded faults hit (95% interval {row['hit_share_ci_95']} %), median delay {delay['median']} s "
                f"(range {delay['low']}-{delay['high']}){lead_text}, {row['false_positives']} false positives in "
                f"{row['healthy_hours']} healthy h ({row['label']})")
        for line in section["baseline_wins"]:
            say(f"Baseline wins ({name}): {line}")
        for line in section.get("summary_lines", ()):  # a dataset's own views (SKAB: per onset, its leaderboard)
            say(f"{name} · {line}")
        smoke = section.get("network_smoke")
        if smoke:
            say(f"{name} network smoke test: {smoke['seconds']} s over OPC UA, same evidence as the replay from files: "
                f"{smoke['same_evidence']} ({smoke['observations']})")
    return report
