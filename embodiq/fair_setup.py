"""Fair model setup (#72, spec #62 K1-K4, K11): each learned model set up the way its own docs say it works best,
beside standard simple baselines, every method's threshold tuned to ONE false-positive rate on held-out healthy
time only, then compared on test runs. Part of the benchmark command: `evaluate-seeds --fair`.

Every setting below (`SETTINGS`) was committed before any fair-setup result was seen; nothing is tuned on test runs.

Splits (three ways, by time or by run, never random):
- fit: the healthy reports the baselines' normalisation and TSPulse's standardisation are fitted on;
- validation: held-out healthy time that only tunes thresholds (and picks TSPulse's head where it holds recorded
  faults). One continuous recording (UCI Hydraulic, MetroPT-3): the last `validation_share` of its training split by
  time, kept out of fitting. A dataset of separate sessions (SKAB): the held-out rows of the other experiments
  (leave one experiment out). The physics cell: its own healthy seeds, disjoint from the fit and test seeds;
- test: the held-out split (datasets) or the story and healthy test seeds (physics), scored once.

Methods, two families on the same evidence the dashboard's evaluators read:
- detection (deviation): healthy bands (|z| against median ± MAD per condition), EWMA chart, CUSUM, a random score;
  TSPulse with the vendor anomaly pipeline's scoring (learned). z uses the fit split's median and MAD per condition,
  the MAD never below the signal's resolution (the smallest step between its training values: a quantised channel
  gets a band, P18).
- forecast (early warning): last value and drift with bootstrapped residual paths, the straight line (Theil-Sen over
  the last 4 h) with bootstrapped residuals and without (the dashboard's), a random chance; Chronos (learned) at
  every available size and every context of the sweep, Chronos-2 with a covariate when its weights are here. A path
  method's chance is the share of its paths that reach the limit at any step within the horizon; Chronos's is the
  largest per-step chance read off its quantiles (a lower bound of the path chance, K1).
A deviation opens at the `persist`-th score in a row at or above its threshold and closes after `persist`
below; a warning opens at 2 checks in a row (owner Q7) and closes after 2 below, or when the series starts again.

Thresholds: the smallest threshold whose deviations or warnings opened in validation healthy time stay within
`target_false_positives_per_healthy_hour` × its healthy hours (rounded down). Scoring of the test runs: the scorecard's
own `recorded_fault_section` (datasets) and `multi_seed.physics_method` (physics). Calibration of every method with
quantiles (PIT histogram and 10-90 % coverage per horizon step) on the test runs. CPU cost per method on this machine.

Numbers are real analogues (datasets) or simulated (physics cell); never evidence about a real factory.
"""

from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import tempfile
import time

import numpy as np

from .early_warning import HORIZON_HOURS, LEVELS, MIN_POINTS, MISSES, STEP_HOURS, TREND_HOURS, exceedance, \
    trend_hours

SETTINGS = {
    "committed": "2026-11-24, in the commit that added this module, before any fair-setup result was seen",
    "changes": ["2026-11-24, after the first UCI Hydraulic and MetroPT-3 runs, found by checks (not chosen on their "
                "numbers), every run repeated: TSPulse loaded with mask_type 'user' (the checkpoint's own masking "
                "hid a random 70 % of each window in eval); SKAB's 8 channels scored one by one (the scorer crashed "
                "on them); a deviation or early warning held open on healthy time counts again every renew_hours when "
                "tuning (an always-on warning had passed as a single false opening)."],
    # Research note "Early-warning gate and model fairness", recommendation 4: an example budget of at most one
    # false warning per 40 healthy hours. One rate for every method, family, track and dataset (the owner may change
    # it; no standard sets a rate for maintenance warnings).
    "target_false_positives_per_healthy_hour": 1 / 40,
    "validation_share": 0.2,
    "physics": {"fit_seeds": list(range(1, 13)), "validation_seeds": [401, 402, 403, 404, 405],
                "test_story_seeds": [101, 102, 103, 104, 105], "test_healthy_seeds": [201, 202, 203, 204, 205]},
    "detection": {"persist": 3, "ewma_lambda": 0.2, "cusum_k": 0.5,
                  "why": "persist: the dashboard's; EWMA λ = 0.2 and CUSUM k = 0.5 σ: the NIST e-Handbook's examples"},
    "forecast": {"open_after": 2, "close_after": MISSES, "horizon_hours": HORIZON_HOURS, "step_hours": STEP_HOURS,
                 "min_points": MIN_POINTS, "chronos_min_points": 16, "contexts": [16, 40, 120, 512, 2048],
                 "baseline_context": 512, "trend_hours": TREND_HOURS, "paths": 200,
                 "why": "contexts: one 16-step input patch (3.2 h), 8 h, 24 h, the dashboard's 512 and Bolt's 2048 "
                        "limit (2 h = 10 steps is under one patch, so the sweep starts at 16); baselines use the "
                        "dashboard's 512-step context and its 4 h trend window"},
    "tspulse": {"context": 512, "aggregation_length": 64, "smoothing_length": 8, "heads": ["time", "fft", "forecast"],
                "ensemble": "max of the heads, each scaled 0-1 by its min and max on validation healthy time",
                "normalisation": "standard score per channel, mean and sd of the fit split (the vendor pipeline's "
                                 "StandardScaler, fitted on training data only)",
                "head_choice": "the head with the most validation hits at the matched rate when the validation split "
                               "holds scored recorded faults (the paper's triangulation); else the ensemble",
                "causal": "every score is assigned to its window's newest point and smoothed over the scores before "
                          "it (the vendor centres and smooths both ways, which reads future points)",
                "revision": "main (hybrid all-head, the model card's pick for AD)",
                "mask_type": "user",
                "mask_why": "the vendor notebooks load TSPulse with mask_type 'user'; the checkpoint's own var_hybrid "
                            "masking hides a random 70 % of each window even in eval"},
    "covariates": {"physics": ["InletPressure"], "metropt-3": ["COMP"]},
    # A deviation or warning held open on healthy time counts again every 8 h (the warning horizon) when thresholds are tuned.
    "renew_hours": HORIZON_HOURS,
    "random_seed": 72,
}

DETECTION_BASELINES = ("bands", "ewma", "cusum", "random-score")
# Rules beside the baselines on one track only, not demanded of every learned row: the station leak-down test's
# reading against a level (P37, #73; the physics cell publishes the test, the datasets do not).
RULES = ("leak-down-test",)
FORECAST_BASELINES = ("last-value", "drift", "straight-line-bootstrap", "straight-line-trend", "random-chance")
TITLES = {"bands": "Healthy bands · |z| against median ± MAD per condition",
          "ewma": "EWMA chart · λ 0.2, in units of its own spread",
          "cusum": "CUSUM · two-sided, k 0.5 σ",
          "random-score": "Random score (uniform)",
          "tspulse": "TSPulse r1 · vendor AD pipeline scoring, 512-point context",
          "last-value": "Last value · bootstrapped one-step changes (random walk paths)",
          "drift": "Drift · first-to-last line with bootstrapped residuals",
          "straight-line-bootstrap": "Straight line · Theil-Sen over the last 4 h with bootstrapped residuals",
          "straight-line-trend": "Straight line · Theil-Sen over the last 4 h, hours to the limit (dashboard's)",
          "random-chance": "Random chance (uniform)",
          "leak-down-test": "Leak-down test rule · a station's latest test reading (bar/min) against a level"}
STEPS = round(HORIZON_HOURS / STEP_HOURS)


class NotTuned(ValueError):
    """A method has no scores in validation healthy time, so no threshold can be tuned for it."""


def _seed(*parts):
    return int(hashlib.sha256(json.dumps([SETTINGS["random_seed"], *parts]).encode()).hexdigest()[:8], 16)


def _number(value):
    return type(value) in (int, float) and not (isinstance(value, float) and math.isnan(value))


def _iso(text):
    return datetime.fromisoformat(text)


# ---- Splits: the fit and validation parts of a training split, and a test part that starts warm ----------------

class _View:
    """A view of one adapter run (`datasets.Adapter`) that changes its split: every other member of the data contract
    is the run's own. Only contract members are taken from the run (review T11), so a typo fails loudly."""

    CONTRACT = frozenset(("name", "title", "licence", "citation", "channels", "assumed", "scored", "system",
                          "condition", "gate", "methods", "bands_title", "gap_seconds", "period_seconds",
                          "early_hours", "run_label", "slug", "method_channels", "series", "rules", "measured_rate"))

    def __getattr__(self, name):
        if name in _View.CONTRACT:
            return getattr(self.base, name)
        raise AttributeError(f"{type(self).__name__} has no {name!r} (not a data contract member)")


