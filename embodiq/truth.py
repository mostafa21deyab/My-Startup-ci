"""Injected-fault truth store: what the simulated packaging cell was scripted to do, kept apart from evidence.

Its own SQLite file (`truth.sqlite` in the demo directory), never the evidence store or the workflow store. Only the
dashboard's scorecard (`embodiq.scorecard`) reads it, and only with `read_run`, which works only after the run ended;
a run that has not ended (or never recorded its end) raises `RunStillLive`, so no page or API can show it while
incidents are handled.

- `runs`: one row per demo run: the full scenario, seed, run seconds and time compression, when it started (wall
  clock and the stations' machine clock) and when it ended.
- `injected_faults`: one row per injected fault, written when playback reaches its onset (a fault scheduled after
  the run stopped is never recorded), with the wall time and machine hours it began. `params` keeps the full
  scenario entry, so causes added later need no schema change. With a fault reset, `repaired_at` and
  `repaired_machine_hours` say when maintenance fixed it (both empty if it was never repaired in the run).
- `recorded_faults` (#66): what a public dataset states really went wrong in a replayed part of it, in the data
  contract's shape (`embodiq.datasets`): kind, where, began, out of spec, stop and repair times on the source clock
  (None when the source does not say), and the source's own params. An injected fault is the simulator's kind of
  recorded fault; a replay run's scenario names the dataset and part instead of a fault scenario. They are written
  before the replay and stay hidden, like injected faults, until the run ends.
  A physics run (#70) writes its injected faults here too, as playback reaches them: a row when the fault begins
  (params: starting age, drawn life, conditions, its physical signature, not detectable), then out of spec (②),
  stop (③) and repair as they happen, on the run's clock. Its `injected_faults` table stays empty.
"""

from contextlib import closing
import json
import sqlite3

from .fault_scenarios import known_cause_name
from .store import connect_readonly, has_table, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, scenario_json TEXT NOT NULL, seed INTEGER NOT NULL, run_seconds REAL NOT NULL,
    compression REAL NOT NULL, started_at TEXT NOT NULL, machine_start TEXT, ended_at TEXT);
CREATE TABLE IF NOT EXISTS injected_faults (
    run_id INTEGER NOT NULL REFERENCES runs(id), fault_id TEXT NOT NULL, cause TEXT NOT NULL,
    station TEXT NOT NULL, component TEXT NOT NULL, onset_hours REAL NOT NULL, began_at TEXT NOT NULL,
    began_machine_hours REAL NOT NULL, params_json TEXT NOT NULL, repaired_at TEXT, repaired_machine_hours REAL,
    PRIMARY KEY (run_id, fault_id));
CREATE TABLE IF NOT EXISTS recorded_faults (
    run_id INTEGER NOT NULL REFERENCES runs(id), fault_id TEXT NOT NULL, kind TEXT NOT NULL, location TEXT NOT NULL,
    began_at TEXT NOT NULL, out_of_spec_at TEXT, stop_at TEXT, repaired_at TEXT, params_json TEXT NOT NULL,
    PRIMARY KEY (run_id, fault_id));
