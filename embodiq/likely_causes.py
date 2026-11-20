"""Likely causes: the short list of known causes the evidence supports for one fault incident episode, with a stated
coverage (the chance the true cause is in the list). It is an inference, never an observation (ADR 0001).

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
   when its p-value is at least 1 - coverage, so for each true cause the list holds it at least `coverage` of the
   time (on incidents like the generated ones). Clear evidence gives one cause; unclear evidence gives more.
5. Measure on the last 20% (held out): coverage, share with one cause, share with two or fewer.

Known cause D (compressor pressure drop) acts on the shared air line. It is one cause shared by both pneumatic
stations: each station's incident episode lists it once, as the air line's, and names the other's episode.

`Namer` writes one "likely_causes" inference per fault incident episode on a pneumatic station (with its
`incident_id`); `for_incident` is the read API for later layers.
"""

from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import pickle
import random
import sqlite3
from threading import Event, Thread

from .fault_scenarios import KNOWN_CAUSES, parse_scenario
from .inferences import InferenceStore, read_inferences
from .packaging import PERIOD, PNEUMATIC, STATIONS, TIMEOUT_MS, TRANSFER_TIMEOUT, play
from .store import connect_readonly, has_table, instant

MODEL_ID = "likely-causes"
KIND = "likely_causes"
TITLE = "Likely causes · gradient-boosted trees with class-conditional conformal sets"
DEFAULT_COVERAGE = 0.9
DEFAULT_DIR = Path("data/models/likely-causes")
DEFAULT_INCIDENTS = 10000
CAUSES = tuple(letter for letter, cause in KNOWN_CAUSES.items() if cause.trained)  # A-D; E is never trained
WINDOW_HOURS = 6  # machine hours of evidence before the timeout the features look at
DROPOUT = 0.25  # chance each optional sensor is missing from one generated incident
OPTIONAL = ("InletPressure", "HeaderPressure", "other station")
FEATURES = ("timeout_ms", "stroke_ratio", "early_ratio", "slowdown", "scatter", "jump", "window_hours",
            "line_speed", "inlet_drop_bar", "header_drop_bar", "other_ratio", "other_slowdown")
AIR_LINE = STATIONS["air-line"]["source"]
SOURCES = {STATIONS[name]["source"]: name for name in PNEUMATIC}
SHARED = {letter for letter, cause in KNOWN_CAUSES.items() if cause.stations == ("air-line",)}


class ModelMissing(LookupError):
    pass


def check_coverage(value):
    """Coverage as a fraction strictly between 0 and 1 (default 0.9)."""
    if type(value) not in (int, float) or not 0.5 <= value < 1:
        raise ValueError("Likely-causes confidence level must be at least 0.5 and below 1, such as 0.9")
    return float(value)


# ---- Healthy reference -------------------------------------------------------------------------------------------

def reference():
    """Healthy medians from the healthy-baseline bands (#49): stroke and inlet per station and line speed, header."""
    from .baseline import healthy_bands
    medians = {}
    for band in healthy_bands()["bands"]:
        medians.setdefault(band["source"], {}).setdefault(band["signal"], {})[str(band["line_speed"])] = band["median"]
    return medians


def _healthy(ref, source, signal, speed):
    values = ref.get(source, {}).get(signal, {})
    if str(speed) in values:
        return values[str(speed)]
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


def _strokes(history, source, ref):
    """Running strokes before the timeout since the station last started, as (t, stroke / healthy)."""
    signals = history.get(source, {})
    restarts = [t for t, value in signals.get("Running", ()) if value is True and t < 0]
    since = max([-WINDOW_HOURS, *restarts[-1:]])
    result = []
    for t, value in signals.get("StrokeTime", ()):
        if since - 1e-9 <= t < -1e-9 and _at(signals.get("Running"), t) is not False:
            healthy = _healthy(ref, source, "StrokeTime", _at(signals.get("LineSpeed"), t))
            if healthy and type(value) in (int, float):
                result.append((t, value / healthy))
    return result


