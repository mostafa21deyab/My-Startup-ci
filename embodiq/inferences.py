"""Inference store: everything Embodiq makes from evidence, kept beside the observations and never mixed into them.

The rule (ADR 0001, ADR 0002, owner decision J9 2026-11-23): what a model or code infers from evidence lives here,
in its own SQLite file (`inferences.sqlite`). It never goes into the evidence store, and never into the team
workflow store, which holds only human work. This file belongs to one evidence file and one team workflow store
(`beside(workflow_path)`). Every row cites the observation ids or incident ids it rests on and copies no
observation.

- `models`: each model that wrote inferences, by id and version, with its fitted parameters (for bands: every band).
  An inference always names the model version that wrote it, so a refit never rewrites history.
- `inferences`: one row per inference. `kind` says what it is:
    - "deviation" (#49 healthy-baseline bands; #50 TSPulse writes the same kind under model id "tspulse"),
    - "health_score" (#50 TSPulse: one per scored sample, `started_at`..`ended_at` its reports),
    - "early_warning" (#57: one per method, straight-line trend or Chronos, open while it warns),
    - "case_match" (#58 case memory: one per fault incident episode, with `incident_id`: case matches, similar
      episodes and recurrence, compared only with what the team had recorded before the episode opened),
    - "likely_causes" (#51, with `incident_id`).
  A warning episode (#75) is a team record in the workflow store; what is inferred for it (its case
  match, evidence pack, explanation, follow-up answers) is kept here under its id, like an incident episode's.
  `source`/`endpoint` scope it to one machine, `subject` to one signal (or None for the whole machine). An inference
  spans receive time `started_at`..`ended_at` (None while it still holds) and rests on observations
  `first_observation_id`..`last_observation_id`. `payload_json` holds the kind's own fields.
- `consumers`: how far each evaluating model has read the evidence (last observation id) and its running state, so a
  restart resumes without judging a report twice.
- What the team reads per fault incident episode (`AI_TABLES`), each row labelled with who wrote it:
    - `evidence_packs` (#53): the evidence pack, built by code alone. One per record and kind (#87): a warning
      episode that became the incident episode keeps its warning pack beside the stop's.
    - `written_explanations` (#54, #55): the incident explanation record per language and pack. `writer` is "model" (the
      local model's checked text) or "template"; `model_id` is the local model asked (None: not asked);
      `fallback_reason` says why the template is shown instead of the model's text (None: no fallback).
    - `follow_up_answers` (#56): one row per answer shown. `answerer` is "model" or "retrieval" (evidence lines);
      `model_id` and `fallback_reason` as above.
    - `investigation_results`: what an investigation run produced, by run id: the investigator's written report
      (`kind` "report") or the explanation run's summary (`kind` "explanation": which path showed the explanation
      and both check scores). `label` names it ("Investigation report (local model <id>)", or the explanation's path
      name); `model_id` is the local model asked. The run itself, its claim on the queue (ADR 0003), stays in the
      team workflow store.
  None of this is training data. Case memory and any training read only the team's confirmed-cause records.

Writers use `InferenceStore`. Every page and API reads through the read functions (`read_inferences`,
`evidence_pack`, `written_explanation`, `follow_up_records`, ...); they open the file read-only and never create it.
`migrate_from_workflow` moves these rows, and the investigation runs' results, out of a team workflow file from
before J9, once, at startup.
"""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from .store import connect_readonly, has_table, utc_now


def beside(workflow_path):
    """The inference store paired with a team workflow store: "x.workflow.sqlite" -> "x.inferences.sqlite",
    "workflow.sqlite" -> "inferences.sqlite", any other name -> name + ".inferences.sqlite"."""
    path = Path(workflow_path)
    if path.name.endswith("workflow.sqlite"):
        return path.with_name(path.name.removesuffix("workflow.sqlite") + "inferences.sqlite")
    return path.with_name(path.name + ".inferences.sqlite")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _label(record, shown):
    """(model id, fallback reason) of an explanation or follow-up answer record: which local model was asked, and
    why its text is not shown."""
    model = shown.get("model") or record.get("model") or {}
    return model.get("served_name"), (shown.get("fallback") or {}).get("reason")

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
CREATE TABLE IF NOT EXISTS evidence_packs (
    incident_id TEXT NOT NULL, pack_id TEXT NOT NULL, payload_json TEXT NOT NULL, built_at TEXT NOT NULL,
    PRIMARY KEY (incident_id, pack_id));
