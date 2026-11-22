"""Inference store: what Embodiq infers from evidence, kept beside the observations and never mixed into them.

ADR 0001 keeps observations free of explanations; this is where model inferences go. Its own SQLite file
(`inferences.sqlite`), never the evidence store or the team workflow store. It belongs to one evidence file: every
inference cites the observation ids it rests on, and copies no observation into itself.

What the team reads per incident episode is kept in the team workflow store instead (`embodiq.workflow`, beside its
incidents): the evidence pack, the incident explanations written from it and the follow-up answers. They cite the
same observation ids and inference ids, and copy no observation either.

- `models`: each model that wrote inferences, by id and version, with its fitted parameters (for bands: every band).
  An inference always names the model version that wrote it, so a refit never rewrites history.
- `inferences`: one row per inference. `kind` says what it is:
    - "deviation" (#49 healthy-baseline bands; #50 TSPulse writes the same kind under model id "tspulse"),
    - "health_score" (#50 TSPulse: one per scored sample, `started_at`..`ended_at` its reports),
    - "early_warning" (#57: one per method, straight-line trend or Chronos, open while it warns),
    - "case_match" (#58 case memory: one per fault incident episode, with `incident_id`: case matches, similar
      episodes and recurrence, compared only with what the team had recorded before the episode opened),
    - later kinds: "likely_causes" (#51, with `incident_id`), ...
  `source`/`endpoint` scope it to one machine, `subject` to one signal (or None for the whole machine). An inference
  spans receive time `started_at`..`ended_at` (None while it still holds) and rests on observations
  `first_observation_id`..`last_observation_id`. `payload_json` holds the kind's own fields.
- `consumers`: how far each evaluating model has read the evidence (last observation id) and its running state, so a
  restart resumes without judging a report twice.

Writers use `InferenceStore`; every page and API reads through `read_inferences`, which opens the file read-only
and never creates it.
"""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from .store import connect_readonly, has_table, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS models (
    id TEXT NOT NULL, version TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, params_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL, PRIMARY KEY (id, version));
CREATE TABLE IF NOT EXISTS inferences (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, model_id TEXT NOT NULL, model_version TEXT NOT NULL,
    source TEXT NOT NULL, endpoint TEXT NOT NULL, subject TEXT, incident_id TEXT,
    started_at TEXT NOT NULL, ended_at TEXT,
    first_observation_id INTEGER NOT NULL, last_observation_id INTEGER NOT NULL,
    payload_json TEXT NOT NULL, recorded_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    FOREIGN KEY (model_id, model_version) REFERENCES models(id, version));
CREATE INDEX IF NOT EXISTS inferences_by_source ON inferences(kind, source, started_at);
CREATE TABLE IF NOT EXISTS consumers (
    id TEXT PRIMARY KEY, observation_id INTEGER NOT NULL, state_json TEXT NOT NULL, updated_at TEXT NOT NULL);
"""


class InferenceStore:
    """The writing side. Group a consumer's writes and its cursor in one `transaction()`."""

    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        with self.db:
            yield self

    def register_model(self, model_id, version, kind, title, params):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO models (id, version, kind, title, params_json, recorded_at) "
                            "VALUES (?, ?, ?, ?, ?, ?)", (model_id, version, kind, title, json.dumps(params),
                                                          utc_now()))

    def open(self, kind, model, source, endpoint, subject, started_at, observation_id, payload, incident_id=None):
        """A new inference resting on one observation so far. `model` is (id, version). Returns its id."""
        now = utc_now()
        return self.db.execute(
            "INSERT INTO inferences (kind, model_id, model_version, source, endpoint, subject, incident_id, "
            "started_at, first_observation_id, last_observation_id, payload_json, recorded_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kind, *model, source, endpoint, subject, incident_id, started_at, observation_id, observation_id,
             json.dumps(payload), now, now)).lastrowid

    def update(self, inference_id, observation_id, payload, ended_at=None):
        """Extend an inference to a later observation; `ended_at` closes it."""
        self.db.execute("UPDATE inferences SET last_observation_id=?, payload_json=?, ended_at=?, updated_at=? "
                        "WHERE id=?", (observation_id, json.dumps(payload), ended_at, utc_now(), inference_id))

    def consumer(self, consumer_id):
        """(last observation id read, state) of an evaluating model; (0, {}) before its first read."""
        row = self.db.execute("SELECT observation_id, state_json FROM consumers WHERE id=?",
                              (consumer_id,)).fetchone()
        return (row[0], json.loads(row[1])) if row else (0, {})

    def advance(self, consumer_id, observation_id, state):
        self.db.execute("INSERT OR REPLACE INTO consumers (id, observation_id, state_json, updated_at) "
                        "VALUES (?, ?, ?, ?)", (consumer_id, observation_id, json.dumps(state), utc_now()))


