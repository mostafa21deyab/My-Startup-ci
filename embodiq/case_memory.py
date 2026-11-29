"""Case memory: a new fault incident episode compared with earlier ones (#58). A case is an episode with a confirmed
cause (glossary). When the new episode's evidence is close to a case, it shows a case match: that case's confirmed
cause, fix and time taken. A case match is an inference; it points to the case's confirmed cause and never confirms
the new episode's cause. Every close case is listed, with a count per cause when they disagree. A close episode that
was resolved with no cause found is a similar episode ("no cause found last time"), never a case match. A case match
that starts soon after that case's fix is a recurrence. No model is retrained: a confirmed cause counts from the next
episode on. Every result is a "case_match" inference (ADR 0001).

What may be compared (no later data, no truth):
- The new episode is described from the evidence up to its fault report only (decision time).
- A case counts only with the confirmed-cause record that was current before the new episode opened (receive
  time); a later confirmation or correction never reaches it. Similar episodes likewise: resolved before it opened.
- Nothing reads the truth store, the fault scenario or any injected fault. Generated incidents are used only to
  calibrate the threshold and to measure it, offline, before the run.

How it works:
1. A backend describes an episode as a fingerprint (seam: `describe`, `describe_samples`, `fit`, `vector`,
   `distance`). `TSPulseBackend` uses the TSPulse register-token embedding (cosine distance). When TSPulse is not
   set up, `FeatureBackend` runs instead: evidence numbers of the likely-causes model plus how the station was
   left, each on a quantile scale (Euclidean distance). The view always names the backend that ran.
2. Calibrate on generated incidents of the known causes (A-D), split by played run. Each calibration incident is
   compared with a small case library (`LIBRARY` other incidents on its station). The threshold method is chosen on
   the calibration incidents alone (`select_method`, `SELECTION_RULE`): "precision", the largest distance at which
   at most `WRONG_MATCH_LEVEL` of the nearest cases closer than it had another cause (a setting), or "wrong-rate",
   the largest distance under which at most that share of wrong-cause nearest cases fall. The chosen method then
   sets the threshold on all calibration incidents.
3. Measure on held-out generated incidents, the unfamiliar fault E included, the same way: hits, wrong matches,
   misses, and the same for the simple baseline rule beside it (`BASELINE_RULE`), on the same incidents and
   libraries.

Only episodes on the same station are compared (fingerprints of different stations hold different signals).
When the chosen backend fails calibration (no distance meets the wrong-match level over `MIN_MATCHES` pairs, so its
threshold is 0 and it would show nothing), `remember` runs the evidence-features fallback instead and says so
(`card["failed"]`: the failed backend's calibration and held-out measures, kept as a measured failure). The fallback
gets the same check. When the backend that runs does not reach the level either, `card["below_level"]` says so with
its number ("did not reach the 10% level: X% wrong"), on the incident, in the demo log and on the scorecard; then no
case match (and so no recurrence) is shown, only similar episodes, as context (they name no cause).
Public API: `backend`, `calibrate` / `remember` (-> `Memory`), `Matcher` / `Worker` (live), `for_incident` (read).
"""

from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import random

from . import workers
from .baseline import healthy_bands
from .known_causes import KNOWN_CAUSES
from .inferences import InferenceStore, read_inferences
from .likely_causes import (AIR_LINE, FEATURES, SOURCES, WINDOW_HOURS, features, history_from_evidence,
                            history_from_samples, reference, split_by_run)
from .packaging import PERIOD, PNEUMATIC, STATIONS, TRANSFER_TIMEOUT, play
from .store import connect_readonly, has_table, instant, utc_now
from .unfamiliar import wilson

MODEL_ID = "case-memory"
KIND = "case_match"
TITLE = "Case memory · nearest earlier episodes by fingerprint, calibrated distance threshold"
WRONG_MATCH_LEVEL = 0.1  # setting: at most this share of calibration case matches pointed to another cause
RECURRENCE_HOURS = 48  # setting: a case match this soon (machine hours) after the case's fix is a recurrence
LIBRARY = 8  # earlier episodes on record per generated incident when calibrating and measuring
ROUNDS = 5  # case libraries drawn per calibration incident
MIN_MATCHES = 20  # the threshold rests on at least this many calibration case matches
CALIBRATION_INCIDENTS = 800
SEED = 58
KNOWN = tuple(letter for letter, cause in KNOWN_CAUSES.items() if cause.trained)  # A-D calibrate
ALL = tuple(KNOWN_CAUSES)  # A-E measure: E (never trained) shows case memory needs no retraining
BASELINE_ID = "same-first-deviation"
BASELINE_RULE = ("Same station and the same first signal to leave its healthy band (3 reports in a row) in the "
                 f"{WINDOW_HOURS} h before the fault; the most recent such case")
STATUSES = ("open", "acknowledged", "resolved")


# ---- Backends ----------------------------------------------------------------------------------------------------