class Tail(_View):
    """One adapter run's training split cut by time: "train" is its first (1 - share) (the fit), "held-out" its last
    `share` (the validation). With a cycle-second condition the cut moves to the next cycle start."""

    def __init__(self, base, share):
        self.base, self.share = base, share
        first, end = (_iso(t) for t in base.split()["train"])
        cut = first + (end - first) * (1 - share)
        if base.condition == "cycle_second":
            cut = next((s.time for s in base.samples("train", ["CycleCount"])
                        if s.time >= cut and "CycleCount" in s.values), end)
        self.first, self.cut, self.end = first, cut, end

    def split(self, train_share=None):
        label = self.base.split()["train_label"]
        return {"rule": f"the training split ({label}) by time: its first {1 - self.share:.0%} fit, its last "
                        f"{self.share:.0%} is held out for validation (thresholds only)",
                "train_label": f"{label}, first {1 - self.share:.0%} (fit)",
                "held_out_label": f"{label}, last {self.share:.0%} (validation)",
                "train": [self.first.isoformat(), self.cut.isoformat()],
                "held-out": [self.cut.isoformat(), self.end.isoformat()]}

    def _range(self, part):
        return (self.first, self.cut) if part == "train" else (self.cut, self.end)

    def samples(self, part, channels):
        begin, finish = self._range(part)
        for sample in self.base.samples("train", channels):
            if begin <= sample.time < finish:
                yield sample
            elif sample.time >= finish:
                break

    def recorded_faults(self, part):
        begin, finish = self._range(part)
        out = []
        for fault in self.base.recorded_faults("train"):
            began = _iso(fault["began_at"])
            ended = _iso(fault.get("stop_at") or fault["repaired_at"]) if fault.get("stop_at") or \
                fault["repaired_at"] else self.end
            if began >= finish or ended <= begin:
                continue
            clipped = list(fault["params"].get("clipped", ()))
            clipped += [edge for edge, cut in (("split start", began < begin), ("split end", ended > finish)) if cut]
            out.append(dict(fault, params=dict(fault["params"], clipped=clipped)))
        return out


class Warm(_View):
    """An adapter run's held-out split with the last `rows` training samples replayed before it, so a model that needs
    history (TSPulse's 512 points) has it from the first held-out report. Past data only; scores and healthy time
    count from `score_from`, the held-out split's start."""

    def __init__(self, base, rows, channels):
        self.base, self.rows = base, rows
        self.score_from = _iso(base.split()["held-out"][0])
        self.warm = list(deque(base.samples("train", channels), maxlen=rows)) if rows else []

    def split(self, train_share=None):
        split = dict(self.base.split())
        if self.warm:
            split["held-out"] = [self.warm[0].time.isoformat(), split["held-out"][1]]
        return split

    def samples(self, part, channels):
        if part == "held-out":
            for sample in self.warm:
                yield type(sample)(sample.time, {k: v for k, v in sample.values.items() if k in channels})
        yield from self.base.samples(part, channels)

    def recorded_faults(self, part):
        return self.base.recorded_faults(part)


# ---- Fit: per-condition median and spread, per-channel standard scores ------------------------------------------

class Scales:
    """Fitted on healthy (source, signal, condition value, value) rows of the fit split."""

    def __init__(self, rows):
        from statistics import median
        from .baseline import MAD_SCALE
        groups, per = defaultdict(list), defaultdict(list)
        for source, signal, condition, value in rows:
            if _number(value):
                groups[(source, signal, condition)].append(value)
                per[(source, signal)].append(value)
        self.resolution = {}
        for key, values in per.items():
            steps = np.diff(np.unique(values))
            self.resolution[key] = float(steps.min()) if len(steps) else None
        self.bands, self.floored, self.unscaled = {}, [], []
        for (source, signal, condition), values in groups.items():
            middle = median(values)
            mad = median(abs(v - middle) for v in values) * MAD_SCALE
            floor = self.resolution[(source, signal)] or 0.0
            scale = max(mad, floor)
            if scale <= 0:
                self.unscaled.append([source, signal, condition])
                continue
            if floor > mad:
                self.floored.append([source, signal, condition])
            self.bands[(source, signal, condition)] = (middle, scale)
        self.standard = {}
        for (source, signal), values in per.items():
            sd = float(np.std(values))
            scale = max(sd, self.resolution[(source, signal)] or 0.0)
            if scale > 0:
                self.standard[(source, signal)] = (float(np.mean(values)), scale)

    def z(self, source, signal, condition, value):
        band = self.bands.get((source, signal, condition))
        return None if band is None or not _number(value) else (value - band[0]) / band[1]

    def describe(self):
        return {"groups": len(self.bands), "floored_at_resolution": len(self.floored),
                "floored_examples": self.floored[:5], "without_spread": self.unscaled[:10],
                "rule": "median ± MAD·1.4826 per condition, the MAD never below the signal's resolution (smallest "
                        "step between its fit values)"}


# ---- Reading the evidence the way the dashboard's evaluators do ------------------------------------------------

def read_samples(evidence, channels, condition_model):
    """source -> samples (one per source timestamp, judged by the baseline's `Condition`: gate and operating
    condition): (first receive time, last receive time, condition value, {signal: last value})."""
    from .baseline import Condition
    from .store import connect_readonly
    condition = Condition(condition_model)
    out, state = defaultdict(list), {}

    def complete(source, machine):
        pending = machine.pop("pending", None)
        if pending is None or not condition.judged(machine):
            return
        value = condition.value(machine, pending["key"])
        out[source].append((pending["first"], pending["last"], value, dict(machine["last"])))

    with closing(connect_readonly(evidence)) as db:
        for row in db.execute("SELECT source, signal, value_json, status_code, source_timestamp, received_at FROM "
                              "observations ORDER BY id"):
            source = row["source"]
            if source not in channels:
                continue
            machine = state.setdefault(source, {"last": {}})
            key = row["source_timestamp"] or row["received_at"]
            if machine.get("pending") and machine["pending"]["key"] != key:
                complete(source, machine)
            machine.setdefault("pending", {"key": key, "first": row["received_at"]})
            machine["pending"]["last"] = row["received_at"]
            usable = row["status_code"] is not None and row["status_code"] >> 30 == 0
            value = json.loads(row["value_json"]) if usable else None
            if not condition.note(machine, row["signal"], value, row["source_timestamp"]):
                if row["signal"] in channels[source]:
                    machine["last"][row["signal"]] = value
    for source, machine in state.items():
        complete(source, machine)
    return out


def read_series(evidence, inference_path, series, covariates=()):
    """source -> segments of the early warning's own grid series (the Watcher's, via its trace): each segment has
    times (machine h), values, observation ids and, per assessment moment, (points so far, receive time); with
    `covariates`, each point's latest covariate values (as of its last observation)."""
    from .early_warning import Watcher
    from .store import connect_readonly
    segments = defaultdict(list)

    def trace(source, points, pending):
        mine = segments[source]
        if points is None:
            if mine and mine[-1]["t"]:
                mine.append({"t": [], "v": [], "obs": [], "assess": []})
            return
        if not mine:
            mine.append({"t": [], "v": [], "obs": [], "assess": []})
        seg = mine[-1]
        if not seg["t"]:
            seg["t"], seg["v"], seg["obs"] = [p[0] for p in points], [p[1] for p in points], [p[2] for p in points]
        elif points[-1][0] == seg["t"][-1]:
            seg["v"][-1], seg["obs"][-1] = points[-1][1], points[-1][2]
        else:
            seg["t"].append(points[-1][0])
            seg["v"].append(points[-1][1])
            seg["obs"].append(points[-1][2])
        seg["assess"].append((len(seg["t"]), pending["first"][1], points[-1][1]))

    watcher = Watcher(evidence, inference_path, None, series=series, trace=trace)
    try:
        while watcher.step(limit=20000):
            pass
    finally:
        watcher.close()
    if covariates:
        with closing(connect_readonly(evidence)) as db:
            found = defaultdict(list)
            for row in db.execute("SELECT id, source, signal, value_json FROM observations WHERE signal IN (%s) "
                                  "ORDER BY id" % ",".join("?" * len(covariates)), tuple(covariates)):
                value = json.loads(row["value_json"])
                found[(row["source"], row["signal"])].append((row["id"], float(value) if value is not None else 0.0))
        for source, segs in segments.items():
            for seg in segs:
                seg["cov"] = {}
                for name in covariates:
                    ids = [i for i, _ in found.get((source, name), [])]
                    values = [v for _, v in found.get((source, name), [])]
                    seg["cov"][name] = [values[k - 1] if k else (values[0] if values else 0.0)
                                        for k in np.searchsorted(ids, seg["obs"], side="right")]
    return {source: [s for s in segs if s["t"]] for source, segs in segments.items()}


# ---- Score traces ---------------------------------------------------------------------------------------------

