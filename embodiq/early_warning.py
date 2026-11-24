"""Early warning: a forecast that a fault 104 (transfer timeout) is likely on a pneumatic station within a stated
horizon. It is an inference, never an observation (ADR 0001), and never a fault.

What is forecast: the station's StrokeTime in machine time (the source timestamp, the machine clock). The PLC raises
fault 104 when a stroke takes longer than TIMEOUT_MS. Reports are put on a grid of STEP_HOURS (the last stroke in
each step) while the station reports Running with no fault code; a stop or a fault starts the series again.

Two methods on the same series. The straight-line trend is the main warning, its estimate the headline everywhere
(owner decision Q3, 2026-11-22); Chronos is shown beside it as a comparison, every chance marked "(Chronos
forecast, not calibrated)". Which methods open a warning is unchanged (pending #62):
1. Straight-line trend: a Theil-Sen line (the median of pairwise slopes, robust to one late stroke) through the last
   TREND_HOURS. Its estimate is when that line reaches TIMEOUT_MS. It warns when that is within the horizon.
2. Chronos: a zero-shot quantile forecast (10th to 90th percentile) of the next HORIZON_HOURS, from local files
   (`ChronosForecaster`, Chronos-Bolt tiny, Apache-2.0; ADR 0005). From the quantiles:
   - the largest single-step chance of a timeout within h: the largest chance any one step up to h is above
     TIMEOUT_MS, read off the quantiles by linear interpolation. It is not the chance of a timeout at any point
     within h (that is at least as large: K1) and is shown so; it cannot read below 10% or above 90%, shown as
     "<10%" and "≥90%" (K11),
   - "likely in ~N h": the first step whose median is above TIMEOUT_MS, with the 10-90% range from the first steps
     the 90th and the 10th percentile are.
   It warns when the chance within the horizon reaches `threshold` (a setting, default 0.5).

Warnings are for gradual known causes only (A fitting leak, C guide friction, a slow D compressor pressure drop):
those slow strokes down for hours before fault 104. A sudden one (B, a fast D) or a random one (E) gives no trend
to forecast. When a likely-causes model is set, a warning is not shown when its likely causes are named and none is
gradual, or when the evidence is an unfamiliar pattern (no known cause fits, so no gradual one does).

The forecaster seam: any object with `id`, `version`, `title` and `forecast(context, steps)`, which takes the stroke
times on the step grid (most recent last) and returns `steps` rows of quantiles at LEVELS. Tests use a fake.

Another series (#67, a public dataset's supply pressure): `Series` says which signal is forecast, its limit and
whether the warning is for falling to it, which sources, whether the Running gate applies, how a step's value is
taken (its last report, or its lowest, assessed once its step is complete so no later report is read) and the
silence on the source clock that starts the series again. The packaging cell's default keeps its model versions.
"""

from collections import deque
import copy
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from statistics import median

from .model_files import Unavailable as _Unavailable, Weights

TIMEOUT_MS = 1000.0
STEP_HOURS = 0.2  # forecast step in machine hours (one simulated sample)
HORIZON_HOURS = 8
NEAR_HOURS = 4  # the nearer horizon a chance is also stated for
TREND_HOURS = 4
MIN_POINTS = 10  # grid steps since the last restart before either method forecasts
CONTEXT = 512  # most recent grid steps given to the forecaster
DEFAULT_THRESHOLD = 0.5
LEVELS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
REPO = "amazon/chronos-bolt-tiny"
REVISION = "a0e552de83495b5c28c14c71c374f3e33280b340"
FILES = {"config.json": (1120, "278f0086733031635fb1c861cb01c1bad6477420c7fcb19381a2993e335785e0"),
         "model.safetensors": (34622352, "75068728d376d2bec670379eeef4bfb4d24c0cfe24d957451f8d19b447030a32")}
SETUP = "uv run --group chronos python -m embodiq setup-chronos"


class Unavailable(_Unavailable):
    """Chronos cannot run here; the message says what is missing and how to set it up."""


WEIGHTS = Weights("Chronos", REPO, REVISION, FILES, "EMBODIQ_CHRONOS_DIR", "data/models/chronos-bolt-tiny", SETUP,
                  "chronos", Unavailable)


