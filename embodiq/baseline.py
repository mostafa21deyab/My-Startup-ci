"""Healthy baseline: per-line-speed bands of what each signal reports while a machine runs healthy.

A band is median ± k·MAD of one signal on one machine at one line speed, fitted from healthy runs. The MAD is
scaled by 1.4826 so it estimates one standard deviation of normal noise (Leys et al. 2013, k = 3). A signal on a
machine with no LineSpeed (the air line's HeaderPressure) has one band, at line speed None.

A deviation is an inference, never a fault and never an observation (ADR 0001): a banded signal reported outside
its band `persist` times in a row while the machine reports Running with no fault code. It is stored in the
inference store (`embodiq.inferences`, kind "deviation"), opened at its first report outside the band (its
`started_at`) and declared at the `persist`-th (payload `declared_at`: from then on it can be shown), and
closed at its first report back inside, once `persist` reports in a row are back inside. Reports are judged
in receive order against the machine's latest LineSpeed; a report while the machine is stopped or faulted is not
judged. `Monitor` judges new observations on a server thread; it resumes from its stored cursor after a restart.

#50 (TSPulse, `embodiq.tspulse`) writes the same "deviation" kind under model id "tspulse", so the tile, incident
and scorecard read both the same way (`deviation_view`).

Bands fitted for a public dataset (#66, `multi_seed.evaluate_dataset`) can key on another operating condition and
skip the Running gate when the source reports no running state (`Condition`): for a cyclic rig such as UCI
Hydraulic the condition is the second within the machine cycle (`cycle_second`, the source-clock seconds since its
`CycleCount` last changed), as a line speed is for the packaging cell.
"""

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
from statistics import median
from contextlib import closing
from pathlib import Path

from .inferences import InferenceStore, read_inferences
from .packaging import STATIONS, play
from .simulators import simulator as _simulator
from .store import connect_readonly, has_table, instant
from .workers import Worker

MODEL_ID = "healthy-bands"
TITLE = "Healthy baseline · median ± 3·MAD bands"
K, PERSIST, MAD_SCALE = 3, 3, 1.4826
FIT_SEEDS = tuple(range(1, 13))  # healthy runs to fit from; the demo plays seed 45, never fitted
SPEED = "LineSpeed"
CYCLE = "CycleCount"
LINE_SPEED, CYCLE_SECOND = "line_speed", "cycle_second"  # what a band is keyed by, beside source and signal
DECIMALS = {"ms": 1, "bar": 3}


def banded_signals(simulator=None):
    """(source, signal) -> unit of every banded signal: each Double a station reports, except its line speed and
    any the station marks `unbanded`. `simulator` names the simulated cell (`embodiq.simulators`; default legacy)."""
    stations = _simulator(simulator).STATIONS if simulator else STATIONS
    return {(spec["source"], name): unit for spec in stations.values()
            for name, (kind, unit) in spec["signals"].items()
            if kind.name == "Double" and name != SPEED and name not in spec.get("unbanded", ())}


def fit(rows, units, k=K, persist=PERSIST, condition=LINE_SPEED, gate="running", title=TITLE):
    """Bands from healthy (source, signal, condition value, value) rows. A group with no spread (MAD 0) gets no
    band. `condition` names what the third value is (LINE_SPEED or CYCLE_SECOND); `gate` "running" judges a report
    only while its machine reports Running with no fault code, None judges every report (a source with no running
    state)."""
    groups = defaultdict(list)
    for source, signal, speed, value in rows:
        groups[(source, signal, speed)].append(value)
    bands = []
    for (source, signal, speed), values in sorted(groups.items(), key=lambda item: (*item[0][:2], item[0][2] or 0)):
        middle = median(values)
        mad = median(abs(value - middle) for value in values) * MAD_SCALE
        if mad <= 0:
            continue
        bands.append({"source": source, "signal": signal, "unit": units[(source, signal)], condition: speed,
                      "median": round(middle, 4), "mad": round(mad, 4), "low": round(middle - k * mad, 4),
                      "high": round(middle + k * mad, 4), "samples": len(values)})
    per = "line speed" if condition == LINE_SPEED else "second of the machine cycle"
    params = {"method": f"median ± k·MAD per {per}", "k": k, "persist": persist, "mad_scale": MAD_SCALE,
              "bands": bands}
    extra = {}
    if (condition, gate) != (LINE_SPEED, "running"):  # the packaging cell's bands keep their version
        extra = {"condition": condition, "gate": gate}
        params |= extra
    version = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]
    return {"model": {"id": MODEL_ID, "version": version, "title": title, "k": k, "persist": persist,
                      "mad_scale": MAD_SCALE, **extra}, "bands": bands}


