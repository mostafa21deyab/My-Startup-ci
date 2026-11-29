"""Generated incident episodes on the physics cell (spec #62 review S3): what likely causes and case memory learn
from when the selected simulator is the physics cell, in place of the legacy cell's typed-in ramps.

One generated incident is one physics fault scenario (format physics, `embodiq.physics_faults`) with ONE fault of a
known cause A-E, played until its first fault 104. The unlisted faults (U1 flow control mis-set, U2 filter
clogging, U5 piston-seal bypass) are never drawn: `scenario` refuses them, so no training or calibration set can
hold one (owner Q12).

How each cause is drawn (generation ranges: a design choice, assumed, not measured; the physics then decides
whether and when the cell stops):
- A fitting leak, C guide friction, E valve sticking: a starting age around the age that starts to stop the cell
  (`AGES`, per station; found by playing a grid of ages and conditions). The band is narrow: the physics barely
  changes a stroke until the fault stalls it (P31, P32). Whether and when it stops in the run follows from use:
  line speed per shift, breaks (E sticks after a rest), temperature and lubrication. For A and C the faulted
  station runs hot (55-80 °C) and dry (C always, A 70 % washed out): then the part wears within hours and the cell slows
  to a stop (gradual); at room temperature it would stay at its starting age for the whole run.
- B extended end sensor: dead (starting age 0.975-0.999; the reed dies when its damage reaches 1) or shifted (a
  slip of 3-15 mm at an hour): sudden either way.
- D compressor pressure drop: from an hour, the compressor keeps 0-8 % of its capacity or the header gets a
  5-8 mm leak: the receiver empties in minutes (P33), so it is sudden at 0.2 h samples.
- Conditions per run: ambient 15-30 °C, each pneumatic station 20-75 °C and factory grease, oiled or washed-out
  lubrication (weights 0.5 / 0.2 / 0.3). Hot or dry parts wear faster (`physics_faults`), so some faults develop
  over hours and some are sudden: the wear speed follows from use, never from a typed-in ramp.

A run that never stops, or stops within MIN_HOURS of its start (too little evidence before the timeout), gives no
incident; `Played.stats` counts them. Runs play in worker processes (`EMBODIQ_INCIDENT_WORKERS`, default the CPU
count less one; 1 plays in this process). The order of incidents does not depend on the worker count.
"""

from dataclasses import dataclass, field
import os
import random
import time

from .known_causes import KNOWN_CAUSES, PNEUMATIC

MACHINE_HOURS = 30  # machine hours each generated run may play before it counts as "no stop"
MIN_HOURS = 0.5  # a run that stops sooner has under half an hour of evidence before its timeout: skipped
STEP_HOURS = (0.15, 0.3)  # sample spacing drawn per run (the live cell samples every 0.2 h)
TIMEOUT = 104
LUBRICATION = (("factory grease", 0.5), ("oiled", 0.2), ("washed out", 0.3))
# Starting ages per (cause, station): around the age where the physics starts to stop the cell (found by playing a
# grid of ages and conditions; the band is narrow because a fault barely changes a stroke until it stalls it).
AGES = {("A", "pusher"): (2.24, 2.31), ("A", "sealer"): (2.24, 2.31), ("C", "pusher"): (1.68, 1.92),
        ("C", "sealer"): (1.62, 1.72), ("E", "pusher"): (1.85, 2.60), ("E", "sealer"): (1.85, 2.60),
        ("B", "pusher"): (0.975, 0.999), ("B", "sealer"): (0.975, 0.999)}
RANGES = {"ambient_c": (15, 30), "temperature_c": (20, 75), "shift_mm": (3, 15), "begins_hours": (1, 25),
          "capacity": (0.0, 0.08), "leak_mm": (5, 8), "worn_temperature_c": (55, 80)}
# How often each cause is drawn: A stops the cell least often (a fitting leak mostly keeps it running, P31), so it is
# drawn three times as often to keep the known causes' incident counts closer (a design choice).
CAUSE_WEIGHTS = {"A": 3}
WORN_DRY = {"A": 0.7, "C": 1.0}  # share of runs whose faulted station also lost its lubrication (washed out)
SOURCE = ("assumed: generation ranges chosen so that the physics stops the cell within a run (a grid of starting "
          "ages played on the physics cell); not measured on any real cell")


class UnlistedFault(ValueError):
    """An unlisted fault (U1, U2, U5) or an unknown letter was asked for: never part of a generated incident."""


