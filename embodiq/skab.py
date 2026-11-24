"""SKAB (Skoltech Anomaly Benchmark, v0.9) through the data contract (`embodiq.datasets`).

A water circulation loop (pump, electric motor, two valves) where each experiment brings one fault, and the same
fault, rotor imbalance, arrives with five onset profiles: sharp, linear, step, Dirac delta (impulse) and
exponential; the water amount rises slowly in one and suddenly in another (Katser & Kozitsin 2020; data/README.md
of the repository). It is water, not compressed air: a real analogue for how detectors handle sudden vs gradual
onset, never evidence about a pneumatic cell. Licence GPL-3.0: Embodiq uses the data files only; no SKAB code is
copied (the leaderboard metric below is written here from its stated definition).

Files (`data/<group>/<n>.csv`, semicolon-separated, one row about every second): `datetime`, eight channels,
then two label columns: point labels (1 = the row is inside the fault) and changepoint labels (1 = the fault's
behaviour changes at this row: its start, the end of its transition, its return). Both label kinds are kept as
recorded faults, apart from each other and from the channels; neither ever reaches evidence.

Each experiment is its own run (`SKAB.runs`): SKAB's own protocol fits on the first 400 rows of each file and tests
on the rest, so each experiment is fitted on its own first 400 rows and its other rows are replayed into a fresh
evidence store. `summarise` reports the results per onset profile and on the leaderboard's own metric.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from .datasets import Adapter, Channel, DatasetMissing, Download, Sample, setup_command

NAME = "skab"
TITLE = "SKAB · Skoltech Anomaly Benchmark v0.9 (water circulation loop test rig)"
COMMIT = "b2c0d46c2971dcbfe71e26087b6d231998bb91c2"  # the repository's master on 2024-08-11 (v0.9 data)
REPOSITORY = "https://github.com/waico/SKAB"
TRAIN_ROWS = 400  # SKAB's own split: core/utils.py preprocess_skab, train_size=400, shuffle=False
WINDOW_SECONDS = 60  # the changepoint leaderboard's window, to the right of each changepoint
POINT, CHANGEPOINT = "anomaly", "changepoint"  # SKAB's own label column names
_UNITS = {"Accelerometer1RMS": "g", "Accelerometer2RMS": "g", "Current": "A", "Pressure": "bar",
          "Temperature": "°C", "Thermocouple": "°C", "Voltage": "V", "Volume Flow RateRMS": "l/min"}
CHANNELS = {name: Channel(name, name, unit, 1.0, "the file's own value, row by row (no aggregation)")
            for name, unit in _UNITS.items()}

_VALVE1 = ("valve closed at the pump inlet", "valve 1 (pump inlet)")
_VALVE2 = ("valve closed at the pump outlet", "valve 2 (pump outlet)")
_LEAK = ("fluid leak or addition", "circulation loop")
_ROTOR = ("rotor imbalance", "pump motor rotor")
_WATER = ("water amount increase", "circulation loop")
# experiment -> (kind, where, onset profile or None, the README's own words). Onset only where the README states it.
EXPERIMENTS = {
    **{f"valve1/{n}": (*_VALVE1, None, "closing the valve at the flow inlet to the pump") for n in range(16)},
    **{f"valve2/{n}": (*_VALVE2, None, "closing the valve at the outlet of the flow from the pump")
       for n in range(4)},
    **{f"other/{n}": (*_LEAK, None, "simulation of fluid leaks and fluid additions") for n in range(1, 5)},
    "other/5": (*_ROTOR, "sharp", "sharply behavior of rotor imbalance"),
    "other/6": (*_ROTOR, "linear", "linear behavior of rotor imbalance"),
    "other/7": (*_ROTOR, "step", "step behavior of rotor imbalance"),
    "other/8": (*_ROTOR, "impulse", "Dirac delta function behavior of rotor imbalance"),
    "other/9": (*_ROTOR, "exponential", "exponential behavior of rotor imbalance"),
    "other/10": (*_WATER, "slow", "the slow increase in the amount of water in the circuit"),
    "other/11": (*_WATER, "sudden", "the sudden increase in the amount of water in the circuit"),
    "other/12": ("tank drained until cavitation", "tank and pump inlet", None,
                 "draining water from the tank until cavitation"),
    "other/13": ("cavitation from two-phase flow", "pump inlet", None,
                 "two-phase flow supply to the pump inlet (cavitation)"),
    "other/14": ("hot water supply", "circulation loop", None, "water supply of increased temperature")}
# Assumed grouping of the stated profiles into the two onset classes the benchmark asks about.
ONSET_CLASS = {"sharp": "sudden", "step": "sudden", "impulse": "sudden", "sudden": "sudden",
               "linear": "gradual", "exponential": "gradual", "slow": "gradual"}
_PREFIX = f"SKAB-{COMMIT}/"
DOWNLOAD = Download(
    url=f"{REPOSITORY}/archive/{COMMIT}.zip", file="skab.zip", size=5419930,
    sha256="45ac11b460e495ba2c1301c3f8e871b688b5ecfa6cd0770b4225594fe45efc80",
    members=(f"{_PREFIX}LICENSE", f"{_PREFIX}data/README.md", f"{_PREFIX}data/anomaly-free/anomaly-free.csv",
             *(f"{_PREFIX}data/{name}.csv" for name in EXPERIMENTS)),
    licence="GPL-3.0 (data use only; no SKAB code copied)", licence_url="https://www.gnu.org/licenses/gpl-3.0.html",
    strip=_PREFIX)

# The repository README's "Proposed Leaderboard" at COMMIT: published by the SKAB authors on SKAB's own split, not
# rerun here. Outlier detection: (method, F1, FAR %, MAR %); changepoint detection: (method, NAB standard, missed
# changepoints of 127, false positives), 60 s window to the right of each changepoint.
LEADERBOARD_SOURCE = f"{REPOSITORY}/blob/{COMMIT}/README.md#proposed-leaderboard"
OUTLIER_BOARD = (("Perfect detector", 1.0, 0.0, 0.0), ("Conv-AE", 0.78, 13.55, 28.02), ("MSET", 0.78, 39.73, 14.13),
                 ("T-squared+Q (PCA-based)", 0.76, 26.62, 24.92), ("LSTM-AE", 0.74, 29.96, 25.92),
                 ("T-squared", 0.66, 19.21, 42.6), ("LSTM-VAE", 0.56, 9.13, 55.03),
                 ("Vanilla LSTM", 0.54, 12.54, 59.53), ("MSCRED", 0.36, 49.94, 69.88),
                 ("Vanilla AE", 0.39, 2.59, 75.15), ("Isolation forest", 0.29, 2.56, 82.89),
                 ("Null detector", 0.0, 0.0, 100.0))
CHANGEPOINT_BOARD = (("MSCRED", 32.42, 55, 342), ("Isolation forest", 26.16, 76, 135),
                     ("T-squared+Q (PCA-based)", 25.35, 72, 232), ("Conv-AE", 23.61, 82, 23),
                     ("LSTM-AE", 23.51, 88, 69), ("T-squared", 19.54, 70, 106), ("MSET", 13.84, 96, 66),
                     ("Vanilla AE", 11.41, 103, 106), ("Vanilla LSTM", 11.31, 90, 342), ("ArimaFD", -0.09, 127, 2))


def _time(text):
    """A row's datetime on the source clock. The files state no time zone; read as UTC (assumed)."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


