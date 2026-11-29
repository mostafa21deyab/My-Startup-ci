"""MetroPT-3 (a metro train's air production unit) through the data contract (`embodiq.datasets`).

The compressor, its air dryer and the reservoirs of one train in service in Porto, February to August 2020 (Davari,
Veloso, Ribeiro & Gama; UCI dataset 791, CC BY 4.0). It is real compressed air on the supply side: the analogue of
our cell's air line (compressor and header), never of a pusher or sealer station, and a train, not a packaging
plant. Four air leaks come from the operator's failure reports (`FAILURES`, copied from the dataset page); the files
themselves hold no labels.

File: one CSV, `MetroPT3(AirCompressor).csv`: an index column (it steps by 10: the rows were thinned from a
denser log), a timestamp, 7 analogue channels (bar, °C, A) and 8 digital ones (0/1). The documentation states 1 Hz
in one place and 0.1 Hz in another; `measured_rate` measures it from the timestamps (research note "Simulator
parameters and wear ranges", Q7: median 10 s). The train is off for hours at a time: the log then has no rows.

How it reaches evidence (see `assumed`): every row is one sample at its own timestamp with the file's values
(digital channels as booleans), change-only as the collector stores them. Each failure report is one recorded
fault, a window from roughly out of spec to the stop, never an exact onset.
"""

import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

from .datasets import Adapter, Channel, DatasetMissing, Download, Sample, setup_command

NAME = "metropt-3"
FILE = "MetroPT3(AirCompressor).csv"
SPLIT_AT = datetime(2020, 4, 1, tzinfo=timezone.utc)
GAP_SECONDS = 60  # assumed: a longer silence between rows is a collection gap (rows are 9-12 s apart, p1-p99)
STATED_HZ = 1.0  # "logged at 1Hz" (dataset information); the attribute information says 0.1 Hz
_ANALOGUE = {"TP2": ("bar", "pressure on the compressor"), "TP3": ("bar", "pressure at the pneumatic panel"),
             "H1": ("bar", "pressure drop when the cyclonic separator filter discharges"),
             "DV_pressure": ("bar", "pressure drop when the towers discharge the air dryers"),
             "Reservoirs": ("bar", "downstream pressure of the reservoirs"),
             "Oil_temperature": ("°C", "compressor oil temperature"),
             "Motor_current": ("A", "current of one phase of the motor")}
_DIGITAL = {"COMP": "air intake valve: active when there is no intake (compressor off or unloaded)",
            "DV_eletric": "compressor outlet valve: active under load", "Towers": "which air-dryer tower works",
            "MPG": "starts the compressor under load when the pressure falls below 8.2 bar",
            "LPS": "active when the pressure drops below 7 bar", "Pressure_switch": "discharge in the dryer towers",
            "Oil_level": "active when the oil is below expected", "Caudal_impulses": "air-flow pulses"}
REPLAY = "the file's value at its own timestamp (no aggregation)"
CHANNELS = {**{name: Channel(name, name, unit, STATED_HZ, f"{REPLAY}; {what}") for name, (unit, what) in
               _ANALOGUE.items()},
            **{name: Channel(name, name, "0/1", STATED_HZ, f"{REPLAY}, as a boolean; {what}", kind="Boolean")
               for name, what in _DIGITAL.items()}}
LPS_BAR = 7.0  # the documented low-pressure switch level: the limit the forecasts and the fixed threshold use
# (start, end, the report's own text) from the dataset page's failure table; all four are "Air leak", "High stress".
FAILURES = (("2020-04-18 00:00", "2020-04-18 23:59", None),
            ("2020-05-29 23:30", "2020-05-30 06:00", "Maintenance on 30Apr at 12:00"),
            ("2020-06-05 10:00", "2020-06-07 14:30", "Maintenance on 8Jun at 16:00"),
            ("2020-07-15 14:30", "2020-07-15 19:00", "Maintenance on 16Jul at 00:00"))