# The larger Chronos-Bolt sizes and Chronos-2 (#72, the fair setup), pinned like tiny; none is downloaded unless the
# owner asks (each over 100 MB): `setup-chronos --size small|base|2`.
BOLT = {"tiny": WEIGHTS,
        "small": Weights("Chronos-Bolt small", "amazon/chronos-bolt-small", "772f3d25d38aec6d914c8949dab4462e2d46f5d8",
                         {"config.json": (1121, "9ca0ebbe049ccebacb0546361e8aa728f0cf104cd18d1838d78d296aa317bd21"),
                          "model.safetensors": (190888824,
                                                "06a6a19bbe74bc10a9cd193bd4bf2bf638ae07f7e0d51653ae7ab8ea968a21dd")},
                         "EMBODIQ_CHRONOS_SMALL_DIR", "data/models/chronos-bolt-small", f"{SETUP} --size small",
                         "chronos", Unavailable),
        "base": Weights("Chronos-Bolt base", "amazon/chronos-bolt-base", "5d9f166d69f47aef3401367a7b842e78fe97b121",
                        {"config.json": (1123, "46f7e7e695569f67b06178faa4f236c281392945aa2d1bdf844442e57155530b"),
                         "model.safetensors": (821203576,
                                               "31f875483a3215bc6880a0837ea608a13ce55f88ad90538c3cdd0b29aeb60b36")},
                        "EMBODIQ_CHRONOS_BASE_DIR", "data/models/chronos-bolt-base", f"{SETUP} --size base",
                        "chronos", Unavailable)}
CHRONOS_2 = Weights("Chronos-2", "amazon/chronos-2", "29ec3766d36d6f73f0696f85560a422f50e8498c",
                    {"config.json": (1067, "ef1143bfdc9c0376d9a056eefca46cb4b1ec3d0ffacd541ff56feb40fb708031"),
                     "model.safetensors": (477930472,
                                           "ddcda3c7508bf2528087723e98a20707cc04b7f370ae275a9fd88078ddba4f42")},
                    "EMBODIQ_CHRONOS2_DIR", "data/models/chronos-2", f"{SETUP} --size 2", "chronos", Unavailable)
SIZES = {**BOLT, "2": CHRONOS_2}


def model_dir(directory=None, size="tiny"):
    return SIZES[size].directory(directory)


class ChronosForecaster:
    """Chronos-Bolt (Amazon, Apache-2.0; tiny 9 M, small 48 M, base 205 M parameters) at the forecaster seam, on CPU
    from local files only. `forecast_batch` forecasts many contexts in one call (the benchmark's sweeps)."""

    def __init__(self, directory=None, size="tiny"):
        weights = BOLT[size]
        directory = weights.check(directory)
        try:
            import torch
            from chronos import BaseChronosPipeline
        except ImportError as error:
            raise weights.missing_runtime(error, "chronos-forecasting") from None
        self.torch = torch
        self.pipeline = BaseChronosPipeline.from_pretrained(str(directory), device_map="cpu")
        self.id, self.version = weights.repo, weights.version
        self.title, self.size = f"Chronos-Bolt {size}", size

    def forecast(self, context, steps):
        return self.forecast_batch([context], steps)[0]

    def forecast_batch(self, contexts, steps):
        with self.torch.no_grad():
            quantiles, _ = self.pipeline.predict_quantiles(
                [self.torch.tensor(c, dtype=self.torch.float32) for c in contexts], prediction_length=steps,
                quantile_levels=list(LEVELS))
        return quantiles.tolist()


class Chronos2Forecaster:
    """Chronos-2 (Amazon, Apache-2.0, 120 M parameters) at the forecaster seam, with past covariates: `forecast(
    context, steps, covariates)` takes {name: values} of the same length as the context (J7: the station pressure
    beside the stroke times). CPU from local files only."""

    covariates = True

    def __init__(self, directory=None):
        directory = CHRONOS_2.check(directory)
        try:
            import torch
            from chronos import BaseChronosPipeline
        except ImportError as error:
            raise CHRONOS_2.missing_runtime(error, "chronos-forecasting") from None
        self.torch = torch
        self.pipeline = BaseChronosPipeline.from_pretrained(str(directory), device_map="cpu")
        self.id, self.version, self.title, self.size = CHRONOS_2.repo, CHRONOS_2.version, "Chronos-2", "2"

    def forecast(self, context, steps, covariates=None):
        return self.forecast_batch([context], steps, [covariates])[0]

    def forecast_batch(self, contexts, steps, covariates=None):
        import numpy as np
        inputs = []
        for i, context in enumerate(contexts):
            given = (covariates or [None] * len(contexts))[i]
            task = {"target": np.asarray(context, dtype=np.float32)}
            if given:
                task["past_covariates"] = {name: np.asarray(v, dtype=np.float32) for name, v in given.items()}
            inputs.append(task)
        with self.torch.no_grad():
            quantiles, _ = self.pipeline.predict_quantiles(inputs, prediction_length=steps,
                                                           quantile_levels=list(LEVELS))
        return [q[0].tolist() for q in quantiles]