CREATE TABLE IF NOT EXISTS written_explanations (
    incident_id TEXT NOT NULL, language TEXT NOT NULL, pack_id TEXT NOT NULL, run_id TEXT NOT NULL,
    writer TEXT NOT NULL, model_id TEXT, fallback_reason TEXT, payload_json TEXT NOT NULL, written_at TEXT NOT NULL,
    PRIMARY KEY (incident_id, language, pack_id));
CREATE TABLE IF NOT EXISTS follow_up_answers (
    id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL, pack_id TEXT NOT NULL, answerer TEXT NOT NULL,
    status TEXT NOT NULL, model_id TEXT, fallback_reason TEXT, payload_json TEXT NOT NULL, asked_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS follow_up_answers_by_incident ON follow_up_answers(incident_id, id);
CREATE TABLE IF NOT EXISTS investigation_results (
    run_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL, kind TEXT NOT NULL, model_id TEXT, label TEXT NOT NULL,
    payload_json TEXT NOT NULL, written_at TEXT NOT NULL);
"""
# Made by code or a model from evidence, read by the team per incident episode: kept here, never in the team
# workflow store (owner decision J9).
AI_TABLES = ("evidence_packs", "written_explanations", "follow_up_answers")
DEFAULT_LANGUAGE = "en"  # as embodiq.language; explanation records from before #55 are English


# A record keeps one evidence pack per kind it has had (#87, ADR 0008): a warning episode's, then, once its station
# stopped, the incident episode's. Explanations are kept per pack. Files from before #87 kept one of each per record.
REKEYED = {"evidence_packs": ("incident_id", "pack_id"), "written_explanations": ("incident_id", "language", "pack_id")}


def _rekey(db):
    """Move a file from before #87 to the keys above, keeping every row and its order."""
    for table, key in REKEYED.items():
        columns = db.execute(f"PRAGMA table_info({table})").fetchall()
        if not columns or tuple(c[1] for c in sorted((c for c in columns if c[5]), key=lambda c: c[5])) == key:
            continue
        with db:
            db.execute(f"ALTER TABLE {table} RENAME TO {table}_before_87")
        db.executescript(SCHEMA)
        with db:
            db.execute(f"INSERT INTO {table} SELECT * FROM {table}_before_87 ORDER BY rowid")
            db.execute(f"DROP TABLE {table}_before_87")


class InferenceStore:
    """The writing side. Group a consumer's writes and its cursor in one `transaction()`."""

    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        _rekey(self.db)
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

    def record_pack(self, incident_id, pack):
        """Keep an episode's evidence pack; a pack, once built, is kept. A record that became the incident episode
        (ADR 0008) keeps its warning pack beside the stop's. Returns whether it was new."""
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO evidence_packs(incident_id,pack_id,payload_json,built_at) "
                                   "VALUES(?,?,?,?)", (incident_id, pack["id"], encode(pack), utc_now())).rowcount == 1

    def record_explanation(self, incident_id, run_id, record, written_at=None):
        """Keep the local writer's latest record (`embodiq.writer.write`) of an incident episode in its language:
        what is shown, the checked text, and its label."""
        model_id, reason = _label(record, record["explanation"])
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO written_explanations(incident_id,language,pack_id,run_id,writer,model_id,"
                "fallback_reason,payload_json,written_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (incident_id, record.get("language", DEFAULT_LANGUAGE), record["pack_id"], run_id, record["writer"],
                 model_id, reason, encode(record | {"run_id": run_id}), written_at or utc_now()))

    def record_follow_up(self, incident_id, record, asked_at=None, identifier=None):
        """Keep one follow-up answer record (`embodiq.follow_up.answer`): what was shown, the checked text, and its
        label. Returns its id."""
        shown = record["shown"]
        model_id, reason = _label(record, shown)
        with self.db:
            return self.db.execute(
                "INSERT OR IGNORE INTO follow_up_answers(id,incident_id,pack_id,answerer,status,model_id,"
                "fallback_reason,payload_json,asked_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (identifier, incident_id, shown["pack_id"], shown["answerer"], shown["status"], model_id, reason,
                 encode(record), asked_at or utc_now())).lastrowid

    def record_investigation_result(self, run_id, incident_id, model_id, result, written_at=None):
        """Keep what an investigation run produced (`embodiq.agent`), labelled; a later write for the run replaces
        it."""
        kind = result.get("kind", "report")
        label = ((result.get("path") or {}).get("label") or "Incident explanation run" if kind == "explanation"
                 else f"Investigation report (local model {model_id})")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO investigation_results(run_id,incident_id,kind,model_id,label,"
                            "payload_json,written_at) VALUES(?,?,?,?,?,?,?)",
                            (run_id, incident_id, kind, model_id, label, encode(result), written_at or utc_now()))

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