class FeatureBackend:
    """The non-TSPulse fallback. Its fingerprint, from the likely-causes evidence numbers (`NUMBERS`): how the last
    stroke failed (jump over the recent strokes), how the strokes drifted before it (slowdown), the air supply
    (inlet and header pressure drop, the other station's stroke) and whether the rod was left at its retracted end.
    Each number is on its quantile among the fit incidents (a missing number sits mid-scale with an indicator);
    Euclidean distance. The set was chosen by hand on simulated runs, with the unfamiliar fault E and the full-story
    run in view (disclosed in notes/58 and the audit notes): a design choice, not fitted and not selected blind. The
    threshold method, by contrast, is selected on calibration incidents only (`select_method`)."""

    id = "evidence-features"
    title = "Evidence features · likely-causes numbers on a quantile scale, Euclidean distance (TSPulse fallback)"
    NUMBERS = ("slowdown", "jump", "inlet_drop_bar", "header_drop_bar", "other_ratio")
    QUANTILES = 101

    def __init__(self, grid=None, simulator=None):
        """`simulator`: the simulated cell whose healthy bands the evidence numbers are measured against."""
        self.grid, self.simulator = grid, simulator or "legacy"
        self.version = hashlib.sha256(json.dumps(grid).encode()).hexdigest()[:12] if grid else "unfitted"
        self.ref = reference(self.simulator)

    def fit(self, raws):
        import warnings
        import numpy as np
        numbers = np.asarray([[math.nan if v is None else v for v in raw[:-1]] for raw in raws], dtype=float)
        with warnings.catch_warnings():  # a number no fit incident had: all-NaN quantiles
            warnings.simplefilter("ignore", RuntimeWarning)
            grid = np.nanquantile(numbers, np.linspace(0, 1, self.QUANTILES), axis=0)
        return FeatureBackend([[None if math.isnan(v) else round(float(v), 6) for v in column]
                               for column in grid.T], self.simulator)

    def describe_history(self, history, source):
        values, _ = features(history, source, self.ref)
        numbers = dict(zip(FEATURES, values))
        return [None if math.isnan(numbers[name]) else round(float(numbers[name]), 6) for name in self.NUMBERS] + [
            _rod_left_retracted(history, source)]

    def describe_samples(self, samples, source):
        return self.describe_history(history_from_samples(samples, len(samples) - 1), source)

    def describe(self, evidence_path, incident):
        anchor = _anchor(incident)
        if anchor is None:
            return None
        with closing(connect_readonly(evidence_path)) as db:
            history = history_from_evidence(db, incident["source"], anchor)
        return self.describe_history(history, incident["source"]) if history.get(incident["source"]) else None

    def vector(self, raw):
        out = []
        for value, column in zip(raw[:-1], self.grid):
            if any(c is None for c in column):
                continue
            out += [0.5, 1.0] if value is None else [_quantile(value, column), 0.0]
        return [round(v, 6) for v in out] + [float(raw[-1])]

    def distance(self, a, b):
        return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


class TSPulseBackend:
    """The TSPulse fingerprint (`tspulse.fingerprint`): the register-token embedding of the station's scored signals
    up to the fault report, compared by cosine distance (1 - cosine similarity)."""

    id = "tspulse-fingerprint"
    name = "TSPulse"

    def __init__(self, health, metric="cosine"):
        """`metric` "cosine" (as #58 built it) or "l2" (the vendor's similarity-search notebook, #72)."""
        self.health, self.metric = health, metric
        self.version = health.model["version"] + ("" if metric == "cosine" else f"-{metric}")
        self.title = f"TSPulse fingerprint · register-token embedding, {metric} distance · {health.scorer.title}"

    def fit(self, _raws):
        return self

    def describe_samples(self, samples, source):
        from .tspulse import samples_fingerprint
        found = samples_fingerprint(samples, source, self.health)
        return found and found["vector"]

    def describe(self, evidence_path, incident):
        from .tspulse import incident_fingerprint
        found = incident_fingerprint(evidence_path, incident, self.health)
        return found and found["vector"]

    def vector(self, raw):
        return raw

    def distance(self, a, b):
        if self.metric == "l2":
            return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))
        dot = sum(x * y for x, y in zip(a, b))
        size = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
        return 1 - dot / size if size else 1.0


def backend(health=None):
    """The TSPulse backend when a TSPulse health model is loaded, else the evidence-features fallback."""
    return TSPulseBackend(health) if health is not None else FeatureBackend()


def _quantile(value, column):
    if value <= column[0]:
        return 0.0
    if value >= column[-1]:
        return 1.0
    for index in range(1, len(column)):
        if value <= column[index]:
            low, high = column[index - 1], column[index]
            share = (value - low) / (high - low) if high > low else 0.0
            return (index - 1 + share) / (len(column) - 1)
    return 1.0


def _at(series, t):
    value = None
    for when, v in series or ():
        if when > t + 1e-9:
            break
        value = v
    return value


def _rod_left_retracted(history, source):
    signals = history.get(source, {})
    return 1.0 if _at(signals.get("RetractedSensor"), 0) is True and _at(signals.get("ValveCommand"), 0) is True \
        else 0.0


def _anchor(incident):
    return next((ref["row_id"] for ref in incident.get("references", []) if ref["kind"] == "observation"), None)


# ---- The simple baseline -----------------------------------------------------------------------------------------

def first_deviation(history, source, bands=None):
    """The first signal of the station (or its air line) to leave its healthy band with 3 reports in a row in the
    WINDOW_HOURS before the fault, or None."""
    bands = bands or healthy_bands()
    index = {(b["source"], b["signal"], b["line_speed"]): b for b in bands["bands"]}
    persist = bands["model"]["persist"]
    speeds = history.get(source, {}).get("LineSpeed", ())
    first = None
    for owner in (source, AIR_LINE):
        for signal, series in history.get(owner, {}).items():
            run = 0
            for t, value in series:
                if t < -WINDOW_HOURS or t >= 0 or type(value) not in (int, float):
                    continue
                band = index.get((owner, signal, _at(speeds, t) if owner == source else None))
                if band is None:
                    continue
                run = run + 1 if not band["low"] <= value <= band["high"] else 0
                if run >= persist:
                    if first is None or t < first[0]:
                        first = (t, signal)
                    break
    return first and first[1]


