"""TSPulse health score: how unlike healthy runs a station's recent signals look, beside the healthy-baseline bands.

TSPulse r1 (IBM granite-tsfm, Apache-2.0, ~1 M parameters) is a time-series foundation model. It runs on this
machine from local files only (ADR 0005); `python -m embodiq setup-tspulse` downloads its weights once.

How a station is scored, once per sample (all reports of one source timestamp):
1. Each scored signal (the banded signals, `baseline.banded_signals`) is put in units of its healthy spread at the
   current line speed: (value − healthy median) / healthy MAD, from the #49 bands. This removes the line speed.
2. The last `CONTEXT` scored samples of each signal form a window (shorter ones are left-padded and masked).
3. The model seam `errors(windows)` returns per window three squared errors on the newest values: time
   reconstruction of the masked last patch, FFT reconstruction of it, and the one-step forecast.
4. Each error is divided by the highest error that mode reached on any healthy run (calibration, seeds 1–12).
   The health score is the largest ratio, so 1 is the highest any healthy run reached.
The demo's model is loaded the vendor's way (`MASK_TYPE` "user", as the fair setup, P56): nothing is hidden at
random, so a window scores and fingerprints the same every call.
A sample is scored only while the station reports Running with no fault code, after `WARMUP` scored samples.
Every score is a "health_score" inference; `PERSIST` scores above 1 in a row open a "deviation" under model id
"tspulse", which closes once `PERSIST` scores in a row are back at or below 1. Both are inferences (ADR 0001).

The seam (`errors`, `embed`) takes plain lists. `TSPulseScorer` is the real model; tests use a fake.
`fingerprint` / `incident_fingerprint` give the TSPulse embedding of an incident episode's signals (#58).
"""

from contextlib import closing
import hashlib
import json
import math
from pathlib import Path

from .baseline import SPEED, Condition, Monitor as _Monitor, banded_signals, healthy_bands, score_short
from .fault_scenarios import load_scenario
from .inferences import InferenceStore, latest_inference
from .model_files import Unavailable as _Unavailable, Weights
from .packaging import STATIONS, play
from .simulators import simulator as _simulator
from .store import connect_readonly, has_table

MODEL_ID, KIND = "tspulse", "health_score"
CONTEXT, PATCH, WARMUP, PERSIST = 512, 8, 16, 3
MODES = ("time", "fft", "forecast")
CALIBRATION_SEEDS = tuple(range(1, 13))
METHOD = "tspulse-health-1"  # change when the scoring method changes, so cached limits are refit
REPO = "ibm-granite/granite-timeseries-tspulse-r1"
REVISION = "2e64fcdc2a06d3565dfadaf0065c0ab5055f80f2"
FILES = {"config.json": (3521, "e33230f47c91dfe4e848ee743924a62a26f710fe7f194566d92835f27c1c6d8b"),
         "model.safetensors": (4374640, "57fa03b67d1473a7253ac37801b24c391d1fa931395db986743e2f59e556b9ac")}
LIMITS_FILE = "embodiq-healthy-limits-user-mask.json"  # own name: older code (random mask) keeps its own cache
MASK_TYPE = "user"  # the vendor notebooks' loading (P56); the checkpoint's own var_hybrid hides a random 70 % in eval
SETUP = "uv run --group tspulse python -m embodiq setup-tspulse"


class Unavailable(_Unavailable):
    """TSPulse cannot run here; the message says what is missing and how to set it up."""


WEIGHTS = Weights("TSPulse", REPO, REVISION, FILES, "EMBODIQ_TSPULSE_DIR", "data/models/tspulse-r1", SETUP, "tspulse",
                  Unavailable)


# The revision the model card recommends for similarity search (#72, K4): same repo, its own pinned files (4.3 MB).
DUALHEAD = Weights("TSPulse dual-head", REPO, "b12164578f7b893ada0028c00d292ba10383d25a",
                   {"config.json": (3522, "4a09cdf00f3146a932954cf5a47ff0e767224de1dce8ae456e73d56bbec81621"),
                    "model.safetensors": (4305624, "b9332ae796ec7c313f991ed32dbec62c29a8e673281decb7308f955bdda7aae0")},
                   "EMBODIQ_TSPULSE_DUALHEAD_DIR", "data/models/tspulse-r1-dualhead",
                   "uv run --group tspulse python -m embodiq setup-tspulse --revision dualhead", "tspulse", Unavailable)
