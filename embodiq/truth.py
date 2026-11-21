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
"""

from contextlib import closing
import json
import sqlite3

from .fault_scenarios import known_cause_name
from .store import connect_readonly, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, scenario_json TEXT NOT NULL, seed INTEGER NOT NULL, run_seconds REAL NOT NULL,
    compression REAL NOT NULL, started_at TEXT NOT NULL, machine_start TEXT, ended_at TEXT);
CREATE TABLE IF NOT EXISTS injected_faults (
    run_id INTEGER NOT NULL REFERENCES runs(id), fault_id TEXT NOT NULL, cause TEXT NOT NULL,
    station TEXT NOT NULL, component TEXT NOT NULL, onset_hours REAL NOT NULL, began_at TEXT NOT NULL,
    began_machine_hours REAL NOT NULL, params_json TEXT NOT NULL, repaired_at TEXT, repaired_machine_hours REAL,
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
    return {"id": run["id"], "scenario": json.loads(run["scenario_json"]), "seed": run["seed"],
            "run_seconds": run["run_seconds"], "compression": run["compression"], "started_at": run["started_at"],
            "machine_start": run["machine_start"], "ended_at": run["ended_at"],
            "injected_faults": [{"id": f["fault_id"], "cause": f["cause"], "station": f["station"],
                                 "component": f["component"], "known_cause": known_cause_name(dict(f)),
                                 "onset_hours": f["onset_hours"], "began_at": f["began_at"],
                                 "began_machine_hours": f["began_machine_hours"], "repaired_at": f["repaired_at"],
                                 "repaired_machine_hours": f["repaired_machine_hours"],
                                 "params": json.loads(f["params_json"])} for f in faults]}