def features(history, source, ref):
    """The FEATURES of one timeout on a pneumatic station, plus which optional sensors were missing."""
    signals = history.get(source, {})
    speed = _at(signals.get("LineSpeed"), 0)
    stroke = _at(signals.get("StrokeTime"), 0)
    strokes = _strokes(history, source, ref)
    ratios = [r for _, r in strokes]
    healthy = _healthy(ref, source, "StrokeTime", speed)
    last, early = _median(ratios[-3:]), _median(ratios[:3])
    diffs = [b - a for a, b in zip(ratios[-12:], ratios[-11:])]
    scatter = math.sqrt(sum(d * d for d in diffs) / len(diffs)) if len(diffs) >= 3 else math.nan
    values = {"timeout_ms": stroke - TIMEOUT_MS if type(stroke) in (int, float) else math.nan,
              "stroke_ratio": last, "early_ratio": early, "slowdown": last - early, "scatter": scatter,
              "jump": stroke / healthy - last if healthy and type(stroke) in (int, float) else math.nan,
              "window_hours": -strokes[0][0] if strokes else 0.0, "line_speed": speed or math.nan}
    missing = []
    inlet = [v for t, v in signals.get("InletPressure", ()) if t > -1][-3:]
    reference_inlet = _healthy(ref, source, "InletPressure", speed)
    values["inlet_drop_bar"] = reference_inlet - _median(inlet) if inlet and reference_inlet else math.nan
    if not inlet:
        missing.append("InletPressure")
    header = [v for t, v in history.get(AIR_LINE, {}).get("HeaderPressure", ()) if t > -1][-3:]
    reference_header = _healthy(ref, AIR_LINE, "HeaderPressure", None)
    values["header_drop_bar"] = reference_header - _median(header) if header and reference_header else math.nan
    if not header:
        missing.append("HeaderPressure")
    other = next((s for s in SOURCES if s != source), None)
    other_strokes = _strokes(history, other, ref) if other in history else []
    other_signals = history.get(other, {})
    other_stroke = _at(other_signals.get("StrokeTime"), 0)
    other_healthy = _healthy(ref, other, "StrokeTime", _at(other_signals.get("LineSpeed"), 0))
    if type(other_stroke) in (int, float) and other_healthy:
        values["other_ratio"] = other_stroke / other_healthy
        values["other_slowdown"] = (values["other_ratio"] - _median([r for _, r in other_strokes[:3]])
                                    if other_strokes else math.nan)
    else:
        values["other_ratio"] = values["other_slowdown"] = math.nan
        missing.append("other station")
    return [values[name] for name in FEATURES], missing


# ---- Generated incidents -----------------------------------------------------------------------------------------

def _scenario(rng, index):
    cause = rng.choice(CAUSES)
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


def generate(count, seed=0, ref=None):
    """`count` generated incident episodes: (features, cause letter, source). One played scenario gives one per
    station that timed out; scenarios that never time out are skipped."""
    rng, ref = random.Random(seed), ref or reference()
    rows, index = [], 0
    while len(rows) < count:
        index += 1
        scenario = _scenario(rng, index)
        step = rng.uniform(0.1, 0.3)
        samples = []
        for sample in play(scenario, run_seconds=min(3600, scenario["machine_hours"] / step * PERIOD)):
            samples.append(sample)
            if any(sample["stations"][name]["FaultCode"] == TRANSFER_TIMEOUT for name in PNEUMATIC):
                break
        last = samples[-1]
        timed_out = [n for n in PNEUMATIC if last["stations"][n]["FaultCode"] == TRANSFER_TIMEOUT]
        if not timed_out:
            continue
        since = -rng.uniform(0.6, WINDOW_HOURS) if rng.random() < 0.4 else None
        history = history_from_samples(samples, len(samples) - 1, since)
        for name in timed_out:
            source = STATIONS[name]["source"]
            dropped = {sensor for sensor in OPTIONAL if rng.random() < DROPOUT}
            view = {s: dict(signals) for s, signals in history.items()}
            if "InletPressure" in dropped:
                view[source].pop("InletPressure", None)
            if "HeaderPressure" in dropped:
                view.pop(AIR_LINE, None)
            if "other station" in dropped:
                for other in SOURCES:
                    if other != source:
                        view.pop(other, None)
            rows.append((features(view, source, ref)[0], scenario["faults"][0]["cause"], source))
    return rows[:count]


# ---- Training and calibration ------------------------------------------------------------------------------------