class Experiment(Adapter):
    """One SKAB file as one run of the data contract: its own split, samples and recorded faults."""
    name, title = NAME, TITLE  # the evidence source: the same rig in every experiment
    channels = CHANNELS
    condition, gate = "line_speed", None  # no operating condition or running state: one band per channel
    system = "a water-loop test rig (not a pneumatic cell)"
    bands_title = "Healthy bands · median ± 3·MAD, one band per channel"

    def __init__(self, experiment, path):
        self.experiment, self.path = experiment, Path(path)
        self._slug, self._run_label = experiment.replace("/", "-"), f"{NAME} {experiment}"
        self.kind, self.where, self.onset, self.stated = EXPERIMENTS[experiment]
        lines = self.path.read_text().splitlines()
        header = lines[0].split(";")
        missing = [c for c in ("datetime", *CHANNELS, POINT, CHANGEPOINT) if c not in header]
        if missing:
            raise ValueError(f"SKAB file {self.path} lacks the columns {', '.join(missing)}")
        at = {c: header.index(c) for c in header}
        self.times, self.values, self.points, self.changes = [], [], [], []
        for line in lines[1:]:
            if not line.strip():
                continue
            cells = line.split(";")
            self.times.append(_time(cells[at["datetime"]]))
            self.values.append({c: float(cells[at[c]]) for c in CHANNELS})
            self.points.append(float(cells[at[POINT]]) == 1)
            self.changes.append(float(cells[at[CHANGEPOINT]]) == 1)
        if len(self.times) <= TRAIN_ROWS:
            raise ValueError(f"SKAB file {self.path} has {len(self.times)} rows; the split needs more than "
                             f"{TRAIN_ROWS}")
        self.scored = {"kind": self.kind, "channels": list(CHANNELS)}

    @property
    def slug(self):
        return self._slug

    @property
    def run_label(self):
        return self._run_label

    def _rows(self, part):
        return range(0, TRAIN_ROWS) if part == "train" else range(TRAIN_ROWS, len(self.times))

    def _end(self, row):
        """The time a part that ends before `row` ends: that row's time, or one second after the file's last."""
        return self.times[row] if row < len(self.times) else self.times[-1] + timedelta(seconds=1)

    def split(self, train_share=None):
        """By time within the experiment: its first 400 rows train, the rest is held out (SKAB's own split)."""
        rows = len(self.times)
        return {"rule": f"by time: the first {TRAIN_ROWS} rows of the experiment train, the rest is held out",
                "train_rows": [1, TRAIN_ROWS], "held_out_rows": [TRAIN_ROWS + 1, rows],
                "train_label": f"{self.experiment} rows 1-{TRAIN_ROWS}",
                "held_out_label": f"{self.experiment} rows {TRAIN_ROWS + 1}-{rows}",
                "train": [self.times[0].isoformat(), self.times[TRAIN_ROWS].isoformat()],
                "held-out": [self.times[TRAIN_ROWS].isoformat(), self._end(rows).isoformat()]}

    def samples(self, part, channels):
        """One Sample per row of `part`, with the named channels' values as the file states them."""
        for row in self._rows(part):
            values = self.values[row]
            yield Sample(self.times[row], {name: values[name] for name in channels})

    def recorded_faults(self, part):
        """The point-labelled faults that overlap `part` (one per run of point labels in a row), and apart from them
        each changepoint inside `part` (kind "changepoint", pointing at its fault)."""
        rows = self._rows(part)
        segments, start = [], None
        for row, flagged in enumerate([*self.points, False]):
            if flagged and start is None:
                start = row
            elif not flagged and start is not None:
                segments.append((start, row))
                start = None
        faults = []
        for first, after in segments:
            if after <= rows.start or first >= rows.stop:
                continue
            clipped = [edge for edge, cut in (("split start", first < rows.start), ("split end", after > rows.stop))
                       if cut]
            faults.append({"id": f"{self.slug}-{first}", "kind": self.kind, "where": self.where,
                           "began_at": self.times[first].isoformat(), "out_of_spec_at": None, "stop_at": None,
                           "repaired_at": self.times[after].isoformat() if after < len(self.times) else None,
                           "params": {"label": "point labels", "experiment": self.experiment,
                                      "rows": [first + 1, after], "onset": self.onset,
                                      "onset_class": ONSET_CLASS.get(self.onset), "onset_as_stated": self.stated,
                                      "clipped": clipped}})
        number = 0
        for row, change in enumerate(self.changes):
            if not change:
                continue
            number += 1
            if row in rows:
                of = next((f"{self.slug}-{first}" for first, after in segments if first <= row <= after), None)
                faults.append({"id": f"{self.slug}-cp{number}", "kind": CHANGEPOINT, "where": self.where,
                               "began_at": self.times[row].isoformat(), "out_of_spec_at": None, "stop_at": None,
                               "repaired_at": None,
                               "params": {"label": "changepoint labels", "experiment": self.experiment,
                                          "row": row + 1, "of": of}})
        return sorted(faults, key=lambda f: (f["began_at"], f["id"]))


