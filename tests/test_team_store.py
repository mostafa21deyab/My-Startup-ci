"""The team workflow store holds only human work (owner decision J9, 2026-11-23): incidents, team actions,
checklists, notifications and technician-confirmed causes. What Embodiq makes from evidence (evidence packs,
incident explanations, follow-up answers) lives in the inference store, each row labelled with who wrote it.
Old workflow files that still hold those tables open, and their rows move to the inference store at startup.
Case memory, and any later training (#64), reads only confirmed-cause records from the team store."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3

from embodiq import follow_up, inferences, writer
from embodiq.case_memory import Matcher, for_incident
from embodiq.fault_scenarios import load_scenario
from embodiq.inferences import AI_TABLES, InferenceStore
from embodiq.workflow import HUMAN_TABLES, Workflow
from conftest import FakeChatModel
from test_case_memory import Recording, memory, valve_sticking  # noqa: F401  (fixture)
from test_incident_explanation import explained


def tables(path):
    with closing(sqlite3.connect(path)) as db:
        return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def rows(path, table):
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(f'SELECT * FROM "{table}"')]


def written(tmp_path):
    """An air-leak episode with its evidence pack, one explanation run whose model did not answer, and one
    follow-up answer with the model off: every AI-made record kind, written the way the server writes them."""
    workflow, [detail] = explained(tmp_path, load_scenario("air-leak"))
    pack = detail["evidence_pack"]
    with InferenceStore(workflow.inference_path) as store:
        store.record_explanation(detail["id"], "run-1", writer.write(pack, FakeChatModel(error="runtime down"),
                                                                      timeout=5))
        store.record_follow_up(detail["id"], follow_up.answer(pack, "Where should we fix it?", None, timeout=5))
    return workflow, detail


def test_ai_made_records_go_to_the_inference_store_labelled_and_the_team_store_holds_none(tmp_path):
    workflow, detail = written(tmp_path)
    assert workflow.inference_path == tmp_path / "inferences.sqlite"
    assert not tables(workflow.path) & set(AI_TABLES)
    assert tables(workflow.path) <= set(HUMAN_TABLES)
    [pack] = rows(workflow.inference_path, "evidence_packs")
    assert pack["incident_id"] == detail["id"] and pack["pack_id"] == detail["evidence_pack"]["id"]
    [text] = rows(workflow.inference_path, "written_explanations")
    assert (text["writer"], text["model_id"]) == ("template", "fake-writer")
    assert text["fallback_reason"] == "The local model did not answer: runtime down"
    [answer] = rows(workflow.inference_path, "follow_up_answers")
    assert (answer["answerer"], answer["model_id"], answer["fallback_reason"]) == ("retrieval", None, None)
    shown = Workflow(workflow.evidence_path, workflow.path).detail(detail["id"])
    assert shown["evidence_pack"] == detail["evidence_pack"]
    assert shown["explanation"]["fallback"]["reason"] == "The local model did not answer: runtime down"
    assert [a["question"] for a in shown["follow_up"]["answers"]] == ["Where should we fix it?"]


OLD_TABLES = """
    CREATE TABLE evidence_packs (incident_id TEXT PRIMARY KEY REFERENCES incidents(id), pack_id TEXT NOT NULL,
        payload TEXT NOT NULL, built_at TEXT NOT NULL);
    CREATE TABLE written_explanations (incident_id TEXT PRIMARY KEY REFERENCES incidents(id), pack_id TEXT NOT NULL,
        run_id TEXT NOT NULL, writer TEXT NOT NULL, payload TEXT NOT NULL, written_at TEXT NOT NULL);
    CREATE TABLE follow_up_answers (id INTEGER PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
        pack_id TEXT NOT NULL, answerer TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL,
        asked_at TEXT NOT NULL);