def check_threshold(value):
    """The chance an early warning needs, as a fraction (default 0.5)."""
    if type(value) not in (int, float) or not 0.1 <= value <= 0.9:
        raise ValueError("Early-warning threshold must be a chance from 0.1 to 0.9, such as 0.5")
    return float(value)


def trend_hours(points, limit, hours=TREND_HOURS):
    """Machine hours until the straight-line trend through the last `hours` reaches `limit`, or None when it does
    not rise or there are too few points. `points` are (machine hours, value), oldest first."""
    recent = [p for p in points if p[0] >= points[-1][0] - hours - 1e-9] if points else []
    if len(recent) < MIN_POINTS:
        return None
    slope = median((b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(recent) for b in recent[i + 1:]
                   if b[0] > a[0])
    if slope <= 0:
        return None
    now = median(v - slope * t for t, v in recent) + slope * recent[-1][0]
    return max(0.0, (limit - now) / slope)


def exceedance(quantiles, limit):
    """The chance a value is above `limit`, from its quantiles at LEVELS (clamped to 10-90%)."""
    if limit <= quantiles[0]:
        return 1 - LEVELS[0]
    if limit >= quantiles[-1]:
        return 1 - LEVELS[-1]
    for i in range(len(LEVELS) - 1):
        low, high = quantiles[i], quantiles[i + 1]
        if low <= limit <= high:
            share = (limit - low) / (high - low) if high > low else 0.0
            return 1 - (LEVELS[i] + share * (LEVELS[i + 1] - LEVELS[i]))
    return 1 - LEVELS[-1]


def _first(forecast, level, limit, step_hours):
    index = LEVELS.index(level)
    return next((round((k + 1) * step_hours, 6) for k, row in enumerate(forecast) if row[index] >= limit), None)


def assess(points, limit=TIMEOUT_MS, forecaster=None, *, step_hours=STEP_HOURS, horizon_hours=HORIZON_HOURS,
           threshold=DEFAULT_THRESHOLD):
    """Both methods on one series of (machine hours, value) on the step grid, oldest first."""
    hours = trend_hours(points, limit)
    result = {"trend": {"hours": None if hours is None else round(hours, 3),
                        "warn": hours is not None and hours <= horizon_hours},
              "chronos": None}
    if forecaster is None or len(points) < MIN_POINTS:
        return result
    steps = round(horizon_hours / step_hours)
    forecast = forecaster.forecast([v for _, v in points[-CONTEXT:]], steps)
    within = lambda h: max(exceedance(row, limit) for row in forecast[:max(1, round(h / step_hours))])
    chance = {str(NEAR_HOURS): round(within(NEAR_HOURS), 4), str(horizon_hours): round(within(horizon_hours), 4)}
    result["chronos"] = {"median_hours": _first(forecast, 0.5, limit, step_hours),
                         "range_hours": [_first(forecast, 0.9, limit, step_hours),
                                         _first(forecast, 0.1, limit, step_hours)],
                         "chance": chance, "warn": chance[str(horizon_hours)] >= threshold - 1e-9}
    return result


# ---- Runtime: early warnings from new observations, stored as inferences -----------------------------------------

KIND = "early_warning"
CONSUMER = "early-warning"
TREND_ID = "straight-line-trend"
TREND_TITLE = f"Straight-line trend · Theil-Sen over the last {TREND_HOURS} h"
SIGNAL, UNIT = "StrokeTime", "ms"
# Code-owned, beside every Chronos chance shown: its quantiles were never calibrated on this cell (no measured
# coverage of its 10-90% band), so a "chance" from it is the model's, not a measured frequency.
NOT_CALIBRATED = "(Chronos forecast, not calibrated)"
MISSES = 2  # assessments in a row that no longer warn before a warning closes


@dataclass(frozen=True)
class Series:
    """What the Watcher forecasts on each source, and when it warns (default: the packaging cell's stroke times)."""
    signal: str = SIGNAL
    unit: str = UNIT
    limit: float = TIMEOUT_MS
    below: bool = False  # warn when the series falls to `limit` (a pressure), not when it rises to it
    sources: tuple = ()  # () = the packaging cell's pneumatic stations
    gate: str = "running"  # None: the source reports no running state; every report counts
    step: str = "last"  # a step's value: its "last" report, or its "lowest" (assessed once the step is complete)
    gap_seconds: float = None  # a silence this long on the source clock starts the series again

    def extra(self):
        """Model params beyond the packaging cell's (whose versions stay as they were)."""
        return {} if self == Series() else {"series": asdict(self)}


def gradual(letter):
    """A known cause that slows strokes for hours before fault 104. D counts: a slow pressure drop is a ramp
    (a fast one gives no trend, so nothing warns)."""
    from .known_causes import KNOWN_CAUSES
    return KNOWN_CAUSES[letter].development in ("gradual", "ramp")


class _Dropped:
    """Pass 1's writes: dropped. `open` returns a stand-in id, so pass 1 takes the same branches as pass 2."""

    def open(self, *args, **kwargs):
        return -1

    def update(self, *args, **kwargs):
        pass


def _version(params):
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]