REVISIONS = {"main": WEIGHTS, "dualhead": DUALHEAD}


def model_dir(directory=None, revision="main"):
    return REVISIONS[revision].directory(directory)


def channels(simulator=None):
    """source -> its scored signals, in report order (on the named simulated cell; default legacy)."""
    out = {}
    for source, signal in banded_signals(simulator):
        out.setdefault(source, []).append(signal)
    return out


class TSPulseScorer:
    """The real model at the seam, from local files only. `revision` "main" (hybrid all-head, the card's pick for
    anomaly detection) or "dualhead" (the card's pick for similarity search, #72); `embedding` "backbone" (the
    register tokens of the backbone, as #58 built case memory) or "decoder" (the vendor helper's default,
    `get_embeddings(component="decoder", mode="register")`); `mask_type` None keeps the checkpoint's own ("var_hybrid":
    in eval it still hides a random 70 % of every window and ignores the mask given, so scores vary call to call), or
    "user", as the vendor's notebooks load it: only the points the caller marks unobserved are hidden (#72)."""

    def __init__(self, directory=None, revision="main", embedding="backbone", mask_type=None):
        weights = REVISIONS[revision]
        directory = weights.check(directory)
        try:
            import torch
            from tsfm_public.models.tspulse import TSPulseForReconstruction
        except ImportError as error:
            raise weights.missing_runtime(error, "granite-tsfm") from None
        self.torch = torch
        extra = {"mask_type": mask_type} if mask_type else {}
        self.model = TSPulseForReconstruction.from_pretrained(str(directory), local_files_only=True, **extra).eval()
        self.id, self.version = REPO, weights.version + (f"-{mask_type}-mask" if mask_type else "")
        self.revision, self.embedding, self.mask_type = revision, embedding, mask_type
        self.title = "IBM granite TSPulse r1" + ("" if revision == "main" else f" ({revision})") + \
            ("" if embedding == "backbone" else f", {embedding} embeddings") + \
            (f", {mask_type} mask" if mask_type else "")
        self.registers = self.model.config.patch_register_tokens
        self.width = self.model.config.d_model

    def _tensors(self, windows, hide_last):
        values, masks = [], []
        for window in windows:
            pad = CONTEXT - len(window)
            values.append([window[0]] * pad + list(window))
            mask = [False] * pad + [True] * len(window)
            if hide_last:
                mask[-PATCH:] = [False] * PATCH
            masks.append(mask)
        torch = self.torch
        return torch.tensor(values, dtype=torch.float32).unsqueeze(-1), torch.tensor(masks).unsqueeze(-1)

    def _forward(self, values, masks):
        with self.torch.no_grad():
            return self.model(past_values=values, past_observed_mask=masks)

    def errors(self, windows, batch=256):
        out = []
        for i in range(0, len(windows), batch):
            chunk = windows[i:i + batch]
            values, masks = self._tensors(chunk, hide_last=True)
            seen = self._forward(values, masks)
            newest = values[:, -PATCH:, 0]
            time = ((seen["reconstruction_outputs"][:, -PATCH:, 0] - newest) ** 2).mean(1)
            fft = ((seen["reconstructed_ts_from_fft"][:, -PATCH:, 0] - newest) ** 2).mean(1)
            before, masks = self._tensors([w[:-1] for w in chunk], hide_last=False)
            forecast = (self._forward(before, masks)["forecast_output"][:, 0, 0] - values[:, -1, 0]) ** 2
            out.extend(zip(time.tolist(), fft.tolist(), forecast.tolist()))
        return [list(e) for e in out]

    def embed(self, windows):
        """The register tokens of the backbone (`patch_register_tokens` × `d_model` values per window), or with
        `embedding` "decoder" the vendor helper's register embedding of the decoder."""
        values, masks = self._tensors(windows, hide_last=False)
        if self.embedding == "decoder":
            from tsfm_public.models.tspulse.utils.helpers import get_embeddings
            with self.torch.no_grad():
                found = get_embeddings(self.model, values, masks, component="decoder", mode="register")
            return found.reshape(len(windows), -1).tolist()
        hidden = self._forward(values, masks)["backbone_hidden_state"]
        return hidden.reshape(len(windows), -1, self.width)[:, -self.registers:, :].reshape(len(windows), -1).tolist()

    def ad_scores(self, windows, aggregation_length=64, batch=64):
        """The vendor anomaly pipeline's per-window scores (`TSPulseADUtility.compute_score`, granite-tsfm): each
        window is CONTEXT + 1 rows of C channel values, oldest first. Heads: "time" and "fft", the squared error of
        the patch-wise masked reconstruction over the context's last `aggregation_length` points; "forecast", the
        squared error of the one-step forecast of the newest row from the CONTEXT before it. Means over the points
        and channels, as the pipeline computes them; its stride-1 windows, smoothing and scaling are the caller's."""
        from tsfm_public.models.tspulse.utils.ad_helpers import TSPulseADUtility
        utility = TSPulseADUtility(self.model, mode=list(MODES), aggregation_length=aggregation_length)
        torch, out = self.torch, []
        for i in range(0, len(windows), batch):
            x = torch.tensor(windows[i:i + batch], dtype=torch.float32)
            b, length, channels = x.shape
            # Channel-independent (the checkpoint's "common_channel" mode, one input channel): each channel is its own
            # series; the mean over channels is the pipeline's mean over the channel axis.
            x = x.permute(0, 2, 1).reshape(b * channels, length, 1)
            with torch.no_grad():
                scores = utility.compute_score({"past_values": x[:, :-1, :], "future_values": x[:, -1:, :]})
            means = {mode: scores[mode].reshape(b, channels).mean(1) for mode in MODES}
            out += [{mode: float(means[mode][k]) for mode in MODES} for k in range(b)]
        return out