# ---- Generated incidents, calibration and held-out measures ------------------------------------------------------

def _generated_scenario(rng, index, causes):
    from .fault_scenarios import parse_scenario  # calibration only: comparing live episodes never loads it
    cause = rng.choice(causes)
    station = "air-line" if KNOWN_CAUSES[cause].stations == ("air-line",) else rng.choice(PNEUMATIC)
    fault = {"id": "F1", "cause": cause, "station": station, "component": "generated",
             "onset_hours": round(rng.uniform(0.5, 20), 2), "severity": round(rng.uniform(0.5, 2.0), 2)}
    if cause == "B":
        fault["mode"] = rng.choice(("dead", "shifted"))
        fault["ramp_hours"] = 0 if fault["mode"] == "dead" or rng.random() < 0.6 else round(rng.uniform(0.2, 3), 2)
    elif cause == "D":
        fault["ramp_hours"] = round(rng.uniform(0, 0.8), 2) if rng.random() < 0.3 else round(rng.uniform(1, 14), 2)
    else:
        fault["ramp_hours"] = round(rng.uniform(1.5, 30), 2)
    return parse_scenario({"name": f"generated-{index}", "title": "Generated incident", "machine_hours": 72,
                           "seed": rng.randrange(2**31), "faults": [fault]})


def generated(count, describe, seed=SEED, causes=ALL, simulator=None, stats=None):
    """`count` generated incident episodes up to their first fault 104: {raw, first_deviation, cause, source,
    run}. `describe(samples, source)` gives the backend's raw fingerprint (None skips the episode). `simulator`
    names the simulated cell that plays them (default legacy; the physics cell's come from
    `embodiq.physics_incidents`, known causes only); `stats` (a dict) gets the physics plays' counts."""
    if simulator not in (None, "legacy"):
        return _physics_generated(count, describe, seed, causes, simulator, stats)
    rng, bands, rows, index = random.Random(seed), healthy_bands(), [], 0
    while len(rows) < count:
        index += 1
        scenario = _generated_scenario(rng, index, causes)
        step = rng.uniform(0.1, 0.3)
        samples = []
        for sample in play(scenario, run_seconds=min(3600, scenario["machine_hours"] / step * PERIOD)):
            samples.append(sample)
            if any(sample["stations"][name]["FaultCode"] == TRANSFER_TIMEOUT for name in PNEUMATIC):
                break
        timed_out = [n for n in PNEUMATIC if samples[-1]["stations"][n]["FaultCode"] == TRANSFER_TIMEOUT]
        history = history_from_samples(samples, len(samples) - 1) if timed_out else {}
        for name in timed_out:
            source = STATIONS[name]["source"]
            raw = describe(samples, source)
            if raw is not None:
                rows.append({"raw": raw, "first_deviation": first_deviation(history, source, bands),
                             "cause": scenario["faults"][0]["cause"], "source": source, "run": index})
    return rows[:count]


def _physics_generated(count, describe, seed, causes, simulator, stats):
    from .physics_incidents import Played
    bands, rows = healthy_bands(simulator), []
    played = Played(seed, tuple(causes))
    runs = iter(played)
    try:
        while len(rows) < count:
            index, cause, samples = next(runs)
            timed_out = [n for n in PNEUMATIC if samples[-1]["stations"][n]["FaultCode"] == TRANSFER_TIMEOUT]
            history = history_from_samples(samples, len(samples) - 1)
            for name in timed_out:
                source = STATIONS[name]["source"]
                raw = describe(samples, source)
                if raw is not None:
                    rows.append({"raw": raw, "first_deviation": first_deviation(history, source, bands),
                                 "cause": cause, "source": source, "run": index})
    finally:
        runs.close()
    if stats is not None:
        stats.update(played.stats)
    return rows[:count]


def threshold(nearest, level=WRONG_MATCH_LEVEL, least=MIN_MATCHES):
    """The calibrated distance from (nearest case distance, same cause?) pairs: the largest distance at which at
    most `level` of the nearest cases this close or closer had another cause, counted over at least `least` of
    them (fewer say too little). 0 when none qualifies."""
    limit, wrong = 0.0, 0
    for count, (distance, same) in enumerate(sorted(nearest), 1):
        wrong += not same
        if count >= least and wrong / count <= level:
            limit = distance
    return limit


def wrong_rate(nearest, level=WRONG_MATCH_LEVEL, least=MIN_MATCHES):
    """The other threshold method: the largest distance at which at most `level` of the nearest cases with another
    cause are this close or closer. It caps how often a wrong-cause nearest case is shown, not the share of shown
    matches that are wrong. 0 with fewer than `least` wrong-cause pairs."""
    wrong = sorted(distance for distance, same in nearest if not same)
    if len(wrong) < least:
        return 0.0
    from bisect import bisect_right
    allowed = math.floor(level * len(wrong))
    # Ties count together: a distance qualifies only if every wrong pair at or under it fits within `allowed`.
    return max((d for d in wrong if bisect_right(wrong, d) <= allowed), default=0.0)


