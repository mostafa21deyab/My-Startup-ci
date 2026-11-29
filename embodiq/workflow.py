"""App-local team workflow store: human work only. Evidence is opened read-only; sync is explicit and bounded.

The rule (ADR 0002, owner decision J9 2026-11-23): this store holds only what people do and decide, and the
bookkeeping that serves it: incidents, their evidence references, team actions (activity), checklists,
notifications and technician-confirmed causes (`HUMAN_TABLES`). Nothing a model or code infers from evidence is
written here. Investigation runs keep only their queue claim and progress here (ADR 0003); what the model produced
goes to the inference store (`investigation_results`). Evidence packs, incident explanations and follow-up answers live in the inference store
(`embodiq.inferences`, `inference_path`). `detail()` reads them from there to show them beside the team's record;
`team_record()` is the same record without them. Case memory, and any training on team records, reads
`team_record()` and the confirmed-cause records only.

A workflow file from before J9 still opens: at startup its AI-made rows move to the inference store, once
(`inferences.migrate_from_workflow`).

Warning episodes (#75, ADR 0009): an early warning opens a team record, kind "warning", in the same `incidents` table,
so it takes the same team actions, confirmed causes, notifications and queue claims. The row holds only bookkeeping:
the early-warning inference ids it rests on (an inference, never an observation: ADR 0001), the evidence reference
of the report the warning opened on, and the person's outcome. What the forecast says, and whether it has cleared, is
read from the inference store. `view()` lists them apart (`warnings`).

A stop takes it over (ADR 0008, #87): a fault report on a station whose warning episode is open turns that row into
the incident episode (same id; the fault report its stop anchor; the warning kept as `warned_by`). A stop after a
closed warning episode opens a new incident episode that refers back to it (`prior_warning`); the closed row stays
as the person left it.
"""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sqlite3
from threading import RLock
from uuid import uuid4

from . import confirmed_causes, inferences
from .language import DEFAULT_LANGUAGE, LANGUAGES
from .store import instant, utc_now
from .rules import downstream_interlock, command_feedback_mismatch, usable_value

TABLES = {"observation": "observations", "diagnostic": "collection_diagnostics"}
# Every table the team workflow store may hold: human work and its bookkeeping. The last three are the automatic
# investigation queue (ADR 0003) and its settings: a run's claim and progress, never what the model produced.
HUMAN_TABLES = ("datasets", "incidents", "evidence_refs", "fingerprints", "activity", "checklist_activity",
                "checklists", "notifications", "confirmed_causes", "investigation_runs", "watch_settings",
                "automatic_attempts")
# Columns that held model output in a team workflow file from before the split; none may remain (`leak_check`).
MODEL_OUTPUT_COLUMNS = {"investigation_runs": ("result",)}
WARNING = "warning"  # the kind of a warning episode's row (#75)
WARNING_TITLE = "Early warning · may stop"
WARNING_SUMMARY = ("The early warning forecasts timeouts on this station. A forecast, not a reported state: the "
                   "machine has not stopped and reports no fault.")
# How a person closes a warning episode (spec #83): fixed (with a confirmed cause), false warning, sensor issue,
# change of operation, or other (with a note).
OUTCOMES = {"fixed": "Fixed", "false_warning": "False warning", "sensor_issue": "Sensor issue",
            "change_of_operation": "Change of operation", "other": "Other"}
STOPS_CHECKED = 100  # the newest fault incident episodes on a station a late early warning is checked against
# A stop with the warning episode open (ADR 0008): the same record becomes the incident episode.
TAKEOVER_NOTE = ("The station stopped while this warning episode was open: it is now the incident episode. The fault "
                 "report is its stop anchor; what it held before the stop stays, marked \"before the stop\".")