class SKAB(Adapter):
    name = NAME
    title = TITLE
    licence = DOWNLOAD.licence
    citation = ("I. D. Katser, V. O. Kozitsin, \"Skoltech Anomaly Benchmark (SKAB)\", Kaggle 2020, "
                f"doi:10.34740/KAGGLE/DSV/1693952; data from {REPOSITORY} at commit {COMMIT}")
    channels = CHANNELS
    system = Experiment.system
    bands_title = Experiment.bands_title
    assumed = (
        "The files state no time zone; their datetimes are read as UTC.",
        "Rows are replayed as the files state them, about one a second (measured from the timestamps; 1-247 s "
        "gaps occur; the documentation states no rate).",
        "Each experiment is its own run with its own evidence store and fit: the files are separate sessions of "
        "the rig, and some overlap in time (other/10-11, other/12-13, other/2-4).",
        "anomaly-free.csv is not used, as in SKAB's own leaderboard.",
        "Onset classes (sudden: sharp, step, impulse, sudden; gradual: linear, exponential, slow) group the "
        "profiles the README names; the README states no class. The other experiments state no profile.")
    scored = {"kind": "the experiment's point-labelled fault (one per file; kinds as the README names them)",
              "channels": list(CHANNELS),
              "analogue": "onset shape (sudden vs gradual) of a fault on a running machine; the valve closures are "
                          "a flow restriction. Water, not air: shapes only, never pneumatic magnitudes",
              "why": "all eight channels, as SKAB's leaderboard methods use them: none was chosen on results"}

    def __init__(self, directory):
        self.directory = Path(directory)
        data = self.directory / "data"
        found = {name: data / f"{name}.csv" for name in EXPERIMENTS if (data / f"{name}.csv").is_file()}
        if not found:
            raise DatasetMissing(f"SKAB files missing in {data} (valve1/0.csv, other/5.csv, ...); download them "
                                 f"once: {setup_command(NAME)}")
        self._experiments = [Experiment(name, path) for name, path in found.items()]

    def runs(self):
        """Every experiment present, in the README's order: each is fitted and replayed on its own."""
        return list(self._experiments)

    def split(self, train_share=None):
        return {"rule": f"by time within each experiment: its first {TRAIN_ROWS} rows train, the rest is held out "
                        "(SKAB's own protocol); every experiment is a separate run",
                "experiments": {run.experiment: run.split() for run in self._experiments}}

    def summarise(self, results, methods):
        """Per onset profile and on the leaderboard's own metric, from finished runs (`results`: one dict per run
        with its `run`, `recorded` truth, `sections` and `deviations` by method)."""
        views = {"by_onset": by_onset(results, methods), "by_onset_class": by_onset_class(results, methods),
                 "leaderboard": leaderboard(results, methods)}
        return views | {"summary_lines": summary_lines(views)}