def scenario(rng, index, cause):
    """One physics fault scenario with a single fault of known cause `cause` (A-E), drawn from `rng`."""
    from .fault_scenarios import parse_scenario  # generation only: naming a live episode never loads it
    if cause not in KNOWN_CAUSES:
        raise UnlistedFault(f"{cause!r} is not a known cause; generated incidents hold known causes "
                            f"{', '.join(KNOWN_CAUSES)} only (unlisted faults never enter training)")
    station = "air-line" if KNOWN_CAUSES[cause].stations == ("air-line",) else rng.choice(PNEUMATIC)
    fault = {"id": "F1", "kind": cause, "station": station, "component": "generated"}
    if cause == "B" and rng.random() < 0.5:
        fault.update(mode="shifted", begins_hours=round(rng.uniform(*RANGES["begins_hours"]), 2),
                     shift_mm=round(rng.uniform(*RANGES["shift_mm"]), 1))
    elif cause == "D":
        fault["begins_hours"] = round(rng.uniform(*RANGES["begins_hours"]), 2)
        if rng.random() < 0.6:
            fault["capacity"] = round(rng.uniform(*RANGES["capacity"]), 3)
        else:
            fault["leak_mm"] = round(rng.uniform(*RANGES["leak_mm"]), 2)
    else:
        fault["starting_age"] = round(rng.uniform(*AGES[(cause, station)]), 3)
        if cause == "A":
            fault["line"] = rng.choice(("cap", "rod"))
    names, weights = zip(*LUBRICATION)
    conditions = {"ambient_c": round(rng.uniform(*RANGES["ambient_c"]), 1),
                  "stations": {name: {"temperature_c": round(rng.uniform(*RANGES["temperature_c"]), 1),
                                      "lubrication": rng.choices(names, weights)[0]} for name in PNEUMATIC}}
    if cause in ("A", "C"):  # a part that wears in hours: hot, and mostly dry (wear speed follows from these)
        conditions["stations"][station] = {
            "temperature_c": round(rng.uniform(*RANGES["worn_temperature_c"]), 1),
            "lubrication": "washed out" if rng.random() < WORN_DRY[cause] else "factory grease"}
    return parse_scenario({"format": "physics", "name": f"generated-{index}", "title": "Generated incident",
                           "machine_hours": MACHINE_HOURS, "seed": rng.randrange(2 ** 31), "conditions": conditions,
                           "faults": [fault]})


def _play(job):
    """Play one generated run up to its first fault 104: (index, samples or None, why, seconds)."""
    from .packaging import PERIOD
    from .physics_cell import play
    index, played, step = job
    began, samples = time.process_time(), []
    for sample in play(played, run_seconds=played["machine_hours"] / step * PERIOD):
        samples.append(sample)
        if any(sample["stations"][name]["FaultCode"] == TIMEOUT for name in PNEUMATIC):
            break
    seconds = time.process_time() - began
    if not any(samples[-1]["stations"][name]["FaultCode"] == TIMEOUT for name in PNEUMATIC):
        return index, None, "no stop", seconds
    if samples[-1]["machine_hours"] < MIN_HOURS:
        return index, None, "stopped too early", seconds
    return index, samples, None, seconds


def workers():
    """How many processes play generated runs (EMBODIQ_INCIDENT_WORKERS, default CPU count less one)."""
    given = os.environ.get("EMBODIQ_INCIDENT_WORKERS")
    return max(1, int(given)) if given else max(1, (os.cpu_count() or 2) - 1)


@dataclass
class Played:
    """The generated runs that stopped, in order: iterate for (index, cause, samples). `stats` counts every run
    played, the ones kept and why the others were skipped, and the CPU seconds the plays took."""
    seed: int
    causes: tuple
    processes: int = None
    stats: dict = field(default_factory=lambda: {"played": 0, "kept": 0, "no stop": 0, "stopped too early": 0,
                                                 "cpu_seconds": 0.0})

    def __iter__(self):
        for cause in self.causes:
            if cause not in KNOWN_CAUSES:
                raise UnlistedFault(f"{cause!r} is not a known cause; unlisted faults never enter training")
        rng = random.Random(f"physics-incidents:{self.seed}")
        processes = self.processes or workers()
        index = 0

        def batch(size):
            nonlocal index
            jobs = []
            for _ in range(size):
                index += 1
                cause = rng.choices(self.causes, [CAUSE_WEIGHTS.get(c, 1) for c in self.causes])[0]
                jobs.append((index, scenario(rng, index, cause), rng.uniform(*STEP_HOURS)))
            return jobs

        def results(jobs, run):
            for (i, played, _), (_, samples, why, seconds) in zip(jobs, run(jobs)):
                self.stats["played"] += 1
                self.stats["cpu_seconds"] = round(self.stats["cpu_seconds"] + seconds, 2)
                if samples is None:
                    self.stats[why] += 1
                    continue
                self.stats["kept"] += 1
                yield i, played["faults"][0]["kind"], samples

        if processes == 1:
            while True:
                yield from results(batch(1), lambda jobs: map(_play, jobs))
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(processes) as pool:
            while True:
                yield from results(batch(processes * 2), lambda jobs: pool.map(_play, jobs))