class Condition:
    """How a baseline reads its machines' state from their reports: which reports it judges (the gate) and the
    operating condition its bands are keyed by. The machine state is a plain dict, so a consumer can store it."""

    def __init__(self, model):
        self.kind, self.gate = model.get("condition", LINE_SPEED), model.get("gate", "running")

    def key(self, band):
        return band[self.kind]

    def note(self, machine, signal, value, source_time):
        """Take a state report (Running, FaultCode, LineSpeed, or CycleCount when keyed by cycle second). Returns
        whether it was one."""
        if signal in ("Running", "FaultCode", SPEED):
            machine[{"Running": "running", "FaultCode": "fault", SPEED: "speed"}[signal]] = value
            return True
        if signal == CYCLE and self.kind == CYCLE_SECOND:
            machine["cycle_start"] = source_time
            return True
        return False

    def judged(self, machine):
        return self.gate is None or (machine.get("running") is True and machine.get("fault") in (0, None))

    def value(self, machine, source_time):
        """The machine's condition for a report at `source_time`: its line speed, or the second within its cycle."""
        if self.kind == LINE_SPEED:
            return machine.get("speed")
        start, now = instant(machine.get("cycle_start")), instant(source_time)
        return int((now - start).total_seconds()) if start and now else None


def simulated_healthy(seeds=FIT_SEEDS, simulator=None):
    """Healthy rows from the simulated cell's `healthy` scenario, one per banded signal per running sample."""
    from .fault_scenarios import load_scenario  # fitting only; judging live reports never loads the scenarios
    scenario, banded = load_scenario("healthy"), banded_signals(simulator)
    cell = _simulator(simulator) if simulator else None
    for seed in seeds:
        for sample in (cell.play if cell else play)(scenario, seed):
            for station, report in sample["stations"].items():
                if report.get("Running") is True and not report.get("FaultCode"):
                    source = STATIONS[station]["source"]
                    for signal, value in report.items():
                        if (source, signal) in banded:
                            yield source, signal, report.get(SPEED), value


@lru_cache(maxsize=2)
def _simulated(simulator=None):
    return json.dumps(fit(simulated_healthy(simulator=simulator), banded_signals(simulator)))


def healthy_bands(simulator=None):
    """Bands fitted from the simulated cell's healthy runs (a fresh copy each call), on the named simulator
    (default legacy: the bands and their version are unchanged)."""
    return json.loads(_simulated(None if simulator in (None, "legacy") else simulator))