class Watcher:
    """Forecasts each pneumatic station's strokes from observations after its cursor and writes early warnings.
    One `step` runs the models over its batch with no lock held, then writes it in one transaction: warnings and
    the cursor move together.

    `forecaster`: the Chronos seam, or None for the straight-line trend alone. `threshold`: the chance within the
    horizon a Chronos warning needs. `likely_causes`: a likely-causes model (`name(history, source)`) to name the
    likely cause of a warning; a warning whose named causes are all sudden or random, or whose pattern is unfamiliar,
    is not shown. `sop`:
    `sop(cause letter, station) -> {id, version, title} | None`, the approved SOP to plan for a likely cause."""

    def __init__(self, evidence_path, inference_path, forecaster=None, threshold=DEFAULT_THRESHOLD,
                 likely_causes=None, sop=None, series=None, trace=None):
        from .inferences import InferenceStore
        from .likely_causes import SOURCES
        self.evidence_path, self.forecaster, self.threshold = evidence_path, forecaster, check_threshold(threshold)
        self.series = series or Series()
        self.likely_causes, self.sop, self.db = likely_causes, sop, None
        # `trace(source, points, pending)`: called with each source's grid points at every assessment moment, and
        # with (source, None, None) when its series starts again; the benchmark's fair setup (#72) forecasts the
        # same series with other methods. Called once per observation (the writing pass only).
        self.trace = trace
        self.sources = self.series.sources or SOURCES
        params = {"signal": self.series.signal, "limit": self.series.limit, "step_hours": STEP_HOURS,
                  "horizon_hours": HORIZON_HOURS, "near_hours": NEAR_HOURS, "min_points": MIN_POINTS,
                  "misses": MISSES} | self.series.extra()
        trend = params | {"method": "Theil-Sen", "window_hours": TREND_HOURS}
        self.models = {"trend": (TREND_ID, _version(trend))}
        self.store = InferenceStore(inference_path)
        self.store.register_model(*self.models["trend"], KIND, TREND_TITLE, trend)
        if forecaster:
            chronos = params | {"forecaster": {"id": forecaster.id, "version": forecaster.version},
                                "context": CONTEXT, "levels": list(LEVELS), "threshold": self.threshold}
            self.models["chronos"] = (forecaster.id, _version(chronos))
            self.store.register_model(*self.models["chronos"], KIND, f"{forecaster.title} · quantile forecast",
                                      chronos)
        self.version = _version({"models": self.models, "named": likely_causes is not None})

    def close(self):
        self.store.close()

    def step(self, limit=2000):
        """Forecast from up to `limit` new observations. Returns how many were read."""
        from contextlib import closing
        from pathlib import Path
        from .store import connect_readonly, has_table
        if not Path(self.evidence_path).exists():
            return 0
        cursor, state = self.store.consumer(CONSUMER)
        if state.get("version") != self.version:
            cursor, state = 0, {"version": self.version, "machines": {}, "threshold": self.threshold,
                                "forecaster": self.forecaster and {"id": self.forecaster.id,
                                                                   "title": self.forecaster.title}}
        with closing(connect_readonly(self.evidence_path)) as db:
            if not has_table(db, "observations"):
                return 0
            rows = db.execute("SELECT id, source, endpoint, signal, value_json, status_code, source_timestamp, "
                              "received_at FROM observations WHERE id > ? ORDER BY id LIMIT ?",
                              (cursor, limit)).fetchall()
            if not rows:
                return 0
            self.db = db
            try:
                # Pass 1, no lock held: run the slow models (Chronos, likely causes) over the batch on a copy of
                # the state, dropping its writes, and keep their answers in order. Other workers write meanwhile.
                self.answers, self.replay, self.sink = [], None, _Dropped()
                self._feed_all(rows, copy.deepcopy(state))
                # Pass 2: the same batch again, the answers replayed, its writes in one short transaction.
                self.replay, self.sink = deque(self.answers), self.store
                with self.store.transaction():
                    self._feed_all(rows, state)
                    if self.replay:  # rolls the batch back: nothing written
                        raise RuntimeError("early warning replay out of step: model answers left over")
                    self.store.advance(CONSUMER, rows[-1]["id"], state)
            finally:
                self.db = self.answers = self.replay = self.sink = None
        return len(rows)

    def _feed_all(self, rows, state):
        for row in rows:
            if row["source"] in self.sources:
                self._feed(row, state["machines"].setdefault(row["source"], {}))

    def _model(self, key, call, *args):
        """A model's answer: computed in pass 1, replayed in pass 2 (same batch, same state, same order)."""
        if self.replay is None:
            answer = call(*args)
            self.answers.append((key, answer))
            return answer
        if not self.replay or self.replay[0][0] != key:
            raise RuntimeError(f"early warning replay out of step at {key}")
        return self.replay.popleft()[1]

    def _feed(self, row, machine):
        for key, value in (("running", None), ("fault", None), ("speed", None), ("stroke", None),
                           ("pending", None), ("points", []), ("tracks", {}), ("causes", None)):
            machine.setdefault(key, value)
        key = row["source_timestamp"] or row["received_at"]
        if machine["pending"] and machine["pending"]["key"] != key:
            self._complete(row["source"], machine)
        if machine["pending"] is None:
            machine["pending"] = {"key": key, "first": [row["id"], row["received_at"]], "endpoint": row["endpoint"]}
        machine["pending"]["last"] = [row["id"], row["received_at"]]
        usable = row["status_code"] is not None and row["status_code"] >> 30 == 0
        value = json.loads(row["value_json"]) if usable else None
        if row["signal"] == "Running":
            machine["running"] = value
        elif row["signal"] == "LineSpeed":
            machine["speed"] = value
        elif row["signal"] == self.series.signal:
            machine["stroke"] = value if type(value) in (int, float) else None
        elif row["signal"] == "FaultCode":
            machine["fault"] = value
            if value not in (0, None):  # the fault the warnings were for: they end here
                self._end(machine, "fault", row["id"], row["received_at"], key, row["source"])

    def _end(self, machine, reason, observation_id, at, key, source=None):
        """End every open warning on this station and start the series again."""
        if self.trace and self.sink is self.store and source is not None:
            self.trace(source, None, None)
        for track in machine["tracks"].values():
            if track["open"] is not None:
                payload = track["payload"] | {"closed_by": reason, "fault_machine_at": key,
                                              "fault_observation_id": observation_id if reason == "fault" else None}
                self.sink.update(track["open"], observation_id, payload, ended_at=at)
        machine["points"], machine["tracks"], machine["causes"], machine["unfamiliar"] = [], {}, None, False

    def _complete(self, source, machine):
        from .store import instant
        spec = self.series
        pending, machine["pending"] = machine["pending"], None
        if spec.gate == "running" and (machine["running"] is not True or machine["fault"] not in (0, None)):
            if machine["points"] or machine["tracks"]:
                self._end(machine, "stop", pending["last"][0], pending["first"][1], pending["key"], source)
            return
        moment = instant(pending["key"])
        if moment is None or machine["stroke"] is None:
            return
        t = moment.timestamp() / 3600
        if spec.gap_seconds and machine.get("seen") is not None and (t - machine["seen"]) * 3600 > spec.gap_seconds:
            if machine["points"] or machine["tracks"]:  # a silence on the source clock: start the series again
                self._end(machine, "gap", pending["last"][0], pending["first"][1], pending["key"], source)
        if spec.gap_seconds:
            machine["seen"] = t
        points = machine["points"]
        point = [round(t, 6), machine["stroke"], pending["last"][0]]
        same_step = bool(points) and int(points[-1][0] / STEP_HOURS + 1e-6) == int(t / STEP_HOURS + 1e-6)
        if spec.step == "lowest":
            if same_step:
                if point[1] < points[-1][1]:
                    points[-1] = point  # the lowest report in each step
                return  # assessed once its step is complete
            complete = points[-CONTEXT:]
            points.append(point)
        else:
            if same_step:
                points[-1] = point  # the last stroke in each step
            else:
                points.append(point)
            complete = points
        del points[:-CONTEXT]
        if self.trace and self.sink is self.store and complete:
            self.trace(source, complete, pending)
        if len(complete) < MIN_POINTS:
            return
        sign = -1 if spec.below else 1  # falling to the limit: the negated series rising to it
        series = [(p[0] - complete[0][0], sign * p[1]) for p in complete]
        result = self._model(("assess", source, pending["last"][0]),
                             lambda: assess(series, sign * spec.limit, self.forecaster, threshold=self.threshold))
        warns = {"trend": result["trend"]["warn"], "chronos": bool(result["chronos"] and result["chronos"]["warn"])}
        tracks = machine["tracks"]
        if any(warns.values()) and self.likely_causes is not None:
            if not any(track["open"] is not None for track in tracks.values()):
                machine["causes"], machine["unfamiliar"] = self._model(
                    ("causes", source, pending["last"][0]), self._likely_causes, source, pending["last"][0])
            if machine.get("unfamiliar") or machine["causes"] and not any(gradual(c["cause"])
                                                                          for c in machine["causes"]):
                # Unfamiliar (no known cause fits) or a sudden or random cause: no gradual known cause, so no
                # advance warning is possible.
                warns = dict.fromkeys(warns, False)
        causes = machine["causes"]
        named = next((c for c in causes or () if gradual(c["cause"])), None)
        payload = {"signal": spec.signal, "unit": spec.unit, "limit": spec.limit, "value": machine["stroke"],
                   "line_speed": machine["speed"], "machine_at": pending["key"],
                   "horizon_hours": HORIZON_HOURS, "near_hours": NEAR_HOURS, "threshold": self.threshold,
                   "trend_hours": result["trend"]["hours"], "trend_window_hours": TREND_HOURS,
                   "chronos": result["chronos"] and {k: result["chronos"][k] for k in
                                                     ("median_hours", "range_hours", "chance")},
                   "forecaster": self.forecaster.title if self.forecaster else None,
                   "likely_causes": causes,
                   "sop": self.sop(named["cause"], named["station"]) if named and self.sop else None,
                   "last_observation_id": pending["last"][0]}
        window = [p for p in complete if p[0] >= t - TREND_HOURS - 1e-9] or complete[-1:]
        for method, model in self.models.items():
            track = tracks.setdefault(method, {"open": None, "misses": 0, "payload": None})
            if warns[method]:
                track["misses"] = 0
                if track["open"] is None:
                    track["first_machine_at"] = pending["key"]
                    track["open"] = self.sink.open(KIND, model, source, pending["endpoint"], spec.signal,
                                                    pending["first"][1], window[0][2], payload)
                track["payload"] = payload | {"method": method, "first_machine_at": track["first_machine_at"]}
                self.sink.update(track["open"], pending["last"][0], track["payload"])
            elif track["open"] is not None:
                track["misses"] += 1
                if track["misses"] == 1:
                    track["first_miss"] = pending["first"][1]
                if track["misses"] >= MISSES:
                    self.sink.update(track["open"], track["payload"]["last_observation_id"],
                                      track["payload"] | {"closed_by": "recovered"}, ended_at=track["first_miss"])
                    track.update(open=None, misses=0, payload=None)

    def _likely_causes(self, source, observation_id):
        from .likely_causes import history_from_evidence
        """(likely causes, unfamiliar?) named from the evidence up to this observation; (None, False) without any."""
        history = history_from_evidence(self.db, source, observation_id)
        if not history:
            return None, False
        named = self.likely_causes.name(history, source)
        return named["causes"], bool((named.get("unfamiliar") or {}).get("flag"))