METHODS = {"precision": threshold, "wrong-rate": wrong_rate}  # in order of preference on a tie
SELECTION_RULE = ("Chosen on the calibration incidents only (known causes A-D; never E, never the test split), "
                  "halved by played run: each method sets its threshold on one half and is scored on the other. "
                  "Among methods at or under the wrong-match level there, the one with the highest found share; if "
                  "none is, the one with the lowest wrong share.")


def select_method(rows, fitted, seed=SEED, level=WRONG_MATCH_LEVEL):
    """Pick the threshold method by SELECTION_RULE from calibration incidents `rows` alone."""
    choose, _, score = split_by_run([row["run"] for row in rows], seed + 1, (0.5, 0.0))
    choose, score = [rows[i] for i in choose], [rows[i] for i in score]
    pairs = _calibration_pairs(choose, [fitted.vector(r["raw"]) for r in choose], fitted.distance, seed)
    vectors = [fitted.vector(r["raw"]) for r in score]
    candidates = {}
    for name, method in METHODS.items():
        limit = method(pairs, level)
        found = measure(score, vectors, fitted.distance, limit, seed)["model"]
        candidates[name] = {"threshold": round(limit, 6),
                            "measured": {k: v for k, v in found.items() if k != "by_cause"}}
    within = [n for n, c in candidates.items()
              if c["measured"]["wrong_share"] is not None and c["measured"]["wrong_share"] <= 100 * level]
    if within:
        chosen = max(within, key=lambda n: (candidates[n]["measured"]["found_share"] or 0, -list(METHODS).index(n)))
    else:
        chosen = min(candidates, key=lambda n: (candidates[n]["measured"]["wrong_share"]
                                                if candidates[n]["measured"]["wrong_share"] is not None
                                                else math.inf, list(METHODS).index(n)))
    return {"method": chosen, "rule": SELECTION_RULE, "candidates": candidates,
            "causes": sorted({row["cause"] for row in rows}), "choose_incidents": len(choose),
            "score_incidents": len(score)}


def best_wrong(nearest, least=MIN_MATCHES):
    """The lowest wrong-match share (%) over the nearest cases up to some distance, counted over at least `least`
    of them, and how many: what calibration could reach. (None, 0) with fewer than `least` pairs."""
    best, wrong = (None, 0), 0
    for count, (_distance, same) in enumerate(sorted(nearest), 1):
        wrong += not same
        if count >= least and (best[0] is None or 100 * wrong / count < best[0]):
            best = (100 * wrong / count, count)
    return (round(best[0], 1) if best[0] is not None else None), best[1]


def _library(rng, rows, i, size):
    pool = [j for j, other in enumerate(rows) if other["source"] == rows[i]["source"] and other["run"] != rows[i]["run"]]
    return rng.sample(pool, min(size, len(pool)))


def _calibration_pairs(rows, vectors, distance, seed, rounds=ROUNDS, size=LIBRARY):
    rng, pairs = random.Random(seed), []
    for i, row in enumerate(rows):
        for _ in range(rounds):
            cases = _library(rng, rows, i, size)
            if cases:
                d, j = min((distance(vectors[i], vectors[j]), j) for j in cases)
                pairs.append((d, rows[j]["cause"] == row["cause"]))
    return pairs


def _outcome(query, matched, library):
    if matched is None:
        return "missed" if any(case["cause"] == query["cause"] for case in library) else "no_match"
    return "hit" if matched["cause"] == query["cause"] else "wrong"


def _measures(outcomes, causes):
    n = len(outcomes)
    counts = {key: sum(o == key for o in outcomes) for key in ("hit", "wrong", "missed", "no_match")}
    shown = counts["hit"] + counts["wrong"]
    findable = counts["hit"] + counts["missed"]
    by_cause = {}
    for outcome, cause in zip(outcomes, causes):
        item = by_cause.setdefault(cause, {"incidents": 0, "hit": 0, "wrong": 0, "missed": 0, "no_match": 0})
        item["incidents"] += 1
        item[outcome] += 1
    return counts | {
        "incidents": n, "shown": shown,
        "hit_share": round(100 * counts["hit"] / n, 1) if n else None, "hit_ci": wilson(counts["hit"], n),
        "wrong_share": round(100 * counts["wrong"] / shown, 1) if shown else None,
        "wrong_ci": wilson(counts["wrong"], shown),
        "found_share": round(100 * counts["hit"] / findable, 1) if findable else None,
        "found_ci": wilson(counts["hit"], findable), "by_cause": dict(sorted(by_cause.items()))}


def measure(rows, vectors, distance, limit, seed=SEED, size=LIBRARY):
    """Held-out measures: each incident against a library of `size` random other held-out incidents on its station
    (other runs), by the backend (nearest case at or under `limit`) and by the baseline rule, same libraries.
    `wrong_share` is of the matches shown; `found_share` of the incidents whose library held a same-cause case."""
    rng = random.Random(seed)
    model, rule = [], []
    for i, query in enumerate(rows):
        cases = _library(rng, rows, i, size)
        library = [rows[j] for j in cases]
        near = min(((distance(vectors[i], vectors[j]), j) for j in cases), default=None)
        matched = rows[near[1]] if near and near[0] <= limit else None
        same = [case for case in library
                if query["first_deviation"] is not None and case["first_deviation"] == query["first_deviation"]]
        model.append(_outcome(query, matched, library))
        rule.append(_outcome(query, same[0] if same else None, library))
    causes = [row["cause"] for row in rows]
    unfamiliar = [i for i, row in enumerate(rows) if row["cause"] not in KNOWN]
    return {"library": size, "model": _measures(model, causes), "baseline": _measures(rule, causes),
            "unfamiliar": {"model": _measures([model[i] for i in unfamiliar], [causes[i] for i in unfamiliar]),
                           "baseline": _measures([rule[i] for i in unfamiliar], [causes[i] for i in unfamiliar])}}


