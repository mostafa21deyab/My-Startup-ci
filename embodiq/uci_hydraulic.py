"""UCI Hydraulic (condition monitoring of hydraulic systems) through the data contract (`embodiq.datasets`).

A hydraulic test rig repeats a constant 60 s load cycle 2205 times while the condition of four components is varied
in a designed order (Helwig, Pignanelli & Schütze 2015; CC BY 4.0). It is hydraulic oil, not compressed air: a real
analogue, never evidence about a pneumatic cell. Valve switching lag (100/90/80/73 %) is the analogue of our known
cause E (valve sticking); internal pump leakage and accumulator pressure loss are kept as recorded faults too.

Files (tab-separated, one row per cycle, row number = cycle number): one per sensor, 6000 values per row at 100 Hz
(PS1-6 pressure bar, EPS1 motor power W), 600 at 10 Hz (FS1-2 volume flow l/min), 60 at 1 Hz (TS1-4 °C, VS1 mm/s, CE
%, CP kW, SE %); `profile.txt` holds the cycle-wise conditions (cooler %, valve %, pump leakage 0-2, accumulator bar,
stable flag).

How it reaches evidence (see `assumed`): one sample per second of each cycle, every channel as its 1 s mean, and
the cycle counter at the cycle's first second. Each condition run (cycles in a row away from optimal) is one
recorded fault, with its grades by cycle.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from .datasets import Adapter, Channel, DatasetMissing, Download, Sample, setup_command

NAME = "uci-hydraulic"
CYCLE_SECONDS = 60
START = datetime(2026, 1, 1, 6, tzinfo=timezone.utc)  # assumed: the dataset has no timestamps
_SENSORS = {"PS1": ("bar", 100), "PS2": ("bar", 100), "PS3": ("bar", 100), "PS4": ("bar", 100),
            "PS5": ("bar", 100), "PS6": ("bar", 100), "EPS1": ("W", 100), "FS1": ("l/min", 10),
            "FS2": ("l/min", 10), "TS1": ("°C", 1), "TS2": ("°C", 1), "TS3": ("°C", 1), "TS4": ("°C", 1),
            "VS1": ("mm/s", 1), "CE": ("%", 1), "CP": ("kW", 1), "SE": ("%", 1)}
CHANNELS = {name: Channel(name, name, unit, rate, "1 s mean" + (f" of the {rate} Hz values" if rate > 1 else
                                                                 " (the dataset's own 1 Hz value)"))
            for name, (unit, rate) in _SENSORS.items()}
CHANNELS["CycleCount"] = Channel("CycleCount", "row number", "cycles", 1 / CYCLE_SECONDS,
                                 "the cycle's row number in the files, reported at its first second", mapped=True,
                                 kind="UInt64")
# (profile column, kind of recorded fault, component, optimal value, column title)
CONDITIONS = ((0, "cooler efficiency loss", "cooler", 100, "cooler condition / %"),
              (1, "valve switching lag", "hydraulic valve", 100, "valve condition / %"),
              (2, "internal pump leakage", "main pump", 0, "internal pump leakage (0 none, 1 weak, 2 severe)"),
              (3, "accumulator pressure loss", "hydraulic accumulator", 130, "hydraulic accumulator / bar"))
DOWNLOAD = Download(
    url="https://archive.ics.uci.edu/static/public/447/condition+monitoring+of+hydraulic+systems.zip",
    file="hydraulic.zip", size=76601704,
    sha256="24128aad2ee45eea7e6b63ebbd9992cdf25d0483a2cebefbfc13bc69079af1f2",
    members=("profile.txt", "description.txt", "documentation.txt", *(f"{name}.txt" for name in _SENSORS)),
    licence="CC BY 4.0", licence_url="https://creativecommons.org/licenses/by/4.0/")


def at(cycle, second=0):
    """The replay clock time of a second within a cycle (cycles numbered from 1, back to back)."""
    return START + timedelta(seconds=(cycle - 1) * CYCLE_SECONDS + second)


class UCIHydraulic(Adapter):
    name = NAME
    title = "UCI Hydraulic · condition monitoring of hydraulic systems (ZeMA test rig)"
    licence = DOWNLOAD.licence
    citation = ("N. Helwig, E. Pignanelli, A. Schütze, \"Condition Monitoring of a Complex Hydraulic System Using "
                "Multivariate Statistics\", I2MTC 2015, doi:10.1109/I2MTC.2015.7151267; UCI Machine Learning "
                "Repository dataset 447")
    channels = CHANNELS
    # Bands key on the second within the load cycle; the rig reports no running state, so every report is judged.
    condition, gate = "cycle_second", None
    assumed = (
        f"Cycles run back to back, {CYCLE_SECONDS} s each, from {START.isoformat()} (assumed: the dataset has no "
        "timestamps, only cycle numbers).",
        "100 Hz and 10 Hz channels reach evidence as 1 s means, computed by this adapter (a collector over OPC UA "
        "could not take 100 Hz report by report).",
        "Condition grades are constant within a cycle and change in a designed order: they show signal shifts per "
        "grade, never a wear rate.",
        "The stable flag (profile column 5) is not used.")
    scored = {"kind": "valve switching lag", "channels": ["PS2"],
              "analogue": "known cause E (valve sticking) on a pneumatic station; hydraulic, not pneumatic",
              "why": "chosen on the training split only (cycles 1-1323 of the full dataset): as 1 s means, PS2 at "
                     "second 9 of the cycle separates 73 % lag from optimal by about 36 healthy standard deviations, "
                     "more than any other channel (measured 2026-11-23)"}

    methods = ("healthy-bands", "tspulse")
    bands_title = "Healthy bands · median ± 3·MAD per second of the cycle"
    system = "a hydraulic test rig (not a pneumatic cell)"

    def measured_rate(self):
        """The files carry no timestamps: the rate is values per row over the stated 60 s cycle, per channel file."""
        rates = {}
        for name in self.scored["channels"]:
            with (self.directory / f"{name}.txt").open() as file:
                rates[name] = len(file.readline().split()) / CYCLE_SECONDS
        return {"from": f"values per row of each channel file / {CYCLE_SECONDS} s (no timestamps in the files)",
                "hz": rates}

    def __init__(self, directory):
        self.directory = Path(directory)
        profile = self.directory / "profile.txt"
        if not profile.is_file():
            raise DatasetMissing(f"UCI Hydraulic files missing in {self.directory} (profile.txt); download them "
                                 f"once: {setup_command(NAME)}")
        self.profile = [[float(v) for v in line.split()] for line in profile.read_text().splitlines()
                        if line.strip()]

    @property
    def cycles(self):
        return len(self.profile)

    def split(self, train_share=0.6):
        """By time: the first `train_share` of cycles train, the rest is held out. Never random cycles."""
        last_train = int(self.cycles * train_share)
        return {"rule": f"by time: the first {train_share:.0%} of cycles train, the rest is held out",
                "train_cycles": [1, last_train], "held_out_cycles": [last_train + 1, self.cycles],
                "train_label": f"cycles 1-{last_train}", "held_out_label": f"cycles {last_train + 1}-{self.cycles}",
                "train": [at(1).isoformat(), at(last_train + 1).isoformat()],
                "held-out": [at(last_train + 1).isoformat(), at(self.cycles + 1).isoformat()]}

    def _range(self, part):
        split = self.split()
        first, last = split["train_cycles" if part == "train" else "held_out_cycles"]
        return first, last

    def _rows(self, name, first, last):
        path = self.directory / f"{name}.txt"
        if not path.is_file():
            raise DatasetMissing(f"UCI Hydraulic channel {name} missing in {self.directory} ({path.name}); "
                                 f"download the dataset once: {setup_command(NAME)}")
        with path.open() as file:
            for number, line in enumerate(file, start=1):
                if number > last:
                    break
                if number >= first:
                    yield [float(v) for v in line.split()]

    def samples(self, part, channels):
        """One Sample per second of each cycle of `part`, each channel as its 1 s mean; CycleCount at second 0."""
        first, last = self._range(part)
        names = [name for name in channels if name != "CycleCount"]
        readers = [self._rows(name, first, last) for name in names]
        for cycle in range(first, last + 1):
            rows = [next(reader) for reader in readers]
            for second in range(CYCLE_SECONDS):
                values = {"CycleCount": cycle} if second == 0 else {}
                for name, row in zip(names, rows):
                    per = len(row) // CYCLE_SECONDS
                    values[name] = round(sum(row[second * per:(second + 1) * per]) / per, 4)
                yield Sample(at(cycle, second), values)

    def recorded_faults(self, part):
        """Each run of cycles in `part` with a component away from optimal: one recorded fault, grades by cycle."""
        first, last = self._range(part)
        faults = []
        for column, kind, where, optimal, title in CONDITIONS:
            run = []
            for cycle in range(first, last + 2):
                value = self.profile[cycle - 1][column] if cycle <= last else optimal
                if value != optimal:
                    run.append((cycle, value))
                    continue
                if run:
                    faults.append(self._fault(column, kind, where, title, optimal, run, first, last))
                    run = []
        return sorted(faults, key=lambda f: (f["began_at"], f["id"]))

    def _fault(self, column, kind, where, title, optimal, run, first, last):
        grades = []
        for cycle, value in run:
            grade = int(value) if value == int(value) else value
            if grades and grades[-1][2] == grade and grades[-1][1] == cycle - 1:
                grades[-1][1] = cycle
            else:
                grades.append([cycle, cycle, grade])
        start, end = run[0][0], run[-1][0]
        # A run the split cuts: it began before this part, or goes on after it.
        clipped = [edge for edge, cut in (
            ("split start", start == first and first > 1 and self.profile[first - 2][column] != optimal),
            ("split end", end == last and last < self.cycles and self.profile[last][column] != optimal)) if cut]
        return {"id": f"{where.split()[-1]}-{start}", "kind": kind, "where": where, "began_at": at(start).isoformat(),
                "out_of_spec_at": None, "stop_at": None,
                "repaired_at": at(end + 1).isoformat() if end < last else None,
                "params": {"column": title, "cycles": [start, end], "grades": grades, "clipped": clipped}}