def monitor(evidence_path, inference_path, options, interval=0.25):
    """A Watcher on a server thread (`options`: forecaster, threshold, likely_causes, sop)."""
    from .baseline import Monitor
    return Monitor(evidence_path, inference_path, options, interval,
                   evaluator=lambda evidence, inferences, given: Watcher(evidence, inferences, **given),
                   name="embodiq-early-warning", label="Early warning")


# ---- Read API: what the tile, the overview and the incident episode show -----------------------------------------

def _h(hours):
    return f"{hours:.1f}".removesuffix(".0")


def _method(inference):
    return "straight-line trend" if inference["model"]["id"] == TREND_ID else inference["payload"].get("forecaster")


def chance_text(chance):
    """A Chronos chance as shown (K1, K11): read off its 10th-90th percentiles, it cannot go below 10% or above 90%,
    so the floor shows "<10%" and the cap "≥90%"."""
    if chance <= LEVELS[0] + 1e-9:
        return "<10%"
    if chance >= LEVELS[-1] - 1e-9:
        return "≥90%"
    return f"{round(chance * 100)}%"


def _chances(chronos, horizon, near):
    """What the Chronos chance is (K1, #73): the largest single-step chance of a timeout up to each horizon, read off
    the quantiles, not the chance of one at any point within it (that is at least as large)."""
    chance = chronos["chance"]
    return (f"largest single-step chance within {near} h: {chance_text(chance[str(near)])}, within {horizon} h: "
            f"{chance_text(chance[str(horizon)])} {NOT_CALIBRATED}")