"""


class RunStillLive(RuntimeError):
    """The run has not ended: injected faults stay hidden."""


class TruthStore:
    def __init__(self, path, clock=utc_now):
        """`clock()` gives the wall time written for run start/end and fault start/repair; an offline replay
        (`embodiq.multi_seed`) passes its own replay clock."""
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self.clock = clock

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.db.close()

    def start_run(self, scenario, seed, run_seconds, machine_start=None):
        compression = scenario["machine_hours"] * 3600 / run_seconds
        with self.db:
            return self.db.execute(
                "INSERT INTO runs (scenario_json, seed, run_seconds, compression, started_at, machine_start) "
                "VALUES (?, ?, ?, ?, ?, ?)", (json.dumps(scenario), seed, run_seconds, compression, self.clock(),
                                              machine_start.isoformat() if machine_start else None)).lastrowid

    def fault_began(self, run_id, fault, machine_hours):
        with self.db:
            self.db.execute(
                "INSERT INTO injected_faults (run_id, fault_id, cause, station, component, onset_hours, began_at, "
                "began_machine_hours, params_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, fault["id"], fault["cause"], fault["station"], fault["component"], fault["onset_hours"],
                 self.clock(), machine_hours, json.dumps(fault)))

    def fault_repaired(self, run_id, fault_id, machine_hours):
        """Maintenance fixed the injected fault at a fault reset (scenarios with `reset_hours`)."""
        with self.db:
            self.db.execute("UPDATE injected_faults SET repaired_at=?, repaired_machine_hours=? "
                            "WHERE run_id=? AND fault_id=? AND repaired_at IS NULL",
                            (self.clock(), machine_hours, run_id, fault_id))

    def record_fault(self, run_id, fault):
        """A recorded fault of a replayed source (the data contract's dict: id, kind, where, began_at, and optional
        out_of_spec_at, stop_at, repaired_at, params)."""
        with self.db:
            self.db.execute(
                "INSERT INTO recorded_faults (run_id, fault_id, kind, location, began_at, out_of_spec_at, stop_at, "
                "repaired_at, params_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, fault["id"], fault["kind"], fault["where"], fault["began_at"], fault.get("out_of_spec_at"),
                 fault.get("stop_at"), fault.get("repaired_at"), json.dumps(fault.get("params") or {})))

    def mark_fault(self, run_id, fault_id, field):
        """A physics run's recorded fault reached a mark (#70): "out_of_spec_at" (②), "stop_at" (③) or
        "repaired_at", at the store's clock now. The first time counts."""
        if field not in ("out_of_spec_at", "stop_at", "repaired_at"):
            raise ValueError(f"Unknown recorded-fault mark {field!r}")
        with self.db:
            self.db.execute(f"UPDATE recorded_faults SET {field}=? WHERE run_id=? AND fault_id=? AND {field} IS NULL",
                            (self.clock(), run_id, fault_id))

    def write_sample(self, run_id, sample, recorded=None):
        """Write what one played sample says about the truth: the legacy cell's injected faults (`onsets`,
        `repairs`) and a physics run's marks (#70). `recorded`: id -> recorded fault from
        `physics_cell.recorded_faults`; its params (starting age, drawn life, conditions, signature) go into the
        store when the fault begins, never anywhere else."""
        for fault in sample["onsets"]:
            self.fault_began(run_id, fault, sample["machine_hours"])
        for fault_id in sample["repairs"]:
            self.fault_repaired(run_id, fault_id, sample["machine_hours"])
        for mark in sample.get("marks", ()):
            fault = recorded[mark["id"]]
            if mark["mark"] == "began":
                params = dict(fault["params"], listed=fault["listed"], sudden=fault["sudden"],
                              shown_by=fault["shown_by"], not_detectable=fault["not_detectable"],
                              would_show=fault["would_show"], began_machine_hours=sample["machine_hours"])
                self.record_fault(run_id, {"id": fault["id"], "kind": fault["kind"], "where": fault["where"],
                                           "began_at": self.clock(), "params": params})
            else:
                self.mark_fault(run_id, mark["id"], f"{mark['mark']}_at")

    def end_run(self, run_id):
        with self.db:
            self.db.execute("UPDATE runs SET ended_at=? WHERE id=? AND ended_at IS NULL", (self.clock(), run_id))


def read_run(path, run_id=None):
    """A finished run and its injected faults, for the scorecard. Defaults to the latest run."""
    with closing(connect_readonly(path)) as db:
        run = db.execute("SELECT * FROM runs WHERE id=?" if run_id else "SELECT * FROM runs ORDER BY id DESC LIMIT 1",
                         (run_id,) if run_id else ()).fetchone()
        if run is None:
            raise LookupError("No recorded run")
        if run["ended_at"] is None:
            raise RunStillLive("The run has not ended; injected faults stay hidden")
        faults = db.execute("SELECT * FROM injected_faults WHERE run_id=? ORDER BY began_machine_hours, fault_id",
                            (run["id"],)).fetchall()
        recorded = db.execute("SELECT * FROM recorded_faults WHERE run_id=? ORDER BY began_at, fault_id",
                              (run["id"],)).fetchall() if has_table(db, "recorded_faults") else []
    return {"id": run["id"], "scenario": json.loads(run["scenario_json"]), "seed": run["seed"],
            "run_seconds": run["run_seconds"], "compression": run["compression"], "started_at": run["started_at"],
            "machine_start": run["machine_start"], "ended_at": run["ended_at"],
            "injected_faults": [{"id": f["fault_id"], "cause": f["cause"], "station": f["station"],
                                 "component": f["component"], "known_cause": known_cause_name(dict(f)),
                                 "onset_hours": f["onset_hours"], "began_at": f["began_at"],
                                 "began_machine_hours": f["began_machine_hours"], "repaired_at": f["repaired_at"],
                                 "repaired_machine_hours": f["repaired_machine_hours"],
                                 "params": json.loads(f["params_json"])} for f in faults],
            "recorded_faults": [{"id": f["fault_id"], "kind": f["kind"], "where": f["location"],
                                 "began_at": f["began_at"], "out_of_spec_at": f["out_of_spec_at"],
                                 "stop_at": f["stop_at"], "repaired_at": f["repaired_at"],
                                 "params": json.loads(f["params_json"])} for f in recorded]}
