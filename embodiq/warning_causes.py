"""Warning-time likely causes (#85): a separate likely-causes model for warning episodes, behind the same small
interface as the likely-causes model (`embodiq.likely_causes.LikelyCausesModel`). It is an inference, never an
observation (ADR 0001).

Why a separate model: the likely-causes model learnt from generated incidents at their first timeout (fault 104).
A warning episode opens hours before any stop, when there is no timeout yet, so that model's measured top pick says
nothing about warning time.

How it works:
1. Play generated runs on the simulated cell, as the likely-causes trainer does (known causes A-D), each up to its
   first fault 104 (`likely_causes.played_runs`).
2. Write each run to an evidence store as a collector would and run the dashboard's early warning on it (the
   straight-line trend, the signal-only gate at its level). The snapshot is the report the first warning on a
   station opened on. A station whose cause acts on it (the timed-out station; both for the shared air line) and
   that had no warning before the stop gives no snapshot: it is counted per cause ("no warning before the stop").
   A sudden cause (B) mostly gives no trend; a cause whose snapshots do not reach both the fit and the calibration
   split is not learnt, never named at warning time, and counted in the card (`not_learnt`).
3. Describe the snapshot with the likely-causes features from the evidence up to the warning's report only, less
   the ones that need a timeout (`TIMEOUT_FEATURES`). Sensors drop out at random, as in the likely-causes trainer.
4. Fit, calibrate and measure with the likely-causes recipe (`likely_causes.fit_and_score`): gradient-boosted trees
   with class-conditional conformal sets, beside the same simple rule, nearest centroid, with the same wrapper on the
   same played-run split. No unfamiliar-pattern check: it needs the station's state at a timeout.
5. The gate (`gate`): the model is on only when its held-out top pick beats the rule's on the same incidents,
   clearly (a paired sign test on the incidents only one of the two got right), and its measured share listed
   reaches the configured confidence level. Off, it says why, with both numbers.
6. Who names the likely cause at warning time (`load`, owner decision 2026-11-28): the model when its gate is on;
   while it is off, the nearest-match rule from the same model file (`WarningCauses.rule`), labelled an inference
   and the simple rule, with the rule's own held-out numbers. Without a model file there is no rule either, and
   the status says so.
"""

from contextlib import closing
from datetime import timedelta
import hashlib
import json
import math
from pathlib import Path
import pickle
import random
import tempfile

from . import likely_causes as lc
from . import conformal
from .known_causes import PNEUMATIC

MODEL_ID = "warning-likely-causes"
KIND = "warning_likely_causes"
TITLE = ("Warning-time likely causes · gradient-boosted trees with class-conditional conformal sets, at the early "
         "warning's open")
MOMENT = ("when the early warning opened (the straight-line trend, signal-only gate), from the evidence up to the "
          "report it opened on")
RULE_NAME = "nearest-match rule"
TIMEOUT_FEATURES = ("timeout_ms", "jump")  # need the stroke that timed out: there is none at warning time
FEATURES = tuple(name for name in lc.FEATURES if name not in TIMEOUT_FEATURES)
COLUMNS = [lc.FEATURES.index(name) for name in FEATURES]
DEFAULT_INCIDENTS = 3000
PHYSICS_INCIDENTS = 1000  # a played physics run costs about 3.5 s CPU


# ---- Snapshots: generated incidents at the warning's open -----------------------------------------------------------