class Cost:
    def __init__(self):
        self.cpu, self.wall, self.scores = defaultdict(float), defaultdict(float), defaultdict(int)

    def timed(self, method, call, count):
        cpu, wall = time.process_time(), time.perf_counter()
        result = call()
        self.cpu[method] += time.process_time() - cpu
        self.wall[method] += time.perf_counter() - wall
        self.scores[method] += count
        return result

    def report(self):
        return {m: {"cpu_seconds": round(self.cpu[m], 2), "wall_seconds": round(self.wall[m], 2),
                    "scores": self.scores[m],
                    "cpu_ms_per_score": round(1000 * self.cpu[m] / self.scores[m], 3) if self.scores[m] else None}
                for m in sorted(self.cpu)}


def machine():
    """What the CPU costs were measured on (measured, this machine)."""
    load = os.getloadavg() if hasattr(os, "getloadavg") else None
    return {"platform": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
            "cpus": os.cpu_count(), "load_average_at_start": [round(x, 2) for x in load] if load else None}


def _track(source):
    return {"source": source, "first": [], "shown": [], "score": [], "segment": [], "subject": []}


def _finish(track, score_from=None):
    """Arrays of a track, keeping only scores shown at or after `score_from` (the warm-up's are dropped)."""
    keep = [k for k, shown in enumerate(track["shown"]) if score_from is None or _iso(shown) >= score_from]
    return {"source": track["source"], "first": [track["first"][k] for k in keep],
            "shown": [track["shown"][k] for k in keep], "when": [_iso(track["shown"][k]) for k in keep],
            "score": np.array([track["score"][k] for k in keep], dtype=float),
            "segment": np.array([track["segment"][k] for k in keep], dtype=int),
            "subject": [track["subject"][k] for k in keep]}


def detection_traces(samples, scales, channels, run, cost, scorer=None, score_from=None):
    """method -> source -> track, for the detection family on one replayed run's samples."""
    spec = SETTINGS["detection"]
    lam, k = spec["ewma_lambda"], spec["cusum_k"]
    ewma_sd = math.sqrt(lam / (2 - lam))
    traces = {m: {} for m in DETECTION_BASELINES}
    heads = {}
    for source, rows in samples.items():
        signals = channels[source]
        rng = np.random.default_rng(_seed(run, source))
        tracks = {m: _track(source) for m in DETECTION_BASELINES}

        def compute():
            ewma, hi, lo = dict.fromkeys(signals, 0.0), dict.fromkeys(signals, 0.0), dict.fromkeys(signals, 0.0)
            for first, last, condition, values in rows:
                z = {s: scales.z(source, s, condition, values.get(s)) for s in signals}
                z = {s: v for s, v in z.items() if v is not None}
                if not z:
                    continue
                per = {"bands": {s: abs(v) for s, v in z.items()}, "ewma": {}, "cusum": {}}
                for s, v in z.items():
                    ewma[s] = lam * v + (1 - lam) * ewma[s]
                    hi[s], lo[s] = max(0.0, hi[s] + v - k), max(0.0, lo[s] - v - k)
                    per["ewma"][s], per["cusum"][s] = abs(ewma[s]) / ewma_sd, max(hi[s], lo[s])
                for method, scores in per.items():
                    top = max(scores, key=scores.get)
                    _add(tracks[method], first, last, scores[top], 0, top)
                _add(tracks["random-score"], first, last, float(rng.random()), 0, next(iter(z)))
        cost.timed("detection baselines", compute, 4 * len(rows))
        for method in DETECTION_BASELINES:
            traces[method][source] = _finish(tracks[method], score_from)
        if scorer is not None:
            heads[source] = tspulse_heads(source, rows, scales, signals, scorer, cost, score_from)
    return traces, heads


def _add(track, first, shown, score, segment, subject):
    track["first"].append(first)
    track["shown"].append(shown)
    track["score"].append(score)
    track["segment"].append(segment)
    track["subject"].append(subject)


def tspulse_heads(source, rows, scales, signals, scorer, cost, score_from=None):
    """TSPulse's raw per-head scores on one source (the vendor pipeline's scoring at the `ad_scores` seam): each
    sample with `context` standardised samples before it is one window; the time and fft heads smoothed over the last
    `smoothing_length` scores (causal). Returns a track per head ({"time", "fft", "forecast"})."""
    spec = SETTINGS["tspulse"]
    context, smooth = spec["context"], spec["smoothing_length"]
    standard = [scales.standard.get((source, s)) for s in signals]
    used = [i for i, sc in enumerate(standard) if sc is not None]
    history, rows_kept, last = [], [], {}
    for first, shown, _, values in rows:
        for i in used:
            value = values.get(signals[i])
            if _number(value):
                last[i] = (value - standard[i][0]) / standard[i][1]
        if len(last) == len(used) and used:
            history.append([last[i] for i in used])
            rows_kept.append((first, shown))
    tracks = {head: _track(source) for head in spec["heads"]}
    if len(history) <= context:
        return {}  # no window of 512 points of history and the newest: TSPulse cannot score this source
    array = np.asarray(history, dtype=np.float32)
    raw = {head: [] for head in spec["heads"]}
    chunk, first = 2048, context
    if score_from is not None:  # the warm-up only gives history; its own samples are not scored
        first = max(context, next((k for k, (_, shown) in enumerate(rows_kept) if _iso(shown) >= score_from),
                                  len(array)))
    for start in range(first, len(array), chunk):
        stop = min(start + chunk, len(array))
        windows = [array[i - context:i + 1].tolist() for i in range(start, stop)]
        scores = cost.timed("tspulse", lambda: scorer.ad_scores(windows, spec["aggregation_length"]), len(windows))
        for score in scores:
            for head in raw:
                raw[head].append(score[head])
    subject = "+".join(signals[i] for i in used)
    for head, values in raw.items():
        values = np.asarray(values, dtype=float)
        if head != "forecast" and smooth > 1:
            cumulative = np.concatenate([[0.0], np.cumsum(values)])
            idx = np.arange(len(values))
            values = (cumulative[idx + 1] - cumulative[np.maximum(0, idx + 1 - smooth)]) / np.minimum(idx + 1, smooth)
        for (begin, shown), value in zip(rows_kept[first:], values):
            _add(tracks[head], begin, shown, float(value), 0, subject)
    return {head: _finish(track, score_from) for head, track in tracks.items()}


def combine_heads(heads, validation_heads, healthy):
    """Each head scaled 0-1 by its min and max over validation healthy scores, and their max (the ensemble).
    `heads`/`validation_heads`: lists of {head: track}; `healthy(track)` the validation healthy mask."""
    scale = {}
    for head in SETTINGS["tspulse"]["heads"]:
        values = np.concatenate([t[head]["score"][healthy(t[head])] for t in validation_heads
                                 if len(t[head]["score"])] or [np.array([])])
        if len(values):
            low, high = float(values.min()), float(values.max())
            scale[head] = (low, high - low if high > low else 1.0)
    out = []
    for tracks in heads:
        variants = {}
        for head, track in tracks.items():
            if head in scale:
                variants[head] = dict(track, score=(track["score"] - scale[head][0]) / scale[head][1])
        if variants:
            first = next(iter(variants.values()))
            variants["ensemble"] = dict(first, score=np.max([v["score"] for v in variants.values()], axis=0))
        out.append(variants)
    return out, {head: list(map(lambda x: round(x, 6), v)) for head, v in scale.items()}