def _chronos_text(chronos, horizon, near):
    """Chronos's estimate as shown beside the straight line: median, 10-90% range and chances, marked not
    calibrated."""
    if chronos is None:
        return "Chronos off"
    low, high = (f"{_h(h)} h" if h is not None else f"> {horizon} h" for h in chronos["range_hours"])
    median_text = f"~{_h(chronos['median_hours'])} h" if chronos["median_hours"] is not None else f"> {horizon} h"
    return f"Chronos median {median_text} (10–90%: {low} to {high}), {_chances(chronos, horizon, near)}"


def method_label(warning):
    """One method's warning as shown on its own (an incident episode lists each): the straight line's estimate, or
    Chronos's, named a comparison and marked not calibrated."""
    p = warning["payload"]
    if warning["model"]["id"] == TREND_ID:
        return f"Early warning · timeouts in ~{_h(p['trend_hours'])} h on the straight-line trend"
    chronos, horizon, near = p["chronos"], p["horizon_hours"], p["near_hours"]
    when = f"in ~{_h(chronos['median_hours'])} h" if chronos["median_hours"] is not None else f"within {horizon} h"
    return f"Chronos forecast (comparison) · timeouts likely {when}, {_chances(chronos, horizon, near)}"


def warning_view(warnings):
    """One station's early warnings (one per method that warns, same series) as one view. The straight-line trend
    is the headline (owner decision Q3, 2026-11-22); Chronos is shown beside it, as a comparison, its chance marked
    not calibrated. When only Chronos warns, the headline still states the straight-line estimate first. Which
    methods open a warning is unchanged (#62)."""
    warnings = sorted(warnings, key=lambda w: w["model"]["id"] != TREND_ID)  # the straight line first
    first = warnings[0]
    p = first["payload"]
    chronos, trend = p["chronos"], p["trend_hours"]
    horizon, near = p["horizon_hours"], p["near_hours"]
    trend_text = f"~{_h(trend)} h" if trend is not None else "not rising"
    if first["model"]["id"] == TREND_ID:
        label = method_label(first)
    else:
        label = (f"Early warning · straight-line trend: {trend_text} (no warning) · Chronos forecast warns "
                 "(comparison, not calibrated)")
    detail = (f"Straight-line trend over the last {p['trend_window_hours']} h: {trend_text} · beside it, for "
              f"comparison: {_chronos_text(chronos, horizon, near)}")
    cause = None
    if p["likely_causes"] is not None:
        gradual_causes = [c for c in p["likely_causes"] if gradual(c["cause"])]
        named = " or ".join(c["name"] for c in gradual_causes) or "not named"
        sop = p["sop"]
        cause = (f"Likely cause: {named} · SOP to plan: " +
                 (f"{sop['title']} v{sop['version']}" if sop else "none tagged for this cause yet"))
    methods = [_method(w) for w in warnings]
    titles = " and ".join(w["model"].get("title") or w["model"]["id"] for w in warnings)
    return {"source": first["source"], "signal": p["signal"], "label": label, "detail": detail, "cause": cause,
            "sop": p["sop"], "likely_causes": p["likely_causes"], "methods": methods,
            "since": min(w["started_at"] for w in warnings), "value": p["value"], "limit": p["limit"],
            "unit": p["unit"], "line_speed": p["line_speed"], "trend_hours": trend, "chronos": chronos,
            "threshold": p["threshold"], "first_machine_at": min(w["payload"]["first_machine_at"] for w in warnings),
            "models": [w["model"] for w in warnings], "ids": [w["id"] for w in warnings],
            "evidence": {"first_observation_id": min(w["evidence"]["first_observation_id"] for w in warnings),
                         "last_observation_id": max(w["evidence"]["last_observation_id"] for w in warnings)},
            "inference": f"forecast of the stroke times by {titles}; not a reported state"}