class Evaluator:
    """Judges observations after its cursor against a baseline and writes deviations. One `step` is one
    transaction: deviations and the cursor move together."""

    def __init__(self, evidence_path, inference_path, baseline):
        self.evidence_path, self.baseline = evidence_path, baseline
        model = baseline["model"]
        self.model, self.persist = (model["id"], model["version"]), model["persist"]
        self.condition = Condition(model)
        self.bands = {(b["source"], b["signal"], self.condition.key(b)): b for b in baseline["bands"]}
        self.signals = {(b["source"], b["signal"]) for b in baseline["bands"]}
        self.store = InferenceStore(inference_path)
        self.store.register_model(model["id"], model["version"], "deviation", model["title"], baseline)

    def close(self):
        self.store.close()

    def step(self, limit=2000):
        """Judge up to `limit` new observations. Returns how many were read."""
        if not Path(self.evidence_path).exists():
            return 0
        cursor, state = self.store.consumer(self.model[0])
        if state.get("version") != self.model[1]:
            cursor, state = 0, {"version": self.model[1], "machines": {}, "signals": {}}
        with closing(connect_readonly(self.evidence_path)) as db:
            if not has_table(db, "observations"):
                return 0
            rows = db.execute("SELECT id, source, endpoint, signal, value_json, status_code, source_timestamp, "
                              "received_at FROM observations WHERE id > ? ORDER BY id LIMIT ?",
                              (cursor, limit)).fetchall()
        if not rows:
            return 0
        with self.store.transaction():
            for row in rows:
                self._judge(row, state)
            self.store.advance(self.model[0], rows[-1]["id"], state)
        return len(rows)

    def judge(self, state, machine, row, value):
        """(signal, value, band) to judge this report against, or None when it is not judged. Here: a banded
        signal's number while its machine is judged, against its fitted band. A rule baseline
        (`embodiq.rule_baselines`) computes its own value and band from the reports so far instead."""
        source, signal = row["source"], row["signal"]
        if (source, signal) not in self.signals or type(value) not in (int, float):
            return None
        if not self.condition.judged(machine):
            return None  # stopped or faulted: not judged
        band = self.bands.get((source, signal, self.condition.value(machine, row["source_timestamp"])))
        return None if band is None else (signal, value, band)

    def _judge(self, row, state):
        source, signal = row["source"], row["signal"]
        usable = row["status_code"] is not None and row["status_code"] >> 30 == 0
        value = json.loads(row["value_json"]) if usable else None
        machine = state["machines"].setdefault(source, {"running": None, "fault": None, "speed": None})
        if self.condition.note(machine, signal, value, row["source_timestamp"]):
            return
        judged = self.judge(state, machine, row, value)
        if judged is None:
            return
        signal, value, band = judged
        track = state["signals"].setdefault(f"{source}\t{signal}", {"out": 0, "back": 0, "first": None,
                                                                     "returned": None, "open": None,
                                                                     "payload": None})
        if band["low"] <= value <= band["high"]:
            track["out"], track["first"] = 0, None
            if track["open"] is not None:
                track["back"] += 1
                if track["back"] == 1:
                    track["returned"] = row["received_at"]
                if track["back"] >= self.persist:
                    self.store.update(track["open"], track["payload"]["last_observation_id"], track["payload"],
                                      ended_at=track["returned"])
                    track.update(open=None, back=0, returned=None, payload=None)
            return
        track["back"], track["returned"] = 0, None
        track["out"] += 1
        if track["first"] is None:
            track["first"] = [row["id"], row["received_at"]]
        payload = _payload(signal, band, machine["speed"], value, track["payload"], row["id"])
        if track["open"] is not None:
            track["payload"] = payload
            self.store.update(track["open"], row["id"], payload)
        elif track["out"] >= self.persist:
            first_id, first_at = track["first"]
            # Declared here, at the persist-th report outside the band: from now on the board can show it.
            payload |= {"declared_at": row["received_at"], "declared_observation_id": row["id"]}
            track["payload"] = payload
            track["open"] = self.store.open("deviation", self.model, source, row["endpoint"], signal, first_at,
                                            first_id, payload)
            self.store.update(track["open"], row["id"], payload)


def _payload(signal, band, speed, value, previous, observation_id):
    edge = band["high"] if value > band["high"] else band["low"]
    excess = round(abs(value - edge), 3)
    peak = previous["peak"] if previous and abs(previous["peak"] - band["median"]) >= abs(value - band["median"]) \
        else value
    declared = {key: previous[key] for key in ("declared_at", "declared_observation_id") if previous and key in previous}
    return {"signal": signal, "unit": band["unit"], "line_speed": speed,
            "band": {"low": band["low"], "median": band["median"], "high": band["high"]},
            "value": value, "peak": peak, "excess": excess, "direction": "above" if value > band["high"] else "below",
            "last_observation_id": observation_id, **declared}