# ---- The vendor anomaly pipeline's scores, run causally (the benchmark's fair setup, #72; review T5) -------------
# Behind this interface: which heads TSPulse scores with, how they are smoothed, scaled and combined. Callers name
# a variant only as an opaque key from AD_VARIANTS.
AD_HEADS = MODES  # what `ad_scores` gives per window
AD_VARIANTS = ("ensemble", *AD_HEADS)  # in the order a caller tries them (the vendor default first)


def ad_head_scores(scorer, history, context, first, aggregation_length=64, smoothing_length=8, timed=None,
                   chunk=2048):
    """Per head, the score of each window ending at `history[i]` for i from `first` (window: the `context` rows
    before it and itself, oldest first): the vendor pipeline's `compute_score` at the `ad_scores` seam, made causal
    (each score at its window's newest point; the time and fft heads smoothed over the last `smoothing_length`
    scores, never later ones). `timed(call, count)` wraps each batch (a cost meter). Returns {head: numpy array}."""
    import numpy as np
    array = np.asarray(history, dtype=np.float32)
    raw = {head: [] for head in AD_HEADS}
    run = timed or (lambda call, count: call())
    for start in range(first, len(array), chunk):
        stop = min(start + chunk, len(array))
        windows = [array[i - context:i + 1].tolist() for i in range(start, stop)]
        for score in run(lambda: scorer.ad_scores(windows, aggregation_length), len(windows)):
            for head in raw:
                raw[head].append(score[head])
    out = {}
    for head, values in raw.items():
        values = np.asarray(values, dtype=float)
        if head != "forecast" and smoothing_length > 1:
            cumulative = np.concatenate([[0.0], np.cumsum(values)])
            idx = np.arange(len(values))
            values = (cumulative[idx + 1] - cumulative[np.maximum(0, idx + 1 - smoothing_length)]) / np.minimum(
                idx + 1, smoothing_length)
        out[head] = values
    return out


def ad_variants(heads, validation_heads, healthy):
    """Each head scaled 0-1 by its min and max over validation healthy scores, and their max ("ensemble"); a head
    with no validation healthy score is left out. `heads` / `validation_heads`: lists of {head: track with a numpy
    "score"}; `healthy(track)`: its validation healthy mask. Returns (variants per item, the scales used)."""
    import numpy as np
    scale = {}
    for head in AD_HEADS:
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
    return out, {head: [round(x, 6) for x in v] for head, v in scale.items()}