def watcher_state(inference_path):
    """How the early warning ran: {"read_up_to", "forecaster": {id, title} | None, "threshold"}; None before it
    read any observation."""
    from contextlib import closing
    from .store import connect_readonly, has_table
    if not inference_path or not Path(inference_path).exists():
        return None
    with closing(connect_readonly(inference_path)) as db:
        row = db.execute("SELECT observation_id, state_json FROM consumers WHERE id=?",
                         (CONSUMER,)).fetchone() if has_table(db, "consumers") else None
    if not row or not row[0]:
        return None
    state = json.loads(row[1])
    return {"read_up_to": row[0], "forecaster": state.get("forecaster"), "threshold": state.get("threshold")}


def open_warnings(inference_path, source=None):
    """source -> the early warning that holds now, for every station with one."""
    from .inferences import read_inferences
    if not inference_path:
        return {}
    by_source = {}
    for warning in read_inferences(inference_path, kind=KIND, source=source, open_only=True, limit=100):
        by_source.setdefault(warning["source"], []).append(warning)
    return {name: warning_view(found) for name, found in by_source.items()}


def forecast_metric(warnings):
    """The overview's forecast metric while the early warning runs."""
    methods = sorted({m for w in warnings.values() for m in w["methods"]}, key=lambda m: m != "straight-line trend")
    names = " and ".join("Chronos" if m != "straight-line trend" else m for m in methods)
    count = len(warnings)
    label = f"{count} early warning{'s' * (count != 1)} · {names}" if count else "No early warning holds"
    return {"state": "warning" if count else "none", "warnings": count, "label": label}