def inferences_after(path, kind, after_id, limit=200):
    """Inferences of a kind with an id above `after_id`, in the order written (a consumer's next page)."""
    if path is None or not Path(path).exists():
        return []
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "inferences"):
            return []
        rows = db.execute("SELECT i.*, m.title AS model_title FROM inferences i LEFT JOIN models m "
                          "ON m.id = i.model_id AND m.version = i.model_version WHERE i.kind=? AND i.id>? "
                          "ORDER BY i.id LIMIT ?", (kind, after_id, limit)).fetchall()
    return [_shape(row) for row in rows]


def last_id(path, kind):
    """The id of the newest inference of a kind; 0 when there is none."""
    if path is None or not Path(path).exists():
        return 0
    with closing(connect_readonly(path)) as db:
        if not has_table(db, "inferences"):
            return 0
        return db.execute("SELECT COALESCE(MAX(id),0) FROM inferences WHERE kind=?", (kind,)).fetchone()[0]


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


# ---- What the team reads per incident episode (AI_TABLES) --------------------------------------------------------

def _read(path, table, query, args):
    if path is None or not Path(path).exists():
        return []
    with closing(connect_readonly(path)) as db:
        if not has_table(db, table):
            return []
        return db.execute(query, args).fetchall()


def evidence_pack(path, incident_id, kind=None):
    """The episode's newest evidence pack (of `kind`, "fault" or "warning", when given), or None while it is not
    built."""
    found = [pack for pack in evidence_packs_of(path, incident_id) if kind is None or pack["incident"]["kind"] == kind]
    return found[-1] if found else None


def evidence_packs_of(path, incident_id):
    """Every evidence pack of one record, oldest first: a warning episode's, then the stop's once it became the
    incident episode (ADR 0008)."""
    return [json.loads(row[0]) for row in _read(
        path, "evidence_packs", "SELECT payload_json FROM evidence_packs WHERE incident_id=? ORDER BY rowid",
        (incident_id,))]


def evidence_pack_ids(path):
    """The incident ids that have an evidence pack."""
    return {row[0] for row in _read(path, "evidence_packs", "SELECT incident_id FROM evidence_packs", ())}


def evidence_pack_kinds(path):
    """incident id -> the kinds of episode ("fault", "warning") it has an evidence pack for."""
    kinds = {}
    for identifier, kind in _read(path, "evidence_packs", "SELECT incident_id, json_extract(payload_json, "
                                  "'$.incident.kind') FROM evidence_packs", ()):
        kinds.setdefault(identifier, set()).add(kind)
    return kinds


def evidence_packs(path):
    """Every evidence pack, in the order built (the writer and follow-up benches read them)."""
    return [json.loads(row[0]) for row in _read(path, "evidence_packs",
                                                 "SELECT payload_json FROM evidence_packs ORDER BY rowid", ())]


def written_explanation(path, incident_id, language=DEFAULT_LANGUAGE, pack_id=None):
    """The latest local-writer record of an episode in `language` (on the evidence pack `pack_id`, when given), or
    None."""
    found = _read(path, "written_explanations", "SELECT payload_json FROM written_explanations WHERE incident_id=? "
                  "AND language=? AND (? IS NULL OR pack_id=?) ORDER BY rowid DESC LIMIT 1",
                  (incident_id, language, pack_id, pack_id))
    return json.loads(found[0][0]) if found else None


def follow_up_records(path, incident_id):
    """Every follow-up answer record of an incident episode, oldest first, each with its id and asked_at."""
    return [json.loads(row[1]) | {"id": row[0], "asked_at": row[2]} for row in _read(
        path, "follow_up_answers", "SELECT id,payload_json,asked_at FROM follow_up_answers WHERE incident_id=? "
        "ORDER BY id", (incident_id,))]