def _shape(row):
    return {"id": row["id"], "kind": row["kind"],
            "model": {"id": row["model_id"], "version": row["model_version"], "title": row["model_title"]},
            "source": row["source"], "endpoint": row["endpoint"], "subject": row["subject"],
            "incident_id": row["incident_id"], "started_at": row["started_at"], "ended_at": row["ended_at"],
            "evidence": {"first_observation_id": row["first_observation_id"],
                         "last_observation_id": row["last_observation_id"]},
            "payload": json.loads(row["payload_json"])}


def read_inferences(path, kind=None, source=None, model_id=None, open_only=False, limit=1000):
    """Inferences oldest first, optionally of one kind, source or model; `open_only` keeps those still holding.
    A missing store has none."""
    if path is None or not Path(path).exists():
        return []
    where, args = [], []
    for column, value in (("kind", kind), ("source", source), ("model_id", model_id)):
        if value is not None:
            where.append(f"i.{column}=?")
            args.append(value)
    if open_only:
        where.append("i.ended_at IS NULL")
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "inferences"):
            return []
        rows = db.execute(f"SELECT i.*, m.title AS model_title FROM inferences i LEFT JOIN models m "
                          f"ON m.id = i.model_id AND m.version = i.model_version{clause} "
                          "ORDER BY julianday(i.started_at), i.id LIMIT ?", (*args, limit)).fetchall()
    return [_shape(row) for row in rows]


def latest_inference(path, kind, source, moment=None):
    """A source's latest inference of a kind, begun by `moment` when given; None when it has none."""
    if path is None or not Path(path).exists():
        return None
    since = " AND julianday(i.started_at) <= julianday(?)" if moment else ""
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "inferences"):
            return None
        row = db.execute("SELECT i.*, m.title AS model_title FROM inferences i LEFT JOIN models m "
                         "ON m.id = i.model_id AND m.version = i.model_version WHERE i.kind=? AND i.source=?"
                         f"{since} ORDER BY julianday(i.started_at) DESC, i.id DESC LIMIT 1",
                         (kind, source, *([moment] if moment else []))).fetchone()
    return row and _shape(row)


def read_model(path, model_id, version):
    """A model's registered record and parameters, or None."""
    if path is None or not Path(path).exists():
        return None
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "models"):
            return None
        row = db.execute("SELECT * FROM models WHERE id=? AND version=?", (model_id, version)).fetchone()
    return row and {"id": row["id"], "version": row["version"], "kind": row["kind"], "title": row["title"],
                    "params": json.loads(row["params_json"])}


def evaluated_up_to(path, consumer_id):
    """The last observation id a consumer has judged; 0 before it judged any."""
    if path is None or not Path(path).exists():
        return 0
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "consumers"):
            return 0
        row = db.execute("SELECT observation_id FROM consumers WHERE id=?", (consumer_id,)).fetchone()
    return row[0] if row else 0


def consumer_state(path, consumer_id):
    """(last observation id judged, state) of a consumer, read-only; (0, {}) before it judged any."""
    if path is None or not Path(path).exists():
        return 0, {}
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "consumers"):
            return 0, {}
        row = db.execute("SELECT observation_id, state_json FROM consumers WHERE id=?", (consumer_id,)).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, {})