def classifier(seed=0):
    """The gradient-boosted tree learner. LightGBM would be a drop-in swap here (it needs libomp on macOS)."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    return HistGradientBoostingClassifier(max_iter=120, learning_rate=0.1, max_leaf_nodes=15, min_samples_leaf=30,
                                          l2_regularization=1.0, early_stopping=False, random_state=seed)


def nonconformity(probabilities):
    """Hinge nonconformity, 1 - p(cause), rounded to 0.01: near-certain incidents tie at 0, so a clear one is never
    left with an empty list. Coarser scores keep conformal coverage valid (only more conservative)."""
    import numpy as np
    return np.round(1 - probabilities, 2)


def _conformal(alphas, labels):
    from crepes import ConformalClassifier
    conformal = ConformalClassifier()
    conformal.fit(alphas, bins=labels)
    return conformal


def _p_values(conformal, probabilities):
    """Class-conditional p-values of every cause (columns in CAUSES order); hinge nonconformity 1 - p(cause)."""
    import numpy as np
    alphas = nonconformity(probabilities)
    return np.array([conformal.predict_p(alphas, np.full(len(alphas), index), smoothing=False)[:, index]
                     for index in range(len(CAUSES))]).T


def measure(p_values, labels, coverage):
    """Held-out measures at one coverage: coverage reached, share with one cause, two or fewer, empty, misses."""
    sets = p_values >= 1 - coverage
    sizes = sets.sum(axis=1)
    covered = sets[range(len(labels)), labels]
    n = len(labels)
    return {"coverage": round(coverage, 3), "incidents": n, "covered": round(float(covered.mean()) * 100, 1),
            "single": round(float((sizes == 1).mean()) * 100, 1),
            "two_or_fewer": round(float(((sizes >= 1) & (sizes <= 2)).mean()) * 100, 1),
            "empty": int((sizes == 0).sum()), "misses": int(n - covered.sum())}


def train(incidents=DEFAULT_INCIDENTS, seed=0, out=DEFAULT_DIR, log=None):
    """Generate, fit, calibrate and measure; write the model to `out`. Returns its card (no classifier)."""
    import numpy as np
    import sklearn
    ref = reference()
    say = log or (lambda message: None)
    say(f"Generating {incidents} incident episodes (known causes {', '.join(CAUSES)}; E left out)...")
    rows = generate(incidents, seed, ref)
    random.Random(seed).shuffle(rows)
    X = np.array([row[0] for row in rows], dtype=float)
    y = np.array([CAUSES.index(row[1]) for row in rows])
    fit_end, calibrate_end = int(len(rows) * 0.6), int(len(rows) * 0.8)
    say(f"Fitting on {fit_end}, calibrating on {calibrate_end - fit_end}, testing on {len(rows) - calibrate_end}...")
    learner = classifier(seed).fit(X[:fit_end], y[:fit_end])
    cal_p = learner.predict_proba(X[fit_end:calibrate_end])
    cal_alphas = nonconformity(cal_p[np.arange(len(cal_p)), y[fit_end:calibrate_end]])
    conformal = _conformal(cal_alphas, y[fit_end:calibrate_end])
    test_p = _p_values(conformal, learner.predict_proba(X[calibrate_end:]))
    test_y = y[calibrate_end:]
    card = {"id": MODEL_ID, "title": TITLE, "causes": list(CAUSES), "features": list(FEATURES),
            "window_hours": WINDOW_HOURS, "dropout": DROPOUT, "seed": seed, "reference": ref,
            "split": {"fit": fit_end, "calibrate": calibrate_end - fit_end, "test": len(rows) - calibrate_end},
            "counts": {c: int((y == i).sum()) for i, c in enumerate(CAUSES)},
            "sklearn": sklearn.__version__, "learner": type(learner).__name__,
            "calibration": {"alphas": [round(float(a), 6) for a in cal_alphas],
                            "labels": [int(v) for v in y[fit_end:calibrate_end]]},
            "test": {"p_values": [[round(float(p), 6) for p in row] for row in test_p],
                     "labels": [int(v) for v in test_y]}}
    blob = pickle.dumps(learner)
    card["version"] = hashlib.sha256(blob + json.dumps(card["calibration"]).encode()).hexdigest()[:12]
    card["measures"] = measure(test_p, test_y, DEFAULT_COVERAGE)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "model.pkl").write_bytes(blob)
    (out / "model.json").write_text(json.dumps(card))
    say(f"Held out at {DEFAULT_COVERAGE:.0%} confidence level (conformal coverage): {card['measures']}")
    say(f"Model {card['version']} written to {out}")
    return {key: value for key, value in card.items() if key not in ("calibration", "test")}


class LikelyCauses:
    """A trained model, loaded. `name(history, source)` gives the likely causes of one timeout."""

    def __init__(self, directory, coverage=DEFAULT_COVERAGE):
        import numpy as np
        import sklearn
        directory = Path(directory)
        if not (directory / "model.json").is_file() or not (directory / "model.pkl").is_file():
            raise ModelMissing(f"No likely-causes model in {directory}; run: python -m embodiq train-likely-causes "
                               f"--out {directory}")
        card = json.loads((directory / "model.json").read_text())
        if card.get("sklearn") != sklearn.__version__:
            raise ModelMissing(f"The likely-causes model in {directory} was trained with scikit-learn "
                               f"{card.get('sklearn')}, not {sklearn.__version__}; run: python -m embodiq "
                               f"train-likely-causes --out {directory}")
        self.card, self.coverage = card, check_coverage(coverage)
        self.learner = pickle.loads((directory / "model.pkl").read_bytes())
        self.conformal = _conformal(np.array(card["calibration"]["alphas"]), np.array(card["calibration"]["labels"]))
        self.version = card["version"]

    def held_out(self, coverage=None):
        import numpy as np
        test = self.card["test"]
        return measure(np.array(test["p_values"]), np.array(test["labels"]), coverage or self.coverage)

    def p_values(self, rows):
        import numpy as np
        return _p_values(self.conformal, self.learner.predict_proba(np.array(rows, dtype=float)))

    def name(self, history, source):
        """{coverage, causes: [{cause, failure, name, station, p_value, shared}], missing_sensors} for a timeout
        on `source`; causes are those whose p-value is at least 1 - coverage, most supported first."""
        values, missing = features(history, source, self.card["reference"])
        p_values = self.p_values([values])[0]
        station = SOURCES[source]
        causes = []
        for index in sorted(range(len(CAUSES)), key=lambda i: -p_values[i]):
            if p_values[index] >= 1 - self.coverage:
                causes.append(cause_view(CAUSES[index], station, float(p_values[index])))
        return {"coverage": self.coverage, "causes": causes, "missing_sensors": missing,
                "features": {name: (None if math.isnan(v) else round(v, 4)) for name, v in zip(FEATURES, values)}}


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
        params = {key: model.card[key] for key in ("causes", "features", "window_hours", "dropout", "split",
                                                   "counts", "sklearn", "learner", "measures")}
        self.store.register_model(MODEL_ID, model.version, KIND, TITLE, params | {"coverage": model.coverage})

    def close(self):
        self.store.close()

    def step(self, now=None):
        """Name every settled fault incident episode not named yet. Returns how many were named."""
        from .store import utc_now
        now = instant(now or utc_now())
        done, state = self.store.consumer(MODEL_ID)
        named = set(state.get("incidents", []))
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


class Worker:
    """Runs a Namer on a server thread."""

    def __init__(self, workflow, evidence_path, inference_path, model, interval=0.25):
        # Open the inference store here, not on the thread: the baseline monitor opens it too, and two first opens
        # at once can find it locked.
        self.namer, self.interval = Namer(workflow, evidence_path, inference_path, model), interval
        self.stopped, self.error = Event(), None
        self.thread = Thread(target=self.run, daemon=True, name="embodiq-likely-causes")

    def run(self):
        while not self.stopped.is_set():
            try:
                self.namer.step()
                self.error = None
            except (sqlite3.Error, OSError) as error:
                self.error = str(error)
            self.stopped.wait(self.interval)

    def close(self):
        self.stopped.set()
        if self.thread.is_alive():
            self.thread.join(timeout=10)
        self.namer.close()


# ---- Read API ----------------------------------------------------------------------------------------------------

def likely_causes_view(inference):
    p = inference["payload"]
    return {"id": inference["id"], "incident_id": inference["incident_id"], "coverage": p["coverage"],
            "label": f"Likely causes (configured {p['coverage']:.0%} confidence level)", "causes": p["causes"],
            "set_size": len(p["causes"]), "missing_sensors": p["missing_sensors"], "shared_with": p["shared_with"],
            "features": p["features"], "inference": inference["model"].get("title") or inference["model"]["id"],
            "model": inference["model"], "evidence": inference["evidence"], "recorded_at": inference["started_at"]}


def for_incident(inference_path, incident_id):
    """The likely causes of one incident episode, as shown, or None if none were named (yet)."""
    found = [i for i in read_inferences(inference_path, kind=KIND, limit=100000) if i["incident_id"] == incident_id]
    return likely_causes_view(found[-1]) if found else None