DOWNLOAD = Download(
    url="https://archive.ics.uci.edu/static/public/791/metropt+3+dataset.zip", file="metropt-3.zip",
    size=218381995, sha256="aab991a970e58210de853bb8078ce0e63abb4d9412fdc5c79792dae3d8e1721a",
    members=(FILE, "Data Description_Metro.pdf"), licence="CC BY 4.0",
    licence_url="https://creativecommons.org/licenses/by/4.0/")


def _time(text):
    """A file timestamp on the replay clock (assumed UTC: the file states no zone)."""
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


class MetroPT3(Adapter):
    name = NAME
    title = "MetroPT-3 · air production unit of a metro train (Porto, 2020)"
    licence = DOWNLOAD.licence
    citation = ("N. Davari, B. Veloso, R. Ribeiro, J. Gama, MetroPT-3 Dataset, UCI Machine Learning Repository "
                "(2021), doi:10.24432/C5VW3R; introduced in Davari, Veloso, Ribeiro, Pereira, Gama, IEEE DSAA 2021")
    channels = CHANNELS
    system = "a metro train's air production unit (compressed-air supply, not a packaging cell)"
    gap_seconds, period_seconds, early_hours = GAP_SECONDS, 10, 8
    methods = ("fixed-threshold", "rolling-z", "duty-change", "straight-line-trend", "chronos")
    method_channels = {"fixed-threshold": ["TP3"], "rolling-z": ["TP3"], "duty-change": ["COMP"],
                       "straight-line-trend": ["TP3"], "chronos": ["TP3"]}
    assumed = (
        "Timestamps are replayed as UTC; the file states no time zone (Porto local time likely). The 2020-03-29 "
        "clock change is not corrected.",
        f"A silence of more than {GAP_SECONDS} s between rows is a collection gap (the train or its logger was off): "
        "it is not healthy time and starts the forecast series again.",
        "Failure windows are the operator's reports, from roughly out of spec to the stop; the real onset may be "
        "earlier and is not known. The report's maintenance time is kept as stated (one says 30 Apr for a 29-30 May "
        "window).",
        "COMP inactive (0) = the compressor takes in air (loaded), from the documented COMP signal.",
        f"{LPS_BAR:g} bar is the documented low-pressure switch (LPS) level, used as the limit; it is the train's, "
        "not a packaging cell's.")
    scored = {"kind": "air leak", "channels": ["TP3", "COMP"],
              "analogue": "a leak on our cell's air line or compressor capacity loss (known cause D, supply side); a "
                          "train's air production unit, not a station",
              "why": "TP3 (panel pressure) is the supply pressure the train's pneumatics see; COMP shows when the "
                     "compressor loads, which a leak makes more often (research note: fixed threshold, rolling "
                     "z-score, duty-cycle change). Chosen from the documentation and the training split only."}

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / FILE
        if not self.path.is_file():
            raise DatasetMissing(f"MetroPT-3 file missing in {self.directory} ({FILE}); download it once: "
                                 f"{setup_command(NAME)}")
        self._ends = None

    def _rows(self):
        """(time, {column: text}) of every row, oldest first."""
        with self.path.open(newline="") as file:
            reader = csv.reader(file)
            header = next(reader)
            columns = header[2:]
            for line in reader:
                yield _time(line[1]), dict(zip(columns, line[2:]))

    def _edges(self):
        if self._ends is None:
            first = last = None
            for when, _ in self._rows():
                first = first or when
                last = when
            self._ends = (first, last + timedelta(seconds=self.period_seconds))
        return self._ends

    def split(self, train_share=None):
        """By time: rows before SPLIT_AT train, the rest is held out (fixed in the research note before any model
        ran; the first failure report is on 2020-04-18). `train_share` is not used: the date is the rule."""
        first, end = self._edges()
        return {"rule": f"by time: rows before {SPLIT_AT.isoformat()} train (no failure report before it), the "
                        "rest is held out",
                "train_label": f"{first.isoformat()} to {SPLIT_AT.isoformat()}",
                "held_out_label": f"{SPLIT_AT.isoformat()} to {end.isoformat()}",
                "train": [first.isoformat(), SPLIT_AT.isoformat()], "held-out": [SPLIT_AT.isoformat(), end.isoformat()]}

    def samples(self, part, channels):
        """One Sample per row of `part`, with the named channels (digital ones as booleans)."""
        for when, row in self._rows():
            if (when < SPLIT_AT) != (part == "train"):
                continue
            yield Sample(when, {name: (float(row[name]) >= 0.5) if CHANNELS[name].kind == "Boolean"
                                else float(row[name]) for name in channels})

    def recorded_faults(self, part):
        """The failure reports inside `part`: one recorded fault each, a window from out of spec to the stop."""
        faults = []
        for number, (start, end, report) in enumerate(FAILURES, start=1):
            began, stop = _time(start), _time(end)
            if (began < SPLIT_AT) != (part == "train"):
                continue
            faults.append({"id": f"air-leak-{number}", "kind": "air leak", "where": "air production unit",
                           "began_at": began.isoformat(), "out_of_spec_at": began.isoformat(),
                           "stop_at": stop.isoformat(), "repaired_at": None,
                           "params": {"severity": "High stress", "report": report, "clipped": [],
                                      "source": "failure table on the UCI dataset page (operator's reports)",
                                      "window": "roughly out of spec to the stop; not an exact onset"}})
        return faults

    def measured_rate(self):
        """The sample spacing measured from every row's timestamp, beside the rates the documentation states."""
        steps, last, gaps = [], None, 0
        for when, _ in self._rows():
            if last is not None:
                step = (when - last).total_seconds()
                if step > GAP_SECONDS:
                    gaps += 1
                else:
                    steps.append(step)
            last = when
        steps.sort()
        pick = lambda q: steps[min(len(steps) - 1, int(q * len(steps)))] if steps else None
        middle = median(steps) if steps else None
        return {"from": f"timestamps of every row ({len(steps) + gaps + (last is not None)} rows); spacing within "
                        f"stretches, {gaps} silences over {GAP_SECONDS} s left out",
                "median_seconds": middle, "p1_seconds": pick(0.01), "p99_seconds": pick(0.99),
                "hz": round(1 / middle, 4) if middle else None, "gaps": gaps,
                "stated": "1 Hz (dataset information) and 0.1 Hz (attribute information)"}

    def rules(self):
        """The rule baselines, set from the documentation and the training split only."""
        from . import rule_baselines
        spec = {"window_seconds": 7200, "min_covered": 1.0, "max_step_seconds": GAP_SECONDS, "loaded_value": False}
        reports = ((s.time.timestamp(), s.values["COMP"]) for s in self.samples("train", ["COMP"]))
        healthy = rule_baselines.shares(reports, spec)
        first, split = self.split()["train"]
        return {"fixed-threshold": rule_baselines.fixed_threshold(
                    NAME, "TP3", "bar", LPS_BAR, "the documented low-pressure switch (LPS) level"),
                "rolling-z": rule_baselines.rolling_z(NAME, "TP3", "bar"),
                "duty-change": rule_baselines.duty_change(
                    NAME, "COMP", False, healthy, f"training split, {first} to {split} (no failure report in it)",
                    window_seconds=spec["window_seconds"], min_covered=spec["min_covered"],
                    max_step_seconds=spec["max_step_seconds"])}

    def series(self):
        """What the early warning forecasts: TP3's lowest report per step, falling to the LPS level."""
        from .early_warning import Series
        return Series(signal="TP3", unit="bar", limit=LPS_BAR, below=True, sources=(NAME,), gate=None,
                      step="lowest", gap_seconds=GAP_SECONDS)