BEFORE_STOP = "Before the stop"
ASKED_BEFORE_STOP = "Asked before the stop"
# Its two anchors, labelled apart (ADR 0001).
WARNING_ANCHOR = "Warning anchor · early warning (inference, not a reported state)"
STOP_ANCHOR = "Stop anchor · fault report (observation)"
LATE_WARNING_NOTE = ("An early warning on this station had opened before this stop; it was read after the stop, so "
                     "nothing was explained or asked before it.")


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
    def __init__(self, evidence_path, path, config=None, procedure_catalog=None, inference_path=None):
        """`inference_path`: the inference store paired with this one (default `inferences.beside(path)`). Evidence
        packs, incident explanations and follow-up answers are kept there."""
        self.evidence_path, self.path = Path(evidence_path), Path(path)
        if self.evidence_path.resolve() == self.path.resolve():
            raise ValueError("Workflow database must be separate from evidence")
        if self.evidence_path.exists() and self.path.exists() and self.evidence_path.samefile(self.path):
            raise ValueError("Workflow database must be separate from evidence")
        self.inference_path = Path(inference_path) if inference_path else inferences.beside(self.path)
        if self.inference_path.resolve() in (self.path.resolve(), self.evidence_path.resolve()):
            raise ValueError("Inference store must be separate from the workflow and the evidence")
        self.procedure_catalog = procedure_catalog
        self.database_lock = RLock()
        self.config = validate_config(config if config is not None else {"assets": []})
        with self.database_lock:
            inferences.migrate_from_workflow(self.path, self.inference_path)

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
                """ + confirmed_causes.SCHEMA)
                db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                if write:
                    db.commit()
            except BaseException:
                db.rollback()
                raise

    def view(self):
        """The team's records, newest first: incident episodes (`incidents`) and warning episodes (`warnings`, each
        with its forecast's state read from the inference store) listed apart."""
        if not self.path.exists():
            return {"incidents": [], "warnings": [], "notifications": [], "checklists": [], "dataset": None,
                    "sync": {"more": False}}
        with self.connection() as db:
            items = [self.incident_payload(row) for row in db.execute(
                "SELECT * FROM incidents WHERE json_extract(payload,'$.kind')!=? ORDER BY rowid DESC LIMIT 500",
                (WARNING,))]
            warnings = [self.incident_payload(row) for row in db.execute(
                "SELECT * FROM incidents WHERE json_extract(payload,'$.kind')=? ORDER BY rowid DESC LIMIT 500",
                (WARNING,))]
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
            result = {"incidents": items, "warnings": warnings, "notifications": notifications,
                      "checklists": summaries,
                      "dataset": {"id": dataset["id"], "attached_at": dataset["attached_at"]} if dataset else None,
                      "sync": {"more": json.loads(dataset["state"]).get("more", False) if dataset else False},
                      "limits": {"incidents": 500, "warnings": 500, "notifications": 1000, "checklists": 500}}
        for warning in warnings:  # inferred, so read beside the team's record (J9)
            warning["forecast"] = self.forecast_state(warning)
        return result

    def forecast_state(self, warning):
        """A warning episode's forecast state as shown ({state, label}), from the inference store; None if its
        inferences are unavailable."""
        from .early_warning import episode_view
        view = episode_view(self.inference_path, warning["warnings"], warning["references"][0]["row_id"])
        return view and {"state": view["state"], "label": view["state_label"]}

    def open_warning_episodes(self):
        """source -> the id of its open warning episode (the newest), for the Live board's link."""
        if not self.path.exists():
            return {}
        found = {}
        with self.connection() as db:
            for row in db.execute("SELECT id, json_extract(payload,'$.source') FROM incidents WHERE "
                                  "json_extract(payload,'$.kind')=? AND json_extract(payload,'$.status')!='resolved' "
                                  "ORDER BY rowid DESC LIMIT 100", (WARNING,)):
                found.setdefault(row[1], row[0])
        return found

    def open_episodes(self):
        """Each source's newest open episode, warning or incident, newest first: [(source, id, kind)], kind
        "warning" or "incident" (#98: the Live board's selected machine stays on its open episode)."""
        if not self.path.exists():
            return []
        found = {}
        with self.connection() as db:
            for row in db.execute("SELECT id, json_extract(payload,'$.source'), json_extract(payload,'$.kind') FROM "
                                  "incidents WHERE json_extract(payload,'$.status')!='resolved' ORDER BY rowid DESC "
                                  "LIMIT 200"):
                found.setdefault(row[1], (row[1], row[0], "warning" if row[2] == WARNING else "incident"))
        return list(found.values())

    def require(self, identifier, warning):
        """404 unless `identifier` is a warning episode (`warning`) or an incident episode (not `warning`): the
        HTTP routes keep the two records apart."""
        if self.path.exists():
            with self.connection() as db:
                row = db.execute("SELECT json_extract(payload,'$.kind') FROM incidents WHERE id=?",
                                 (identifier,)).fetchone()
            if row and (row[0] == WARNING) == warning:
                return
        raise WorkflowError("Warning episode not found" if warning else "Incident not found", 404)

    @staticmethod
    def incident_payload(row):
        return json.loads(row["payload"]) | {"id": row["id"], "version": row["version"], "dataset_id": row["dataset_id"]}

    def team_record(self, identifier):
        """An incident episode as the team recorded it, and nothing inferred: the incident, its activity (team actions,
        sync and run events), its response plan and its confirmed-cause records. What case memory reads."""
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
            return result

    def detail(self, identifier, language=DEFAULT_LANGUAGE):
        """An incident episode as the workspace shows it: the team's record, and beside it what was inferred, read
        from the inference store: its evidence pack, its incident explanation in `language` ("en", "de") and its
        follow-up answers."""
        if language not in LANGUAGES:
            raise WorkflowError("Unknown language", 400)
        result = self.team_record(identifier)
        # The record's evidence pack: the newest of its own kind. A warning episode that became the incident
        # episode (ADR 0008) shows its warning pack "before the stop" beside the stop's, which is built anew.
        result["evidence_pack"] = pack = inferences.evidence_pack(self.inference_path, identifier, result["kind"])
        earlier = inferences.evidence_pack(self.inference_path, identifier, WARNING) if result.get("warned_by") else None
        result["explanation"] = pack and self.explanation(identifier, pack, language)
        result["before_stop"] = earlier and {"label": BEFORE_STOP, "evidence_pack": earlier,
                                             "explanation": self.explanation(identifier, earlier, language)}
        result["language"] = language
        result["follow_up"] = pack and self.follow_up(identifier, pack, earlier, language)
        return result

    def explanation(self, identifier, pack, language):
        """The explanation of one evidence pack in the viewer's language (#55): the local model's wording of it in
        that language when it passed the check (#54), else the fixed template's in that language (#53), labelled
        with the fallback reason when the model was asked."""
        from .explanation import template
        from .writer import path
        written = inferences.written_explanation(self.inference_path, identifier, language, pack["id"])
        if written:
            shown = written["explanation"]
            return shown | {"path": path(shown, language, written.get("missed"))}
        return (shown := template(pack, language)) | {"path": path(shown, language)}

    FOLLOW_UPS_SHOWN = 20

    def follow_up(self, identifier, pack, earlier=None, language=DEFAULT_LANGUAGE):
        """Follow-up questions under the incident explanation (#56): the three suggested ones, and the answers
        shown so far on this evidence pack, newest first, framed in the viewer's `language` (#96). On a record
        that became the incident episode (ADR 0008) the answers on its warning pack (`earlier`) stay in the thread,
        marked "asked before the stop"."""
        from .explanation import is_warning
        from .follow_up import framed, suggest
        packs = {pack["id"]: False} | ({earlier["id"]: True} if earlier else {})
        warned = {pack["id"]: is_warning(pack)} | ({earlier["id"]: True} if earlier else {})
        answers = [framed(record["shown"], language, warned[record["shown"]["pack_id"]])
                   | {"id": record["id"], "asked_at": record["asked_at"],
                      "asked_before_stop": packs[record["shown"]["pack_id"]],
                      "mark": ASKED_BEFORE_STOP if packs[record["shown"]["pack_id"]] else None}
                   for record in inferences.follow_up_records(self.inference_path, identifier)
                   if record["shown"]["pack_id"] in packs]
        return {"suggested": suggest(pack), "answers": answers[::-1][:self.FOLLOW_UPS_SHOWN]}

    def current_pack(self, identifier):
        """The evidence pack questions and explanation runs on this record use now: the newest of its own kind (a
        record that became the incident episode waits for the stop's), or None."""
        record = self.team_record(identifier)
        return inferences.evidence_pack(self.inference_path, identifier, record["kind"])

    def follow_up_view(self, identifier, language=DEFAULT_LANGUAGE):
        """The follow-up questions of an incident episode, or None while it has no evidence pack."""
        detail = self.detail(identifier, language)
        return detail["follow_up"]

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
                # A replacement dataset never opens warning episodes from early warnings on the file it replaced.
                from .early_warning import KIND as EARLY_WARNING
                start = {"warnings": inferences.last_id(self.inference_path, EARLY_WARNING)} if dataset else {}
                db.execute("INSERT INTO datasets(id,file_identity,attached_at,baseline,cursors,state,active) "
                           "VALUES(?,?,?,?,?,?,1)", (identifier, identity, utc_now(), encode(baseline),
                                                    encode({kind: 0 for kind in TABLES}), encode(start)))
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
            self.consume_warnings(db, source, dataset, state, cursors["observation"])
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
                # A warning that opened before this stop takes its place among the reports first (ADR 0008).
                self.consume_warnings(db, source, dataset, state, row["id"])
                reference = self.reference(db, dataset["id"], kind, row)
                title = f"Fault code {value} reported"
                summary = "The source reported a usable nonzero fault code. Physical cause is unresolved."
                warning = self.open_warning_episode(db, dataset, row)
                if warning:  # the station stopped with its warning episode open: that record becomes this one
                    context["faults"][node] = self.take_over(db, source, dataset, warning, row, [reference], title,
                                                             summary)
                else:
                    closed = self.closed_warning_before(db, dataset, row)
                    context["faults"][node] = self.open_incident(db, source, dataset, "fault", row, [reference],
                                                                 title, summary,
                                                                 extra=closed and {"prior_warning": closed})
        if kind == "diagnostic":
            if row["kind"] in ("coverage_interrupted", "collector_stopped") and not context["gap"]:
                reference = self.reference(db, dataset["id"], kind, row)
                context["gap"] = self.open_incident(db, source, dataset, "coverage", row, [reference],
                    "Collection coverage interrupted", "Observation coverage is missing. Machine behavior during the gap is unknown; this does not establish a machine stop.")
            elif row["kind"] == "subscribed" and context["gap"]:
                self.recover(db, context["gap"], dataset["id"], kind, row,
                             "Subscription restored; earlier gap remains unknown. Usable reports are required for present machine state.")
                context["gap"] = None

    def consume_warnings(self, db, source, dataset, state, synced):
        """Open a warning episode for each new early warning in the inference store (#75), anchored to it and to
        the report it opened on: one per source while open, a repeat warning joins the open one. A warning is taken
        only once the sync has read the report it opened on (`synced`, the observation cursor), so it keeps its
        place among the reports. Bounded: 200 new warnings per sync.

        A warning read only after the stop it warned of (the early warning ran behind the sync) joins that stop's
        incident episode instead (ADR 0008: one record from "may stop" to "stopped")."""
        from .early_warning import KIND, opened_observation, opened_time
        for warning in inferences.inferences_after(self.inference_path, KIND, state.get("warnings", 0), 200):
            if opened_observation(warning) > synced:
                break  # its report is not synced yet: the next sync takes it
            state["warnings"] = warning["id"]
            row = source.execute("SELECT * FROM observations WHERE id=?", (opened_observation(warning),)).fetchone()
            if row is None or (row["source"], row["endpoint"]) != (warning["source"], warning["endpoint"]):
                continue  # not a report of this dataset: never cite another file's row
            row, at = dict(row), opened_time(warning)
            stopped = self.stop_it_warned_of(db, source, dataset, warning, row)
            if stopped:
                self.join_late_warning(db, dataset, stopped, warning, row, at)
                continue
            joined = db.execute("SELECT * FROM incidents WHERE dataset_id=? AND json_extract(payload,'$.kind')=? "
                                "AND json_extract(payload,'$.source')=? AND json_extract(payload,'$.endpoint')=? "
                                "AND json_extract(payload,'$.status')!='resolved' ORDER BY rowid DESC LIMIT 1",
                                (dataset["id"], WARNING, row["source"], row["endpoint"])).fetchone()
            if joined:
                payload = json.loads(joined["payload"])
                payload["warnings"].append(warning["id"])
                db.execute("UPDATE incidents SET payload=?,version=version+1 WHERE id=?",
                           (encode(payload), joined["id"]))
                db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                           (joined["id"], "Evidence sync", "warning joined", at,
                            "A new early warning on this station joined the open warning episode."))
                continue
            self.open_incident(db, source, dataset, WARNING, row, [self.reference(db, dataset["id"], "observation", row)],
                               WARNING_TITLE, WARNING_SUMMARY, at=at,
                               episode=encode([row["source"], row["endpoint"], WARNING, "inference", warning["id"]]),
                               extra={"warnings": [warning["id"]], "outcome": None})

    def stop_it_warned_of(self, db, source, dataset, warning, opened):
        """The fault incident episode already open for the stop this early warning warned of, or None: the first
        fault on its station after the report it opened on, when the fault report ended the warning, or the warning
        still holds and no stop was reported in between."""
        from .early_warning import opened_observation
        start = opened_observation(warning)
        faults = []
        for row in db.execute("SELECT * FROM incidents WHERE dataset_id=? AND json_extract(payload,'$.kind')='fault' "
                              "AND json_extract(payload,'$.source')=? AND json_extract(payload,'$.endpoint')=? "
                              "ORDER BY rowid DESC LIMIT ?", (dataset["id"], opened["source"], opened["endpoint"],
                                                               STOPS_CHECKED)):
            payload = json.loads(row["payload"])
            report = payload["references"][0]
            if report["kind"] == "observation" and report["row_id"] > start:
                faults.append((report["row_id"], row["id"]))
        if not faults:
            return None
        report, identifier = min(faults)
        ended = warning["payload"]
        if warning["ended_at"] is not None:
            return identifier if ended.get("closed_by") == "fault" and ended.get("fault_observation_id") == report \
                else None
        fault = source.execute("SELECT source_timestamp FROM observations WHERE id=?", (report,)).fetchone()
        for row in source.execute("SELECT value_json, status_code, source_timestamp FROM observations WHERE source=? "
                                  "AND endpoint=? AND signal='Running' AND id>? AND id<?",
                                  (opened["source"], opened["endpoint"], start, report)):
            if usable_value(dict(row)) is False and (row["source_timestamp"] or "") < (fault["source_timestamp"] or ""):
                return None  # it stopped before: the warning ended there, not at this fault
        return identifier

    def join_late_warning(self, db, dataset, identifier, warning, opened, at):
        """An early warning read after the stop it warned of joins that incident episode: it was warned, though no
        warning episode was open (nothing was explained or asked before the stop)."""
        row = db.execute("SELECT * FROM incidents WHERE id=?", (identifier,)).fetchone()
        payload = json.loads(row["payload"])
        if payload.get("warned_by"):
            payload["warned_by"]["warnings"].append(warning["id"])
        else:
            payload["warned_by"] = {"warnings": [warning["id"]], "opened_at": at, "title": WARNING_TITLE,
                                 "reference": self.reference(db, dataset["id"], "observation", opened)}
        db.execute("UPDATE incidents SET payload=?,version=version+1 WHERE id=?", (encode(payload), identifier))
        db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                   (identifier, "Evidence sync", "warned", at, LATE_WARNING_NOTE))

    def open_warning_episode(self, db, dataset, row):
        """The open warning episode on a fault report's station, opened before it, or None."""
        found = db.execute("SELECT * FROM incidents WHERE dataset_id=? AND json_extract(payload,'$.kind')=? "
                           "AND json_extract(payload,'$.source')=? AND json_extract(payload,'$.endpoint')=? "
                           "AND json_extract(payload,'$.status')!='resolved' ORDER BY rowid DESC LIMIT 1",
                           (dataset["id"], WARNING, row["source"], row["endpoint"])).fetchone()
        at = row.get("received_at", row.get("recorded_at"))
        return found if found and instant(json.loads(found["payload"])["recorded_at"]) <= instant(at) else None

    def closed_warning_before(self, db, dataset, row):
        """The id of the warning episode a person closed on a fault report's station with no stop since, which a
        new incident episode refers back to (ADR 0008), or None. Only the first stop after it refers back."""
        found = db.execute("SELECT rowid AS sequence, * FROM incidents WHERE dataset_id=? AND "
                           "json_extract(payload,'$.kind')=? AND json_extract(payload,'$.source')=? AND "
                           "json_extract(payload,'$.endpoint')=? ORDER BY rowid DESC LIMIT 1",
                           (dataset["id"], WARNING, row["source"], row["endpoint"])).fetchone()
        if found is None or json.loads(found["payload"])["status"] != "resolved":
            return None
        since = db.execute("SELECT 1 FROM incidents WHERE rowid>? AND dataset_id=? AND "
                           "json_extract(payload,'$.kind')='fault' AND json_extract(payload,'$.source')=? AND "
                           "json_extract(payload,'$.endpoint')=? LIMIT 1",
                           (found["sequence"], dataset["id"], row["source"], row["endpoint"])).fetchone()
        return None if since else found["id"]

    def take_over(self, db, source, dataset, warning, row, refs, title, summary):
        """The station stopped while its warning episode was open (ADR 0008): that record becomes the incident
        episode, keeping its id, activity and what was inferred for it. The fault report is its stop anchor (its
        first reference, as on every incident episode); the warning anchor, an inference, is kept in `warned_by`."""
        before = json.loads(warning["payload"])
        payload = self.new_payload(source, dataset, "fault", row, refs, title, summary) | {"warned_by": {
            "warnings": before["warnings"], "opened_at": before["recorded_at"], "title": before["title"],
            "reference": before["references"][0]}}
        episode = encode([row["source"], row["endpoint"], "fault", "observation", row["id"]])
        db.execute("UPDATE incidents SET episode=?,payload=?,version=version+1 WHERE id=?",
                   (episode, encode(payload), warning["id"]))
        db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                   (warning["id"], "Evidence sync", "stopped", payload["recorded_at"], TAKEOVER_NOTE))
        self.notify(db, warning["id"], payload, row)
        return warning["id"]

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

    def open_incident(self, db, source, dataset, kind, row, refs, title, summary, at=None, episode=None, extra=None):
        """Open an incident episode on `row` (its first supporting report), or a warning episode (`kind` "warning":
        `at` its warning's open time, `episode` its key, `extra` its bookkeeping)."""
        identifier = str(uuid4())
        payload = self.new_payload(source, dataset, kind, row, refs, title, summary, at, extra)
        ref_kind = "observation" if "signal" in row else "diagnostic"
        episode = episode or encode([row["source"], row["endpoint"], kind, ref_kind, row["id"]])
        db.execute("INSERT INTO incidents(id,dataset_id,episode,payload,version) VALUES(?,?,?,?,1)",
                   (identifier, dataset["id"], episode, encode(payload)))
        db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                   (identifier, "Evidence sync", "detected", payload["recorded_at"], summary))
        self.notify(db, identifier, payload, row)
        return identifier

    def new_payload(self, source, dataset, kind, row, refs, title, summary, at=None, extra=None):
        """A new episode's record on `row`, its first supporting report."""
        ref_kind = "observation" if "signal" in row else "diagnostic"
        eligible = self.eligible(source, dataset, ref_kind, row)
        at = at or row.get("received_at", row.get("recorded_at"))
        return {"kind": kind, "title": title, "summary": summary, "source": row["source"],
                "endpoint": row["endpoint"], "recorded_at": at, "origin": "live" if eligible else "recorded",
                "automatic_eligible": eligible, "status": "open", "recovery": "unconfirmed", "recovered_at": None,
                "resolution_note": None, "references": refs, **self.metadata(row), **(extra or {})}

    def notify(self, db, identifier, payload, row):
        """Tell each stakeholder of a new live episode, or of a warning episode that became the incident episode
        (its notification, unread again)."""
        if not payload["automatic_eligible"]:
            return
        for recipient in payload["stakeholders"]:
            notification = {"incident_id": identifier, "recipient": recipient, "title": payload["title"],
                            "summary": payload["summary"], "response_team": payload["response_team"], "at": utc_now(),
                            "read_at": None,
                            "href": f"/?view={'warnings' if payload['kind'] == WARNING else 'incidents'}"
                                    f"&event={identifier}",
                            "source": row["source"], "endpoint": row["endpoint"],
                            "asset_name": payload["asset_name"], "location": payload["location"],
                            "demo_metadata": payload["demo_metadata"]}
            db.execute("INSERT INTO notifications(incident_id,recipient,payload,version) VALUES(?,?,?,1) "
                       "ON CONFLICT(incident_id,recipient) DO UPDATE SET payload=excluded.payload,version=version+1",
                       (identifier, recipient, encode(notification)))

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

    def close_warning(self, identifier, body):
        """A person closes a warning episode with an outcome (spec #83): "fixed" with a confirmed cause (the same
        human record an incident takes, so case memory learns from it), "false_warning", "sensor_issue",
        "change_of_operation", or "other" with a note. The forecast clearing never closes it."""
        self.validate_action(body, {"version", "actor", "outcome", "note", "confirmed_cause"})
        outcome, note = body.get("outcome"), body.get("note", "")
        if outcome not in OUTCOMES:
            raise WorkflowError("outcome must be one of: " + ", ".join(OUTCOMES))
        if not isinstance(note, str) or len(note) > 2000:
            raise WorkflowError("A note must be text of at most 2000 characters")
        if outcome == "fixed" and "confirmed_cause" not in body:
            raise WorkflowError("A fixed warning needs its confirmed cause: what was found and the fix")
        if outcome != "fixed" and "confirmed_cause" in body:
            raise WorkflowError("A confirmed cause is recorded only when the warning was fixed")
        if outcome == "other" and not note.strip():
            raise WorkflowError("Other needs a note saying what happened")
        actor, note = body["actor"].strip(), note.strip()
        with self.connection(True) as db:
            row = db.execute("SELECT * FROM incidents WHERE id=?", (identifier,)).fetchone()
            payload = row and json.loads(row["payload"])
            if payload is None or payload["kind"] != WARNING:
                raise WorkflowError("Warning episode not found", 404)
            if row["version"] != body["version"]:
                raise WorkflowError("Warning episode changed. Refresh and review before closing it", 409)
            if payload["status"] == "resolved":
                raise WorkflowError("Warning episode already closed", 409)
            confirmed = self.confirmed_input(body["confirmed_cause"], payload["source"]) if outcome == "fixed" else None
            at = utc_now()
            text = f"{OUTCOMES[outcome]}: {note}" if note else OUTCOMES[outcome]
            payload.update(status="resolved", resolution_note=text,
                           outcome={"code": outcome, "label": OUTCOMES[outcome], "note": note or None, "by": actor,
                                    "at": at})
            db.execute("UPDATE incidents SET payload=?,version=version+1 WHERE id=? AND version=?",
                       (encode(payload), identifier, body["version"]))
            # "resolved", as an incident's: case memory reads a closed episode the same way.
            db.execute("INSERT INTO activity(incident_id,actor,action,at,note) VALUES(?,?,?,?,?)",
                       (identifier, actor, "resolved", at, text))
            if confirmed:
                confirmed_causes.record(db, identifier, confirmed, actor)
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