def _hours_between(earlier, later):
    from .store import instant
    one, two = instant(earlier), instant(later)
    return round((two - one).total_seconds() / 3600, 2) if one and two else None


def for_incident(inference_path, incident, likely=None):
    """What the early warning said before this incident episode: the warnings its fault report ended, with how
    far ahead each warned, or why there was none. `likely`: the episode's likely-causes view, if named."""
    from .inferences import read_inferences
    rows = {r["row_id"] for r in incident.get("references", []) if r["kind"] == "observation"}
    ended = [w for w in read_inferences(inference_path, kind=KIND, source=incident.get("source"), limit=100000)
             if w["payload"].get("fault_observation_id") in rows] if rows and Path(inference_path).exists() else []
    if ended:
        # The straight line first (owner decision Q3); Chronos beside it, as a comparison.
        warnings = sorted(({"method": _method(w), "model": w["model"], "label": method_label(w),
                            "detail": warning_view([w])["detail"], "since": w["started_at"],
                            "lead_hours": _hours_between(w["payload"]["first_machine_at"],
                                                         w["payload"]["fault_machine_at"])} for w in ended),
                          key=lambda w: w["method"] != "straight-line trend")
        ahead = " · ".join(f"{w['method']} {_h(w['lead_hours'])} h ahead" for w in warnings)
        return {"state": "warned", "label": f"Early warning before this incident · {ahead}",
                "detail": warning_view(ended)["detail"], "warnings": warnings, "sop_checks": False}
    causes = likely["causes"] if likely else None
    if likely and (likely.get("unfamiliar") or {}).get("flag"):
        return {"state": "not_possible", "label": "No advance warning possible · no gradual known cause fits",
                "detail": "The evidence fits no known cause, so there is no known trend to forecast.",
                "warnings": [], "sop_checks": False}
    if causes is not None and not any(gradual(c["cause"]) for c in causes):
        if any(c["cause"] == "B" for c in causes):
            return {"state": "not_possible", "label": "No advance warning possible · the likely cause is sudden",
                    "detail": "A sudden cause gives no trend to forecast. Run the immediate SOP checks in the "
                              "response plan.", "warnings": [], "sop_checks": True}
        return {"state": "not_possible", "label": "No advance warning possible · no gradual known cause fits",
                "detail": "Random timeouts give no trend to forecast.", "warnings": [], "sop_checks": False}
    return {"state": "none", "label": "No early warning before this incident", "detail": None, "warnings": [],
            "sop_checks": False}