def record(samples, path, simulator=None):
    """Write played samples to an evidence store as a collector would (`multi_seed.Collected`): change-only
    reports, the machine clock as source timestamp. Returns {source timestamp: sample index}."""
    from .multi_seed import START, Collected
    from .simulators import simulator as cell
    from .store import Store
    played = cell(simulator or "legacy")
    store, at = Store(path), {}
    collected = Collected(store, session_id="warning-snapshot")
    try:
        for index, sample in enumerate(samples):
            received = START + timedelta(seconds=sample["index"] * played.PERIOD)
            machine, offset = START + timedelta(hours=sample["machine_hours"]), 0
            at[machine.isoformat()] = index
            for station in sorted(played.STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
                offset = collected.write(played.STATIONS[station]["source"],
                                         f"opc.tcp://127.0.0.1:4840/embodiq/{station}/",
                                         played.NAMESPACE.format(station=station), sample["stations"][station],
                                         played.SIGNAL_TYPES, machine, received, offset)
    finally:
        store.close()
    return at


def opened_observation(db, warning):
    """The observation an early warning opened on: the one its watcher kept (`opened`), else the first report of the
    check it was declared at, else its first one."""
    payload = warning["payload"]
    kept = (payload.get("opened") or {}).get("opened_observation_id")
    if kept:
        return kept
    when = payload.get("declared_at") or warning["started_at"]
    row = db.execute("SELECT id FROM observations WHERE source=? AND received_at=? ORDER BY id LIMIT 1",
                     (warning["source"], when)).fetchone()
    return row["id"] if row else warning["evidence"]["first_observation_id"]


def first_warnings(samples, directory, simulator, levels):
    """Each pneumatic station's first early warning in a played run, as the dashboard's watcher opens it (straight-
    line trend, signal-only gate at `levels`): {source: (sample index, machine time)} of the report it opened on."""
    from .early_warning import KIND as WARNING, Watcher
    from .inferences import read_inferences
    from .store import connect_readonly
    evidence, inferences = Path(directory) / "evidence.sqlite", Path(directory) / "inferences.sqlite"
    at = record(samples, evidence, simulator)
    watcher = Watcher(evidence, inferences, None, levels={"trend": levels["trend"]})
    try:
        while watcher.step(limit=5000):
            pass
    finally:
        watcher.close()
    found = {}
    with closing(connect_readonly(evidence)) as db:
        for warning in sorted(read_inferences(inferences, kind=WARNING, limit=100000), key=lambda w: w["id"]):
            if warning["source"] in found:
                continue
            row = db.execute("SELECT source_timestamp FROM observations WHERE id=?",
                             (opened_observation(db, warning),)).fetchone()
            found[warning["source"]] = (at[row["source_timestamp"]], row["source_timestamp"])
    return found


def snapshot_features(history, source, ref):
    """The warning-time FEATURES of one snapshot (the likely-causes features less TIMEOUT_FEATURES) and the optional
    sensors missing. `history` is relative to the warning's report (t = 0)."""
    values, missing = lc.features(history, source, ref)
    return [values[i] for i in COLUMNS], missing


def generate(count, seed=0, ref=None, simulator=None, levels=None, stats=None):
    """`count` warning snapshots: (features, cause letter, source, hours before the stop, run). `stats` (a dict)
    gets the runs played, the snapshots kept and, per cause, the stations with no warning before their stop."""
    rng, ref = random.Random(seed), ref or lc.reference(simulator)
    runs, played = lc.played_runs(rng, lc.CAUSES, simulator, seed)
    silent, stopped, rows = {c: 0 for c in lc.CAUSES}, 0, []
    with tempfile.TemporaryDirectory() as scratch:
        while len(rows) < count:
            index, cause, samples = next(runs)
            last = samples[-1]
            timed_out = [n for n in PNEUMATIC if last["stations"][n]["FaultCode"] == lc.TRANSFER_TIMEOUT]
            if not timed_out:
                continue
            stopped += 1
            # The stations the cause acts on: the one that timed out; both for the shared air line.
            stations = PNEUMATIC if cause in lc.SHARED else timed_out
            warned = first_warnings(samples, Path(scratch) / str(index), simulator, levels)
            for name in stations:
                source = lc.STATIONS[name]["source"]
                if source not in warned:
                    silent[cause] += 1
                    continue
                at, _ = warned[source]
                since = -rng.uniform(0.6, lc.WINDOW_HOURS) if rng.random() < 0.4 else None
                # Only the samples up to the warning's report: nothing after it can reach the features.
                history = lc.history_from_samples(samples[:at + 1], at, since)
                view = lc.dropped_view(history, source, rng)
                lead = round(last["machine_hours"] - samples[at]["machine_hours"], 3)
                rows.append((snapshot_features(view, source, ref)[0], cause, source, lead, index))
    if hasattr(runs, "close"):
        runs.close()
    if stats is not None:
        stats.update({"stopped_runs": stopped, "snapshots": min(count, len(rows)),
                      "no warning before the stop": silent} | ({"played": played} if played else {}))
    return rows[:count]


# ---- The gate ---------------------------------------------------------------------------------------------------------

def _share(held):
    ci = held.get("top_pick_ci")
    return f"{held['top_pick']:g}%" + (f" (95% CI {ci[0]:g}–{ci[1]:g}%)" if ci else "")


SIGNIFICANCE = 0.05  # how unlikely by chance the model's paired margin over the rule must be to count as beating it


def sign_test(model_only, rule_only):
    """One-sided exact sign test (exact McNemar) on the incidents only one of the two picks right: the chance of at
    least `model_only` of them going to the model if both were equally good."""
    n = model_only + rule_only
    return sum(math.comb(n, k) for k in range(model_only, n + 1)) / 2 ** n if n else 1.0


def paired(p_values, rule_p_values, labels):
    """On the same held-out incidents: how many only the model's top pick got right, and how many only the rule's."""
    model, rule = p_values.argmax(axis=1) == labels, rule_p_values.argmax(axis=1) == labels
    return {"model_only": int((model & ~rule).sum()), "rule_only": int((rule & ~model).sum())}


def gate(model, rule, confidence_level, discordant):
    """Whether warning-time likely causes are shown. On only when both hold:
    - its held-out top pick beats the nearest-match rule's on the same incidents, clearly: more right, and of the
      incidents only one of the two got right (`discordant`, from `paired`), the model's share is unlikely by
      chance (`sign_test` below SIGNIFICANCE);
    - its measured share listed reaches the configured confidence level.
    `model` and `rule` are held-out measures (`likely_causes.measure`) at that level. Returns {on, reasons, text,
    model, rule, paired, ...}: both numbers, either way."""
    level, n = round(confidence_level * 100, 1), model["incidents"]
    p_value = sign_test(discordant["model_only"], discordant["rule_only"])
    ahead = model["top_pick"] > rule["top_pick"]
    beats = ahead and p_value < SIGNIFICANCE
    reaches = model["listed"] >= level
    reasons = []
    if not ahead:
        reasons.append(f"its top pick, {_share(model)}, does not beat the {RULE_NAME}'s {_share(rule)} on the same "
                       f"{n} held-out generated incidents")
    elif not beats:
        reasons.append(f"its top pick, {_share(model)}, is not clearly above the {RULE_NAME}'s {_share(rule)} on the "
                       f"same {n} held-out generated incidents ({discordant['model_only']} picked right by the model "
                       f"only, {discordant['rule_only']} by the rule only: p = {p_value:.2g}, needs below "
                       f"{SIGNIFICANCE:g})")
    if not reaches:
        ci = model.get("listed_ci")
        reasons.append(f"its measured share listed, {model['listed']:g}%"
                       + (f" (95% CI {ci[0]:g}–{ci[1]:g}%)" if ci else "")
                       + f" on {n} held-out generated incidents, is below the configured confidence level {level:g}%")
    on = beats and reaches
    measured = (f"measured on {n} held-out generated incidents (simulated): top pick {model['top_pick']:g}% vs the "
                f"{RULE_NAME}'s {rule['top_pick']:g}%, {model['listed']:g}% listed the true cause at the configured "
                f"{level:g}%")
    text = (f"On: top pick {_share(model)} beats the {RULE_NAME}'s {_share(rule)} (p = {p_value:.2g}), and "
            f"{model['listed']:g}% listed the true cause at the configured {level:g}% (measured on {n} held-out "
            "generated incidents; simulated, not a real factory)." if on else
            "Off: the warning-time model names no likely cause. Its gate is not met: " + "; and ".join(reasons)
            + ". Simulated incidents, not a real factory.")
    pick = lambda held: {k: held.get(k) for k in ("top_pick", "top_pick_ci", "top_pick_count", "listed",  # noqa: E731
                                                   "listed_ci", "single", "incidents")}
    return {"on": on, "reasons": reasons, "text": text, "measured_text": measured,
            "rule_measured_text": rule_measured(rule, level),
            "confidence_level": confidence_level, "incidents": n,
            "model": pick(model), "rule": pick(rule) | {"name": RULE_NAME, "rule": lc.NearestCentroid.RULE},
            "paired": discordant | {"p_value": round(p_value, 4), "significance": SIGNIFICANCE,
                                    "test": "one-sided exact sign test (exact McNemar) on the same incidents"}}


def rule_measured(rule, level):
    """The nearest-match rule's held-out numbers as said beside the cause it names: top pick and share listed, N."""
    ci = rule.get("listed_ci")
    return (f"the simple rule, measured on {rule['incidents']} held-out generated incidents (simulated): top pick "
            f"{_share(rule)}, share listed {rule['listed']:g}%" + (f" (95% CI {ci[0]:g}–{ci[1]:g}%)" if ci else "")
            + f" at the configured {level:g}%")


LABEL = "Warning-time likely causes · inference"
RULE_ID = "nearest-match-rule"
RULE_LABEL = f"{LABEL} · {RULE_NAME} (the simple rule)"
RULE_NOTE = (f"Named by the {RULE_NAME}, the simple rule, while the warning-time model is off. The model is shown "
             f"only when it clearly beats the rule on the same held-out incidents (paired test, p < {SIGNIFICANCE:g}).")


class Named:
    """The namer the early warning asks at a warning's open: the model or its rule, each result marked with who
    named it (`named_by`: id, label, phrase, measured_text, note), so the tile and the episode say which path ran."""

    def __init__(self, namer, by):
        self.namer, self.by = namer, by

    def name(self, history, source):
        return self.namer.name(history, source) | {"named_by": self.by}


def load(option, simulator=None):
    """The dashboard's warning-time namer and its status: (namer or None, status). `option` is a model behind the
    interface (with `gate()`, and `rule()` for its nearest-match rule), {"model": directory, "confidence_level",
    "simulator"}, or None. Gate on: the model names. Off: its nearest-match rule names (owner decision 2026-11-28).
    A model that cannot be loaded (none trained, or learnt on another simulated cell) leaves no rule either; the
    status says why. `named_by` in the status: "model", RULE_ID or None."""
    model = reason = None
    if option is None:
        reason = ("no warning-time likely-causes model is loaded (train one with: python -m embodiq "
                  "train-warning-causes)")
    else:
        try:
            model = option if hasattr(option, "gate") else WarningCauses(
                option["model"], option.get("confidence_level", lc.DEFAULT_CONFIDENCE_LEVEL),
                option.get("simulator", simulator))
        except lc.ModelMissing as missing:
            reason = str(missing).rstrip(".")
    shown = model.gate() if model else off(reason)
    namer = by = None
    if model and shown["on"]:
        namer, by = model, {"id": "model", "label": LABEL, "phrase": "warning-time model",
                            "measured_text": shown["measured_text"], "note": None}
    elif model and hasattr(model, "rule"):
        namer, by = model.rule(), {"id": RULE_ID, "label": RULE_LABEL, "phrase": f"{RULE_NAME}, the simple rule",
                                   "measured_text": shown["rule_measured_text"], "note": RULE_NOTE}
        shown = shown | {"text": shown["text"] + f" Meanwhile the {RULE_NAME} names the likely cause at warning "
                                                 f"time, an inference: {shown['rule_measured_text']}."}
    if by:
        short = "No likely cause named at warning time: there was no evidence to name one from"
    elif model:
        short = ("No likely cause named at warning time: the warning-time model is off and has no "
                 f"{RULE_NAME} (" + shown["measured_text"] + ")")
    else:
        short = (f"No likely cause named at warning time: no warning-time model file is loaded, so the {RULE_NAME} "
                 f"is unavailable too ({reason})")
    # A card's short line for this status (#98); `text` and `short` say it in full.
    short_label = ("Warning-time model names causes" if by and by["id"] == "model" else
                   "Rule names causes (model off)" if by else
                   "No cause at warning time (model off)" if model else "No cause at warning time (no model)")
    return Named(namer, by) if namer else None, shown | {
        "named_by": by and by["id"], "by": by, "short": short, "short_label": short_label, "label": LABEL,
        "title": model.title if model else TITLE, "model_version": model.version if model else None}


def off(reason):
    """The gate when no warning-time model is loaded: off, with the reason (such as how to train one). The
    nearest-match rule comes from the same file, so it is unavailable too."""
    return {"on": False, "reasons": [reason], "text": f"Off: warning episodes name no likely cause: {reason}. The "
                                                      f"{RULE_NAME} is unavailable too: it comes from the same file.",
            "measured_text": None, "rule_measured_text": None,
            "confidence_level": None, "incidents": None, "model": None, "rule": None, "paired": None}


def by_cause(p_values, labels, causes, rule_p_values):
    """Held-out top pick per true cause, the model's and the rule's on the same incidents: where each one wins."""
    found = {}
    for i, cause in enumerate(causes):
        rows = labels == i
        n = int(rows.sum())
        hits = [int((p[rows].argmax(axis=1) == i).sum()) if n else 0 for p in (p_values, rule_p_values)]
        found[cause] = {"incidents": n, "model_top_pick": round(100 * hits[0] / n, 1) if n else None,
                        "rule_top_pick": round(100 * hits[1] / n, 1) if n else None,
                        "wins": None if not n else "model" if hits[0] > hits[1] else
                        "rule" if hits[1] > hits[0] else "tie"}
    return found


# ---- Training -----------------------------------------------------------------------------------------------------------

def train(incidents=DEFAULT_INCIDENTS, seed=0, out=None, log=None, simulator=None, levels=None):
    """Generate warning snapshots, fit, calibrate and measure the warning-time likely-causes model beside the
    nearest-match rule; write it to `out`. Returns the card (no classifier). `levels` sets the early warning's
    signal-only level ({"trend": chance}); default the dashboard's, tuned on the simulator's healthy runs."""
    import numpy as np
    import sklearn
    from .early_warning import tuned_levels
    simulator = simulator or "legacy"
    say = log or (lambda message: None)
    levels = {"trend": float((levels or tuned_levels(simulator, log=say))["trend"])}
    ref = lc.reference(simulator)
    say(f"Generating {incidents} warning snapshots on the {simulator} cell: generated incidents of known causes "
        f"{', '.join(lc.CAUSES)} at the moment the early warning opened (trend level {levels['trend']:.3g})...")
    stats = {}
    generated = generate(incidents, seed, ref, simulator, levels, stats)
    fit, calibrate, test = lc.split_by_run([row[4] for row in generated], seed)
    # A cause is learnt when its snapshots reach both the fit and the calibration split. One that does not (a sudden
    # cause rarely warns before its stop) is never named at warning time; its snapshots are left out of every split
    # and counted in the card, so the measures say what they cover.
    learnt = {generated[i][1] for i in fit} & {generated[i][1] for i in calibrate}
    causes = tuple(c for c in lc.CAUSES if c in learnt)
    if len(causes) < 2:
        raise ValueError("Too few warning snapshots: fewer than two known causes reach both the fit and the "
                         "calibration split; generate more (--incidents)")
    not_learnt = {c: {"snapshots": sum(row[1] == c for row in generated),
                      "why": "too few warnings before its stop to learn; never named at warning time"}
                  for c in lc.CAUSES if c not in learnt}
    fit, calibrate, test = ([i for i in part if generated[i][1] in learnt] for part in (fit, calibrate, test))
    rows = [generated[i] for i in fit + calibrate + test]
    X = np.array([row[0] for row in rows], dtype=float)
    y = np.array([causes.index(row[1]) for row in rows])
    fit_end, calibrate_end = len(fit), len(fit) + len(calibrate)
    say(f"Fitting on {fit_end}, calibrating on {calibrate_end - fit_end}, testing on {len(rows) - calibrate_end} "
        f"(split by played run; learnt {', '.join(causes)})...")
    scored = lc.fit_and_score(X, y, fit_end, calibrate_end, seed, classes=len(causes))
    test_y = y[calibrate_end:]
    leads = sorted(row[3] for row in rows)
    card = {"id": MODEL_ID, "title": TITLE, "simulator": simulator, "moment": MOMENT, "causes": list(causes),
            "not_learnt": not_learnt,
            "features": list(FEATURES), "left_out": {name: "needs a timeout" for name in TIMEOUT_FEATURES},
            "early_warning": {"method": "straight-line trend", "gate": "signal-only", "levels": levels},
            "window_hours": lc.WINDOW_HOURS, "dropout": lc.DROPOUT, "seed": seed, "reference": ref,
            "split": {"fit": fit_end, "calibrate": calibrate_end - fit_end, "test": len(rows) - calibrate_end,
                      "by": "played run"},
            "counts": {c: int((y == i).sum()) for i, c in enumerate(causes)},
            "hours_before_stop": {"min": leads[0], "median": leads[len(leads) // 2], "max": leads[-1]},
            "sklearn": sklearn.__version__, "learner": type(scored["learner"]).__name__,
            "generated": stats, "generation": lc.generation_source(simulator),
            "calibration": {"alphas": [round(float(a), 6) for a in scored["cal_alphas"]],
                            "labels": [int(v) for v in y[fit_end:calibrate_end]]},
            "test": {"p_values": [[round(float(p), 6) for p in row] for row in scored["test_p"]],
                     "labels": [int(v) for v in test_y]},
            "cause_baseline": {"id": lc.NearestCentroid.ID, "rule": lc.NearestCentroid.RULE, "name": RULE_NAME,
                               **scored["simple"].params(),
                               "calibration": {"alphas": [round(float(a), 6) for a in scored["simple_alphas"]]},
                               "test": {"p_values": [[round(float(p), 6) for p in row]
                                                     for row in scored["simple_test_p"]]}}}
    blob = pickle.dumps(scored["learner"])
    card["version"] = hashlib.sha256(blob + json.dumps(card["calibration"]).encode()).hexdigest()[:12]
    level = lc.DEFAULT_CONFIDENCE_LEVEL
    card["measures"] = lc.measure(scored["test_p"], test_y, level)
    card["cause_baseline"]["measures"] = lc.measure(scored["simple_test_p"], test_y, level)
    card["by_cause"] = by_cause(scored["test_p"], test_y, causes, scored["simple_test_p"])
    card["paired"] = paired(scored["test_p"], scored["simple_test_p"], test_y)
    card["gate"] = gate(card["measures"], card["cause_baseline"]["measures"], level, card["paired"])
    out = Path(out or directory(simulator))
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.pkl").write_bytes(blob)
    (out / "model.json").write_text(json.dumps(card))
    say(f"Held out at {level:.0%} confidence level: {card['measures']}")
    say(f"Cause baseline ({lc.NearestCentroid.RULE}) held out: {card['cause_baseline']['measures']}")
    say(f"Per cause (top pick, model vs rule): {card['by_cause']}")
    say(f"Gate: {card['gate']['text']}")
    say(f"Model {card['version']} written to {out}")
    return {key: value for key, value in card.items() if key not in ("calibration", "test")}


def directory(simulator=None):
    from .model_files import warning_causes_dir
    return warning_causes_dir(simulator)


# ---- The loaded model -------------------------------------------------------------------------------------------------

def _retrain(where, why, simulator):
    return lc.ModelMissing(f"The warning-time likely-causes model in {where} {why}; run: python -m embodiq "
                           f"train-warning-causes --simulator {simulator or 'legacy'} --out {where}")


class WarningCauses:
    """A trained warning-time model, loaded: the `likely_causes.LikelyCausesModel` interface, plus `gate()`."""

    title = TITLE

    def __init__(self, where, confidence_level=lc.DEFAULT_CONFIDENCE_LEVEL, simulator=None):
        import numpy as np
        import sklearn
        where = Path(where)
        if not (where / "model.json").is_file() or not (where / "model.pkl").is_file():
            raise lc.ModelMissing(f"No warning-time likely-causes model in {where}; run: python -m embodiq "
                                  f"train-warning-causes --simulator {simulator or 'legacy'} --out {where}")
        card = json.loads((where / "model.json").read_text())
        if simulator is not None and card["simulator"] != simulator:
            raise _retrain(where, f"learnt from the {card['simulator']} cell's incidents, not the {simulator} cell's",
                           simulator)
        if card.get("sklearn") != sklearn.__version__:
            raise _retrain(where, f"was trained with scikit-learn {card.get('sklearn')}, not {sklearn.__version__}",
                           simulator)
        self.card, self.confidence_level = card, lc.check_confidence_level(confidence_level)
        self.causes, self.version = tuple(card["causes"]), card["version"]
        self.learner = pickle.loads((where / "model.pkl").read_bytes())
        labels = np.array(card["calibration"]["labels"])
        self.conformal = conformal.calibrated(np.array(card["calibration"]["alphas"]), labels)
        simple = card["cause_baseline"]
        self.simple = lc.NearestCentroid(simple["mean"], simple["scale"], simple["centroids"])
        self.simple_conformal = conformal.calibrated(np.array(simple["calibration"]["alphas"]), labels)
        held = self.held_out()
        self.measured = {"incidents": held["incidents"], "listed": held["listed"], "listed_ci": held["listed_ci"]}

    def held_out(self, confidence_level=None):
        import numpy as np
        test = self.card["test"]
        return lc.measure(np.array(test["p_values"]), np.array(test["labels"]),
                          confidence_level or self.confidence_level)

    def held_out_baseline(self, confidence_level=None):
        import numpy as np
        return lc.measure(np.array(self.card["cause_baseline"]["test"]["p_values"]),
                          np.array(self.card["test"]["labels"]), confidence_level or self.confidence_level)

    def gate(self):
        """The gate at the configured confidence level (`gate`)."""
        return gate(self.held_out(), self.held_out_baseline(), self.confidence_level, self.card["paired"])

    def params(self):
        params = {key: self.card[key] for key in ("causes", "not_learnt", "features", "left_out", "moment",
                                                  "early_warning", "split", "counts", "sklearn", "learner",
                                                  "by_cause", "paired")}
        return params | {"confidence_level": self.confidence_level, "measures": self.held_out(),
                         "cause_baseline": {"id": lc.NearestCentroid.ID, "rule": lc.NearestCentroid.RULE,
                                            "measures": self.held_out_baseline()},
                         "gate": self.gate()}

    def rule(self):
        """The nearest-match rule of this model file as a namer (`Rule`): it names the likely cause at warning time
        while the gate is off."""
        return Rule(self)

    def name(self, history, source, by_rule=False):
        """The likely causes at a warning's open on `source`, from `history` relative to the report it opened on:
        {confidence_level, measured, causes, baseline_causes, missing_sensors, features, moment, gate}. Shown only
        when the gate is on. `by_rule`: the nearest-match rule's causes in `causes` instead, and its measures."""
        import numpy as np
        fallbacks = set()
        values, missing = lc.features(history, source, self.card["reference"], fallbacks)
        row = np.array([[values[i] for i in COLUMNS]], dtype=float)
        threshold, station = 1 - self.confidence_level, lc.SOURCES[source]

        def listed(p_values):
            order = sorted(range(len(self.causes)), key=lambda i: -p_values[i])
            return [i for i in order if p_values[i] >= threshold] or order[:1]
        p_values = conformal.p_values(self.conformal, self.learner.predict_proba(row))[0]
        simple_p = conformal.p_values(self.simple_conformal, self.simple.predict_proba(row))[0]
        shown = simple_p if by_rule else p_values
        causes = [lc.cause_view(self.causes[i], station, float(shown[i]))
                  | {"below_level": bool(shown[i] < threshold)} for i in listed(shown)]
        measured = self.measured
        if by_rule:
            held = self.held_out_baseline()
            measured = {"incidents": held["incidents"], "listed": held["listed"], "listed_ci": held["listed_ci"]}
        return {"confidence_level": self.confidence_level, "measured": measured, "causes": causes,
                "moment": MOMENT, "gate": self.gate(),
                "baseline_causes": {"rule": lc.NearestCentroid.RULE, "causes": [self.causes[i] for i in listed(simple_p)]},
                "reference_fallbacks": [{"source": a, "signal": b, "line_speed": c, "used": lc.FALLBACK}
                                        for a, b, c in sorted(fallbacks, key=str)],
                "missing_sensors": missing, "separating_sensors": [],
                "features": {name: (None if math.isnan(values[lc.FEATURES.index(name)]) else
                                    round(values[lc.FEATURES.index(name)], 4)) for name in FEATURES}}


class Rule:
    """The nearest-match rule (nearest centroid, same conformal wrapper) of a warning-time model file, behind the
    same `name(history, source)` as the model: the simple rule that names the likely cause at warning time while
    the model's gate is off. An inference, with the rule's own held-out numbers."""

    title = f"Warning-time likely causes · {RULE_NAME} ({lc.NearestCentroid.RULE}), at the early warning's open"

    def __init__(self, model):
        self.model = model

    def name(self, history, source):
        return self.model.name(history, source, by_rule=True)