class Monitor(Worker):
    """Runs an Evaluator (or another evaluator class with `step` and `close`) on a server thread, polling for new
    observations (`embodiq.workers.Worker`)."""

    def __init__(self, evidence_path, inference_path, baseline, interval=0.25, evaluator=None,
                 name="embodiq-baseline", label="Healthy baseline bands"):
        self.evaluator = (evaluator or Evaluator)(evidence_path, inference_path, baseline)
        super().__init__(label, name, self.evaluator, interval, busy=bool)


def _number(value, unit):
    return f"{round(value, DECIMALS.get(unit, 2)):g}"


def deviation_view(inference):
    """A stored deviation as the tile and the incident show it: signal, size and since, labelled as an inference."""
    from .live_board import clock
    p = inference["payload"]
    if "score" in p:  # TSPulse health score (#50): no band, a score over its healthy limit of 1
        return _scored_view(inference, clock)
    unit = p["unit"]
    speed = f" at {p['line_speed']:g} packs/min" if p["line_speed"] is not None else ""
    healthy = f"{_number(p['band']['low'], unit)}–{_number(p['band']['high'], unit)} {unit}"
    label = (f"Deviation · {p['signal']} {_number(p['value'], unit)} {unit}, {_number(p['excess'], unit)} {unit} "
             f"{p['direction']} its healthy baseline (healthy {healthy}{speed}) since {clock(inference['started_at'])}")
    sign = "+" if p["direction"] == "above" else "−"
    short = f"{p['signal']} {sign}{_number(abs(p['excess']), unit)} {unit} {p['direction']} band"  # #98: a card's line
    return {"id": inference["id"], "signal": p["signal"], "unit": unit, "line_speed": p["line_speed"],
            "band": p["band"], "value": p["value"], "peak": p["peak"], "excess": p["excess"],
            "direction": p["direction"], "since": inference["started_at"], "ended_at": inference["ended_at"],
            "label": label, "short_label": short, "inference": inference["model"].get("title") or inference["model"]["id"],
            "model": inference["model"], "evidence": inference["evidence"]}


def _scored_view(inference, clock):
    p = inference["payload"]
    speed = f" at {p['line_speed']:g} packs/min" if p["line_speed"] is not None else ""
    label = (f"Deviation · TSPulse health score {round(p['score'], 1):g} (healthy runs ≤ 1), most unusual "
             f"{p['signal']} {_number(p['value'], p['unit'])} {p['unit']}{speed} since {clock(inference['started_at'])}")
    return {"id": inference["id"], "signal": p["signal"], "unit": p["unit"], "line_speed": p["line_speed"],
            "band": None, "value": p["value"], "peak": p["peak"], "excess": None, "direction": "above",
            "score": p["score"], "since": inference["started_at"], "ended_at": inference["ended_at"],
            "label": label, "short_label": f"{p['signal']} unusual (TSPulse {round(p['score'], 1):g})", "inference": inference["model"].get("title") or inference["model"]["id"],
            "model": inference["model"], "evidence": inference["evidence"]}


def score_short(score):
    """A TSPulse health score as a card's short line (#98): the score against its healthy limit of 1."""
    return f"TSPulse score {round(score, 1):g} (healthy ≤ 1)"


def open_deviations(inference_path, source):
    """Deviations on a machine that still hold, as shown."""
    return [deviation_view(i) for i in read_inferences(inference_path, kind="deviation", source=source,
                                                       open_only=True)]


def deviations_at(inference_path, source, moment):
    """Deviations on a machine that had begun by `moment` and not ended before it, as shown."""
    when = instant(moment)
    if source is None or when is None:
        return []
    return [deviation_view(i) for i in read_inferences(inference_path, kind="deviation", source=source)
            if instant(i["started_at"]) <= when and (i["ended_at"] is None or instant(i["ended_at"]) >= when)]