def _z(source, report, speed, index, signals):
    """The sample's signals in healthy spreads at this line speed, or None when one has no value or band."""
    out = []
    for signal in signals:
        band, value = index.get((source, signal, speed)), report.get(signal)
        if band is None or type(value) not in (int, float):
            return None
        out.append(round((value - band["median"]) / band["mad"], 4))
    return out


def _windows(history):
    """One window per signal from the scored history, or None while it is shorter than WARMUP."""
    if len(history) < WARMUP:
        return None
    return [[row[c] for row in history[-CONTEXT:]] for c in range(len(history[0]))]


def _band_index(bands):
    condition = Condition(bands["model"])
    return {(b["source"], b["signal"], condition.key(b)): b for b in bands["bands"]}


def calibrate_on(scorer, bands, scored, stretches):
    """source -> mode -> the highest error of that mode on any scored sample of the healthy stretches. `scored` is
    source -> its signals; each stretch is (source, [(report, condition value), ...]) of one unbroken healthy run,
    so no window spans a fault."""
    index = _band_index(bands)
    limits = {source: [0.0] * len(MODES) for source in scored}
    for source, samples in stretches:
        history, windows = [], []
        for report, condition in samples:
            z = _z(source, report, condition, index, scored[source])
            if z is not None:
                history.append(z)
                windows.extend(_windows(history) or [])
        for error in scorer.errors(windows) if windows else ():
            limits[source] = [max(a, b) for a, b in zip(limits[source], error)]
    return {source: dict(zip(MODES, (round(v, 6) for v in values))) for source, values in limits.items()}


def calibrate(scorer, bands, seeds=CALIBRATION_SEEDS, simulator=None):
    """source -> mode -> the highest error of that mode on any scored sample of the simulated healthy runs."""
    scored, scenario = channels(simulator), load_scenario("healthy")
    cell = _simulator(simulator) if simulator else None
    stretches = []
    for seed in seeds:
        runs = {source: [] for source in scored}
        for sample in (cell.play if cell else play)(scenario, seed):
            for station, report in sample["stations"].items():
                source = STATIONS[station]["source"]
                if source in scored and report.get("Running") is True and not report.get("FaultCode"):
                    runs[source].append((report, report.get(SPEED)))
        stretches += list(runs.items())
    return calibrate_on(scorer, bands, scored, stretches)


class Health:
    """A scorer, the bands it normalizes with, and its healthy limits: everything one health score needs. By
    default the simulated packaging cell's: its stations' banded signals (`channels`), bands and calibration
    seeds. A public dataset (#66) passes its own `scored` signals (source -> signals), bands, limits (`calibrate_on`)
    and a line saying what they were calibrated on."""

    def __init__(self, scorer, bands=None, limits=None, scored=None, calibration=CALIBRATION_SEEDS):
        self.scorer, self.bands = scorer, bands or healthy_bands()
        self.limits = limits or calibrate(scorer, self.bands)
        zero = [f"{source} {mode}" for source, modes in self.limits.items() for mode, limit in modes.items()
                if not limit > 0]
        if zero:  # its errors could not be scaled: refuse visibly rather than score them as 0
            raise Unavailable(f"TSPulse healthy limit is 0 for {', '.join(zero)} (no healthy run moved it); refit "
                              f"the limits: {SETUP}")
        self.channels = scored or channels()
        self.units = {(b["source"], b["signal"]): b["unit"] for b in self.bands["bands"]}
        self.condition = Condition(self.bands["model"])
        params = {"scorer": {"id": scorer.id, "version": scorer.version}, "method": METHOD,
                  "bands_version": self.bands["model"]["version"], "context": CONTEXT, "patch": PATCH,
                  "warmup": WARMUP, "persist": PERSIST, "modes": MODES, "calibration_seeds": calibration,
                  "signals": self.channels, "limits": self.limits}
        version = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]
        self.model = {"id": MODEL_ID, "version": version, "title": f"TSPulse health score · {scorer.title}",
                      "persist": PERSIST, "params": params}

    def score(self, source, windows):
        """(score, signal index, mode) of the newest sample: the largest error over its healthy limit."""
        return self.scores([(source, windows)])[0]

    def scores(self, items):
        """`score` for many (source, windows) samples, asking the scorer once for all their windows (P5)."""
        flat = [window for _, windows in items for window in windows]
        errors, out, i = self.scorer.errors(flat) if flat else [], [], 0
        for source, windows in items:
            limits, mine = self.limits[source], errors[i:i + len(windows)]
            i += len(windows)
            out.append(max((error / limits[mode], c, mode)  # every limit is above 0 (checked when built)
                           for c, errors_c in enumerate(mine) for mode, error in zip(MODES, errors_c)))
        return out


