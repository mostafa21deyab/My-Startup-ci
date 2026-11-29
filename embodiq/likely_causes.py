"""Likely causes: the short list of known causes the evidence supports for one fault incident episode. The
confidence level is a setting: the share of incidents like the generated ones whose true cause the list should
hold (the conformal target). What it actually held is measured on held-out generated incidents and always
shown beside it, labelled apart. It is an inference, never an observation (ADR 0001).

How it works:
1. Generate incidents. `generate` plays about 10k single-fault scenarios on the simulated cell (known causes A-D;
   E, the unfamiliar one, is left out) up to their first fault 104, and keeps what a collector would have recorded
   in the hours before it: change-only reports per signal, in machine time. Sensors drop out at random (inlet
   pressure, header pressure, the other pneumatic station), so the model learns to work without them.
2. Describe each incident with a few numbers (`FEATURES`): how slow strokes were against the healthy baseline for
   the line speed, how fast they slowed, how much they scattered, the jump at the timeout, the inlet and header
   pressure drop, and the other pneumatic station's stroke. A missing sensor is NaN.
3. Fit a gradient-boosted tree classifier (scikit-learn's histogram GBDT, LightGBM's algorithm) on 60% of them.
4. Calibrate on 20%: class-conditional (Mondrian) conformal prediction with crepes. A known cause is in the list
   when its p-value is at least 1 - confidence level, so for each true cause the list holds it at least that share
   of the time (on incidents like the generated ones). Clear evidence gives one cause; unclear evidence gives more.
5. Check for an unfamiliar pattern first (`embodiq.unfamiliar`, a separate calibrated check fitted and calibrated
   on the same splits). An unfamiliar incident gets no known cause. A familiar one always lists at least its most
   supported known cause: an empty list is filled with it (lists only grow, so the confidence level still holds).
6. Measure on the last 20% (held out): known cause listed, share with one cause, share with two or fewer, and the
   unfamiliar check's false flags; and its catches on generated incidents of E (used only to measure).

When two or more causes remain and a sensor that was not reported would separate them (in training, its feature
told those two causes apart), the list names that sensor (`separating_sensors`).

Known cause D (compressor pressure drop) acts on the shared air line. It is one cause shared by both pneumatic
stations: each station's incident episode lists it once, as the air line's, and names the other's episode.

`Namer` writes one "likely_causes" inference per fault incident episode on a pneumatic station (with its
`incident_id`); `for_incident` is the read API for later layers. Naming reads the known cause list
(`embodiq.known_causes`); only training scripts its generated incidents through the fault scenarios.
"""

from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import pickle
import random

from . import unfamiliar, workers
from .known_causes import KNOWN_CAUSES, causes_short
from .inferences import InferenceStore, read_inferences
from .packaging import PERIOD, PNEUMATIC, STATIONS, TIMEOUT_MS, TRANSFER_TIMEOUT, play
from .store import connect_readonly, has_table, instant

MODEL_ID = "likely-causes"
KIND = "likely_causes"
TITLE = "Likely causes · gradient-boosted trees with class-conditional conformal sets"
DEFAULT_CONFIDENCE_LEVEL = 0.9
DEFAULT_DIR = Path("data/models/likely-causes")
DEFAULT_INCIDENTS = 10000
PHYSICS_INCIDENTS = 1500  # the physics cell's default: a played run costs about 3.5 s CPU (about 25 min on 9 cores)
CAUSES = tuple(letter for letter, cause in KNOWN_CAUSES.items() if cause.trained)  # A-D; E is never trained
UNTRAINED = tuple(letter for letter, cause in KNOWN_CAUSES.items() if not cause.trained)  # E: only to measure
WINDOW_HOURS = 6  # machine hours of evidence before the timeout the features look at
DROPOUT = 0.25  # chance each optional sensor is missing from one generated incident
OPTIONAL = ("InletPressure", "HeaderPressure", "other station")
FEATURES = ("timeout_ms", "stroke_ratio", "early_ratio", "slowdown", "scatter", "jump", "window_hours",
            "line_speed", "inlet_drop_bar", "header_drop_bar", "other_ratio", "other_slowdown")
AIR_LINE = STATIONS["air-line"]["source"]
SOURCES = {STATIONS[name]["source"]: name for name in PNEUMATIC}
SHARED = {letter for letter, cause in KNOWN_CAUSES.items() if cause.stations == ("air-line",)}
# The features each optional sensor gives, for the missing-sensor hint.
SENSOR_FEATURES = {"InletPressure": ("inlet_drop_bar",), "HeaderPressure": ("header_drop_bar",),
                   "other station": ("other_ratio", "other_slowdown")}
SEPARATES = 0.9  # a sensor separates two causes when its feature tells them apart this well (ROC AUC) in training
PLAUSIBLE = 0.1  # a cause not listed still counts for the missing-sensor hint at this classifier probability


class ModelMissing(LookupError):
    pass


class LikelyCausesModel:
    """The small interface any likely-causes model offers, so one can be swapped without touching its
    callers (`Namer`, the dashboard, the early warning). `LikelyCauses` is the shipped one; tests swap in others.

    - `version` (str) and `title` (str): stored with every inference it writes.
    - `confidence_level` (float): the configured setting.
    - `name(history, source) -> dict`: the likely causes of one timeout from evidence up to it, with at least
      `confidence_level`, `measured` (or None), `causes` (`cause_view` items), `missing_sensors`, `features`;
      optional `unfamiliar`, `separating_sensors`, `baseline_causes`.
    - `params() -> dict`: what to register for the scorecard, with `measures` (held out at the configured level).
    - `held_out(confidence_level=None) -> dict`: measured values on held-out incidents.
    No caller reads a model's card or internals."""


def check_confidence_level(value):
    """The likely-causes confidence level as a fraction, at least 0.5 and below 1 (default 0.9)."""
    if type(value) not in (int, float) or not 0.5 <= value < 1:
        raise ValueError("Likely-causes confidence level must be at least 0.5 and below 1, such as 0.9")
    return float(value)