def summary_lines(views):
    """Plain lines for the command's output: each onset profile per method, then the leaderboard comparison."""
    lines = []
    for onset, profile in views["by_onset"].items():
        for method, r in profile["methods"].items():
            delay = f"{r['delay_seconds']:g} s after it began" if r["delay_seconds"] is not None else "no delay"
            lines.append(f"{onset} onset ({profile['experiment']}, {profile['kind']}, N = 1) · {method}: "
                         f"{r['result']}, {delay}, first on {r['channel']}, {r['false_positives']} false positives in "
                         f"{r['healthy_seconds']} healthy s")
    board = views["leaderboard"]
    for method, row in board["ours"].items():
        o, c = row["outlier"], row["changepoint"]
        lines.append(f"{method} on SKAB's outlier metric: F1 {o['f1']}, FAR {o['far_percent']} %, MAR "
                     f"{o['mar_percent']} % ({board['held_out_rows']} held-out rows of {board['experiments']} "
                     f"experiments); changepoints missed {c['missed']} of {c['changepoints']}, {c['false_positives']} "
                     f"false positives; F1 above published {', '.join(board['above'][method]) or 'none'}; "
                     f"published with a lower FAR: {', '.join(board['lower_far'][method]) or 'none'}; with a lower "
                     f"MAR: {', '.join(board['lower_mar'][method]) or 'none'} (published rows not rerun here)")
    return lines


def _point_fault(result):
    return next((f for f in result["recorded"]["recorded_faults"] if f["kind"] == result["run"].kind), None)