def calibration_key(scorer, bands):
    return hashlib.sha256(json.dumps([METHOD, scorer.id, scorer.version, bands["model"]["version"], CONTEXT, PATCH,
                                      WARMUP, CALIBRATION_SEEDS]).encode()).hexdigest()[:16]


def load(directory=None, calibrate_if_missing=True, simulator=None):
    """The real TSPulse health model from local files. Healthy limits are cached beside the weights (the setup step
    writes them; a missing cache is refit here, about 20 s). `simulator` names the simulated cell its bands and
    limits come from (default legacy; another simulator keeps its own limits file). Raises Unavailable."""
    directory = model_dir(directory)
    other = simulator not in (None, "legacy")
    scorer, bands = TSPulseScorer(directory, mask_type=MASK_TYPE), healthy_bands(simulator)
    key = calibration_key(scorer, bands)
    cache = directory / (LIMITS_FILE.replace(".json", f"-{simulator}.json") if other else LIMITS_FILE)
    try:
        cached = json.loads(cache.read_text())
        limits = cached["limits"] if cached.get("key") == key else None
    except (OSError, ValueError, KeyError):
        limits = None
    if limits is None:
        if not calibrate_if_missing:
            raise Unavailable(f"TSPulse healthy limits not fitted in {directory}; run: {SETUP}")
        limits = calibrate(scorer, bands, simulator=simulator if other else None)
        try:
            cache.write_text(json.dumps({"key": key, "limits": limits}, indent=1))
        except OSError:
            pass
    if other:
        return Health(scorer, bands, limits, scored=channels(simulator))
    return Health(scorer, bands, limits)


class Sampler:
    """Groups one source's reports into samples (one source timestamp each) and keeps its scored history.
    Its state is a plain dict so a consumer can store it."""

    def __init__(self, health, source, state):
        self.health, self.source, self.state = health, source, state
        self.index = _band_index(health.bands)
        state.setdefault("running", None), state.setdefault("fault", None), state.setdefault("speed", None)
        state.setdefault("last", {}), state.setdefault("history", []), state.setdefault("pending", None)

    def feed(self, row):
        """Take one observation row; returns the sample it completed, if any (see `complete`)."""
        state, done = self.state, None
        key = row["source_timestamp"] or row["received_at"]
        if state["pending"] and state["pending"]["key"] != key:
            done = self.complete()
        if state["pending"] is None:
            state["pending"] = {"key": key, "first": [row["id"], row["received_at"]], "endpoint": row["endpoint"]}
        state["pending"]["last"] = [row["id"], row["received_at"]]
        usable = row["status_code"] is not None and row["status_code"] >> 30 == 0
        value = json.loads(row["value_json"]) if usable else None
        if not self.health.condition.note(state, row["signal"], value, row["source_timestamp"]):
            state["last"][row["signal"]] = value
        return done

    def complete(self):
        """Close the pending sample. Returns it with its windows when it was scored-ready, else None."""
        state, pending = self.state, self.state["pending"]
        state["pending"] = None
        if pending is None or not self.health.condition.judged(state):
            return None
        condition = self.health.condition.value(state, pending["key"])
        z = _z(self.source, state["last"], condition, self.index, self.health.channels[self.source])
        if z is None:
            return None
        state["history"].append(z)
        del state["history"][:-CONTEXT]
        windows = _windows(state["history"])
        return windows and {**pending, "windows": windows, "values": dict(state["last"]), "speed": state["speed"]}