class Memory:
    """A fitted backend, its calibrated threshold and the held-out measures (`card`)."""

    def __init__(self, fitted, limit, card):
        self.backend, self.threshold, self.card = fitted, limit, card
        self.version = hashlib.sha256(json.dumps([fitted.id, fitted.version, limit, card["level"],
                                                  card.get("threshold_method"), RECURRENCE_HOURS]
                                                 ).encode()).hexdigest()[:12]


def calibrate(chosen, incidents=CALIBRATION_INCIDENTS, seed=SEED, level=WRONG_MATCH_LEVEL, simulator=None,
              rows=None, stats=None):
    """Fit a backend, calibrate its threshold on generated incidents and measure it on held-out ones -> Memory.
    `rows`: incidents already generated and described by this backend (else generated here, on `simulator`)."""
    rows = generated(incidents, chosen.describe_samples, seed, simulator=simulator) if rows is None else rows
    fit, calibration, test = split_by_run([row["run"] for row in rows], seed, (0.4, 0.3))
    fitted = chosen.fit([rows[i]["raw"] for i in fit if rows[i]["cause"] in KNOWN])
    calibration = [rows[i] for i in calibration if rows[i]["cause"] in KNOWN]
    test = [rows[i] for i in test]
    selection = select_method(calibration, fitted, seed, level)  # blind: calibration incidents only
    pairs = _calibration_pairs(calibration, [fitted.vector(r["raw"]) for r in calibration], fitted.distance, seed)
    limit, (best, best_count) = METHODS[selection["method"]](pairs, level), best_wrong(pairs)
    measured = measure(test, [fitted.vector(r["raw"]) for r in test], fitted.distance, limit, seed)
    card = {"backend": {"id": fitted.id, "version": fitted.version, "title": fitted.title},
            "threshold": round(limit, 6), "threshold_method": selection["method"], "selection": selection,
            "level": level, "recurrence_hours": RECURRENCE_HOURS,
            "incidents": len(rows), "seed": seed, "fit_incidents": len(fit),
            "calibration_incidents": len(calibration), "test_incidents": len(test),
            "causes_calibrated": list(KNOWN), "causes_measured": list(ALL), "measured": measured,
            "calibration": {"pairs": len(pairs), "least": MIN_MATCHES, "best_wrong_share": best,
                            "best_count": best_count,
                            # The level is about shown matches: some distance must keep them within it.
                            "meets_level": threshold(pairs, level) > 0},
            "baseline": {"id": BASELINE_ID, "rule": BASELINE_RULE}}
    if simulator not in (None, "legacy"):
        from .physics_incidents import SOURCE
        card |= {"simulator": simulator, "generation": SOURCE, "generated": stats}
    return Memory(fitted, limit, card)


def failed_text(card, name="TSPulse"):
    """Why a backend did not calibrate, in one phrase, with its numbers."""
    found = card["calibration"]
    best = (f"best {found['best_wrong_share']:g}% wrong over ≥{found['least']} pairs"
            if found["best_wrong_share"] is not None else f"fewer than {found['least']} calibration pairs")
    return f"{name} similarity did not calibrate ({best} vs the {card['level']:.0%} wrong-match level)"


def reaches_level(memory):
    """Whether some distance keeps the shown case matches within the wrong-match level on the calibration incidents
    (and the chosen method's threshold is above 0)."""
    return memory.threshold > 0 and memory.card["calibration"]["meets_level"]


def below_level(card):
    """What is said when the backend that runs did not reach the wrong-match level on its calibration incidents:
    {text, short, best_wrong_share}. Then no case match (and so no recurrence) is shown; similar episodes, which name
    no cause, are shown as context only."""
    found = card["calibration"]
    best = found["best_wrong_share"]
    share = f"{best:g}% wrong" if best is not None else f"fewer than {found['least']} calibration pairs"
    short = f"did not reach the {card['level']:.0%} level: {share}"
    detail = f" (best over ≥{found['least']} calibration pairs)" if best is not None else ""
    return {"text": f"Case memory {short}{detail}. Case matches are not shown; similar episodes are shown as context "
                    "only.", "short": short, "best_wrong_share": best}