def forecast_traces(segments, limit, below, run, forecasters, cost, calibration, contexts, score_from=None):
    """method -> source -> track, for the forecast family on one run's grid series; `calibration` collects each
    quantile method's PIT and 10-90 % coverage per horizon step (only from realised steps in the same segment)."""
    spec = SETTINGS["forecast"]
    sign = -1.0 if below else 1.0
    limit = sign * limit
    paths_n, base_ctx = spec["paths"], spec["baseline_context"]
    names = list(FORECAST_BASELINES) + [f"{_learned_id(f)}-ctx{c}" for f in forecasters for c in contexts]
    traces = {m: {} for m in names}
    k_steps = np.arange(1, STEPS + 1)
    for source, segs in segments.items():
        tracks = {m: _track(source) for m in names}
        rng = np.random.default_rng(_seed(run, source))
        for number, seg in enumerate(segs):
            values = sign * np.asarray(seg["v"], dtype=float)
            times = np.asarray(seg["t"], dtype=float)
            for n, received, last in seg["assess"]:
                v = values[:n].copy()
                v[-1] = sign * last  # the value as of this assessment (a step can still change within it)
                t = times[:n]
                realised = values[n:n + STEPS]

                def baselines():
                    out = {}
                    if n < MIN_POINTS:
                        return {m: (-math.inf, None) for m in FORECAST_BASELINES}
                    ctx = v[-base_ctx:]
                    d = np.diff(ctx)
                    walk = ctx[-1] + np.cumsum(rng.choice(d, (paths_n, STEPS)), axis=1)
                    out["last-value"] = _paths(walk, limit)
                    slope = (ctx[-1] - ctx[0]) / (len(ctx) - 1)
                    drift = ctx[-1] + slope * k_steps + np.cumsum(rng.choice(d - slope, (paths_n, STEPS)), axis=1)
                    out["drift"] = _paths(drift, limit)
                    recent = t >= t[-1] - TREND_HOURS - 1e-9
                    if recent.sum() >= MIN_POINTS:
                        rt, rv = t[recent], v[recent]
                        i, j = np.triu_indices(len(rt), 1)
                        ok = rt[j] > rt[i]
                        b = float(np.median((rv[j] - rv[i])[ok] / (rt[j] - rt[i])[ok]))
                        a = float(np.median(rv - b * rt))
                        line = a + b * (t[-1] + STEP_HOURS * k_steps)
                        out["straight-line-bootstrap"] = _paths(line + rng.choice(rv - (a + b * rt), (paths_n, STEPS)),
                                                                limit)
                    else:
                        out["straight-line-bootstrap"] = (-math.inf, None)
                    hours = trend_hours(list(zip((t - t[0]).tolist(), v.tolist())), limit)
                    out["straight-line-trend"] = (-math.inf if hours is None else -hours, None)
                    out["random-chance"] = (float(rng.random()), None)
                    return out

                results = cost.timed("forecast baselines", baselines, len(FORECAST_BASELINES))
                for method, (score, deciles) in results.items():
                    _add(tracks[method], received, received, score, number, seg_signal(seg))
                    if deciles is not None:
                        calibration.add(method, deciles, realised)
        for forecaster in forecasters:
            for context in contexts:
                method = f"{_learned_id(forecaster)}-ctx{context}"
                chronos_scores(forecaster, context, segs, sign, limit, tracks[method], calibration, method, cost)
        for method in names:
            traces[method][source] = _finish(tracks[method], score_from)
    return traces


def seg_signal(seg):
    return seg.get("signal", "series")


def _learned_id(forecaster):
    return "chronos-" + str(getattr(forecaster, "size", forecaster.id)).replace("/", "-")


def _paths(paths, limit):
    """(chance any step reaches the limit, deciles per step) of bootstrapped paths."""
    chance = float(np.mean((paths >= limit).any(axis=1)))
    return chance, np.quantile(paths, LEVELS, axis=0).T


def chronos_scores(forecaster, context, segs, sign, limit, track, calibration, method, cost):
    """One forecaster at one context length over every assessment with at least one input patch of history: its
    chance (the largest per-step chance read off its quantiles, a lower bound of the path chance) and calibration."""
    spec = SETTINGS["forecast"]
    jobs = []
    for number, seg in enumerate(segs):
        values = sign * np.asarray(seg["v"], dtype=float)
        for n, received, last in seg["assess"]:
            if n < spec["chronos_min_points"]:
                _add(track, received, received, -math.inf, number, seg_signal(seg))
                continue
            v = values[:n].copy()
            v[-1] = sign * last
            begin = max(0, n - context)
            covariates = {name: list(seg["cov"][name][begin:n]) for name in seg.get("cov", {})} \
                if getattr(forecaster, "covariates", False) else None
            jobs.append((len(track["score"]), v[begin:].tolist(), covariates, values[n:n + STEPS]))
            _add(track, received, received, None, number, seg_signal(seg))
    batch = 256
    for i in range(0, len(jobs), batch):
        part = jobs[i:i + batch]
        contexts = [job[1] for job in part]

        def call():
            if getattr(forecaster, "covariates", False):
                return forecaster.forecast_batch(contexts, STEPS, [job[2] for job in part])
            if hasattr(forecaster, "forecast_batch"):
                return forecaster.forecast_batch(contexts, STEPS)
            return [forecaster.forecast(c, STEPS) for c in contexts]
        forecasts = cost.timed(method, call, len(part))
        for (index, _, _, realised), forecast in zip(part, forecasts):
            deciles = np.asarray(forecast, dtype=float)
            track["score"][index] = max(exceedance(list(row), limit) for row in deciles)
            calibration.add(method, deciles, realised)


class Calibration:
    """PIT histogram (10 bins: how many of the 9 deciles lie below the realised value) and 10-90 % coverage per
    horizon step, over every assessment whose step was realised in the same segment."""

    def __init__(self):
        self.n, self.covered, self.pit = {}, {}, {}

    def add(self, method, deciles, realised):
        if method not in self.n:
            self.n[method], self.covered[method] = np.zeros(STEPS, int), np.zeros(STEPS, int)
            self.pit[method] = np.zeros((STEPS, 10), int)
        k = len(realised)
        if not k:
            return
        d = np.asarray(deciles, dtype=float)[:k]
        y = np.asarray(realised, dtype=float)
        self.n[method][:k] += 1
        self.covered[method][:k] += (d[:, 0] <= y) & (y <= d[:, -1])
        bins = (d < y[:, None]).sum(axis=1)
        self.pit[method][np.arange(k), bins] += 1

    def report(self):
        out = {}
        for method, n in self.n.items():
            coverage = [round(c / m, 4) if m else None for c, m in zip(self.covered[method], n)]
            out[method] = {"label": "measured on the test runs; outcomes overlap (one assessment per step, 8 h "
                                    "ahead), so they are not independent",
                           "nominal_share_inside_10_90": 0.8, "horizon_steps": STEPS, "step_hours": STEP_HOURS,
                           "n_per_step": n.tolist(), "share_inside_10_90_per_step": coverage,
                           "pit_per_step": self.pit[method].tolist(),
                           "pit_all_steps": self.pit[method].sum(axis=0).tolist(),
                           "mean_share_inside_10_90": round(float(np.mean([c for c in coverage if c is not None])), 4)
                           if any(c is not None for c in coverage) else None}
        return out


# ---- Deviations and warnings, threshold tuning and scoring -------------------------------------------------------------------

def episodes(track, theta, open_after, close_after):
    """(first, last) score indices of every deviation or warning: it opens at `open_after` scores in a row at or above theta and
    closes after `close_after` in a row below, or at a new segment."""
    out = []
    scores, segments = track["score"], track["segment"]
    if not len(scores):
        return out
    edges = np.flatnonzero(np.diff(segments)) + 1
    for begin, end in zip(np.r_[0, edges], np.r_[edges, len(scores)]):
        s = np.where(np.isfinite(scores[begin:end]), scores[begin:end], -np.inf)
        high = _trailing(s, open_after, np.min, -np.inf) >= theta
        low = _trailing(s, close_after, np.max, np.inf) < theta
        state = np.where(high, 1, np.where(low, 0, -1))
        filled = np.r_[0, state]
        idx = np.where(filled != -1, np.arange(len(filled)), 0)
        filled = filled[np.maximum.accumulate(idx)][1:]
        starts = np.flatnonzero((filled == 1) & (np.r_[0, filled[:-1]] == 0))
        stops = np.flatnonzero((filled == 1) & (np.r_[filled[1:], 0] == 0))
        out += [(begin + a, begin + b) for a, b in zip(starts, stops)]
    return out


def openings(track, theta, open_after, close_after):
    """Indices where a deviation or warning opens (see `episodes`)."""
    return [first for first, _ in episodes(track, theta, open_after, close_after)]