def _flagged_spans(deviations):
    """Each deviation as [declared, ended) on whole seconds of the source clock (SKAB rows are whole seconds)."""
    whole = (lambda text: datetime.fromisoformat(text).astimezone(timezone.utc).replace(microsecond=0))
    return [(whole(d["payload"]["declared_at"]), whole(d["ended_at"]) if d["ended_at"] else None) for d in deviations]


def _marks(result, deviations):
    """Per held-out row: (time, inside a point-labelled fault, flagged by a deviation, changepoint label)."""
    run = result["run"]
    faults = result["recorded"]["recorded_faults"]
    windows = [(datetime.fromisoformat(f["began_at"]),
                datetime.fromisoformat(f["repaired_at"]) if f["repaired_at"] else None)
               for f in faults if f["kind"] == run.kind]
    changes = {datetime.fromisoformat(f["began_at"]) for f in faults if f["kind"] == CHANGEPOINT}
    spans = _flagged_spans(deviations) if deviations is not None else None
    for sample in run.samples("held-out", []):
        t = sample.time
        truth = any(a <= t and (b is None or t < b) for a, b in windows)
        flagged = truth if spans is None else any(a <= t and (b is None or t < b) for a, b in spans)
        yield t, truth, flagged, t in changes


def _binary(marks):
    """The leaderboard's outlier metric over held-out rows: F1 = TP / (TP + (FN + FP) / 2), FAR = FP / (FP + TN),
    MAR = FN / (FN + TP), counts pooled over every experiment."""
    tp = sum(1 for _, truth, flagged, _ in marks if truth and flagged)
    fp = sum(1 for _, truth, flagged, _ in marks if flagged and not truth)
    fn = sum(1 for _, truth, flagged, _ in marks if truth and not flagged)
    tn = len(marks) - tp - fp - fn
    return {"f1": round(tp / (tp + (fn + fp) / 2), 2) if tp + fn + fp else None,
            "far_percent": round(100 * fp / (fp + tn), 2) if fp + tn else None,
            "mar_percent": round(100 * fn / (fn + tp), 2) if fn + tp else None,
            "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def _changepoints(per_run):
    """The leaderboard's changepoint counts: a window of 60 s to the right of each labelled changepoint (a window
    reaching the next one starts where the earlier ends); a flag change (start or end of a flagged stretch) inside
    a window detects it, the first one giving the delay from the window's start; a window with none is missed;
    a flag change outside every window is a false positive."""
    true = missed = false = 0
    delays = []
    for marks in per_run:
        windows = [[t, t + timedelta(seconds=WINDOW_SECONDS)] for t, *_, change in marks if change]
        for before, after in zip(windows, windows[1:]):
            if before[1] >= after[0]:
                after[0] = before[1]
        edges = [t for i, (t, _, flagged, _) in enumerate(marks)
                 if (flagged if i == 0 else flagged != marks[i - 1][2])]
        for low, high in windows:
            inside = [t for t in edges if low <= t <= high]
            true += 1
            if inside:
                delays.append((inside[0] - low).total_seconds())
            else:
                missed += 1
        false += sum(1 for t in edges if not any(low <= t <= high for low, high in windows))
    return {"changepoints": true, "missed": missed, "false_positives": false,
            "mean_delay_seconds": round(sum(delays) / len(delays), 2) if delays else None}


def leaderboard(results, methods):
    """Our methods on the leaderboard's own metric and split, beside its published rows (not rerun here). A row is
    flagged from the moment a deviation is declared until the deviation's end (its first report back inside)."""
    from .multi_seed import METHODS
    ours = {}
    for method in methods:
        per_run = [list(_marks(r, r["deviations"][method])) for r in results if method in r["deviations"]]
        if not per_run:
            continue
        ours[method] = {"role": METHODS[method]["role"], "baseline": METHODS[method]["baseline"],
                        "outlier": _binary([m for marks in per_run for m in marks]),
                        "changepoint": _changepoints(per_run)}
    truth = [list(_marks(r, None)) for r in results]
    rows = [m for marks in truth for m in marks]
    checks = {"Null detector (flags nothing)": _binary([(t, a, False, c) for t, a, _, c in rows]),
              "Perfect detector (flags the point labels)": _binary(rows)}
    return {"metric": "SKAB's outlier metric (F1, FAR %, MAR % over every held-out row, pooled) and its changepoint "
                      "counts (60 s window to the right of each changepoint), on SKAB's own split (first 400 rows "
                      "of each experiment train). NAB scores are not reproduced here.",
            "experiments": len(results), "held_out_rows": len(rows),
            "point_labelled_rows": sum(1 for _, a, _, _ in rows if a),
            "changepoints": sum(1 for *_, c in rows if c), "ours": ours, "metric_checks": checks,
            "published": {"source": LEADERBOARD_SOURCE,
                          "label": "published by the SKAB authors (multivariate methods with their own "
                                   "post-processing), not rerun here",
                          "outlier": [{"method": m, "f1": f1, "far_percent": far, "mar_percent": mar}
                                      for m, f1, far, mar in OUTLIER_BOARD],
                          "changepoint": [{"method": m, "nab_standard": nab, "missed_of_127": missed,
                                           "false_positives": fps} for m, nab, missed, fps in CHANGEPOINT_BOARD]},
            # Per method of ours: the published rows its F1 is above, and those with a lower FAR or MAR than it.
            "above": {method: [m for m, f1, *_ in OUTLIER_BOARD if row["outlier"]["f1"] is not None
                               and row["outlier"]["f1"] > f1] for method, row in ours.items()},
            "lower_far": {method: [m for m, _, far, _ in OUTLIER_BOARD if row["outlier"]["far_percent"] is not None
                                   and far < row["outlier"]["far_percent"]] for method, row in ours.items()},
            "lower_mar": {method: [m for m, *_, mar in OUTLIER_BOARD if row["outlier"]["mar_percent"] is not None
                                   and mar < row["outlier"]["mar_percent"]] for method, row in ours.items()}}


def _result(result, method):
    from .multi_seed import METHODS
    section = result["sections"][method]
    measures = {m["label"]: m["value"] for m in section["measures"]}
    fault = _point_fault(result)
    row = next((r for r in section["rows"] if fault and r["fault"] == fault["id"]), None)
    return {"role": METHODS[method]["role"], "baseline": METHODS[method]["baseline"],
            "result": row["result"] if row else None, "delay_seconds": row["delay_seconds"] if row else None,
            "channel": row["deviation_signal"] if row else None, "false_positives": measures["False deviations"],
            "healthy_seconds": round(measures["Healthy hours"] * 3600),
            "deviation_channels": measures["Deviation channels"],
            **{k: v for k, v in _binary(list(_marks(result, result["deviations"][method]))).items()
               if k in ("f1", "far_percent", "mar_percent")}}


def by_onset(results, methods):
    """onset profile -> its experiment, recorded fault and each method's result on it (N = 1 experiment each)."""
    out = {}
    for result in results:
        fault = _point_fault(result)
        onset = fault["params"].get("onset") if fault else None
        if onset is None:
            continue
        out[onset] = {"experiment": fault["params"]["experiment"], "kind": fault["kind"], "where": fault["where"],
                      "onset_as_stated": fault["params"]["onset_as_stated"],
                      "onset_class": fault["params"]["onset_class"], "fault": fault["id"],
                      "label": "real analogue · one experiment of a water-loop test rig (N = 1)",
                      "methods": {m: _result(result, m) for m in methods if m in result["sections"]}}
    return out


def by_onset_class(results, methods):
    """sudden / gradual (assumed grouping) -> per method: hits of N, delays (median and range), false positives."""
    from .multi_seed import spread
    groups = {}
    for result in results:
        fault = _point_fault(result)
        group = fault["params"].get("onset_class") if fault else None
        if group:
            groups.setdefault(group, []).append(result)
    out = {}
    for group, members in groups.items():
        out[group] = {"experiments": [_point_fault(r)["params"]["experiment"] for r in members], "methods": {}}
        for method in methods:
            mine = [_result(r, method) for r in members if method in r["sections"]]
            if mine:
                out[group]["methods"][method] = {
                    "hits": sum(r["result"] == "Hit" for r in mine), "of": len(mine),
                    "delay_seconds": spread([r["delay_seconds"] for r in mine if r["result"] == "Hit"]),
                    "false_positives": sum(r["false_positives"] for r in mine)}
    return out