def remember(chosen, incidents=CALIBRATION_INCIDENTS, seed=SEED, level=WRONG_MATCH_LEVEL, fallback=FeatureBackend,
             simulator=None, cache_dir=None):
    """Calibrate `chosen`; if it does not reach the wrong-match level (`reaches_level`), calibrate the
    evidence-features fallback instead and record the failure on its card. The level is never relaxed: when the
    backend that runs does not reach it either, its card says so (`below_level`) and no case match is shown.

    `simulator`: the simulated cell whose generated incidents calibrate it (default legacy, unchanged). On the
    physics cell the incidents are played once and described by both backends; with `cache_dir`, they are kept in
    `cache_dir/case-memory-<simulator>.json` (keyed by everything they depend on) so the next start plays none."""
    if simulator in (None, "legacy"):
        memory = calibrate(chosen, incidents, seed, level)
        if not reaches_level(memory) and not isinstance(chosen, FeatureBackend):
            memory = _fell_back(memory, calibrate(fallback(), incidents, seed, level), chosen)
    else:
        backup = None if isinstance(chosen, FeatureBackend) else fallback(simulator=simulator)
        rows, stats = _physics_rows(chosen, backup, incidents, seed, simulator, cache_dir)
        memory = calibrate(chosen, incidents, seed, level, simulator, rows["chosen"], stats)
        if not reaches_level(memory) and backup is not None:
            memory = _fell_back(memory, calibrate(backup, incidents, seed, level, simulator, rows["fallback"], stats),
                                chosen)
    if not reaches_level(memory):
        memory.card["below_level"] = below_level(memory.card)
    return memory


def cached(chosen, simulator, cache_dir, seed=SEED, level=WRONG_MATCH_LEVEL, fallback=FeatureBackend):
    """Case memory from the cached generated incidents of `simulator` (any count that `calibrate-case-memory`
    wrote), or None when there is no cache for this backend, these bands and this code."""
    backup = None if isinstance(chosen, FeatureBackend) else fallback(simulator=simulator)
    found = _read_cache(chosen, backup, seed, simulator, cache_dir)
    if found is None:
        return None
    return remember(chosen, found["incidents"], seed, level, fallback, simulator, cache_dir)


def _fell_back(failed_memory, memory, chosen):
    failed = failed_memory.card
    text = failed_text(failed, getattr(chosen, "name", failed["backend"]["title"]))
    memory.card["failed"] = {"backend": failed["backend"], "threshold": failed["threshold"], "level": failed["level"],
                             "calibration": failed["calibration"], "measured": failed["measured"], "text": text}
    memory.card["fallback_reason"] = text
    return memory


CACHED_CODE = ("physics_cell.py", "physics_faults.py", "physics_incidents.py", "packaging.py", "likely_causes.py",
               "case_memory.py", "tspulse.py", "baseline.py")


def _cache_key(chosen, backup, seed, simulator):
    """What the cached incidents depend on: the generator and physics code, the bands, both backends, the seed."""
    code = hashlib.sha256(b"".join((Path(__file__).with_name(name)).read_bytes() for name in CACHED_CODE))
    return hashlib.sha256(json.dumps([simulator, seed, list(ALL), code.hexdigest(),
                                      healthy_bands(simulator)["model"]["version"], chosen.id, chosen.version,
                                      backup and [backup.id, backup.version]]).encode()).hexdigest()[:16]


def _cache_path(cache_dir, simulator):
    return Path(cache_dir) / f"case-memory-{simulator}.json"


def _read_cache(chosen, backup, seed, simulator, cache_dir):
    path = cache_dir and _cache_path(cache_dir, simulator)
    if not path or not path.is_file():
        return None
    found = json.loads(path.read_text())
    return found if found.get("key") == _cache_key(chosen, backup, seed, simulator) else None


def _physics_rows(chosen, backup, incidents, seed, simulator, cache_dir):
    """The physics cell's generated incidents described by `chosen` (and the fallback `backup`), from the cache
    when it holds this many for the same key, else played here (and cached)."""
    found = _read_cache(chosen, backup, seed, simulator, cache_dir)
    if found is not None and found["incidents"] == incidents:
        return found["rows"], found["stats"]

    def describe(samples, source):
        raws = {"chosen": chosen.describe_samples(samples, source),
                "fallback": backup.describe_samples(samples, source) if backup else None}
        return raws if raws["chosen"] is not None or raws["fallback"] is not None else None
    stats = {}
    both = generated(incidents, describe, seed, simulator=simulator, stats=stats)
    rows = {name: [dict(row, raw=row["raw"][name]) for row in both if row["raw"][name] is not None]
            for name in ("chosen", "fallback")}
    if cache_dir:
        path = _cache_path(cache_dir, simulator)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"key": _cache_key(chosen, backup, seed, simulator), "incidents": incidents,
                                    "simulator": simulator, "rows": rows, "stats": stats}))
    return rows, stats


# ---- Live: one case-match inference per fault incident episode ---------------------------------------------------

def _machine_time(db, observation_id):
    row = observation_id and db.execute("SELECT source_timestamp, received_at FROM observations WHERE id=?",
                                        (observation_id,)).fetchone()
    return row and (row["source_timestamp"] or row["received_at"])


def as_of(detail, start):
    """What the team workflow said about an earlier episode before `start` (receive time): its confirmed-cause
    record then current, and whether it was resolved then."""
    moment = instant(start)
    records = [r for r in detail.get("confirmed_cause_history", []) if instant(r["recorded_at"]) < moment]
    statuses = sorted((instant(a["at"]), a["action"]) for a in detail.get("activity", [])
                      if a["action"] in STATUSES and instant(a["at"]) < moment)
    return (records[-1] if records else None), bool(statuses) and statuses[-1][1] == "resolved"


def _headline(measured):
    """The held-out totals shown with each inference; the per-cause split stays on the model card."""
    return {"library": measured["library"],
            **{side: {k: v for k, v in measured[side].items() if k != "by_cause"} for side in ("model", "baseline")}}