def investigation_results(path, run_ids):
    """What each listed investigation run produced: {run id: result}; a run with none is left out."""
    run_ids = list(run_ids)
    if not run_ids:
        return {}
    marks = ",".join("?" * len(run_ids))
    return {row[0]: json.loads(row[1]) for row in _read(
        path, "investigation_results", f"SELECT run_id,payload_json FROM investigation_results WHERE run_id IN ({marks})",
        run_ids)}


def _migrate_run_results(workflow_path, inference_path):
    """Move the `result` column of a workflow file's `investigation_runs` (from before the split) into
    `investigation_results`, then drop the column. The run rows, the queue claim, stay. Safe to repeat."""
    with closing(connect_readonly(workflow_path)) as db:
        if not has_table(db, "investigation_runs") or "result" not in {
                row[1] for row in db.execute("PRAGMA table_info(investigation_runs)")}:
            return 0
    with closing(sqlite3.connect(workflow_path, timeout=5)) as old, InferenceStore(inference_path) as store:
        found = old.execute("SELECT id,incident_id,model,result,COALESCE(finished_at,created_at) FROM "
                            "investigation_runs WHERE result IS NOT NULL ORDER BY rowid").fetchall()
        for run_id, incident_id, model, result, at in found:
            if not store.db.execute("SELECT 1 FROM investigation_results WHERE run_id=?", (run_id,)).fetchone():
                store.record_investigation_result(run_id, incident_id, model, json.loads(result), at)
        with old:
            old.execute("ALTER TABLE investigation_runs DROP COLUMN result")
    return len(found)


def migrate_from_workflow(workflow_path, inference_path):
    """Move the AI-made rows of a team workflow file from before J9 (`AI_TABLES`) into the inference store, then
    drop those tables from the workflow file. Safe to repeat: a row already moved is not copied twice, and a crash
    between the copy and the drop copies nothing new on the next start. Returns how many rows were found."""
    if not Path(workflow_path).exists():
        return 0
    moved = _migrate_run_results(workflow_path, inference_path)
    with closing(connect_readonly(workflow_path)) as db:
        found = [name for name in AI_TABLES if has_table(db, name)]
    if not found:
        return moved
    with closing(sqlite3.connect(workflow_path, timeout=5)) as old, InferenceStore(inference_path) as store:
        old.row_factory = sqlite3.Row
        if "evidence_packs" in found:
            for row in old.execute("SELECT * FROM evidence_packs ORDER BY rowid").fetchall():
                moved += 1
                with store.db:
                    store.db.execute("INSERT OR IGNORE INTO evidence_packs(incident_id,pack_id,payload_json,"
                                     "built_at) VALUES(?,?,?,?)",
                                     (row["incident_id"], row["pack_id"], row["payload"], row["built_at"]))
        if "written_explanations" in found:
            for row in old.execute("SELECT * FROM written_explanations ORDER BY rowid").fetchall():
                moved += 1
                language = row["language"] if "language" in row.keys() else DEFAULT_LANGUAGE  # before #55
                if not store.db.execute("SELECT 1 FROM written_explanations WHERE incident_id=? AND language=?",
                                        (row["incident_id"], language)).fetchone():
                    store.record_explanation(row["incident_id"], row["run_id"],
                                             json.loads(row["payload"]) | {"language": language}, row["written_at"])
        if "follow_up_answers" in found:
            for row in old.execute("SELECT * FROM follow_up_answers ORDER BY id").fetchall():
                moved += 1
                store.record_follow_up(row["incident_id"], json.loads(row["payload"]), row["asked_at"], row["id"])
        with old:
            for name in found:
                old.execute(f"DROP TABLE IF EXISTS {name}")
    return moved


def packs_beside(workflow_path):
    """Every evidence pack of a team workflow file's incidents, read-only, in the order built (the writer and
    follow-up benches read them): from the inference store beside it, or, for a file from before J9 not yet
    opened by the app, from its own old table."""
    found = evidence_packs(beside(workflow_path))
    if found or not Path(workflow_path).exists():
        return found
    with closing(connect_readonly(workflow_path)) as db:
        if not has_table(db, "evidence_packs"):
            return []
        return [json.loads(row[0]) for row in db.execute("SELECT payload FROM evidence_packs ORDER BY rowid")]