"""


def test_an_old_workflow_file_with_ai_tables_opens_and_its_rows_move_once_to_the_inference_store(tmp_path):
    workflow, detail = written(tmp_path)
    pack = detail["evidence_pack"]
    text = rows(workflow.inference_path, "written_explanations")[0]
    answer = rows(workflow.inference_path, "follow_up_answers")[0]
    # The same records, as a workflow file from before J9 (and before #55: English explanations only) kept them.
    workflow.inference_path.unlink()
    with closing(sqlite3.connect(workflow.path)) as db, db:
        db.executescript(OLD_TABLES)
        db.execute("INSERT INTO evidence_packs VALUES(?,?,?,?)", (detail["id"], pack["id"], json.dumps(pack),
                                                                 "2026-11-20T10:00:00+00:00"))
        db.execute("INSERT INTO written_explanations VALUES(?,?,?,?,?,?)",
                   (detail["id"], pack["id"], "run-1", "template", text["payload_json"], text["written_at"]))
        db.execute("INSERT INTO follow_up_answers VALUES(?,?,?,?,?,?,?)",
                   (7, detail["id"], pack["id"], "retrieval", "answered", answer["payload_json"], answer["asked_at"]))

    reopened = Workflow(workflow.evidence_path, workflow.path)
    shown = reopened.detail(detail["id"])
    assert shown["evidence_pack"] == pack
    assert shown["explanation"]["fallback"]["reason"] == "The local model did not answer: runtime down"
    assert [a["id"] for a in shown["follow_up"]["answers"]] == [7]
    assert not tables(workflow.path) & set(AI_TABLES)
    moved = rows(workflow.inference_path, "written_explanations")
    assert [(r["language"], r["writer"], r["model_id"], r["fallback_reason"]) for r in moved] == [
        ("en", "template", "fake-writer", "The local model did not answer: runtime down")]

    # A second startup, and a crash replay (rows already copied, old tables still there), add nothing.
    Workflow(workflow.evidence_path, workflow.path)
    with closing(sqlite3.connect(workflow.path)) as db, db:
        db.executescript(OLD_TABLES)
        db.execute("INSERT INTO evidence_packs VALUES(?,?,?,?)", (detail["id"], pack["id"], json.dumps(pack),
                                                                 "2026-11-20T10:00:00+00:00"))
        db.execute("INSERT INTO follow_up_answers VALUES(?,?,?,?,?,?,?)",
                   (7, detail["id"], pack["id"], "retrieval", "answered", answer["payload_json"], answer["asked_at"]))
    Workflow(workflow.evidence_path, workflow.path)
    assert len(rows(workflow.inference_path, "evidence_packs")) == 1
    assert len(rows(workflow.inference_path, "follow_up_answers")) == 1
    assert not tables(workflow.path) & set(AI_TABLES)
    assert inferences.evidence_pack_ids(workflow.inference_path) == {detail["id"]}


class TeamRecordsOnly:
    """A workflow that offers case memory only the team's own records: the incident list and each incident's
    human record (status, resolution note, confirmed causes). Any other read fails the test."""

    def __init__(self, workflow):
        self.workflow = workflow

    def view(self):
        return self.workflow.view()

    def team_record(self, identifier):
        return self.workflow.team_record(identifier)

    def __getattr__(self, name):
        raise AssertionError(f"case memory read workflow.{name}")


def test_case_memory_reads_only_team_records_never_ai_made_ones(tmp_path, memory):  # noqa: F811
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first)
    record = recording.workflow.team_record(first["id"])
    assert not set(record) & {"evidence_pack", "explanation", "follow_up"}
    assert record["confirmed_cause"]["causes"][0]["name"] == "Case sealer S1 · valve sticking"
    first, second = recording.until()
    matcher = Matcher(TeamRecordsOnly(recording.workflow), recording.evidence, recording.inferences, memory)
    matcher.step((datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
    matcher.close()
    [case] = for_incident(recording.inferences, second["id"])["cases"]
    assert case["incident_id"] == first["id"]