class Matcher:
    """Compares each new fault incident episode on a pneumatic station, once its evidence has settled (`settle`
    seconds after it opened), with the earlier episodes on its station, and stores a "case_match" inference."""

    def __init__(self, workflow, evidence_path, inference_path, memory, settle=1.0):
        self.workflow, self.evidence_path, self.inference_path = workflow, evidence_path, inference_path
        self.memory, self.settle = memory, settle
        self.bands = healthy_bands(memory.card.get("simulator"))  # the simulated cell it was calibrated on
        self.store = InferenceStore(inference_path)
        self.store.register_model(MODEL_ID, memory.version, KIND, TITLE, memory.card)

    def close(self):
        self.store.close()

    def step(self, now=None):
        """Compare every settled fault incident episode and warning episode (#75: described at the report its warning
        opened on) not compared yet, oldest first. A warning episode that became the incident episode when its
        station stopped (ADR 0008) is compared again at its fault report (`warnings` lists the ids compared only at
        their warning). Returns how many."""
        now = instant(now or utc_now())
        done, state = self.store.consumer(MODEL_ID)
        seen, warned = set(state.get("incidents", [])), set(state.get("warnings", []))
        listed = self.workflow.view()
        pending = sorted((i for i in [*reversed(listed["incidents"]), *reversed(listed["warnings"])]
                          if i["kind"] in ("fault", "warning") and i["source"] in SOURCES
                          and (i["id"] not in seen or i["kind"] == "fault" and i["id"] in warned)
                          and (now - instant(i["recorded_at"])).total_seconds() >= self.settle),
                         key=lambda i: instant(i["recorded_at"]))
        if not pending or not Path(self.evidence_path).exists():
            return 0
        with closing(connect_readonly(self.evidence_path)) as db:
            if not has_table(db, "observations"):
                return 0
        earlier = [i for i in read_inferences(self.inference_path, kind=KIND, model_id=MODEL_ID, limit=100000)
                   if i["model"]["version"] == self.memory.version]
        last = done
        for incident in pending:
            payload, anchor = self._compare(incident, earlier)
            with self.store.transaction():
                if payload is not None:
                    inference = self.store.open(KIND, (MODEL_ID, self.memory.version), incident["source"],
                                                incident["endpoint"], None, incident["recorded_at"], anchor,
                                                payload, incident_id=incident["id"])
                    self.store.update(inference, anchor, payload, ended_at=incident["recorded_at"])
                    earlier.append({"incident_id": incident["id"], "source": incident["source"],
                                    "started_at": incident["recorded_at"], "payload": payload})
                seen.add(incident["id"])
                (warned.add if incident["kind"] == "warning" else warned.discard)(incident["id"])
                last = max(last, anchor or 0)
                self.store.advance(MODEL_ID, last, {"incidents": sorted(seen), "warnings": sorted(warned),
                                                    "version": self.memory.version})
        return len(pending)

    def _compare(self, incident, earlier):
        anchor = _anchor(incident)
        if anchor is None:
            return None, None
        chosen, start = self.memory.backend, incident["recorded_at"]
        with closing(connect_readonly(self.evidence_path)) as db:
            machine_time = _machine_time(db, anchor)
            history = history_from_evidence(db, incident["source"], anchor)
        raw = chosen.describe(self.evidence_path, incident)
        vector = chosen.vector(raw) if raw is not None else None
        deviation = first_deviation(history, incident["source"], self.bands) if history else None
        cases, similar, rule = [], [], None
        # Below the wrong-match level, no case match is shown (nor its recurrence); similar episodes stay as context.
        below = self.memory.card.get("below_level")
        considered = set()  # a record compared at its warning and again at its stop counts once: its newest before
        for other in reversed(earlier):  # newest first
            if other["source"] != incident["source"] or other["incident_id"] == incident["id"] \
                    or instant(other["started_at"]) >= instant(start) or other["incident_id"] in considered:
                continue
            considered.add(other["incident_id"])
            detail = self.workflow.team_record(other["incident_id"])  # human records only, never AI-made ones
            record, resolved = as_of(detail, start)
            theirs = other["payload"].get("fingerprint")
            distance = chosen.distance(vector, theirs) if vector is not None and theirs is not None else None
            close = distance is not None and distance <= self.memory.threshold
            if record is not None:
                case = self._case(detail, record, distance, start)
                if close and not below:
                    cases.append(case)
                if rule is None and deviation is not None and other["payload"].get("first_deviation") == deviation:
                    rule = case
            elif resolved and close:
                similar.append({"incident_id": detail["id"], "title": detail.get("title"),
                                "opened_at": detail["recorded_at"], "distance": round(distance, 6),
                                "resolution_note": detail.get("resolution_note")})
        cases.sort(key=lambda c: c["distance"])
        similar.sort(key=lambda c: c["distance"])
        counts = {}
        for case in cases:
            for name in case["causes"]:
                counts[name] = counts.get(name, 0) + 1
        recurrence = self._recurrence(cases, machine_time)
        payload = {"backend": self.memory.card["backend"], "threshold": self.memory.card["threshold"],
                   "level": self.memory.card["level"], "recurrence_hours": RECURRENCE_HOURS,
                   "fallback_reason": self.memory.card.get("fallback_reason"), "below_level": below,
                   "measured": _headline(self.memory.card["measured"]), "machine_time": machine_time,
                   "episode": incident["kind"],
                   "fingerprint": vector, "first_deviation": deviation, "cases": cases,
                   "counts": [{"name": n, "count": c} for n, c in sorted(counts.items(), key=lambda x: -x[1])],
                   "similar_episodes": similar, "recurrence": recurrence,
                   "baseline": {"id": BASELINE_ID, "rule": BASELINE_RULE, "first_deviation": deviation,
                                "case": rule}}
        return payload, anchor

    def _case(self, detail, record, distance, start):
        history = detail.get("confirmed_cause_history", [])
        fixed_at = None
        if detail.get("recovery") == "reported" and detail.get("recovered_at") \
                and instant(detail["recovered_at"]) < instant(start):
            recovery = [r for r in detail.get("references", []) if r["kind"] == "observation"][-1:]
            with closing(connect_readonly(self.evidence_path)) as db:
                fixed_at = recovery and _machine_time(db, recovery[0]["row_id"]) or None
        return {"incident_id": detail["id"], "case": history[0]["id"], "title": detail.get("title"),
                "opened_at": detail["recorded_at"], "causes": [c["name"] for c in record["causes"]],
                "fix": record["fix"], "time_taken_minutes": record["time_taken_minutes"],
                "confirmed_at": record["recorded_at"], "record": record["id"],
                "distance": None if distance is None else round(distance, 6), "recovered_machine_time": fixed_at}

    @staticmethod
    def _recurrence(cases, machine_time):
        now = instant(machine_time) if machine_time else None
        for case in cases:
            fixed = instant(case["recovered_machine_time"]) if case["recovered_machine_time"] else None
            if now is None or fixed is None:
                continue
            hours = (now - fixed).total_seconds() / 3600
            if 0 <= hours <= RECURRENCE_HOURS:
                return {"case": case["case"], "incident_id": case["incident_id"], "hours": round(hours, 1)}
        return None


