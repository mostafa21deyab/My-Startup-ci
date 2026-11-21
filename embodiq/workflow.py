"""App-local team workflow. Evidence is opened read-only; sync is explicit and bounded."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from threading import RLock
from uuid import uuid4

from . import confirmed_causes
from .language import DEFAULT_LANGUAGE, LANGUAGES
from .store import utc_now
from .rules import downstream_interlock, command_feedback_mismatch, usable_value

TABLES = {"observation": "observations", "diagnostic": "collection_diagnostics"}


class WorkflowError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def serial(row):
    return {key: value.hex() if isinstance(value, bytes) else value for key, value in dict(row).items()}


def signature(row):
    return sha256(encode(serial(row)).encode()).hexdigest()


def file_identity(path):
    stat = Path(path).stat()
    return encode([str(Path(path).resolve()), stat.st_dev, stat.st_ino])


@contextmanager
def source_connection(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        yield db


def validate_config(config):
    if not isinstance(config, dict) or set(config) - {"assets"} or not isinstance(config.get("assets"), list):
        raise ValueError("Workspace config must contain an assets list")
    if len(config["assets"]) > 100:
        raise ValueError("At most 100 configured assets are supported")
    seen = set()
    for asset in config["assets"]:
        if not isinstance(asset, dict) or set(asset) - {"source", "endpoint", "name", "location", "response_team", "stakeholders", "demo"}:
            raise ValueError("Unknown workspace asset fields")
        for key in ("source", "endpoint"):
            if not isinstance(asset.get(key), str) or not 1 <= len(asset[key].strip()) <= 500:
                raise ValueError("Each asset requires bounded source and endpoint labels")
        identity = (asset["source"], asset["endpoint"])
        if identity in seen:
            raise ValueError("Duplicate configured source/endpoint")
        seen.add(identity)
        for key in ("name", "location", "response_team"):
            value = asset.get(key)
            if value is not None and (not isinstance(value, str) or not 1 <= len(value.strip()) <= 120):
                raise ValueError("Asset metadata labels must contain 1..120 characters")
        recipients = asset.get("stakeholders", [])
        if not isinstance(recipients, list) or len(recipients) > 20 or any(
                not isinstance(item, str) or not 1 <= len(item.strip()) <= 100 for item in recipients):
            raise ValueError("stakeholders must contain at most 20 labels of 1..100 characters")
        if len(set(item.strip() for item in recipients)) != len(recipients):
            raise ValueError("Stakeholder labels must be distinct")
        if type(asset.get("demo", False)) is not bool:
            raise ValueError("demo must be boolean")
    return config


class Workflow:
    def __init__(self, evidence_path, path, config=None, procedure_catalog=None):
        self.evidence_path, self.path = Path(evidence_path), Path(path)
        if self.evidence_path.resolve() == self.path.resolve():
            raise ValueError("Workflow database must be separate from evidence")
        if self.evidence_path.exists() and self.path.exists() and self.evidence_path.samefile(self.path):
            raise ValueError("Workflow database must be separate from evidence")
        self.procedure_catalog = procedure_catalog
        self.database_lock = RLock()
        self.config = validate_config(config if config is not None else {"assets": []})

    @contextmanager
    def connection(self, write=False):
        # Background jobs and polling share this local repository. Serialize connection
        # lifetimes, including schema setup, so read-only polling never races a journal
        # transition on the same process's workflow database.
        with self.database_lock:
            with self._connection(write) as db:
                yield db

    @contextmanager
    def _connection(self, write=False):
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=5)
        else:
            db = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        with closing(db):
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            if not write:
                db.execute("BEGIN")
            if write:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS datasets (
                        id TEXT PRIMARY KEY, file_identity TEXT NOT NULL, attached_at TEXT NOT NULL,
                        baseline TEXT NOT NULL, cursors TEXT NOT NULL, state TEXT NOT NULL,
                        active INTEGER NOT NULL, verify_cursor INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE TABLE IF NOT EXISTS incidents (
                        id TEXT PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id),
                        episode TEXT NOT NULL, payload TEXT NOT NULL, version INTEGER NOT NULL,
                        UNIQUE(dataset_id, episode)
                    );
                    CREATE TABLE IF NOT EXISTS evidence_refs (
                        id INTEGER PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id),
                        kind TEXT NOT NULL, row_id INTEGER NOT NULL, signature TEXT NOT NULL,
                        snapshot TEXT NOT NULL, UNIQUE(dataset_id,kind,row_id)
                    );
                    CREATE TABLE IF NOT EXISTS fingerprints (
                        id INTEGER PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets(id),
                        kind TEXT NOT NULL, row_id INTEGER NOT NULL, signature TEXT NOT NULL,
                        UNIQUE(dataset_id,kind,row_id)
                    );
                    CREATE TABLE IF NOT EXISTS activity (
                        id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
                        actor TEXT NOT NULL, action TEXT NOT NULL, at TEXT NOT NULL, note TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS checklist_activity (
                        id INTEGER PRIMARY KEY, checklist_id TEXT NOT NULL REFERENCES checklists(id),
                        payload TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS checklists (
                        id TEXT PRIMARY KEY, incident_id TEXT UNIQUE NOT NULL REFERENCES incidents(id),
                        payload TEXT NOT NULL, version INTEGER NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS notifications (
                        id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
                        recipient TEXT NOT NULL, payload TEXT NOT NULL, version INTEGER NOT NULL,
                        UNIQUE(incident_id,recipient)
                    );
                    CREATE TABLE IF NOT EXISTS evidence_packs (
                        incident_id TEXT PRIMARY KEY REFERENCES incidents(id), pack_id TEXT NOT NULL,
                        payload TEXT NOT NULL, built_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS written_explanations (
                        incident_id TEXT NOT NULL REFERENCES incidents(id), language TEXT NOT NULL,
                        pack_id TEXT NOT NULL, run_id TEXT NOT NULL, writer TEXT NOT NULL, payload TEXT NOT NULL,
                        written_at TEXT NOT NULL, PRIMARY KEY(incident_id, language)
                    );
                    CREATE TABLE IF NOT EXISTS follow_up_answers (
                        id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
                        pack_id TEXT NOT NULL, answerer TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL,
                        asked_at TEXT NOT NULL
                    );
                """ + confirmed_causes.SCHEMA)
                if "language" not in {row[1] for row in db.execute("PRAGMA table_info(written_explanations)")}:
                    # A workflow file from before #55: one English record per incident. Keep them, as English.
                    db.executescript("""
                        ALTER TABLE written_explanations RENAME TO written_explanations_en;
                        CREATE TABLE written_explanations (
                            incident_id TEXT NOT NULL REFERENCES incidents(id), language TEXT NOT NULL,
                            pack_id TEXT NOT NULL, run_id TEXT NOT NULL, writer TEXT NOT NULL, payload TEXT NOT NULL,
                            written_at TEXT NOT NULL, PRIMARY KEY(incident_id, language)
                        );
                        INSERT INTO written_explanations SELECT incident_id, 'en', pack_id, run_id, writer, payload,
                            written_at FROM written_explanations_en;
                        DROP TABLE written_explanations_en;
                    """)
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                if write:
                    db.commit()
            except BaseException:
                db.rollback()
                raise

    def view(self):
        if not self.path.exists():
            return {"incidents": [], "notifications": [], "checklists": [], "dataset": None, "sync": {"more": False}}
        with self.connection() as db:
            items = [self.incident_payload(row) for row in db.execute("SELECT * FROM incidents ORDER BY rowid DESC LIMIT 500")]
            notifications = [json.loads(row["payload"]) | {"id": row["id"], "version": row["version"]}
                             for row in db.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT 1000")]
            dataset = db.execute("SELECT * FROM datasets WHERE active=1").fetchone()
            summaries = []
            if db.execute("SELECT name FROM sqlite_master WHERE name='checklists'").fetchone():
                for row in db.execute("SELECT * FROM checklists ORDER BY rowid DESC LIMIT 500"):
                    checklist = json.loads(row["payload"])
                    summaries.append({"id": row["id"], "incident_id": row["incident_id"], "version": row["version"],
                        "procedure_id": checklist["procedure"]["id"], "procedure_version": checklist["procedure"]["version"],
                        "progress": {"complete": sum(step["state"] == "complete" for step in checklist["steps"]), "total": len(checklist["steps"])}})
            return {"incidents": items, "notifications": notifications, "checklists": summaries,
                    "dataset": {"id": dataset["id"], "attached_at": dataset["attached_at"]} if dataset else None,
                    "sync": {"more": json.loads(dataset["state"]).get("more", False) if dataset else False},
                    "limits": {"incidents": 500, "notifications": 1000, "checklists": 500}}

    @staticmethod
    def incident_payload(row):
        return json.loads(row["payload"]) | {"id": row["id"], "version": row["version"], "dataset_id": row["dataset_id"]}

    def detail(self, identifier, language=DEFAULT_LANGUAGE):
        """An incident episode as the workspace shows it, its incident explanation in `language` ("en", "de")."""
        if language not in LANGUAGES:
            raise WorkflowError("Unknown language", 400)
        if not self.path.exists():
            raise WorkflowError("Incident not found", 404)
        with self.connection() as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise WorkflowError("Incident not found", 404)
            result = self.incident_payload(row)
            result["activity"] = [dict(item) for item in db.execute(
                "SELECT actor,action,at,note FROM activity WHERE incident_id=? ORDER BY id DESC LIMIT 100", (identifier,))]
            result["response_plan"] = self.response_plan(db, result)
            result["known_causes"] = confirmed_causes.known_causes(result["source"])
            records = confirmed_causes.history(db, identifier)
            result["confirmed_cause"] = confirmed_causes.current(records)
            result["confirmed_cause_history"] = records
            result["evidence_pack"] = pack = self.evidence_pack(db, identifier)
            # The incident explanation in the viewer's language (#55): the local model's wording of the evidence
            # pack in that language when it passed the check (#54), else the fixed template's in that language
            # (#53), labelled with the fallback reason when the model was asked.
            from .explanation import template
            written = self.written_explanation(db, identifier, language)
            if pack and written and written["pack_id"] == pack["id"]:
                result["explanation"] = written["explanation"]
            else:
                result["explanation"] = pack and template(pack, language)
            result["language"] = language
            result["follow_up"] = pack and self.follow_up(db, identifier, pack)
            return result

    FOLLOW_UPS_SHOWN = 20

    @classmethod
    def follow_up(cls, db, identifier, pack):
        """Follow-up questions under the incident explanation (#56): the three suggested ones, and the answers
        shown so far on this evidence pack, newest first."""
        from .follow_up import suggest
        answers = [record["shown"] | {"id": record["id"], "asked_at": record["asked_at"]}
                   for record in cls.follow_up_records(db, identifier) if record["shown"]["pack_id"] == pack["id"]]
        return {"suggested": suggest(pack), "answers": answers[::-1][:cls.FOLLOW_UPS_SHOWN]}

    @staticmethod
    def follow_up_records(db, identifier):
        if not db.execute("SELECT name FROM sqlite_master WHERE name='follow_up_answers'").fetchone():
            return []
        return [json.loads(row[1]) | {"id": row[0], "asked_at": row[2]} for row in db.execute(
            "SELECT id,payload,asked_at FROM follow_up_answers WHERE incident_id=? ORDER BY id", (identifier,))]

    def record_follow_up(self, incident_id, record):
        """Keep one follow-up answer record (`embodiq.follow_up.answer`): what was shown, and the checked text."""
        shown = record["shown"]
        with self.connection(True) as db:
            return db.execute("INSERT INTO follow_up_answers(incident_id,pack_id,answerer,status,payload,asked_at) "
                              "VALUES(?,?,?,?,?,?)", (incident_id, shown["pack_id"], shown["answerer"],
                                                      shown["status"], encode(record), utc_now())).lastrowid

    def follow_up_answers(self, identifier):
        """Every follow-up answer record of an incident episode, oldest first."""
        if not self.path.exists():
            return []
        with self.connection() as db:
            return self.follow_up_records(db, identifier)

    def follow_up_view(self, identifier):
        if not self.path.exists():
            return None
        with self.connection() as db:
            pack = self.evidence_pack(db, identifier)
            return pack and self.follow_up(db, identifier, pack)

    @staticmethod
    def written_explanation(db, identifier, language=DEFAULT_LANGUAGE):
        """The latest record of the local writer for an incident episode in `language` (`embodiq.writer.write`),
        or None. A workflow file from before #55 holds English records only."""
        columns = {row[1] for row in db.execute("PRAGMA table_info(written_explanations)")}
        if not columns:
            return None
        if "language" not in columns:
            row = language == "en" and db.execute("SELECT payload FROM written_explanations WHERE incident_id=?",
                                                  (identifier,)).fetchone()
        else:
            row = db.execute("SELECT payload FROM written_explanations WHERE incident_id=? AND language=?",
                             (identifier, language)).fetchone()
        return json.loads(row[0]) if row else None

    def record_explanation(self, incident_id, run_id, record):
        """Keep the local writer's latest record for an incident episode in its language: what is shown, and the
        checked text."""
        with self.connection(True) as db:
            db.execute("INSERT OR REPLACE INTO written_explanations(incident_id,language,pack_id,run_id,writer,"
                       "payload,written_at) VALUES(?,?,?,?,?,?,?)",
                       (incident_id, record.get("language", DEFAULT_LANGUAGE), record["pack_id"], run_id,
                        record["writer"], encode(record | {"run_id": run_id}), utc_now()))

    def explanation_record(self, identifier, language=DEFAULT_LANGUAGE):
        """The latest local-writer record of an incident episode in `language`, or None."""
        if not self.path.exists():
            return None
        with self.connection() as db:
            return self.written_explanation(db, identifier, language)

    def evidence_pack_of(self, identifier):
        """The incident episode's evidence pack, or None while it is not built."""
        if not self.path.exists():
            return None
        with self.connection() as db:
            return self.evidence_pack(db, identifier)

    @staticmethod
    def evidence_pack(db, identifier):
        """The incident episode's evidence pack, or None (not built yet, or an older workflow file)."""
        if not db.execute("SELECT name FROM sqlite_master WHERE name='evidence_packs'").fetchone():
            return None
        row = db.execute("SELECT payload FROM evidence_packs WHERE incident_id=?", (identifier,)).fetchone()
        return json.loads(row[0]) if row else None

    def evidence_pack_ids(self):
        """The incident ids that have an evidence pack."""
        if not self.path.exists():
            return set()
        with self.connection() as db:
            if not db.execute("SELECT name FROM sqlite_master WHERE name='evidence_packs'").fetchone():
                return set()
            return {row[0] for row in db.execute("SELECT incident_id FROM evidence_packs")}

    def confirmed_cause_history(self, identifier):
        """Every confirmed-cause record of an incident, oldest first (corrections link to what they correct)."""
        if not self.path.exists():
            return []
        with self.connection() as db:
            return confirmed_causes.history(db, identifier)

    def confirmed_cause(self, identifier):
        """The current confirmed cause of an incident, or None (none recorded: not a case)."""
        return confirmed_causes.current(self.confirmed_cause_history(identifier))

    def confirmed_incidents(self):
        """Every incident episode with a current confirmed cause, oldest first: [{incident, confirmed_cause}]."""
        if not self.path.exists():
            return []
        with self.connection() as db:
            if not db.execute("SELECT name FROM sqlite_master WHERE name='confirmed_causes'").fetchone():
                return []
            rows = db.execute("SELECT * FROM incidents WHERE id IN (SELECT incident_id FROM confirmed_causes) "
                              "ORDER BY rowid").fetchall()
            return [{"incident": self.incident_payload(row),
                     "confirmed_cause": confirmed_causes.current(confirmed_causes.history(db, row["id"]))}
                    for row in rows]

    def reference(self, db, dataset, kind, row):
        snapshot = serial(row)
        db.execute("INSERT OR IGNORE INTO evidence_refs(dataset_id,kind,row_id,signature,snapshot) VALUES(?,?,?,?,?)",
                   (dataset, kind, row["id"], signature(row), encode(snapshot)))
        identifier = db.execute("SELECT id FROM evidence_refs WHERE dataset_id=? AND kind=? AND row_id=?",
                                (dataset, kind, row["id"])).fetchone()[0]
        return {"id": identifier, "kind": kind, "row_id": row["id"], "dataset_id": dataset,
                "source": row["source"], "endpoint": row["endpoint"],
                "url": f"/api/references/{identifier}"}

    def inspect(self, identifier):
        if not self.path.exists():
            raise WorkflowError("Evidence reference not found", 404)
        with self.connection() as db:
            ref = db.execute("SELECT r.*,d.file_identity,d.active FROM evidence_refs r JOIN datasets d "
                             "ON d.id=r.dataset_id WHERE r.id=?", (identifier,)).fetchone()
            if ref is None:
                raise WorkflowError("Evidence reference not found", 404)
            if (not self.evidence_path.exists() or not ref["active"]
                    or file_identity(self.evidence_path) != ref["file_identity"]):
                raise WorkflowError("Original dataset unavailable; reference has not been redirected", 409)
            with source_connection(self.evidence_path) as source:
                row = source.execute(f"SELECT * FROM {TABLES[ref['kind']]} WHERE id=?", (ref["row_id"],)).fetchone()
                if row is None or signature(row) != ref["signature"]:
                    raise WorkflowError("Original report changed or unavailable; reference has not been redirected", 409)
            result = {"dataset_id": ref["dataset_id"], "kind": ref["kind"], "report": serial(row)}
            if ref["kind"] == "observation":
                # Decode the verified snapshot, avoiding a second read of a possibly replaced file.
                import base64
                from asyncua import ua
                from asyncua.common.utils import Buffer
                from asyncua.ua.ua_binary import struct_from_binary
                value = struct_from_binary(ua.DataValue, Buffer(row["raw_datavalue"]))
                result["report"].pop("raw_datavalue", None)
                result["report"]["raw_datavalue_base64"] = base64.b64encode(row["raw_datavalue"]).decode()
                displayed = value.Value.Value if value.Value else None
                if isinstance(displayed, float) and not math.isfinite(displayed):
                    displayed = "NaN" if math.isnan(displayed) else "+Infinity" if displayed > 0 else "-Infinity"
                result["report"]["decoded_datavalue"] = {"value": displayed,
                    "value_type": value.Value.VariantType.name if value.Value else "Null",
                    "status_code": value.StatusCode.value if value.StatusCode is not None else None,
                    "source_timestamp": value.SourceTimestamp.isoformat() if value.SourceTimestamp else None,
                    "server_timestamp": value.ServerTimestamp.isoformat() if value.ServerTimestamp else None,
                    "source_picoseconds": value.SourcePicoseconds, "server_picoseconds": value.ServerPicoseconds}
                result["evidence_kind"] = "Decoded OPC UA DataValue; not original network packets"
            if file_identity(self.evidence_path) != ref["file_identity"]:
                raise WorkflowError("Original dataset unavailable; reference has not been redirected", 409)
            return result

    def sync(self, limit=500, new_dataset=False):
        if type(limit) is not int or not 1 <= limit <= 2000 or type(new_dataset) is not bool:
            raise WorkflowError("limit must be 1..2000 and new_dataset must be boolean")
        if not self.evidence_path.exists():
            raise WorkflowError("Evidence database not found; collection must create it", 503)
        identity = file_identity(self.evidence_path)
        with self.connection(True) as db, source_connection(self.evidence_path) as source:
            dataset = db.execute("SELECT * FROM datasets WHERE active=1").fetchone()
            if dataset and dataset["file_identity"] != identity and not new_dataset:
                raise WorkflowError("Dataset replaced. Attach it explicitly as a new recorded dataset", 409)
            if not dataset or new_dataset:
                baseline = {kind: source.execute(f"SELECT COALESCE(MAX(id),0) FROM {table}").fetchone()[0]
                            for kind, table in TABLES.items()}
                db.execute("UPDATE datasets SET active=0")
                identifier = str(uuid4())
                db.execute("INSERT INTO datasets(id,file_identity,attached_at,baseline,cursors,state,active) "
                           "VALUES(?,?,?,?,?,?,1)", (identifier, identity, utc_now(), encode(baseline),
                                                    encode({kind: 0 for kind in TABLES}), '{}'))
                dataset = db.execute("SELECT * FROM datasets WHERE id=?", (identifier,)).fetchone()
            # Bounded integrity sweep, plus exact per-citation verification on every inspection.
            checked = db.execute("SELECT * FROM fingerprints WHERE dataset_id=? AND id>? ORDER BY id LIMIT 2000",
                                 (dataset["id"], dataset["verify_cursor"])).fetchall()
            for anchor in checked:
                row = source.execute(f"SELECT * FROM {TABLES[anchor['kind']]} WHERE id=?", (anchor["row_id"],)).fetchone()
                if row is None or signature(row) != anchor["signature"]:
                    raise WorkflowError("Retained source changed. Attach explicitly as a new recorded dataset", 409)
            verification = checked[-1]["id"] if len(checked) == 2000 else 0
            cursors, state = json.loads(dataset["cursors"]), json.loads(dataset["state"])
            pages = {kind: [dict(row) for row in source.execute(
                f"SELECT * FROM {table} WHERE id>? ORDER BY id LIMIT ?", (cursors[kind], limit + 1))]
                     for kind, table in TABLES.items()}
            # Merge table fronts without comparing their independent integer sequences.
            count = 0
            while count < limit and any(pages.values()):
                kind = min((kind for kind in pages if pages[kind]),
                           key=lambda kind: (pages[kind][0].get("received_at", pages[kind][0].get("recorded_at")), kind))
                row = pages[kind].pop(0)
                self.consume(db, source, dataset, state, kind, row)
                cursors[kind] = row["id"]
                db.execute("INSERT INTO fingerprints(dataset_id,kind,row_id,signature) VALUES(?,?,?,?)",
                           (dataset["id"], kind, row["id"], signature(row)))
                count += 1
            if file_identity(self.evidence_path) != identity:
                raise WorkflowError("Evidence dataset changed during sync; retry with the correct dataset", 409)
            state["more"] = any(pages.values())
            db.execute("UPDATE datasets SET cursors=?,state=?,verify_cursor=? WHERE id=?",
                       (encode(cursors), encode(state), verification, dataset["id"]))
        result = self.view()
        result["sync"]["processed"] = count
        return result

    def consume(self, db, source, dataset, state, kind, row):
        scope = encode([row["source"], row["endpoint"]])
        context = state.setdefault("sources", {}).setdefault(scope, {"faults": {}, "gap": None})
        self.consume_rules(db, source, dataset, context, kind, row)
        reference = None
        if kind == "observation" and row["signal"] == "FaultCode":
            value = json.loads(row["value_json"])
            if row["status_code"] is None or row["status_code"] >> 30 != 0 or type(value) is not int or value < 0:
                return
            node = encode([row["namespace_uri"], row["node_id"]])
            active = context["faults"].get(node)
            if value == 0:
                if active:
                    self.recover(db, active, dataset["id"], kind, row, "Usable zero fault code reported")
                    context["faults"].pop(node)
            elif not active:
                reference = self.reference(db, dataset["id"], kind, row)
                context["faults"][node] = self.open_incident(db, source, dataset, "fault", row, [reference],
                    f"Fault code {value} reported", "The source reported a usable nonzero fault code. Physical cause is unresolved.")
        if kind == "diagnostic":
            if row["kind"] in ("coverage_interrupted", "collector_stopped") and not context["gap"]:
                reference = self.reference(db, dataset["id"], kind, row)
                context["gap"] = self.open_incident(db, source, dataset, "coverage", row, [reference],
                    "Collection coverage interrupted", "Observation coverage is missing. Machine behavior during the gap is unknown; this does not establish a machine stop.")
            elif row["kind"] == "subscribed" and context["gap"]:
                self.recover(db, context["gap"], dataset["id"], kind, row,
                             "Subscription restored; earlier gap remains unknown. Usable reports are required for present machine state.")
                context["gap"] = None

    def consume_rules(self, db, source, dataset, context, kind, row):
        rules = context.setdefault("rules", {"reports": {}, "active": {}, "session": None, "heartbeat": None})
        at = row.get("received_at", row.get("recorded_at"))
        session = row.get("session_id")
        if kind == "diagnostic" and row["kind"] in ("coverage_interrupted", "collector_stopped", "queue_overflow"):
            rules["reports"], rules["heartbeat"] = {}, None
            rules["blocked"] = True
            return
        if kind == "diagnostic" and row["kind"] == "subscribed":
            rules["blocked"] = False
        if rules["session"] != session:
            rules.update(reports={}, heartbeat=None, session=session, overflow=False)
        if rules.get("blocked"):
            return
        if rules["heartbeat"] and (datetime.fromisoformat(at) - datetime.fromisoformat(rules["heartbeat"])).total_seconds() > 6:
            rules["reports"], rules["heartbeat"] = {}, None
        if kind == "observation":
            if row["signal"] not in ("Running", "DownstreamAvailable", "FaultCode", "RunCommand", "MotorFeedback"):
                return
            node = encode([row["namespace_uri"], row["node_id"]])
            if len(rules["reports"]) >= 64 and node not in rules["reports"]:
                rules["overflow"] = True
                return
            rules["reports"][node] = {key: value for key, value in row.items() if key != "raw_datavalue"}
        elif row["kind"] == "collector_heartbeat":
            rules["heartbeat"] = at
        else:
            return
        if rules.get("overflow"):
            return
        reports = list(rules["reports"].values())
        for rule, evaluate in (("downstream_interlock", downstream_interlock),
                               ("command_feedback_mismatch", lambda items: command_feedback_mismatch(items, at)
                                if rules["heartbeat"] else None)):
            match = evaluate(reports)
            active = rules["active"].get(rule)
            if match and not active:
                refs = []
                for identifier in match["evidence_ids"]:
                    original = source.execute("SELECT * FROM observations WHERE id=?", (identifier,)).fetchone()
                    retained = db.execute("SELECT signature FROM fingerprints WHERE dataset_id=? AND kind='observation' AND row_id=?",
                                          (dataset["id"], identifier)).fetchone()
                    if original is None or retained and signature(original) != retained["signature"]:
                        raise WorkflowError("Retained rule evidence changed. Attach as a new recorded dataset", 409)
                    refs.append(self.reference(db, dataset["id"], "observation", original))
                if rule == "command_feedback_mismatch":
                    beat = source.execute("SELECT * FROM collection_diagnostics WHERE source=? AND endpoint=? "
                        "AND kind='collector_heartbeat' AND recorded_at=? ORDER BY id DESC LIMIT 1",
                        (row["source"], row["endpoint"], rules["heartbeat"])).fetchone()
                    if beat:
                        refs.append(self.reference(db, dataset["id"], "diagnostic", beat))
                rules["active"][rule] = self.open_incident(db, source, dataset, "rule", row, refs,
                                                           match["label"], match["detail"])
            elif active and not match:
                # Only positive usable counter-evidence clears a rule; unknown or gaps cannot.
                values = {}
                for report in reports:
                    values.setdefault(report["signal"], []).append(usable_value(report))
                one = {key: items[0] for key, items in values.items() if len(items) == 1}
                cleared = ((one.get("Running") is True or one.get("DownstreamAvailable") is True
                            or type(one.get("FaultCode")) is int and one["FaultCode"] > 0)
                           if rule == "downstream_interlock" else
                           (one.get("RunCommand") is False or one.get("MotorFeedback") is True
                            or one.get("Running") is True or one.get("DownstreamAvailable") is False
                            or type(one.get("FaultCode")) is int and one["FaultCode"] > 0))
                if cleared:
                    self.recover(db, active, dataset["id"], kind, row,
                                 "Usable counter-evidence no longer matches the declared rule. Physical cause and response outcome remain unresolved.")
                    rules["active"].pop(rule)

    def metadata(self, row):
        asset = next((item for item in self.config.get("assets", [])
                      if item["source"] == row["source"] and item["endpoint"] == row["endpoint"]), {})
        return {"asset_name": asset.get("name") or row["source"], "location": asset.get("location"),
                "response_team": asset.get("response_team") or "Local response team",
                "stakeholders": asset.get("stakeholders", []), "demo_metadata": asset.get("demo", False)}

    def eligible(self, source, dataset, kind, row):
        baseline = json.loads(dataset["baseline"])
        at = row.get("received_at", row.get("recorded_at"))
        try:
            now = datetime.now(timezone.utc)
            moment = datetime.fromisoformat(at)
            attached = datetime.fromisoformat(dataset["attached_at"])
            if row["id"] <= baseline[kind] or moment < attached or not 0 <= (now - moment).total_seconds() <= 6:
                return False
            session = row.get("session_id")
            if not session:
                return False
            columns = {item[1] for item in source.execute("PRAGMA table_info(collection_diagnostics)")}
            if "session_id" not in columns:
                return False
            heartbeat = source.execute("SELECT recorded_at FROM collection_diagnostics WHERE source=? AND endpoint=? "
                "AND session_id=? AND kind='collector_heartbeat' ORDER BY id DESC LIMIT 1",
                (row["source"], row["endpoint"], session)).fetchone()
            if heartbeat is None:
                return False
            beat = datetime.fromisoformat(heartbeat[0])
            event = source.execute("SELECT kind,session_id FROM collection_diagnostics WHERE source=? AND endpoint=? "
                "AND kind IN ('subscribed','connection_started','coverage_interrupted','collector_stopped','collector_started') "
                "ORDER BY id DESC LIMIT 1", (row["source"], row["endpoint"])).fetchone()
            supported = bool(event and event["session_id"] == session and
                             (event["kind"] == "subscribed" or kind == "diagnostic" and
                              row["kind"] in ("coverage_interrupted", "collector_stopped")))
            return supported and 0 <= (now - beat).total_seconds() <= 6 and abs((moment - beat).total_seconds()) <= 6
        except (ValueError, TypeError):
            return False

    def open_incident(self, db, source, dataset, kind, row, refs, title, summary):
        identifier = str(uuid4())
        ref_kind = "observation" if "signal" in row else "diagnostic"
        eligible = self.eligible(source, dataset, ref_kind, row)
        at = row.get("received_at", row.get("recorded_at"))
        payload = {"kind": kind, "title": title, "summary": summary, "source": row["source"],
                   "endpoint": row["endpoint"], "recorded_at": at, "origin": "live" if eligible else "recorded",
                   "automatic_eligible": eligible, "status": "open", "recovery": "unconfirmed", "recovered_at": None,
                   "resolution_note": None, "references": refs, **self.metadata(row)}
        episode = encode([row["source"], row["endpoint"], kind, ref_kind, row["id"]])
        db.execute("INSERT INTO incidents(id,dataset_id,episode,payload,version) VALUES(?,?,?,?,1)",
                   (identifier, dataset["id"], episode, encode(payload)))
        db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                   (identifier, "Evidence sync", "detected", at, summary))
        if eligible:
            for recipient in payload["stakeholders"]:
                notification = {"incident_id": identifier, "recipient": recipient, "title": title, "summary": summary,
                                "response_team": payload["response_team"], "at": utc_now(), "read_at": None,
                                "href": f"/?view=incidents&event={identifier}",
                                "source": row["source"], "endpoint": row["endpoint"],
                                "asset_name": payload["asset_name"], "location": payload["location"],
                                "demo_metadata": payload["demo_metadata"]}
                db.execute("INSERT INTO notifications(incident_id,recipient,payload,version) VALUES(?,?,?,1)",
                           (identifier, recipient, encode(notification)))
        return identifier

    def record_investigation_status(self, db, incident_id, run_id, status):
        """Update the existing factual alerts/activity in the caller's run transaction."""
        for row in db.execute('SELECT * FROM notifications WHERE incident_id=?', (incident_id,)).fetchall():
            payload = json.loads(row['payload'])
            payload['investigation'] = {'run_id': run_id, 'status': status}
            db.execute('UPDATE notifications SET payload=?,version=version+1 WHERE id=?', (encode(payload), row['id']))
        db.execute('INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)',
                   (incident_id, 'Investigation agent', 'investigation ' + status, utc_now(),
                    'Read-only model investigation; original factual alert retained.'))

    def recover(self, db, identifier, dataset, kind, row, note):
        incident = db.execute("SELECT * FROM incidents WHERE id=?", (identifier,)).fetchone()
        payload = json.loads(incident["payload"])
        payload.update(recovery="reported", recovered_at=row.get("received_at", row.get("recorded_at")))
        payload["references"].append(self.reference(db, dataset, kind, row))
        db.execute("UPDATE incidents SET payload=?,version=version+1 WHERE id=?", (encode(payload), identifier))
        db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                   (identifier, "Evidence sync", "observed recovery", payload["recovered_at"], note))

    def transition(self, identifier, body):
        """Move an incident's team status. Resolving may also record a confirmed cause (optional: an incident can be
        resolved with no cause found)."""
        self.validate_action(body, {"version", "actor", "status", "note", "confirmed_cause"})
        status = body.get("status")
        note = body.get("note", "")
        if status not in ("open", "acknowledged", "resolved"):
            raise WorkflowError("status must be open, acknowledged or resolved")
        if not isinstance(note, str) or len(note) > 2000 or (status == "resolved" and not note.strip()):
            raise WorkflowError("Resolution requires an outcome note; notes must be at most 2000 characters")
        if "confirmed_cause" in body and status != "resolved":
            raise WorkflowError("A confirmed cause is recorded when resolving")
        with self.connection(True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise WorkflowError("Incident not found", 404)
            if row["version"] != body["version"]:
                raise WorkflowError("Incident changed. Refresh and review before applying your action", 409)
            payload = json.loads(row["payload"])
            confirmed = None
            if "confirmed_cause" in body:
                confirmed = self.confirmed_input(body["confirmed_cause"], payload["source"])
                if confirmed_causes.current(confirmed_causes.history(db, identifier)):
                    raise WorkflowError("A confirmed cause is already recorded. Correct it instead", 409)
            payload["status"] = status
            payload["resolution_note"] = note.strip() if status == "resolved" else None
            updated = db.execute("UPDATE incidents SET payload=?,version=version+1 WHERE id=? AND version=?",
                                 (encode(payload), identifier, body["version"]))
            if updated.rowcount != 1:
                raise WorkflowError("Incident changed. Refresh and review", 409)
            db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                       (identifier, body["actor"].strip(), status, utc_now(), note.strip()))
            if confirmed:
                confirmed_causes.record(db, identifier, confirmed, body["actor"].strip())
        return self.detail(identifier)

    def correct_confirmed_cause(self, identifier, body):
        """Correct the current confirmed cause with a new record linked to it; the original is kept."""
        self.validate_action(body, {"version", "actor", "corrects", "reason", "confirmed_cause"})
        corrects, reason = body.get("corrects"), body.get("reason")
        if type(corrects) is not int:
            raise WorkflowError("corrects must name the current confirmed cause record")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise WorkflowError("A correction needs a reason of 1..500 characters")
        with self.connection(True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise WorkflowError("Incident not found", 404)
            if row["version"] != body["version"]:
                raise WorkflowError("Incident changed. Refresh and review before correcting", 409)
            confirmed = self.confirmed_input(body.get("confirmed_cause"), json.loads(row["payload"])["source"])
            latest = confirmed_causes.current(confirmed_causes.history(db, identifier))
            if latest is None:
                raise WorkflowError("No confirmed cause to correct. Record one when resolving", 409)
            if latest["id"] != corrects:
                raise WorkflowError("Confirmed cause changed. Refresh and correct the current record", 409)
            confirmed_causes.record(db, identifier, confirmed, body["actor"].strip(), corrects, reason.strip())
            db.execute("UPDATE incidents SET version=version+1 WHERE id=?", (identifier,))
        return self.detail(identifier)

    @staticmethod
    def confirmed_input(value, source):
        try:
            return confirmed_causes.parse(value, source)
        except confirmed_causes.ConfirmedCauseError as error:
            raise WorkflowError(str(error), error.status) from None

    @staticmethod
    def validate_action(body, fields):
        if set(body) - fields or type(body.get("version")) is not int or not 0 < body["version"] < 2**63:
            raise WorkflowError("Known fields and a positive integer version are required")
        actor = body.get("actor")
        if not isinstance(actor, str) or not 1 <= len(actor.strip()) <= 100:
            raise WorkflowError("An actor label of 1..100 characters is required")

    def read_notification(self, identifier, body):
        self.validate_action(body, {"version", "actor"})
        with self.connection(True) as db:
            row = db.execute("SELECT * FROM notifications WHERE id=?", (identifier,)).fetchone()
            if row is None:
                raise WorkflowError("Notification not found", 404)
            if row["version"] != body["version"]:
                raise WorkflowError("Notification changed. Refresh before applying your action", 409)
            payload = json.loads(row["payload"])
            payload.update(read_at=utc_now(), read_by=body["actor"].strip())
            db.execute("UPDATE notifications SET payload=?,version=version+1 WHERE id=? AND version=?",
                       (encode(payload), identifier, body["version"]))
        return payload | {"id": identifier, "version": body["version"] + 1}


    def response_plan(self, db, incident):
        from .procedures import read_catalog, applicable
        try:
            catalog = read_catalog(self.procedure_catalog)
            error = None
        except WorkflowError as problem:
            catalog, error = [], str(problem)
        choices = [item for item in catalog if applicable(item, incident)]
        # Older workflow files stay inspectable without a GET migration.
        exists = db.execute("SELECT name FROM sqlite_master WHERE name='checklists'").fetchone()
        row = db.execute("SELECT * FROM checklists WHERE incident_id=?", (incident['id'],)).fetchone() if exists else None
        checklist = json.loads(row['payload']) | {'id': row['id'], 'version': row['version']} if row else None
        if checklist:
            checklist['progress'] = {'complete': sum(step['state'] == 'complete' for step in checklist['steps']), 'total': len(checklist['steps'])}
            history = db.execute('SELECT payload FROM checklist_activity WHERE checklist_id=? ORDER BY id DESC LIMIT 101', (row['id'],)).fetchall()
            checklist['history_truncated'] = len(history) > 100
            checklist['history'] = [json.loads(event[0]) for event in reversed(history[:100])]
            original = checklist['procedure']
            current = next((item for item in catalog if item['id'] == original['id'] and item['version'] == original['version']), None)
            checklist['catalog_state'] = ('unavailable' if error or current is None else
                'unchanged' if current['source_signature'] == original['source_signature'] else 'changed')
            checklist['source_url'] = f"/api/incidents/{incident['id']}/checklist/source"
        return {'state': 'active' if checklist else 'ready' if choices else 'procedure_needed',
                'review_task': None if checklist or choices else 'Procedure needed: ask the response team to find a suitable approved source. No repair steps have been generated.',
                'catalog_error': error, 'applicable_procedures': choices, 'checklist': checklist}

    def checklist_source(self, identifier):
        checklist = self.detail(identifier)['response_plan']['checklist']
        if not checklist:
            raise WorkflowError('Checklist not found', 404)
        return checklist['procedure']

    def create_checklist(self, identifier, body):
        from .procedures import read_catalog, applicable
        self.validate_action(body, {'version', 'actor', 'procedure_id', 'procedure_version', 'source_signature'})
        if any(not isinstance(body.get(key), str) or not 1 <= len(body[key]) <= 120
               for key in ('procedure_id', 'procedure_version', 'source_signature')):
            raise WorkflowError('Procedure identity, version and source signature are required')
        with self.connection(True) as db:
            row = db.execute('SELECT * FROM incidents WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise WorkflowError('Incident not found', 404)
            if row['version'] != body['version']:
                raise WorkflowError('Incident changed. Refresh and review before creating a checklist', 409)
            incident = self.incident_payload(row)
            catalog = read_catalog(self.procedure_catalog)
            procedure = next((item for item in catalog if item['id'] == body['procedure_id'] and item['version'] == body['procedure_version']), None)
            if not procedure or not applicable(procedure, incident):
                raise WorkflowError('Procedure needed: the requested approved version is missing or unsuitable', 409)
            if procedure['source_signature'] != body['source_signature']:
                raise WorkflowError('Procedure source changed. Refresh and review before creating a checklist', 409)
            if db.execute('SELECT id FROM checklists WHERE incident_id=?', (identifier,)).fetchone():
                raise WorkflowError('A checklist already exists. Refresh to review its saved source and progress', 409)
            at, actor = utc_now(), body['actor'].strip()
            checklist = {'procedure': procedure, 'created_at': at, 'created_by': actor,
                         'steps': [step | {'state': 'pending', 'updated_at': at, 'updated_by': actor} for step in procedure['steps']]}
            checklist_id = str(uuid4())
            db.execute('INSERT INTO checklists(id,incident_id,payload,version) VALUES(?,?,?,1)',
                       (checklist_id, identifier, encode(checklist)))
            db.execute('INSERT INTO checklist_activity(checklist_id,payload) VALUES(?,?)',
                       (checklist_id, encode({'actor': actor, 'at': at, 'action': 'created', 'step_id': None, 'state': None})))
            db.execute('UPDATE incidents SET version=version+1 WHERE id=?', (identifier,))
            db.execute('INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)',
                       (identifier, actor, 'checklist created', at, f"Applied {procedure['id']} version {procedure['version']}; source {procedure['source']['id']}"))
        return self.detail(identifier)


    def update_step(self, identifier, step_id, body):
        self.validate_action(body, {'version', 'actor', 'state'})
        if body.get('state') not in ('pending', 'in-progress', 'complete'):
            raise WorkflowError('Step state must be pending, in-progress or complete')
        with self.connection(True) as db:
            row = db.execute('SELECT * FROM checklists WHERE incident_id=?', (identifier,)).fetchone()
            if row is None:
                raise WorkflowError('Checklist not found', 404)
            if row['version'] != body['version']:
                raise WorkflowError('Checklist changed. Refresh and review before applying your action', 409)
            checklist = json.loads(row['payload'])
            step = next((item for item in checklist['steps'] if item['id'] == step_id), None)
            if step is None:
                raise WorkflowError('Original procedure step not found', 404)
            if step['state'] == body['state']:
                raise WorkflowError('Step already has that state. Refresh and review', 409)
            at, actor, previous = utc_now(), body['actor'].strip(), step['state']
            step.update(state=body['state'], updated_at=at, updated_by=actor)
            db.execute('UPDATE checklists SET payload=?,version=version+1 WHERE id=? AND version=?',
                       (encode(checklist), row['id'], body['version']))
            db.execute('INSERT INTO checklist_activity(checklist_id,payload) VALUES(?,?)', (row['id'], encode({
                'actor': actor, 'at': at, 'action': 'step updated', 'step_id': step_id,
                'from_state': previous, 'state': body['state']})))
            db.execute('INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)',
                       (identifier, actor, 'checklist step updated', at, f"{step_id}: {previous} → {body['state']}"))
        return self.detail(identifier)