def _counted(track, theta, open_after, close_after):
    """False positives on a healthy-only track: one per opening, and one more for every `renew_hours` it stays open (a
    warning held for 24 h has told the team three times; a threshold that keeps one warning open all day is not one
    false positive)."""
    renew = SETTINGS["renew_hours"] * 3600
    total = 0
    for first, last in episodes(track, theta, open_after, close_after):
        total += 1 + int((track["seconds"][last] - track["seconds"][first]) // renew)
    return total


def healthy_only(tracks, healthy):
    """Each track's healthy scores, every unbroken healthy stretch its own segment."""
    out = []
    for track in tracks:
        mask = healthy(track)
        if not mask.any():
            continue
        changes = np.cumsum(np.r_[0, np.diff(mask.astype(int)) != 0] | np.r_[0, np.diff(track["segment"]) != 0])
        seconds = np.array([w.timestamp() for w in track["when"]], dtype=float)
        out.append({"score": track["score"][mask], "segment": changes[mask], "seconds": seconds[mask]})
    return out


def _trailing(s, k, reduce, pad):
    if k <= 1:
        return s
    if len(s) < k:
        return np.full(len(s), pad)
    return np.r_[np.full(k - 1, pad), reduce(np.lib.stride_tricks.sliding_window_view(s, k), axis=1)]


def tune(tracks, healthy, healthy_hours, open_after, close_after):
    """The smallest threshold whose deviations or warnings on validation healthy time stay within the budget. `tracks`: validation
    tracks; `healthy(track)`: bool mask per score. Only healthy scores are used: each unbroken healthy stretch is its
    own series (a deviation or warning a fault opened cannot be carried into healthy time and hide later ones). Raises NotTuned when
    no healthy score exists."""
    rate = SETTINGS["target_false_positives_per_healthy_hour"]
    budget = math.floor(rate * healthy_hours + 1e-9)
    stretches = healthy_only(tracks, healthy)
    candidates = np.unique(np.concatenate(
        [_trailing(np.where(np.isfinite(t["score"]), t["score"], -np.inf), open_after, np.min, -np.inf)
         for t in stretches] or [np.array([])]))
    candidates = candidates[np.isfinite(candidates)]
    if not len(candidates):
        raise NotTuned("no score in validation healthy time")

    def count(theta):
        return sum(_counted(t, theta, open_after, close_after) for t in stretches)

    options = np.r_[candidates, np.nextafter(candidates[-1], np.inf)]
    low, high = 0, len(options) - 1
    while low < high:
        middle = (low + high) // 2
        if count(options[middle]) <= budget:
            high = middle
        else:
            low = middle + 1
    while count(options[low]) > budget and low < len(options) - 1:
        low += 1
    theta = float(options[low])
    found = count(theta)
    return {"value": theta, "budget": budget, "validation_false_positives": found,
            "validation_healthy_hours": round(healthy_hours, 4),
            "validation_rate": round(found / healthy_hours, 4) if healthy_hours else None,
            "target_rate": rate, "above_every_validation_score": low == len(options) - 1}


def raised(tracks, theta, method, open_after, close_after):
    """Deviation or warning dicts (the inference shape the scorecard reads) opened on the tracks at `theta`."""
    out = []
    for track in tracks:
        for i in openings(track, theta, open_after, close_after):
            begin = max(0, i - open_after + 1)
            out.append({"id": f"{method}:{track['source']}:{i}", "source": track["source"],
                        "subject": track["subject"][i], "started_at": track["first"][begin],
                        "payload": {"declared_at": track["shown"][i]}, "model": {"id": method}})
    return out


def healthy_mask(truth, kind, score_from=None):
    """A function: track -> bool per score, True when shown outside every recorded fault of `kind` (began to repaired,
    stop or the run's end) and at or after `score_from`."""
    start = _iso(truth["machine_start"])
    end = start + timedelta(seconds=truth["run_seconds"])
    spans = [(_iso(f["began_at"]), _iso(f["repaired_at"]) if f["repaired_at"] else _iso(f["stop_at"])
              if f.get("stop_at") else end) for f in truth["recorded_faults"] if kind is None or f["kind"] == kind]

    def mask(track):
        return np.array([(score_from is None or w >= score_from) and not any(a <= w < b for a, b in spans)
                         for w in track["when"]], dtype=bool)
    return mask


# ---- Rows ---------------------------------------------------------------------------------------------------

def _spread(values):
    from .multi_seed import spread
    return spread(values)


def family_of(method):
    return "detection" if method in DETECTION_BASELINES + RULES or method.startswith("tspulse") else "forecast"


def role_of(method):
    return "baseline" if method in DETECTION_BASELINES + FORECAST_BASELINES + RULES else "learned"


def require_all_baselines(rows):
    """Raise MissingBaseline unless every learned row has every simple baseline of its family on the same runs."""
    from .multi_seed import MissingBaseline
    for row in rows:
        if row["role"] != "learned":
            continue
        needed = DETECTION_BASELINES if row["family"] == "detection" else FORECAST_BASELINES
        present = {r["method"] for r in rows if r["runs"] == row["runs"] and r["role"] == "baseline"}
        missing = [b for b in needed if b not in present]
        if missing:
            raise MissingBaseline(f"{row['method']} has no {', '.join(missing)} row on the same runs ({row['runs']}); "
                                  "every learned model is reported beside every simple baseline of its family")


def fair_wins(rows):
    """Plain statements of where a simple baseline beats a learned model on the same runs, at the matched rate."""
    wins = []
    for row in (r for r in rows if r["role"] == "learned" and r["threshold"]["tuned"]):
        for base in (r for r in rows if r["role"] == "baseline" and r["runs"] == row["runs"]
                     and r["threshold"]["tuned"]):
            unit = row["time_unit"]
            if base["hits"] > row["hits"]:
                wins.append(f"hits: {base['method']} {base['hits']} vs {row['method']} {row['hits']} of "
                            f"{row['episodes']}")
            a, b = base["detection_delay"]["median"], row["detection_delay"]["median"]
            if a is not None and (b is None or a < b):
                wins.append(f"median delay: {base['method']} {a} {unit} vs {row['method']} {b} {unit}")
            a, b = (base.get("lead_to_stop") or {}).get("median"), (row.get("lead_to_stop") or {}).get("median")
            if a is not None and (b is None or a > b):
                wins.append(f"median lead to the stop: {base['method']} {a} {unit} vs {row['method']} {b} {unit}")
            a, b = base["false_positives_per_healthy_hour"], row["false_positives_per_healthy_hour"]
            if a is not None and b is not None and a < b:
                wins.append(f"false positives per healthy h on the test runs: {base['method']} {a} vs {row['method']} {b}")
    return wins


def _row_common(method, threshold, runs, label, channels, cost):
    row = {"method": method, "title": TITLES.get(method, method), "role": role_of(method),
           "family": family_of(method), "kind": "deviation" if family_of(method) == "detection" else "early_warning",
           "runs": runs, "label": label, "channels": channels, "threshold": threshold}
    if cost is not None:
        row["cost"] = cost
    return row


def dataset_row(method, sections, threshold, runs, label, channels, cost):
    from .unfamiliar import wilson
    noun = "deviation" if family_of(method) == "detection" else "early warning"
    measures = [{m["label"]: m["value"] for m in s["measures"]} for s in sections]
    scored = [r for s in sections for r in s["rows"] if r["scored"]]
    total = (lambda label: sum(m.get(label, 0) for m in measures))
    healthy, false = round(total("Healthy hours"), 4), total(f"False {noun}s")
    row = _row_common(method, threshold, runs, label, channels, cost) | {
        "time_unit": "s", "episodes": len(scored), "hits": total("Hits"), "misses": total("Misses"),
        "hit_share_ci_95": wilson(total("Hits"), len(scored)),
        "not_scored": total("Not scored (cut by the split)") + total("Not scored (no observations in it)"),
        "detection_delay": _spread([r["delay_seconds"] for r in scored]),
        "false_positives": false, "healthy_hours": healthy,
        "false_positives_per_healthy_hour": round(false / healthy, 4) if healthy else None}
    if any("lead_seconds" in r for r in scored):
        row["lead_to_stop"] = _spread([r.get("lead_seconds") for r in scored])
    early = [v for m in measures for k, v in m.items() if k.startswith(f"False {noun}s in the ")]
    if early:
        row["false_positives_before_out_of_spec"] = sum(early)
    return row


# ---- One dataset ---------------------------------------------------------------------------------------------

def _numeric(adapter, channels):
    return [c for c in channels if adapter.channels[c].kind == "Double"]


def _clip(covered, begin, end):
    spans = covered or [(begin, end)]
    return [(max(a, begin), b) for a, b in spans if b > begin]


def _replay(where, part, channels, scales, numeric, scorer, forecasters, cost, calibration, contexts, kind, run,
            score_from=None, covariates=()):
    """Replay one part into a fresh evidence store, compute every method's score track while the truth stays live,
    then end the run and read its recorded faults."""
    from .multi_seed import record_source
    from .truth import read_run
    paths, truth, run_id, observations, covered = record_source(where, part, "held-out", channels)
    try:
        condition = {"condition": part.condition, "gate": part.gate}
        samples = read_samples(paths["evidence"], {part.name: numeric}, condition)
        detection, heads = detection_traces(samples, scales, {part.name: numeric}, run, cost, scorer, score_from)
        forecast = {}
        series = part.series()
        if series is not None:
            segments = read_series(paths["evidence"], paths["inferences"], series, covariates)
            forecast = forecast_traces(segments, series.limit, series.below, run, forecasters, cost, calibration,
                                       contexts, score_from)
        truth.end_run(run_id)  # only now can the recorded faults be read
    finally:
        truth.close()
    recorded = read_run(paths["truth"], run_id)
    begin = _iso(recorded["machine_start"])
    end = begin + timedelta(seconds=recorded["run_seconds"])
    if score_from is not None:
        covered = _clip(covered, score_from, end)
    return {"label": part.split()["held_out_label"], "truth": recorded, "covered": covered, "kind": kind,
            "tracks": {m: list(t.values()) for m, t in {**detection, **forecast}.items()},
            "heads": [h for h in heads.values() if h], "score_from": score_from, "observations": observations,
            "series": series is not None, "evidence": paths["evidence"], "part": part}


def counted_as_tuned(tracks, mask, theta, method):
    """False positives on a test run's healthy time, counted as the tuning counts them (renewals included)."""
    return sum(_counted(t, theta, *open_close(method)) for t in healthy_only(tracks, mask))


def _rate(count, hours):
    return {"count": count, "per_healthy_hour": round(count / hours, 4) if hours else None,
            "rule": "as the threshold tuning counts them: one per opening on healthy time and one more per "
                    f"{SETTINGS['renew_hours']:g} h it stays open"}


def _healthy_hours(run):
    from .scorecard import recorded_fault_section
    section = recorded_fault_section(run["truth"], [], run["kind"], covered=run["covered"])
    return next(m["value"] for m in section["measures"] if m["label"] == "Healthy hours")


def dataset_section(run, method, found, early_hours):
    from .scorecard import recorded_fault_section
    noun = "deviation" if family_of(method) == "detection" else "early warning"
    return recorded_fault_section(run["truth"], found, run["kind"], f"fair-{method}", f"{method} · {run['kind']}",
                                  noun=noun, covered=run["covered"], early_hours=early_hours)


def open_close(method):
    if method in RULES:  # one test is one reading: it opens at the reading above the level, closes at the next below
        return 1, 1
    spec =SETTINGS["detection"] if family_of(method) == "detection" else SETTINGS["forecast"]
    return (spec["persist"], spec["persist"]) if family_of(method) == "detection" else \
        (spec["open_after"], spec["close_after"])


def _tuned(method, validation, tracks_of):
    """The threshold of `method`, tuned on the validation runs' healthy time."""
    tracks, masks, hours = [], [], 0.0
    for run in validation:
        mask = healthy_mask(run["truth"], run["kind"], run["score_from"])
        for track in tracks_of(run):
            tracks.append(track)
            masks.append(mask(track))
        hours += run["healthy_hours"]
    lookup = {id(t): m for t, m in zip(tracks, masks)}
    try:
        return matching(tune(tracks, lambda t: lookup[id(t)], hours, *open_close(method)))
    except NotTuned as reason:
        return matching({"value": math.inf, "not_tuned": str(reason), "validation_healthy_hours": round(hours, 4),
                         "target_rate": SETTINGS["target_false_positives_per_healthy_hour"]})


def matching(threshold):
    """A tuned threshold with what the decision must know (review T2, S5): `tuned` (False: no validation healthy
    score existed, so it sits at infinity and opens nothing; it is no 0-hit rival), `rate_matched` (the validation
    budget allowed at least one false positive; with less healthy time than one per target rate, 1/40 h needs 40 h,
    the threshold only sits above every validation score and the test rate is not matched, P53) and `rate_note`."""
    rate = SETTINGS["target_false_positives_per_healthy_hour"]
    hours = threshold["validation_healthy_hours"]
    tuned = "not_tuned" not in threshold
    matched = tuned and threshold["budget"] >= 1
    note = None if matched else (
        f"not tuned: {threshold['not_tuned']}" if not tuned else
        f"rate not matched: validation {hours:g} healthy h gives a budget of 0 false positives at {rate:g}/h; one "
        f"needs {1 / rate:g} h")
    return threshold | {"tuned": tuned, "rate_matched": matched, "rate_note": note}


def pooled_matching(per_run):
    """`matching` over the per-run thresholds of a dataset of separate runs (SKAB, leave one out)."""
    marks = [matching(t) if "rate_matched" not in t else t for t in per_run]
    tuned = any(t["tuned"] for t in marks)
    matched = tuned and all(t["rate_matched"] for t in marks)
    notes = sorted({t["rate_note"] for t in marks if t["rate_note"]})
    return {"tuned": tuned, "rate_matched": matched,
            "rate_note": None if matched else f"{sum(not t['rate_matched'] for t in marks)} of {len(marks)} runs: "
                                              + "; ".join(notes[:2])}


def _validation_hits(method, validation, tracks_of, theta, early_hours):
    hits = 0
    for run in validation:
        found = raised(tracks_of(run), theta, method, *open_close(method))
        section = dataset_section(run, method, found, early_hours)
        hits += next(m["value"] for m in section["measures"] if m["label"] == "Hits")
    return hits


def _tspulse_variants(runs, validation):
    """The test runs' and validation runs' TSPulse heads, scaled on validation healthy time, and the scales."""
    def masks(run):
        return healthy_mask(run["truth"], run["kind"], run["score_from"])
    val_heads = [(h, masks(run)) for run in validation for h in run["heads"]]
    if not val_heads:
        return None, None, None
    lookup = {id(h[head]): m for h, m in val_heads for head in h}
    combined, scales = combine_heads([h for run in runs for h in run["heads"]], [h for h, _ in val_heads],
                                     lambda t: lookup[id(t)](t))
    val_combined, _ = combine_heads([h for h, _ in val_heads], [h for h, _ in val_heads], lambda t: lookup[id(t)](t))
    return combined, val_combined, scales


def evaluate_dataset_fair(name, directory=None, scorer=None, forecasters=(), workdir=None, log=None, off=None,
                          methods=None, keep=None):
    """The fair setup on one public dataset (module docstring). `scorer`: TSPulse at its `ad_scores` seam;
    `forecasters`: Chronos models at the forecaster seam. `methods` limits the rows (a learned row without every
    baseline of its family fails the benchmark: MissingBaseline). `keep`: a dict the one report (#73) reads back:
    the test runs ("tests", each with its evidence path and truth) and per method its test sections, thresholds and
    test tracks ("methods")."""
    from .datasets import load
    from .multi_seed import healthy_rows
    say = log or (lambda message: None)
    notes = list(off or [])
    adapter = load(name, directory)
    workdir = Path(workdir or tempfile.mkdtemp(prefix=f"embodiq-fair-{name}-"))
    cost, calibration = Cost(), Calibration()
    contexts = SETTINGS["forecast"]["contexts"]
    covariates = SETTINGS["covariates"].get(name, ())
    parts = adapter.runs()
    several = len(parts) > 1
    channels = adapter.scored["channels"]
    numeric = _numeric(adapter, channels)
    use_tspulse = scorer is not None and "tspulse" in adapter.methods
    tests, validations, fitted = [], [], {}
    for part in parts:
        where = workdir / (part.slug if several else ".")
        kind = part.scored["kind"]
        fit_part = part if several else Tail(part, SETTINGS["validation_share"])
        say(f"Fair setup: fitting on {fit_part.split()['train_label']}...")
        rows, _ = healthy_rows(fit_part, numeric, kind)
        scales = Scales(rows)
        fitted[part.split()["held_out_label"]] = scales.describe()
        if not several:
            say(f"Fair setup: replaying the validation split ({fit_part.split()['held_out_label']})...")
            run = _replay(where / "validation", fit_part, channels, scales, numeric,
                          scorer if use_tspulse else None, forecasters, cost, Calibration(), contexts, kind,
                          f"{name}-validation", covariates=covariates)
            run["healthy_hours"] = _healthy_hours(run)
            validations.append(run)
        warm = Warm(part, SETTINGS["tspulse"]["context"] + 1, channels) if use_tspulse else part
        say(f"Fair setup: replaying the test split ({part.split()['held_out_label']})...")
        run = _replay(where / "test", warm, channels, scales, numeric, scorer if use_tspulse else None, forecasters,
                      cost, calibration, contexts, kind, f"{name}-test-{part.split()['held_out_label']}",
                      score_from=warm.score_from if use_tspulse else None, covariates=covariates)
        run["healthy_hours"] = _healthy_hours(run)
        tests.append(run)
    early_hours = adapter.early_hours
    # Validation for each test run: the dataset's own validation split, or the other experiments (leave one out).
    val_of = (lambda i: [r for j, r in enumerate(tests) if j != i]) if several else (lambda i: validations)
    runs_label = f"{name} held-out {tests[0]['label']}" if not several else \
        f"{name} held-out rows of {len(tests)} experiments"
    system = adapter.system
    label = f"real analogue · {system} · test runs only; threshold tuned on validation healthy time"
    method_names = list(DETECTION_BASELINES) + (["tspulse"] if use_tspulse else [])
    if any(r["series"] for r in tests):
        method_names += [m for m in tests[0]["tracks"] if family_of(m) == "forecast"]
    if methods:
        method_names = [m for m in method_names if m in methods]
    rows = []
    variants = {}
    if use_tspulse:
        for i, run in enumerate(tests):
            combined, val_combined, scales = _tspulse_variants([run], val_of(i))
            variants[i] = (combined, val_combined, scales)
    # Per method, per test run it could be scored on: (section, threshold, false positives counted as tuned). A run
    # a method cannot score (TSPulse without 512 points of history, a threshold not tuned) is said, never dropped
    # silently, and every comparison uses only runs both sides scored (review T1).
    scored, skipped = {}, {}
    for method in method_names:
        scored[method], skipped[method] = {}, {}
        for i, run in enumerate(tests):
            validation = val_of(i)
            if method == "tspulse":
                combined, val_combined, scales = variants[i]
                if not combined or not val_combined:
                    skipped[method][i] = (f"fewer than {SETTINGS['tspulse']['context'] + 1} points (512 of history and "
                                          "the newest) in " + ("this run" if not combined else "its validation runs"))
                    continue
                head, threshold = _pick_head(validation, val_combined, early_hours)
                test_tracks = [c[head] for c in combined if head in c]
                threshold |= {"head": head, "head_scales": scales}
            else:
                threshold = _tuned(method, validation, lambda r: r["tracks"].get(method, []))
                test_tracks = run["tracks"].get(method, [])
            if "not_tuned" in threshold and several:
                skipped[method][i] = f"not tuned ({threshold['not_tuned']})"
                continue
            found = raised(test_tracks, threshold["value"], method, *open_close(method))
            section = dataset_section(run, method, found, early_hours)
            if keep is not None:
                keep.setdefault("methods", {}).setdefault(method, []).append(
                    {"run": i, "threshold": threshold, "shown": found, "section": section})
            counted = counted_as_tuned(test_tracks, healthy_mask(run["truth"], run["kind"], run["score_from"]),
                                threshold["value"], method)
            scored[method][i] = (section, threshold, counted)
        for i, why in skipped[method].items():
            notes.append(f"{method} not scored on {tests[i]['label']}: {why}")

    def runs_of(indices):
        if len(indices) == len(tests):
            return runs_label
        return f"{runs_label}, the {len(indices)} of {len(tests)} runs every method in the comparison scored"

    def row_on(method, indices):
        per_run = {tests[i]["label"]: scored[method][i][1] for i in indices}
        values = {label: t["value"] if math.isfinite(t["value"]) else None for label, t in per_run.items()}
        threshold = next(iter(per_run.values())) if not several else {
            "per_experiment": values, "values": _spread(list(values.values())),
            "target_rate": SETTINGS["target_false_positives_per_healthy_hour"],
            "validation": "held-out rows of the other experiments (leave one out)",
            "not_tuned": {tests[i]["label"]: why for i, why in skipped[method].items() if why.startswith("not tuned")},
            **pooled_matching(list(per_run.values()))}
        used = numeric if family_of(method) == "detection" else [_series_signal(adapter)]
        row = dataset_row(method, [scored[method][i][0] for i in indices], threshold, runs_of(indices), label, used,
                          _cost_of(method, cost))
        row["scored_runs"] = [tests[i]["label"] for i in indices]
        row["false_positives_counted_as_tuned"] = _rate(sum(scored[method][i][2] for i in indices),
                                                        row["healthy_hours"])
        return row

    rows, made = [], set()
    for method in method_names:
        if scored[method]:
            rows.append(row_on(method, sorted(scored[method])))
            made.add((method, tuple(sorted(scored[method]))))
    for row in [r for r in rows if r["role"] == "learned"]:
        bases = [m for m in method_names if role_of(m) == "baseline" and family_of(m) == row["family"]]
        common = sorted(set(scored[row["method"]]).intersection(*(scored[m] for m in bases)))
        if not common or len(common) == len(tests):
            continue
        for method in (row["method"], *bases):
            if (method, tuple(common)) not in made:
                made.add((method, tuple(common)))
                rows.append(row_on(method, common))
        if len(common) < len(scored[row["method"]]):
            rows.remove(row)  # the learned row stands only on runs its baselines scored too
    require_all_baselines(rows)
    if keep is not None:
        keep.update(tests=tests, early_hours=early_hours, system=adapter.system, adapter=adapter)
    val_hours = round(sum(r["healthy_hours"] for r in validations), 4) if validations else \
        round(sum(r["healthy_hours"] for r in tests), 4)
    return {"note": "Fair setup (#72): every method's threshold tuned to one rate of false positives on validation healthy "
                    "time only, then scored once on the test runs. Real analogue, not a pneumatic cell and not a "
                    "factory.",
            "settings": SETTINGS, "dataset": name, "system": system,
            "split": {"fit": "first 80 % of the training split by time" if not several else
                      "each experiment's training rows", "validation": [r["label"] for r in validations] or
                      "the other experiments' held-out rows (leave one out)",
                      "validation_healthy_hours": val_hours, "test": [r["label"] for r in tests]},
            "fitted": fitted, "rows": rows, "baseline_wins": fair_wins(rows), "calibration": calibration.report(),
            "cost": {"machine": machine(), "methods": cost.report()}, "off": notes}


def _series_signal(adapter):
    series = adapter.series()
    return series.signal if series is not None else None


def _cost_of(method, cost):
    report = cost.report()
    if method == "tspulse":
        return report.get("tspulse")
    if method in report:
        return report[method]
    return report.get("detection baselines" if family_of(method) == "detection" else "forecast baselines")


def _pick_head(validation, val_combined, early_hours):
    """TSPulse's head: the most validation hits at the matched rate when validation holds scored recorded faults,
    else the ensemble (the vendor default). Returns (head, threshold of that head)."""
    runs = [r for r in validation for _ in r["heads"]]
    labelled = any(f["kind"] == r["kind"] and not f["params"].get("clipped") for r in validation
                   for f in r["truth"]["recorded_faults"])
    heads = [h for h in ("ensemble", "time", "fft", "forecast") if all(h in c for c in val_combined)]
    best = None
    for head in heads if labelled else heads[:1]:
        pseudo = [dict(run, tracks={"tspulse": [c[head]]}) for run, c in zip(runs, val_combined)]
        threshold = _tuned("tspulse", pseudo, lambda r: r["tracks"]["tspulse"])
        hits = _validation_hits("tspulse", pseudo, lambda r: r["tracks"]["tspulse"], threshold["value"],
                                early_hours) if labelled else None
        threshold["validation_hits"] = hits
        if best is None or (hits or 0) > (best[1]["validation_hits"] or 0):
            best = (head, threshold)
    head, threshold = best
    threshold["head_choice"] = "most validation hits at the matched rate" if labelled else \
        "ensemble (no scored recorded fault in the validation split)"
    return head, threshold


# ---- The physics cell (Track 1) ------------------------------------------------------------------------------

def physics_row(method, story, healthy, healthy_hours, threshold, cost):
    """One method pooled over the physics test seeds: `story` its `multi_seed.physics_method` result per story
    seed, `healthy` its count per healthy test seed (each one there is false)."""
    from .multi_seed import SUDDEN
    from .unfamiliar import wilson
    results = [r for run in story for r in run["faults"].values()]
    hits = sum(r["result"] == "Hit" for r in results)
    misses = sum(r["result"] == "Miss" for r in results)
    scored = [r for r in results if r["result"] in ("Hit", "Miss")]
    ids = sorted({fid for run in story for fid in run["faults"]})
    false = sum(healthy)
    label = "simulated (physics cell) · test seeds only; threshold tuned on the validation healthy seeds"
    return _row_common(method, threshold, "physics test seeds", label,
                       ["StrokeTime"] if family_of(method) == "forecast" else
                       ["LeakDownExtended", "LeakDownRetracted", "LeakDownRate"] if method in RULES else
                       "banded signals", cost) | {
        "time_unit": "h", "episodes": len(scored), "hits": hits, "misses": misses,
        "sudden": sum(r["result"] == SUDDEN for r in results), "hit_share_ci_95": wilson(hits, len(scored)),
        "detection_delay": _spread([r["delay_hours"] for r in scored if r["result"] == "Hit"]),
        "lead_to_stop": _spread([r["lead_hours"] for r in scored if r["result"] == "Hit"]),
        "faults": {fid: {"hits": sum(run["faults"].get(fid, {}).get("result") == "Hit" for run in story),
                         "of": sum(fid in run["faults"] for run in story),
                         "lead_hours": _spread([run["faults"][fid]["lead_hours"] for run in story
                                                if fid in run["faults"]])} for fid in ids},
        "false_positives_story": sum(run["false_positives"] for run in story),
        "false_positives_before_out_of_spec": sum(run["false_positives_before_out_of_spec"] for run in story),
        "false_positives": false, "healthy_hours": round(healthy_hours, 2),
        "false_positives_per_healthy_hour": round(false / healthy_hours, 4) if healthy_hours else None}


def leak_down_traces(evidence, cost):
    """source -> track of the leak-down test rule: at every sample, the source's latest leak-down readings (a
    station's held extended and retracted, the air line's whole-cell decay), the larger one as its score. A reading
    stands until the next test (the cell publishes it so), so its score does too."""
    from .physics_cell import LEAK_TESTS, STATIONS
    channels = {spec["source"]: [s for s in spec["signals"] if s in (*LEAK_TESTS, "LeakDownRate")]
                for spec in STATIONS.values()}
    samples = read_samples(evidence, {source: signals for source, signals in channels.items() if signals},
                           {"gate": None})
    out = {}

    def compute():
        for source, rows in samples.items():
            track = _track(source)
            for first, last, _, values in rows:
                readings = {s: v for s, v in values.items() if _number(v)}
                if readings:
                    top = max(readings, key=readings.get)
                    _add(track, first, last, float(readings[top]), 0, top)
            out[source] = _finish(track)
    cost.timed("leak-down-test", compute, sum(len(r) for r in samples.values()))
    return out


def _physics_run(where, scenario, seed, run_seconds, scales, numeric, forecasters, cost, calibration, contexts):
    from .early_warning import Series
    from .multi_seed import record
    from .truth import read_run
    paths = record(where, scenario, seed, run_seconds, cell="physics")
    samples = read_samples(paths["evidence"], numeric, {})
    detection, _ = detection_traces(samples, scales, numeric, f"physics-{scenario['name']}-{seed}", cost)
    detection["leak-down-test"] = leak_down_traces(paths["evidence"], cost)
    segments = read_series(paths["evidence"], paths["inferences"], Series(),
                           SETTINGS["covariates"]["physics"])
    forecast = forecast_traces(segments, Series().limit, False, f"physics-{scenario['name']}-{seed}", forecasters,
                               cost, calibration, contexts)
    truth = read_run(paths["truth"])
    return {"label": f"{scenario['name']} seed {seed}", "truth": truth, "kind": None, "covered": None,
            "score_from": None, "healthy_hours": truth["run_seconds"] * truth["compression"] / 3600,
            "tracks": {m: list(t.values()) for m, t in {**detection, **forecast}.items()}, "heads": [],
            "evidence": paths["evidence"]}


def evaluate_physics_fair(forecasters=(), scorer=None, run_seconds=60, workdir=None, log=None, off=None,
                          story_scenario=None, seeds=None, methods=None, keep=None):
    """The fair setup on the physics cell: fit on its fit seeds, tune on its validation healthy seeds, score the
    story seeds against their recorded faults and count false positives on the healthy test seeds. `keep`: a dict the
    one report (#73) reads back: the runs by group ("runs") and each method's threshold ("thresholds")."""
    from .baseline import simulated_healthy
    from .fault_scenarios import load_scenario
    from .multi_seed import PHYSICS_STORY, physics_method
    from .tspulse import channels as banded
    say = log or (lambda message: None)
    seeds = dict(SETTINGS["physics"], **(seeds or {}))
    workdir = Path(workdir or tempfile.mkdtemp(prefix="embodiq-fair-physics-"))
    cost, calibration = Cost(), Calibration()
    contexts = SETTINGS["forecast"]["contexts"]
    numeric = banded("physics")
    say(f"Fair setup (physics): fitting on healthy seeds {seeds['fit_seeds']}...")
    scales = Scales(simulated_healthy(seeds=tuple(seeds["fit_seeds"]), simulator="physics"))
    healthy, story = load_scenario("healthy"), load_scenario(story_scenario or PHYSICS_STORY)
    runs = {}
    for group, scenario, key in (("validation", healthy, "validation_seeds"), ("story", story, "test_story_seeds"),
                                 ("healthy", healthy, "test_healthy_seeds")):
        runs[group] = []
        for seed in seeds[key]:
            say(f"Fair setup (physics): {group} {scenario['name']} seed {seed}...")
            runs[group].append(_physics_run(workdir / f"{group}-{seed}", scenario, seed, run_seconds, scales,
                                            numeric, forecasters, cost, Calibration() if group == "validation"
                                            else calibration, contexts))
    names = [m for m in runs["validation"][0]["tracks"] if not methods or m in methods]
    rows = []
    for method in names:
        threshold = _tuned(method, runs["validation"], lambda r: r["tracks"].get(method, []))
        if keep is not None:
            keep.setdefault("thresholds", {})[method] = threshold
        kind = "deviation" if family_of(method) == "detection" else "early_warning"
        results = [physics_method(r["truth"], raised(r["tracks"][method], threshold["value"], method,
                                                     *open_close(method)), kind) for r in runs["story"]]
        false = [len(raised(r["tracks"][method], threshold["value"], method, *open_close(method)))
                 for r in runs["healthy"]]
        hours = sum(r["healthy_hours"] for r in runs["healthy"])
        rows.append(physics_row(method, results, false, hours, threshold, _cost_of(method, cost)))
        counted = sum(counted_as_tuned(r["tracks"][method], healthy_mask(r["truth"], None), threshold["value"], method)
                      for r in runs["healthy"])
        rows[-1]["false_positives_counted_as_tuned"] = _rate(counted, hours)
    require_all_baselines(rows)
    if keep is not None:
        keep["runs"] = runs
    notes = list(off or [])
    notes.append(f"TSPulse not run on the physics cell: a run has {run_seconds * 4} samples, fewer than the "
                 f"{SETTINGS['tspulse']['context']} points of history its documented setup needs (K4); denser "
                 "sampling or longer runs would be an owner choice")
    return {"note": "Fair setup (#72) on the simulated physics cell: thresholds tuned to one rate of false positives on the "
                    "validation healthy seeds only, then scored once on the test seeds. Simulated, not a real cell.",
            "settings": SETTINGS, "story_scenario": story["name"], "seeds": seeds, "run_seconds": run_seconds,
            "fitted": scales.describe(), "rows": rows, "baseline_wins": fair_wins(rows),
            "calibration": calibration.report(), "cost": {"machine": machine(), "methods": cost.report()},
            "off": notes}


# ---- The command ----------------------------------------------------------------------------------------------

def load_models(tspulse_on=True, chronos_on=True, say=print):
    """The real models set up here, and a line for each one that is not (with its setup command and size)."""
    off, forecasters, scorer = [], [], None
    if tspulse_on:
        from . import tspulse
        try:
            scorer = tspulse.TSPulseScorer(mask_type=SETTINGS["tspulse"]["mask_type"])
            say(f"TSPulse on: {scorer.title}")
        except tspulse.Unavailable as error:
            off.append(f"TSPulse off: {error}")
    else:
        off.append("TSPulse off: --no-tspulse")
    if chronos_on:
        from . import early_warning
        for size, weights in early_warning.SIZES.items():
            megabytes = sum(s for s, _ in weights.files.values()) / 1e6
            try:
                forecasters.append(early_warning.Chronos2Forecaster() if size == "2" else
                                   early_warning.ChronosForecaster(size=size))
                say(f"Chronos on: {forecasters[-1].title}")
            except early_warning.Unavailable as error:
                off.append(f"{weights.label} off ({megabytes:.0f} MB, not set up here; an owner decision to "
                           f"download): {error}")
    else:
        off.append("Chronos off: --no-chronos")
    return scorer, forecasters, off


def main(args, say=print):
    """`evaluate-seeds --fair`: the fair setup on every `--dataset` and, with `--simulator physics`, the physics
    cell. Writes {"fair": {...}} to `--out`."""
    from .multi_seed import seed_list
    scorer, forecasters, off = load_models(not args.no_tspulse, not args.no_chronos, say)
    report = {"fair": {"settings": SETTINGS, "machine": machine(), "datasets": {}}}
    for name in args.dataset or ():
        where = Path(tempfile.mkdtemp(prefix=f"embodiq-fair-{name}-"))
        report["fair"]["datasets"][name] = evaluate_dataset_fair(name, args.dataset_dir, scorer, forecasters, where,
                                                                 say, off)
    if not args.skip_simulator:
        if getattr(args, "simulator", "legacy") == "physics":
            seeds = {"test_story_seeds": list(seed_list(args.story_seeds)) or SETTINGS["physics"]["test_story_seeds"],
                     "test_healthy_seeds": list(seed_list(args.healthy_seeds)) or
                     SETTINGS["physics"]["test_healthy_seeds"]}
            report["fair"]["simulator"] = evaluate_physics_fair(forecasters, None, log=say, off=off,
                                                                story_scenario=args.story_scenario, seeds=seeds)
        else:
            say("Fair setup: the simulated sections run on the physics cell only (--simulator physics)")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, default=json_value))
    say(f"Report written to {out}")
    sections = list(report["fair"]["datasets"].items())
    if "simulator" in report["fair"]:
        sections.append(("physics", report["fair"]["simulator"]))
    rate = SETTINGS["target_false_positives_per_healthy_hour"]
    for name, section in sections:
        for line in section["off"]:
            say(f"{name}: {line}")
        for row in section["rows"]:
            unit, delay = row["time_unit"], row["detection_delay"]
            say(f"{name} · {row['method']} ({row['role']}): {row['hits']} of {row['episodes']} hit, median delay "
                f"{delay['median']} {unit}, {row['false_positives']} false positives in {row['healthy_hours']} healthy test "
                f"h; threshold tuned to {rate:g}/h on validation healthy time: "
                f"{row['threshold'].get('rate_note') or 'rate matched'}")
        for line in section["baseline_wins"]:
            say(f"Baseline wins ({name}, matched rate): {line}")
    return report


def json_value(value):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    raise TypeError(f"{type(value)} is not JSON")