class HealthEvaluator:
    """Scores observations after its cursor and writes health scores and deviations. One `step` scores its batch
    with no lock held, then writes it in one transaction: inferences and the cursor move together."""

    def __init__(self, evidence_path, inference_path, health):
        self.evidence_path, self.health = evidence_path, health
        self.model = (MODEL_ID, health.model["version"])
        self.store = InferenceStore(inference_path)
        self.store.register_model(*self.model, KIND, health.model["title"], health.model["params"])

    def close(self):
        self.store.close()

    def step(self, limit=2000):
        """Score up to `limit` new observations. Returns how many were read."""
        if not Path(self.evidence_path).exists():
            return 0
        cursor, state = self.store.consumer(MODEL_ID)
        if state.get("version") != self.model[1]:
            cursor, state = 0, {"version": self.model[1], "machines": {}, "tracks": {}}
        with closing(connect_readonly(self.evidence_path)) as db:
            if not has_table(db, "observations"):
                return 0
            rows = db.execute("SELECT id, source, endpoint, signal, value_json, status_code, source_timestamp, "
                              "received_at FROM observations WHERE id > ? ORDER BY id LIMIT ?",
                              (cursor, limit)).fetchall()
        if not rows:
            return 0
        # Score first, with no lock held: the model is slow, and other workers write to this store meanwhile.
        ready = []
        for row in rows:
            if row["source"] in self.health.channels:
                sampler = Sampler(self.health, row["source"], state["machines"].setdefault(row["source"], {}))
                sample = sampler.feed(row)
                if sample:
                    ready.append((row["source"], sample))
        # One call to the model for the whole batch's windows (P5: one window set per sample was slow).
        results = self.health.scores([(source, sample["windows"]) for source, sample in ready])
        scored = [(source, sample, result) for (source, sample), result in zip(ready, results)]
        # Then write the batch in one short transaction.
        with self.store.transaction():
            for source, sample, result in scored:
                self._record(source, sample, result, state["tracks"])
            self.store.advance(MODEL_ID, rows[-1]["id"], state)
        return len(rows)

    def _record(self, source, sample, result, tracks):
        score, c, mode = result
        signal = self.health.channels[source][c]
        (first_id, first_at), (last_id, last_at) = sample["first"], sample["last"]
        unit = self.health.units[(source, signal)]
        payload = {"score": round(score, 3), "limit": 1, "mode": mode, "signal": signal, "unit": unit,
                   "value": sample["values"][signal], "line_speed": sample["speed"], "last_observation_id": last_id}
        scored = self.store.open(KIND, self.model, source, sample["endpoint"], signal, first_at, first_id, payload)
        self.store.update(scored, last_id, payload, ended_at=last_at)
        track = tracks.setdefault(source, {"out": 0, "back": 0, "first": None, "returned": None, "open": None,
                                           "payload": None})
        if score <= 1:
            track["out"], track["first"] = 0, None
            if track["open"] is not None:
                track["back"] += 1
                if track["back"] == 1:
                    track["returned"] = first_at
                if track["back"] >= PERSIST:
                    self.store.update(track["open"], track["payload"]["last_observation_id"], track["payload"],
                                      ended_at=track["returned"])
                    track.update(open=None, back=0, returned=None, payload=None)
            return
        track["back"], track["returned"] = 0, None
        track["out"] += 1
        if track["first"] is None:
            track["first"] = [first_id, first_at, signal]
        previous = track["payload"]
        payload = {**payload, "peak": max(payload["score"], previous["peak"] if previous else 0)}
        if track["open"] is not None:
            payload |= {key: previous[key] for key in ("declared_at", "declared_observation_id") if key in previous}
            track["payload"] = payload
            self.store.update(track["open"], last_id, payload)
        elif track["out"] >= PERSIST:
            opened_id, opened_at, opened_signal = track["first"]
            # Declared at the PERSIST-th high score: from then on the board can show it.
            payload |= {"declared_at": last_at, "declared_observation_id": last_id}
            track["payload"] = payload
            track["open"] = self.store.open("deviation", self.model, source, sample["endpoint"], opened_signal,
                                            opened_at, opened_id, payload)
            self.store.update(track["open"], last_id, payload)


class Monitor(_Monitor):
    """Runs a HealthEvaluator on a server thread."""

    def __init__(self, evidence_path, inference_path, health, interval=0.25):
        super().__init__(evidence_path, inference_path, health, interval, evaluator=HealthEvaluator,
                         name="embodiq-tspulse", label="TSPulse health score")