# ---- Healthy reference -------------------------------------------------------------------------------------------

def reference(simulator=None):
    """Healthy medians from the healthy-baseline bands (#49): stroke and inlet per station and line speed, header.
    `simulator` names the simulated cell whose healthy runs the bands come from (default legacy)."""
    from .baseline import healthy_bands
    medians = {}
    for band in healthy_bands(simulator)["bands"]:
        medians.setdefault(band["source"], {}).setdefault(band["signal"], {})[str(band["line_speed"])] = band["median"]
    return medians


FALLBACK = "median of the other line speeds' healthy values"


def _healthy(ref, source, signal, speed, fallbacks=None):
    """The healthy median at this line speed. With none fitted at it, the median over the other line speeds; that
    fallback is added to `fallbacks` (when given) so it is shown, never silent."""
    values = ref.get(source, {}).get(signal, {})
    if str(speed) in values:
        return values[str(speed)]
    if values and fallbacks is not None:
        fallbacks.add((source, signal, speed))
    return sorted(values.values())[len(values) // 2] if values else None


# ---- History: what was recorded before a timeout -----------------------------------------------------------------

def _changes(history, source, signal, t, value):
    series = history.setdefault(source, {}).setdefault(signal, [])
    if not series or series[-1][1] != value:
        series.append((t, value))


def history_from_samples(samples, fault_index, since_hours=None):
    """Change-only reports per source and signal, as (machine hours relative to the timeout, value), from played
    samples up to and including the timeout sample. `since_hours` (relative, negative) drops older reports, as a
    recent restart would."""
    end = samples[fault_index]["machine_hours"]
    history = {}
    for sample in samples[:fault_index + 1]:
        t = round(sample["machine_hours"] - end, 9)
        if since_hours is not None and t < since_hours:
            continue
        for station, report in sample["stations"].items():
            for signal, value in report.items():
                _changes(history, STATIONS[station]["source"], signal, t, value)
    return history


def history_from_evidence(db, source, fault_observation_id):
    """The same from recorded evidence: every report up to the fault observation's source timestamp (the machine
    clock), WINDOW_HOURS back, on the pneumatic stations and the air line. Reports are change-only already."""
    fault = db.execute("SELECT source_timestamp, received_at FROM observations WHERE id=?",
                       (fault_observation_id,)).fetchone()
    end = fault and instant(fault["source_timestamp"] or fault["received_at"])
    if end is None:
        return {}
    sources = [*SOURCES, AIR_LINE]
    rows = db.execute(
        f"SELECT id, source, signal, value_json, status_code, source_timestamp, received_at FROM observations "
        f"WHERE source IN ({','.join('?' * len(sources))}) ORDER BY id", sources).fetchall()
    history = {}
    for row in rows:
        moment = instant(row["source_timestamp"] or row["received_at"])
        if moment is None or moment > end or row["status_code"] is None or row["status_code"] >> 30 != 0:
            continue
        value = json.loads(row["value_json"])
        _changes(history, row["source"], row["signal"], round((moment - end).total_seconds() / 3600, 9), value)
    for signals in history.values():
        for series in signals.values():
            series.sort(key=lambda item: item[0])
    return history


def _at(series, t):
    value = None
    for when, v in series or ():
        if when > t + 1e-9:
            break
        value = v
    return value


def _median(values):
    values = sorted(values)
    if not values:
        return math.nan
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def _strokes(history, source, ref, fallbacks=None):
    """Running strokes before the timeout since the station last started, as (t, stroke / healthy)."""
    signals = history.get(source, {})
    restarts = [t for t, value in signals.get("Running", ()) if value is True and t < 0]
    since = max([-WINDOW_HOURS, *restarts[-1:]])
    result = []
    for t, value in signals.get("StrokeTime", ()):
        if since - 1e-9 <= t < -1e-9 and _at(signals.get("Running"), t) is not False:
            healthy = _healthy(ref, source, "StrokeTime", _at(signals.get("LineSpeed"), t), fallbacks)
            if healthy and type(value) in (int, float):
                result.append((t, value / healthy))
    return result


def features(history, source, ref, fallbacks=None):
    """The FEATURES of one timeout on a pneumatic station, plus which optional sensors were missing. `fallbacks`
    (a set) collects each healthy reference taken from other line speeds (see `_healthy`)."""
    signals = history.get(source, {})
    speed = _at(signals.get("LineSpeed"), 0)
    stroke = _at(signals.get("StrokeTime"), 0)
    strokes = _strokes(history, source, ref, fallbacks)
    ratios = [r for _, r in strokes]
    healthy = _healthy(ref, source, "StrokeTime", speed, fallbacks)
    last, early = _median(ratios[-3:]), _median(ratios[:3])
    diffs = [b - a for a, b in zip(ratios[-12:], ratios[-11:])]
    scatter = math.sqrt(sum(d * d for d in diffs) / len(diffs)) if len(diffs) >= 3 else math.nan
    values = {"timeout_ms": stroke - TIMEOUT_MS if type(stroke) in (int, float) else math.nan,
              "stroke_ratio": last, "early_ratio": early, "slowdown": last - early, "scatter": scatter,
              "jump": stroke / healthy - last if healthy and type(stroke) in (int, float) else math.nan,
              "window_hours": -strokes[0][0] if strokes else 0.0, "line_speed": speed or math.nan}
    missing = []
    inlet = [v for t, v in signals.get("InletPressure", ()) if t > -1][-3:]
    reference_inlet = _healthy(ref, source, "InletPressure", speed, fallbacks)
    values["inlet_drop_bar"] = reference_inlet - _median(inlet) if inlet and reference_inlet else math.nan
    if not inlet:
        missing.append("InletPressure")
    header = [v for t, v in history.get(AIR_LINE, {}).get("HeaderPressure", ()) if t > -1][-3:]
    reference_header = _healthy(ref, AIR_LINE, "HeaderPressure", None, fallbacks)
    values["header_drop_bar"] = reference_header - _median(header) if header and reference_header else math.nan
    if not header:
        missing.append("HeaderPressure")
    other = next((s for s in SOURCES if s != source), None)
    other_strokes = _strokes(history, other, ref, fallbacks) if other in history else []
    other_signals = history.get(other, {})
    other_stroke = _at(other_signals.get("StrokeTime"), 0)
    other_healthy = _healthy(ref, other, "StrokeTime", _at(other_signals.get("LineSpeed"), 0), fallbacks)
    if type(other_stroke) in (int, float) and other_healthy:
        values["other_ratio"] = other_stroke / other_healthy
        values["other_slowdown"] = (values["other_ratio"] - _median([r for _, r in other_strokes[:3]])
                                    if other_strokes else math.nan)
    else:
        values["other_ratio"] = values["other_slowdown"] = math.nan
        missing.append("other station")
    return [values[name] for name in FEATURES], missing


# ---- Generated incidents -----------------------------------------------------------------------------------------

def _scenario(rng, index, causes=CAUSES):
    from .fault_scenarios import parse_scenario  # training only: naming a live episode never loads it
    cause = rng.choice(causes)
    station = "air-line" if cause in SHARED else rng.choice(PNEUMATIC)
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


def _legacy_runs(rng, causes):
    """The legacy cell's generated runs, each up to its first fault 104: (index, cause, samples)."""
    index = 0
    while True:
        index += 1
        scenario = _scenario(rng, index, causes)
        step = rng.uniform(0.1, 0.3)
        samples = []
        for sample in play(scenario, run_seconds=min(3600, scenario["machine_hours"] / step * PERIOD)):
            samples.append(sample)
            if any(sample["stations"][name]["FaultCode"] == TRANSFER_TIMEOUT for name in PNEUMATIC):
                break
        yield index, scenario["faults"][0]["cause"], samples


def played_runs(rng, causes, simulator=None, seed=0):
    """Generated runs up to their first fault 104 on the named simulator: (index, cause, samples). The legacy
    cell's come from its fault scenarios (typed-in ramps); the physics cell's from `embodiq.physics_incidents`
    (one physical fault of a known cause per run; unlisted faults are never drawn). Returns (runs, stats or None)."""
    if simulator in (None, "legacy"):
        return _legacy_runs(rng, causes), None
    from .physics_incidents import Played
    played = Played(seed, tuple(causes))
    return iter(played), played.stats


def generation_source(simulator):
    """Where a simulator's generated incidents come from, as the model card states it."""
    if simulator in (None, "legacy"):
        return "the legacy cell's fault scenarios (typed-in ramps)"
    from .physics_incidents import SOURCE
    return SOURCE


def dropped_view(history, source, rng):
    """A generated incident's history as a site with fewer sensors would record it: each optional sensor (`OPTIONAL`)
    is left out with chance DROPOUT, so the model learns to work without it."""
    dropped = {sensor for sensor in OPTIONAL if rng.random() < DROPOUT}
    view = {s: dict(signals) for s, signals in history.items()}
    if "InletPressure" in dropped:
        view.get(source, {}).pop("InletPressure", None)
    if "HeaderPressure" in dropped:
        view.pop(AIR_LINE, None)
    if "other station" in dropped:
        for other in SOURCES:
            if other != source:
                view.pop(other, None)
    return view


def generate(count, seed=0, ref=None, causes=CAUSES, simulator=None, stats=None):
    """`count` generated incident episodes: (features, cause letter, source, unfamiliar-check extras, run). One
    played scenario run gives one per station that timed out; runs that never time out are skipped. `simulator`
    names the simulated cell that plays them (default legacy); `stats` (a dict) gets the physics plays' counts."""
    rng, ref = random.Random(seed), ref or reference(simulator)
    runs, played = played_runs(rng, causes, simulator, seed)
    rows = []
    while len(rows) < count:
        index, cause, samples = next(runs)
        last = samples[-1]
        timed_out = [n for n in PNEUMATIC if last["stations"][n]["FaultCode"] == TRANSFER_TIMEOUT]
        if not timed_out:
            continue
        since = -rng.uniform(0.6, WINDOW_HOURS) if rng.random() < 0.4 else None
        history = history_from_samples(samples, len(samples) - 1, since)
        for name in timed_out:
            source = STATIONS[name]["source"]
            view = dropped_view(history, source, rng)
            rows.append((features(view, source, ref)[0], cause, source, unfamiliar.extra(view, source, _at), index))
    if hasattr(runs, "close"):
        runs.close()
    if stats is not None and played is not None:
        stats.update(played)
    return rows[:count]


def split_by_run(runs, seed=0, shares=(0.6, 0.2)):
    """Row indices for fit, calibration and test, about `shares` of the rows each, grouped by played scenario run
    (`runs[i]` is row i's run): both stations' rows of one run always land in the same split."""
    order = sorted(set(runs))
    random.Random(seed).shuffle(order)
    rank = {run: i for i, run in enumerate(order)}
    rows = sorted(range(len(runs)), key=lambda i: (rank[runs[i]], i))

    def cut(share):
        at = int(len(rows) * share)
        while 0 < at < len(rows) and runs[rows[at]] == runs[rows[at - 1]]:
            at += 1
        return at
    fit_end, calibrate_end = cut(shares[0]), cut(shares[0] + shares[1])
    return rows[:fit_end], rows[fit_end:calibrate_end], rows[calibrate_end:]


# ---- Training and calibration ------------------------------------------------------------------------------------

def classifier(seed=0):
    """The gradient-boosted tree learner. LightGBM would be a drop-in swap here (it needs libomp on macOS)."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_iter=120, learning_rate=0.1, max_leaf_nodes=15, min_samples_leaf=30,
                                          l2_regularization=1.0, early_stopping=False, random_state=seed)


class NearestCentroid:
    """The simple baseline the classifier is scored against: each known cause's mean incident on the fit incidents,
    the same FEATURES. Each feature is standardised on the fit incidents; a missing number counts as the fit mean.
    p(cause) is a softmax of minus half the squared distance to each centroid (unit-variance Gaussian classes).
    Nothing is tuned. It runs on the same split with the same conformal wrapper and is shown only; it never changes
    what is listed."""

    ID = "nearest-centroid"
    RULE = ("Nearest centroid: the known cause whose mean fit incident is closest on the same standardised features "
            "(missing = fit mean), with the same conformal wrapper")

    def __init__(self, mean, scale, centroids):
        import numpy as np
        self.mean, self.scale, self.centroids = (np.asarray(v, dtype=float) for v in (mean, scale, centroids))

    @classmethod
    def fit(cls, X, y, classes=len(CAUSES)):
        """Fitted on rows X with labels y, each an index into the `classes` causes learnt."""
        import numpy as np
        import warnings
        with warnings.catch_warnings():  # a feature no fit incident reported: all-NaN column
            warnings.simplefilter("ignore", RuntimeWarning)
            mean = np.nan_to_num(np.nanmean(X, axis=0))
            scale = np.nan_to_num(np.nanstd(X, axis=0))
        scale[scale <= 0] = 1.0
        z = cls(mean, scale, np.zeros((classes, X.shape[1])))._z(X)
        return cls(mean, scale, [z[y == i].mean(axis=0) if (y == i).any() else np.zeros(X.shape[1])
                                 for i in range(classes)])

    def _z(self, X):
        import numpy as np
        X = np.asarray(X, dtype=float)
        return np.where(np.isnan(X), 0.0, (X - self.mean) / self.scale)

    def predict_proba(self, X):
        import numpy as np
        z = self._z(X)
        logits = -0.5 * ((z[:, None, :] - self.centroids[None, :, :]) ** 2).sum(axis=2)
        logits -= logits.max(axis=1, keepdims=True)
        weights = np.exp(logits)
        return weights / weights.sum(axis=1, keepdims=True)

    def params(self):
        return {"mean": [round(float(v), 6) for v in self.mean], "scale": [round(float(v), 6) for v in self.scale],
                "centroids": [[round(float(v), 6) for v in row] for row in self.centroids]}


def nonconformity(probabilities):
    """Hinge nonconformity, 1 - p(cause), rounded to 0.01: near-certain incidents tie at 0, so a clear one is never
    left with an empty list. Coarser scores keep the conformal guarantee valid (only more conservative)."""
    import numpy as np
    return np.round(1 - probabilities, 2)


def _conformal(alphas, labels):
    from crepes import ConformalClassifier
    conformal = ConformalClassifier()
    conformal.fit(alphas, bins=labels)
    return conformal


def _p_values(conformal, probabilities):
    """Class-conditional p-values of every cause learnt (columns in the order learnt, CAUSES for this model); hinge
    nonconformity 1 - p(cause)."""
    import numpy as np
    alphas = nonconformity(probabilities)
    return np.array([conformal.predict_p(alphas, np.full(len(alphas), index), smoothing=False)[:, index]
                     for index in range(probabilities.shape[1])]).T


def measure(p_values, labels, confidence_level, flagged=None):
    """Held-out measures at one confidence level: known cause listed, share with one cause, two or fewer, misses.
    Incidents `flagged` unfamiliar list no cause; any other empty list is filled with its most supported cause."""
    import numpy as np
    sets = p_values >= 1 - confidence_level
    flagged = np.zeros(len(labels), bool) if flagged is None else np.asarray(flagged, bool)
    empty = ~sets.any(axis=1) & ~flagged
    sets[np.flatnonzero(empty), p_values[empty].argmax(axis=1)] = True
    sets[flagged] = False
    sizes = sets.sum(axis=1)
    listed = sets[range(len(labels)), labels]
    # Top pick: the most supported cause (highest p-value), listed first. A flagged incident has none.
    top = (p_values.argmax(axis=1) == labels) & ~flagged
    n = len(labels)
    return {"confidence_level": round(confidence_level, 3), "incidents": n,
            "listed": round(float(listed.mean()) * 100, 1), "listed_ci": unfamiliar.wilson(int(listed.sum()), n),
            "top_pick": round(float(top.mean()) * 100, 1), "top_pick_count": int(top.sum()),
            "top_pick_ci": unfamiliar.wilson(int(top.sum()), n),
            "single_ci": unfamiliar.wilson(int((sizes == 1).sum()), n),
            "single": round(float((sizes == 1).mean()) * 100, 1),
            "two_or_fewer": round(float(((sizes >= 1) & (sizes <= 2)).mean()) * 100, 1),
            "filled": int(empty.sum()), "unfamiliar": int(flagged.sum()), "misses": int(n - listed.sum())}


def separation(X, y):
    """How well each optional sensor's features tell each pair of known causes apart (ROC AUC, 0.5 to 1) on the fit
    incidents where that sensor reported: the table behind the missing-sensor hint."""
    import numpy as np
    from sklearn.metrics import roc_auc_score
    table = {}
    for sensor, names in SENSOR_FEATURES.items():
        columns = [FEATURES.index(name) for name in names]
        for i, a in enumerate(CAUSES):
            for b in CAUSES[i + 1:]:
                best = 0.5
                for column in columns:
                    keep = np.isin(y, (CAUSES.index(a), CAUSES.index(b))) & ~np.isnan(X[:, column])
                    if len(set(y[keep])) == 2:
                        auc = roc_auc_score(y[keep] == CAUSES.index(a), X[keep, column])
                        best = max(best, auc, 1 - auc)
                table.setdefault(sensor, {})[f"{a}-{b}"] = round(float(best), 3)
    return table


def fit_and_score(X, y, fit_end, calibrate_end, seed=0, classes=len(CAUSES)):
    """The recipe every likely-causes model shares: fit the classifier and the nearest-centroid baseline on rows
    [:fit_end], calibrate each one's class-conditional conformal wrapper on [fit_end:calibrate_end], and give both
    one's p-values on the held-out rest. Labels y index the `classes` causes learnt; each is in the fit rows."""
    import numpy as np
    calibrate_y = y[fit_end:calibrate_end]
    learner = classifier(seed).fit(X[:fit_end], y[:fit_end])
    cal_p = learner.predict_proba(X[fit_end:calibrate_end])
    cal_alphas = nonconformity(cal_p[np.arange(len(cal_p)), calibrate_y])
    test_probabilities = learner.predict_proba(X[calibrate_end:])
    test_p = _p_values(_conformal(cal_alphas, calibrate_y), test_probabilities)
    # The simple baseline: same features, same split, same conformal wrapper.
    simple = NearestCentroid.fit(X[:fit_end], y[:fit_end], classes)
    simple_cal = simple.predict_proba(X[fit_end:calibrate_end])
    simple_alphas = nonconformity(simple_cal[np.arange(len(simple_cal)), calibrate_y])
    simple_test_p = _p_values(_conformal(simple_alphas, calibrate_y), simple.predict_proba(X[calibrate_end:]))
    return {"learner": learner, "cal_p": cal_p, "cal_alphas": cal_alphas, "test_probabilities": test_probabilities,
            "test_p": test_p, "simple": simple, "simple_alphas": simple_alphas, "simple_test_p": simple_test_p}


def train(incidents=DEFAULT_INCIDENTS, seed=0, out=DEFAULT_DIR, log=None, simulator=None):
    """Generate, fit, calibrate and measure the likely-causes model and its unfamiliar-pattern check; write both to
    `out`. Returns the card (no classifier). `simulator` names the simulated cell whose generated incidents it
    learns from (default legacy); the card records it, and a model is only loaded for its own simulator."""
    import numpy as np
    import sklearn
    simulator = simulator or "legacy"
    ref = reference(simulator)
    say = log or (lambda message: None)
    say(f"Generating {incidents} incident episodes on the {simulator} cell (known causes {', '.join(CAUSES)}; "
        f"{', '.join(UNTRAINED)} left out)...")
    stats = {}
    generated = generate(incidents, seed, ref, simulator=simulator, stats=stats)
    fit, calibrate, test = split_by_run([row[4] for row in generated], seed)
    rows = [generated[i] for i in fit + calibrate + test]
    X = np.array([row[0] for row in rows], dtype=float)
    P = np.array([row[0] + row[3] for row in rows], dtype=float)  # what the unfamiliar check sees
    y = np.array([CAUSES.index(row[1]) for row in rows])
    fit_end, calibrate_end = len(fit), len(fit) + len(calibrate)
    missing = [c for i, c in enumerate(CAUSES) if not (y[:fit_end] == i).any() or not (
        y[fit_end:calibrate_end] == i).any()]
    if missing:
        raise ValueError(f"Too few generated incidents: known cause {', '.join(missing)} is missing from the fit or "
                         "calibration split; generate more (--incidents)")
    say(f"Fitting on {fit_end}, calibrating on {calibrate_end - fit_end}, testing on {len(rows) - calibrate_end} "
        "(split by played run)...")
    scored = fit_and_score(X, y, fit_end, calibrate_end, seed)
    learner, cal_p, cal_alphas, test_p = scored["learner"], scored["cal_p"], scored["cal_alphas"], scored["test_p"]
    test_probabilities, test_y = scored["test_probabilities"], y[calibrate_end:]
    simple, simple_alphas, simple_test_p = scored["simple"], scored["simple_alphas"], scored["simple_test_p"]
    check = unfamiliar.Check.fit(P[:fit_end], P[fit_end:calibrate_end])
    known_p, _ = check.p_values(P[calibrate_end:])
    count = max(20, incidents // 10)
    say(f"Generating {count} incident episodes of {', '.join(UNTRAINED)} (the unfamiliar fault), only to measure "
        "the unfamiliar-pattern check...")
    unseen_stats = {}
    unseen = generate(count, seed + 1, ref, UNTRAINED, simulator=simulator, stats=unseen_stats)
    unseen_p, _ = check.p_values([row[0] + row[3] for row in unseen])
    baseline = unfamiliar.Baseline(cal_p.max(axis=1))
    known_top = test_probabilities.max(axis=1)
    unseen_top = learner.predict_proba(np.array([row[0] for row in unseen], dtype=float)).max(axis=1)
    compared = {"rule": baseline.RULE, "threshold": baseline.threshold(),
                "calibration_top": [round(float(v), 6) for v in cal_p.max(axis=1)],
                "measures": unfamiliar.measure(baseline.p_values(known_top), baseline.p_values(unseen_top))}
    card = {"id": MODEL_ID, "title": TITLE, "simulator": simulator, "causes": list(CAUSES), "features": list(FEATURES),
            "window_hours": WINDOW_HOURS, "dropout": DROPOUT, "seed": seed, "reference": ref,
            "split": {"fit": fit_end, "calibrate": calibrate_end - fit_end, "test": len(rows) - calibrate_end,
                      "by": "played run"},
            "counts": {c: int((y == i).sum()) for i, c in enumerate(CAUSES)},
            "sklearn": sklearn.__version__, "learner": type(learner).__name__,
            **({"generated": stats, "generated_unfamiliar": unseen_stats, "generation": generation_source(simulator)}
               if stats else {}),
            "calibration": {"alphas": [round(float(a), 6) for a in cal_alphas],
                            "labels": [int(v) for v in y[fit_end:calibrate_end]]},
            "test": {"p_values": [[round(float(p), 6) for p in row] for row in test_p],
                     "labels": [int(v) for v in test_y], "outlier_p": [round(float(p), 6) for p in known_p]},
            "separation": separation(X[:fit_end], y[:fit_end]),
            "unfamiliar": unfamiliar.card(check, unfamiliar.measure(known_p, unseen_p), compared),
            "cause_baseline": {"id": NearestCentroid.ID, "rule": NearestCentroid.RULE, **simple.params(),
                               "calibration": {"alphas": [round(float(a), 6) for a in simple_alphas]},
                               "test": {"p_values": [[round(float(p), 6) for p in row] for row in simple_test_p]}}}
    blob = pickle.dumps(learner)
    card["version"] = hashlib.sha256(blob + json.dumps(card["calibration"]).encode()
                                     + check.version.encode()).hexdigest()[:12]
    card["measures"] = measure(test_p, test_y, DEFAULT_CONFIDENCE_LEVEL, known_p < check.alpha)
    card["cause_baseline"]["measures"] = measure(simple_test_p, test_y, DEFAULT_CONFIDENCE_LEVEL,
                                                 known_p < check.alpha)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.pkl").write_bytes(blob)
    check.save(out)
    (out / "model.json").write_text(json.dumps(card))
    say(f"Held out at {DEFAULT_CONFIDENCE_LEVEL:.0%} confidence level: {card['measures']}")
    say(f"Unfamiliar-pattern check held out: {card['unfamiliar']['measures']}")
    say(f"Baseline ({baseline.RULE}) held out: {compared['measures']}")
    say(f"Cause baseline ({NearestCentroid.RULE}) held out: {card['cause_baseline']['measures']}")
    say(f"Model {card['version']} written to {out}")
    return {key: value for key, value in card.items() if key not in ("calibration", "test")}


def _simulator_option(simulator):
    return f"--simulator {simulator or 'legacy'} "


def _retrain(directory, why, simulator=None):
    return ModelMissing(f"The likely-causes model in {directory} {why}; run: python -m embodiq train-likely-causes "
                        f"{_simulator_option(simulator)}--out {directory}")


class LikelyCauses:
    """A trained model, loaded. `name(history, source)` gives the likely causes of one timeout, after the
    unfamiliar-pattern check."""

    def __init__(self, directory, confidence_level=DEFAULT_CONFIDENCE_LEVEL, simulator=None):
        """`simulator`: the simulated cell the caller runs; a model trained on another cell's incidents is refused
        (ModelMissing), so the physics demo never names causes learnt from the legacy cell (P26)."""
        import numpy as np
        import sklearn
        directory = Path(directory)
        if not (directory / "model.json").is_file() or not (directory / "model.pkl").is_file():
            raise ModelMissing(f"No likely-causes model in {directory}; run: python -m embodiq train-likely-causes "
                               f"{_simulator_option(simulator)}--out {directory}")
        card = json.loads((directory / "model.json").read_text())
        trained_on = card.get("simulator", "legacy")
        if simulator is not None and trained_on != simulator:
            raise _retrain(directory, f"learnt from the {trained_on} cell's incidents, not the {simulator} cell's",
                           simulator)
        if card.get("sklearn") != sklearn.__version__:
            raise _retrain(directory, f"was trained with scikit-learn {card.get('sklearn')}, not "
                                      f"{sklearn.__version__}")
        if "unfamiliar" not in card or not (directory / unfamiliar.FILE).is_file():
            raise _retrain(directory, "has no unfamiliar-pattern check (trained before it existed)")
        if "cause_baseline" not in card:
            raise _retrain(directory, "has no nearest-centroid baseline (trained before it existed)")
        self.card, self.confidence_level = card, check_confidence_level(confidence_level)
        self.learner = pickle.loads((directory / "model.pkl").read_bytes())
        labels = np.array(card["calibration"]["labels"])
        self.conformal = _conformal(np.array(card["calibration"]["alphas"]), labels)
        simple = card["cause_baseline"]
        self.simple = NearestCentroid(simple["mean"], simple["scale"], simple["centroids"])
        self.simple_conformal = _conformal(np.array(simple["calibration"]["alphas"]), labels)
        self.check = unfamiliar.Check.load(directory, card["unfamiliar"]["alpha"], card["unfamiliar"]["version"])
        self.baseline = unfamiliar.Baseline(card["unfamiliar"]["baseline"]["calibration_top"], self.check.alpha)
        self.version = card["version"]
        held = self.held_out()
        # What the configured confidence level gave on this model's own held-out simulated incidents: measured,
        # never the same thing as the setting.
        self.measured = {"incidents": held["incidents"], "listed": held["listed"], "listed_ci": held["listed_ci"]}

    title = TITLE

    def params(self):
        """What the Namer registers with the model id: the card's settings and the held-out measures at the
        configured confidence level (not the training default), with both baselines' held-out measures."""
        params = {key: self.card[key] for key in ("causes", "features", "window_hours", "dropout", "split",
                                                  "counts", "sklearn", "learner")}
        params["measures"] = self.held_out()
        params["cause_baseline"] = {"id": NearestCentroid.ID, "rule": NearestCentroid.RULE,
                                    "measures": self.held_out_baseline()}
        check = {key: value for key, value in self.card["unfamiliar"].items() if key != "test"}
        check["baseline"] = {k: v for k, v in check.get("baseline", {}).items() if k != "calibration_top"}
        return params | {"confidence_level": self.confidence_level, "unfamiliar": check}

    def held_out(self, confidence_level=None):
        import numpy as np
        test = self.card["test"]
        return measure(np.array(test["p_values"]), np.array(test["labels"]),
                       confidence_level or self.confidence_level, np.array(test["outlier_p"]) < self.check.alpha)

    def held_out_baseline(self, confidence_level=None):
        """The nearest-centroid baseline's held-out measures: the same incidents, the same unfamiliar flags."""
        import numpy as np
        test = self.card["test"]
        return measure(np.array(self.card["cause_baseline"]["test"]["p_values"]), np.array(test["labels"]),
                       confidence_level or self.confidence_level, np.array(test["outlier_p"]) < self.check.alpha)

    def p_values(self, rows):
        import numpy as np
        return _p_values(self.conformal, self.learner.predict_proba(np.array(rows, dtype=float)))

    def name(self, history, source):
        """{confidence_level, causes: [{cause, failure, name, station, p_value, shared, below_level}],
        missing_sensors, separating_sensors, unfamiliar, features} for a timeout on `source`. An unfamiliar pattern
        lists no cause. Otherwise the causes are those whose p-value is at least 1 - confidence level, most
        supported first, or the most supported one alone when none is."""
        import numpy as np
        fallbacks = set()
        values, missing = features(history, source, self.card["reference"], fallbacks)
        probabilities = self.learner.predict_proba(np.array([values], dtype=float))
        p_values = _p_values(self.conformal, probabilities)[0]
        top = float(probabilities.max())
        [baseline_p] = self.baseline.p_values([top])
        [outlier], [distance] = self.check.p_values([values + unfamiliar.extra(history, source, _at)])
        flag = self.check.flag(outlier)
        station, threshold = SOURCES[source], 1 - self.confidence_level
        order = sorted(range(len(CAUSES)), key=lambda i: -p_values[i])
        listed = [] if flag else [i for i in order if p_values[i] >= threshold] or order[:1]
        causes = [cause_view(CAUSES[i], station, float(p_values[i])) | {"below_level": bool(p_values[i] < threshold)}
                  for i in listed]
        # The nearest-centroid baseline's list, same wrapper and same unfamiliar flag: scored beside it, never shown
        # as the likely causes.
        simple_p = _p_values(self.simple_conformal, self.simple.predict_proba(np.array([values], dtype=float)))[0]
        simple_order = sorted(range(len(CAUSES)), key=lambda i: -simple_p[i])
        simple_listed = [] if flag else [i for i in simple_order if simple_p[i] >= threshold] or simple_order[:1]
        return {"confidence_level": self.confidence_level, "measured": self.measured, "causes": causes,
                "baseline_causes": {"rule": NearestCentroid.RULE, "causes": [CAUSES[i] for i in simple_listed]},
                # Healthy references not fitted at the line speed seen, replaced by other speeds' (shown).
                "reference_fallbacks": [{"source": a, "signal": b, "line_speed": c, "used": FALLBACK}
                                        for a, b, c in sorted(fallbacks, key=str)],
                "missing_sensors": missing,
                "separating_sensors": self.separating(
                    [c["cause"] for c in causes], missing, station,
                    [CAUSES[i] for i in order if probabilities[0][i] >= PLAUSIBLE]),
                "unfamiliar": {"flag": flag, "p_value": round(float(outlier), 4), "alpha": self.check.alpha,
                               "distance": round(float(distance), 3),
                               "model": {"id": unfamiliar.MODEL_ID, "version": self.check.version},
                               # The simple baseline, scored beside the check; it never changes what is listed.
                               "baseline": {"rule": unfamiliar.Baseline.RULE, "top_probability": round(top, 4),
                                            "threshold": self.baseline.threshold(),
                                            "flag": bool(baseline_p < self.check.alpha)}},
                "features": {name: (None if math.isnan(v) else round(v, 4)) for name, v in zip(FEATURES, values)}}

    def separating(self, letters, missing, station, plausible=()):
        """The sensors not reported here that would tell a listed cause from another listed or `plausible` one (the
        classifier gives it at least PLAUSIBLE). Without the missing sensor, the list can settle on one of two causes
        the evidence cannot tell apart: the hint names what would."""
        table, found = self.card["separation"], []
        others = list(letters) + [c for c in plausible if c not in letters]
        pairs = [(a, b) for i, a in enumerate(letters) for b in others[i + 1:]]
        for sensor in missing:
            apart = [[a, b] for a, b in pairs if table.get(sensor, {}).get("-".join(sorted((a, b))), 0) >= SEPARATES]
            if apart:
                found.append({"sensor": sensor, "label": sensor_label(sensor, station), "separates": apart})
        return found


def sensor_label(sensor, station):
    """An optional sensor as named in the missing-sensor hint."""
    if sensor == "InletPressure":
        return f"Inlet pressure at {STATIONS[station]['name']}"
    if sensor == "HeaderPressure":
        return "Compressor header pressure on the air line"
    other = next(name for name in PNEUMATIC if name != station)
    return f"Stroke time on {STATIONS[other]['name']}"


def cause_view(letter, station, p_value):
    """A known cause as listed: component and failure, the place it acts, and whether it is shared."""
    cause, shared = KNOWN_CAUSES[letter], letter in SHARED
    place = "air-line" if shared else station
    spec = STATIONS[place]
    component = "Air line" if shared else spec["name"]
    return {"cause": letter, "failure": cause.failure, "station": place, "source": spec["source"],
            "name": f"{component} · {cause.failure}", "p_value": round(p_value, 4), "shared": shared,
            "stations": [STATIONS[n]["name"] for n in PNEUMATIC] if shared else [spec["name"]]}


# ---- Runtime: one inference per fault incident episode -----------------------------------------------------------

class Namer:
    """Names the likely causes of each new fault incident episode on a pneumatic station, once its evidence has
    settled (`settle` seconds after it opened), and stores them as a "likely_causes" inference."""

    def __init__(self, workflow, evidence_path, inference_path, model, settle=1.0):
        self.workflow, self.evidence_path, self.model, self.settle = workflow, evidence_path, model, settle
        self.inference_path = inference_path
        self.store = InferenceStore(inference_path)
        # Only the LikelyCausesModel interface: any model behind it can be named here.
        self.store.register_model(MODEL_ID, model.version, KIND, model.title, model.params())

    def close(self):
        self.store.close()

    def step(self, now=None):
        """Name every settled fault incident episode not named yet. Returns how many were named."""
        from .store import utc_now
        now = instant(now or utc_now())
        done, state = self.store.consumer(MODEL_ID)
        named = set(state.get("incidents", []))
        # Fault incident episodes only: a warning episode names no likely cause (spec #83) until a warning-time
        # model is measured and beats the nearest-match rule.
        pending = [i for i in reversed(self.workflow.view()["incidents"])
                   if i["kind"] == "fault" and i["source"] in SOURCES and i["id"] not in named
                   and (now - instant(i["recorded_at"])).total_seconds() >= self.settle]
        if not pending or not Path(self.evidence_path).exists():
            return 0
        with closing(connect_readonly(self.evidence_path)) as db:
            if not has_table(db, "observations"):
                return 0
            results = [(i, self._name(db, i)) for i in pending]
        with self.store.transaction():
            for incident, (payload, first, last, started) in results:
                if payload is not None:
                    inference = self.store.open(KIND, (MODEL_ID, self.model.version), incident["source"],
                                                incident["endpoint"], None, started, first, payload,
                                                incident_id=incident["id"])
                    self.store.update(inference, last, payload, ended_at=started)
                named.add(incident["id"])
            self.store.advance(MODEL_ID, max([done, *(r[1][2] or 0 for r in results)]),
                               {"incidents": sorted(named), "version": self.model.version})
        self._link_shared()
        return len(results)

    def _name(self, db, incident):
        reference = next((r for r in incident["references"] if r["kind"] == "observation"), None)
        if reference is None:
            return None, None, None, None
        row = db.execute("SELECT id, source_timestamp FROM observations WHERE id=?",
                         (reference["row_id"],)).fetchone()
        if row is None:
            return None, None, None, None
        history = history_from_evidence(db, incident["source"], row["id"])
        if not history:
            return None, None, None, None
        payload = self.model.name(history, incident["source"])
        span = db.execute(
            f"SELECT min(id), max(id) FROM observations WHERE source IN ({','.join('?' * (len(SOURCES) + 1))}) "
            "AND id <= ? AND id > ? - 5000", (*SOURCES, AIR_LINE, row["id"], row["id"])).fetchone()
        payload |= {"machine_time": row["source_timestamp"], "shared_with": []}
        return payload, span[0] or row["id"], row["id"], incident["recorded_at"]

    def _link_shared(self):
        """Episodes on both pneumatic stations at the same machine time that both list a shared cause name each
        other: one shared cause, not two."""
        named = [i for i in read_inferences(self.inference_path, kind=KIND, model_id=MODEL_ID, limit=100000)
                 if any(c["shared"] for c in i["payload"]["causes"])]
        for inference in named:
            others = sorted(o["incident_id"] for o in named
                            if o["source"] != inference["source"] and _same_time(o, inference))
            if others != inference["payload"].get("shared_with"):
                payload = inference["payload"] | {"shared_with": others}
                with self.store.transaction():
                    self.store.update(inference["id"], inference["evidence"]["last_observation_id"], payload,
                                      ended_at=inference["ended_at"])


def _same_time(a, b):
    one, two = instant(a["payload"].get("machine_time")), instant(b["payload"].get("machine_time"))
    return one is not None and two is not None and abs((one - two).total_seconds()) <= 60


class Worker(workers.Worker):
    """Runs a Namer on a server thread (`embodiq.workers.Worker`)."""

    def __init__(self, workflow, evidence_path, inference_path, model, interval=0.25):
        self.namer = Namer(workflow, evidence_path, inference_path, model)
        super().__init__("Likely causes", "embodiq-likely-causes", self.namer, interval)


# ---- Read API ----------------------------------------------------------------------------------------------------

def likely_causes_view(inference):
    """One likely-causes inference as shown. `unfamiliar` is the unfamiliar-pattern check (flag, label, text,
    p-value); `separating_sensors` the missing-sensor hint."""
    p = _stored(inference["payload"])
    level = p["confidence_level"]
    separating = [s | {"text": separating_text(s)} for s in p.get("separating_sensors", ())]
    return {"id": inference["id"], "incident_id": inference["incident_id"], "confidence_level": level,
            "label": f"Likely causes · confidence level {level:.0%} (setting)",
            "short_label": causes_short(p["causes"], bool(p.get("unfamiliar") and p["unfamiliar"]["flag"])),
            "measured": measured_view(level, p.get("measured")), "causes": p["causes"],
            "set_size": len(p["causes"]), "missing_sensors": p["missing_sensors"], "separating_sensors": separating,
            "unfamiliar": unfamiliar.view(p), "shared_with": p["shared_with"],
            "baseline_causes": p.get("baseline_causes"),
            "reference_fallbacks": [f | {"text": reference_text(f)} for f in p.get("reference_fallbacks", ())],
            "features": p["features"], "inference": inference["model"].get("title") or inference["model"]["id"],
            "model": inference["model"], "evidence": inference["evidence"], "recorded_at": inference["started_at"]}


# Payloads stored before #52 named the confidence level "coverage" and the measured share "covered"; read them
# under the current names (never shown or written under the old ones).
_OLD_NAMES = {"coverage": "confidence_level"}
_OLD_MEASURED = {"covered": "listed", "covered_ci": "listed_ci"}


def _stored(payload):
    payload = {_OLD_NAMES.get(key, key): value for key, value in payload.items()}
    if payload.get("measured"):
        payload["measured"] = {_OLD_MEASURED.get(k, k): v for k, v in payload["measured"].items()}
    return payload


def reference_text(fallback):
    """A healthy reference that came from other line speeds, as shown."""
    speed = "no line speed" if fallback["line_speed"] is None else f"{fallback['line_speed']:g} packs/min"
    return (f"No healthy {fallback['signal']} reference at {speed} for {fallback['source']}: the {fallback['used']} "
            "was used.")


def measured_view(level, measured):
    """The configured confidence level beside what it gave on held-out simulated incidents, labelled apart."""
    if not measured:
        return None
    ci = measured.get("listed_ci")
    band = f" (95% CI {ci[0]:.0f}–{ci[1]:.0f}%)" if ci else ""
    return measured | {"text": f"Measured {measured['listed']:g}% on {measured['incidents']} held-out generated "
                               f"incidents{band}: the share whose true known cause was listed at this setting. "
                               "Simulated incidents, not a real factory."}


def separating_text(sensor):
    """The missing-sensor hint as shown: which listed causes the sensor would tell apart."""
    pairs = ", ".join(f"{KNOWN_CAUSES[a].failure} from {KNOWN_CAUSES[b].failure}" for a, b in sensor["separates"])
    return f"{sensor['label']} is not reported here. It would tell {pairs}."


def for_incident(inference_path, incident_id):
    """The likely causes of one incident episode, as shown, or None if none were named (yet)."""
    found = [i for i in read_inferences(inference_path, kind=KIND, limit=100000) if i["incident_id"] == incident_id]
    return likely_causes_view(found[-1]) if found else None