class Worker(workers.Worker):
    """Runs a Matcher on a server thread (`embodiq.workers.Worker`)."""

    def __init__(self, workflow, evidence_path, inference_path, memory, interval=0.25):
        self.matcher = Matcher(workflow, evidence_path, inference_path, memory)
        super().__init__("Case memory", "embodiq-case-memory", self.matcher, interval)


# ---- Read API ----------------------------------------------------------------------------------------------------

def _share(value, ci):
    return "n/a" if value is None else f"{value:g}%" + (f" (95% CI {ci[0]:.0f}–{ci[1]:.0f}%)" if ci else "")


def measured_text(measured):
    """The held-out measures in one sentence, the baseline beside them. Simulated incidents, never a factory."""
    model, rule = measured["model"], measured["baseline"]
    return (f"Measured on {model['incidents']} held-out generated incidents, {measured['library']} earlier "
            f"episodes each: {model['shown']} case matches shown, {_share(model['wrong_share'], model['wrong_ci'])} "
            f"of them wrong; {_share(model['found_share'], model['found_ci'])} of the findable cases found. "
            f"Baseline rule: {rule['shown']} shown, {_share(rule['wrong_share'], rule['wrong_ci'])} wrong; "
            f"{_share(rule['found_share'], rule['found_ci'])} found. Simulated incidents, not a real factory.")


def case_memory_view(inference):
    """One case-match inference as shown."""
    p = inference["payload"]
    recurrence = p["recurrence"] and p["recurrence"] | {
        "text": f"Same pattern returned {p['recurrence']['hours']:g} machine hours after case "
                f"#{p['recurrence']['case']}'s fix: the fix may not have held."}
    fallback = p["backend"]["id"] != TSPulseBackend.id
    below = p.get("below_level")
    setting = (f"setting; {below['short']} on calibration incidents" if below else
               f"setting: at most {p['level']:.0%} wrong case matches on calibration incidents")
    return {"id": inference["id"], "incident_id": inference["incident_id"], "backend": p["backend"],
            "fallback": fallback, "fallback_reason": fallback and (p.get("fallback_reason") or "TSPulse not loaded"),
            "fingerprint": p["fingerprint"] is not None,
            "threshold": p["threshold"], "level": p["level"], "recurrence_hours": p["recurrence_hours"],
            "label": f"Threshold {p['threshold']:g} ({setting}) · recurrence within {p['recurrence_hours']} machine "
                     "hours (setting)",
            "below_level": below and below["text"], "below_level_short": below and below["short"],
            "measured": measured_text(p["measured"]) if p.get("measured") else None,
            "cases": p["cases"], "counts": p["counts"], "disagree": len(p["counts"]) > 1,
            "similar_episodes": p["similar_episodes"], "recurrence": recurrence, "baseline": p["baseline"],
            "machine_time": p["machine_time"], "model": inference["model"], "evidence": inference["evidence"],
            "recorded_at": inference["started_at"],
            "warning_note": WARNING_NOTE if p.get("episode") == "warning" else None}


# A warning episode is compared at the report its warning opened on, before any fault: the threshold and the measures
# above come from generated fault incidents only (#75).
WARNING_NOTE = ("Compared at the warning time, before any fault. The threshold and the measures are from fault "
                "incidents; case matches are not measured on warning episodes.")


def for_incident(inference_path, incident_id):
    """The case memory of one incident episode, as shown, or None if it was not compared (yet)."""
    found = [i for i in read_inferences(inference_path, kind=KIND, limit=100000) if i["incident_id"] == incident_id]
    return case_memory_view(found[-1]) if found else None