def _number(value, decimals=2):
    return f"{round(value, decimals):g}"


def health_view(inference):
    """A stored health score as the tile and the incident show it, labelled as an inference."""
    from .live_board import clock
    p = inference["payload"]
    label = (f"TSPulse health score {_number(p['score'], 1)} (healthy runs ≤ 1) at {clock(inference['started_at'])}"
             f", most unusual {p['signal']} {_number(p['value'])} {p['unit']}")
    return {"id": inference["id"], "score": p["score"], "limit": p["limit"], "mode": p["mode"],
            "signal": p["signal"], "unit": p["unit"], "value": p["value"], "line_speed": p["line_speed"],
            "at": inference["started_at"], "label": label, "short_label": score_short(p["score"]),
            "inference": inference["model"].get("title") or inference["model"]["id"],
            "model": inference["model"], "evidence": inference["evidence"]}


def health_score_at(inference_path, source, moment=None):
    """A machine's latest health score (begun by `moment`, when given), as shown; None when it has none."""
    if source is None:
        return None
    latest = latest_inference(inference_path, KIND, source, moment)
    return latest and health_view(latest)


def fingerprint(evidence_path, source, until_observation_id, health):
    """The TSPulse embedding of a source's scored signals up to an observation: one vector, the embedding of each
    signal's window in turn. None when fewer than WARMUP samples were scored by then."""
    if source not in health.channels:
        return None
    with closing(connect_readonly(evidence_path)) as db:
        rows = db.execute("SELECT id, source, endpoint, signal, value_json, status_code, source_timestamp, "
                          "received_at FROM observations WHERE source=? AND id <= ? ORDER BY id",
                          (source, until_observation_id)).fetchall()
    sampler, first, last = Sampler(health, source, {}), None, None
    for row in rows:
        sampler.feed(row)
        first, last = first or row["id"], row["id"]
    sampler.complete()
    windows = _windows(sampler.state["history"])
    if windows is None:
        return None
    vector = [v for embedding in health.scorer.embed(windows) for v in embedding]
    return {"model": {"id": MODEL_ID, "version": health.model["version"]}, "source": source,
            "signals": health.channels[source], "vector": [round(v, 6) for v in vector],
            "samples": len(sampler.state["history"]),
            "evidence": {"first_observation_id": first, "last_observation_id": last}}


def incident_fingerprint(evidence_path, incident, health):
    """An incident episode's fingerprint, anchored to its first supporting report (`workflow.detail` shape)."""
    anchor = next((ref["row_id"] for ref in incident.get("references", []) if ref["kind"] == "observation"), None)
    return anchor and fingerprint(evidence_path, incident["source"], anchor, health)


def samples_fingerprint(samples, source, health):
    """The same fingerprint from played samples (generated incidents, to calibrate case memory): the source's
    Running, fault-free samples, scored as `Sampler` does, up to the last sample."""
    if source not in health.channels:
        return None
    index, history = _band_index(health.bands), []
    for sample in samples:
        for station, report in sample["stations"].items():
            if STATIONS[station]["source"] != source or report.get("Running") is not True or report.get("FaultCode"):
                continue
            z = _z(source, report, report.get(SPEED), index, health.channels[source])
            if z is not None:
                history.append(z)
    windows = _windows(history[-CONTEXT:])
    if windows is None:
        return None
    vector = [v for embedding in health.scorer.embed(windows) for v in embedding]
    return {"model": {"id": MODEL_ID, "version": health.model["version"]}, "source": source,
            "signals": health.channels[source], "vector": [round(v, 6) for v in vector], "samples": len(history)}


def similarity(a, b):
    """Cosine similarity of two fingerprints of the same model version and signals."""
    if (a["model"], a["signals"]) != (b["model"], b["signals"]):
        raise ValueError("Fingerprints of different models or signals are not comparable")
    dot = sum(x * y for x, y in zip(a["vector"], b["vector"]))
    size = math.sqrt(sum(x * x for x in a["vector"])) * math.sqrt(sum(y * y for y in b["vector"]))
    return dot / size if size else 0.0
