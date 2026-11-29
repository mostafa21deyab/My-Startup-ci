"""Stop takeover (#87, ADR 0008): when a station stops while its warning episode is open, that same record becomes
the incident episode. The fault report is its stop anchor; a new evidence pack is built from the data up to the
fault report and the explanation is rewritten from it; the earlier explanation stays, marked "before the stop", and
earlier follow-up answers are marked "asked before the stop" while the chat continues on the new pack. The record
shows "warned N h ahead". A warning episode a person already closed is never reopened: the stop opens a new incident
episode that refers back to it.

Tested at the public dashboard HTTP boundary and in the served Workspace, with the fake forecaster and the fake local
model at their seams, as the warning-episode tests do. The leakage test runs the layers in turn, as the other
evidence-pack leakage tests do.
"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3

from embodiq.baseline import healthy_bands
from embodiq.explanation import ARRIVAL
from embodiq.fault_scenarios import load_scenario
from embodiq.store import instant
from test_early_warning import slowing
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_incident_explanation import ENDPOINTS, as_known
from test_incidents import application, get, post
from test_likely_causes import record
from test_tspulse import Cell
from test_warning_episodes import model_dir  # noqa: F401 (the trained likely-causes model, a fixture)
from test_warning_episodes import (Writer, answered, catalog_file, close, detail, opened, refused, rising, run_layers,
                                   served, warned_pack, worded)
from embodiq.packaging_demo import workspace

BEFORE_STOP = "Before the stop"
ASKED_BEFORE_STOP = "Asked before the stop"


def stop(path, hours=7.0, start=None):
    """The pusher stops on fault 104, `hours` machine hours after a `Cell`'s clock start (`rising` reports 7 h),
    received from `start` (default now)."""
    pusher = Cell(path, start=start or datetime.now(timezone.utc))
    pusher.machine_clock += timedelta(hours=hours)
    pusher.sample(Running=False, FaultCode=104, StrokeTime=1180.0)
    pusher.close()


def incidents(url):
    """Sync, then the incident episodes the workspace lists."""
    return post(url, "/api/incidents/sync", {"limit": 2000})["incidents"]


def incident(url, identifier):
    return get(url, f"/api/incidents/{identifier}")


def answers(question, view):
    """A grounded follow-up answer from a warning pack or a stop pack."""
    pack = view["evidence_pack"]
    if "fault code" in question.lower():
        [fault] = [f for f in pack["what_happened"] if f["kind"] == "fault"]
        return {"status": "answered", "steps": [], "lines": [
            {"text": f"Fault code {fault['value_text']} was reported.", "evidence": fault["evidence"]}]}
    return answered(question, view)


# ---- A stop with the warning episode open: the same record becomes the incident episode ---------------------------

def test_a_stop_with_its_warning_episode_open_turns_that_record_into_the_incident_episode(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer(follow_up=answers)) as url:
        [episode] = opened(url)
        before = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        asked = post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})["answer"]
        stop(evidence)
        record_ = wait_for(lambda: (found := [i for i in incidents(url) if i["id"] == episode["id"]]) and found[0], 30)
        listed = get(url)
        shown = wait_for(lambda: (v := incident(url, episode["id"]))["evidence_pack"] and v, 30)
        later = post(url, f"/api/incidents/{episode['id']}/questions", {"question": "What fault code was reported?"})
        after = incident(url, episode["id"])
        stop_report = get(url, shown["anchors"][1]["reference"]["url"])["report"]
        gone = refused(lambda: detail(url, episode))
        not_closable = refused(lambda: post(url, f"/api/warnings/{episode['id']}/close", {
            "version": after["version"], "actor": "Bo", "outcome": "false_warning"}))

    # The same record, now an incident episode: listed with the incidents, not the warnings; no second record.
    assert record_["kind"] == "fault" and record_["title"] == "Fault code 104 reported"
    assert [i["id"] for i in listed["incidents"] if i["kind"] == "fault"] == [episode["id"]]
    assert listed["warnings"] == []
    assert gone[0] == 404 and not_closable[0] == 404
    # Both anchors, labelled apart (ADR 0001): the warning an inference, the fault report an observation.
    warning_anchor, stop_anchor = shown["anchors"]
    assert (warning_anchor["role"], warning_anchor["kind"]) == ("warning", "inference")
    assert warning_anchor["label"] == "Warning anchor · early warning (inference, not a reported state)"
    assert warning_anchor["inference_ids"] == [w["id"] for w in before["warning"]["inferences"]]
    assert warning_anchor["reference"] == before["references"][0]  # the report the warning opened on
    assert warning_anchor["at"] == before["recorded_at"]
    assert (stop_anchor["role"], stop_anchor["kind"]) == ("stop", "observation")
    assert stop_anchor["label"] == "Stop anchor · fault report (observation)"
    assert stop_anchor["reference"] == shown["references"][0]
    assert stop_report["signal"] == "FaultCode" and stop_report["decoded_datavalue"]["value"] == 104
    assert shown["recorded_at"] == record_["recorded_at"] != before["recorded_at"]
    # Warned N h ahead: from the warning to the fault report, in machine hours.
    warned = shown["warned"]
    assert warned["lead_hours"] > 0 and warned["label"] == f"Warned {warned['lead_hours']:g} h ahead"
    assert any(a["action"] == "stopped" for a in shown["activity"])
    # A new evidence pack with the fault, and the explanation rewritten from it.
    pack = shown["evidence_pack"]
    assert pack["id"] != before["evidence_pack"]["id"] and pack["incident"]["kind"] == "fault"
    assert [e["role"] for e in pack["evidence"]][0] == "fault"
    assert shown["explanation"]["pack_id"] == pack["id"] and shown["explanation"]["title"] == "Incident explanation"
    assert shown["explanation"]["sections"][0]["lines"][0]["text"] == "Pusher P1 reported fault code 104."
    # The earlier explanation stays, on its own pack, marked "before the stop".
    earlier = shown["before_stop"]
    assert earlier["label"] == BEFORE_STOP
    assert earlier["evidence_pack"] == before["evidence_pack"]
    assert earlier["explanation"] == before["explanation"]
    # Earlier answers are marked "asked before the stop"; the chat continues on the new pack.
    thread = after["follow_up"]["answers"]
    assert [a["question"] for a in thread] == ["What fault code was reported?", "When could it stop?"]
    assert [a["asked_before_stop"] for a in thread] == [False, True]
    assert [a["mark"] for a in thread] == [None, ASKED_BEFORE_STOP]
    assert thread[1]["pack_id"] == asked["pack_id"] == before["evidence_pack"]["id"]
    assert later["answer"]["pack_id"] == pack["id"] and thread[0]["pack_id"] == pack["id"]
    assert "What fault code was reported?" in shown["follow_up"]["suggested"]


def invented_after_the_stop(view):
    """The fake local model: the warning pack worded correctly; the stop pack with a number it does not hold."""
    if any(e["role"] == "warning" for e in view["evidence"]):
        return worded(view)
    fault = [e["id"] for e in view["evidence"] if e["role"] == "fault"]
    return {"what_happened": [{"text": "The Pusher P1 stroke reached 2345 ms.", "evidence": fault}],
            "likely_causes": [{"text": "No likely causes were named.", "evidence": fault}],
            "where_to_fix": [{"text": f"No component is named. Start at the {view['machine']}.", "evidence": fault}],
            "checklist": [{"text": "No approved SOP applies.", "evidence": fault}], "steps": []}


def test_after_a_takeover_a_rejected_model_text_shows_the_template_and_the_earlier_model_text_stays(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer(invented_after_the_stop)) as url:
        [episode] = opened(url)
        ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/investigations", {"version": ready["version"]})
        before = wait_for(lambda: (v := detail(url, episode))["explanation"]["writer"] == "model" and v, 30)
        stop(evidence)
        taken = wait_for(lambda: incidents(url) and (v := incident(url, episode["id"]))["evidence_pack"] and v, 30)
        # The record changed when its station stopped: a run on the warning's route no longer starts.
        assert refused(lambda: post(url, f"/api/warnings/{episode['id']}/investigations",
                                    {"version": taken["version"]}))[0] == 404
        post(url, f"/api/incidents/{episode['id']}/investigations", {"version": taken["version"]})
        shown = wait_for(lambda: (v := incident(url, episode["id"]))["explanation"]["fallback"] and v, 30)
    now = shown["explanation"]
    assert now["writer"] == "template" and now["path"]["code"] == "template_rejected"
    assert now["path"]["label"].startswith("Template (model text rejected: ")
    assert now["pack_id"] == shown["evidence_pack"]["id"] and "2345" not in json.dumps(now["sections"])
    # The earlier explanation, the model's checked text of the warning pack, stays as it was.
    assert shown["before_stop"]["explanation"] == before["explanation"]
    assert shown["before_stop"]["explanation"]["path"] == {"code": "model_text", "label": "Model text"}


def worded_either(view):
    """The fake local model wording a warning pack or a stop pack correctly."""
    if any(e["role"] == "warning" for e in view["evidence"]):
        return worded(view)
    from test_model_explanation import worded as worded_stop
    return worded_stop(view | {"likely_causes": view["likely_causes"] or {
        "configured_text": "", "measured": None, "causes": []}})


def test_in_automatic_mode_the_stop_pack_is_worded_too_on_the_record_s_one_attempt(tmp_path):
    """ADR 0003 with ADR 0008: one record, one automatic attempt. The attempt spent when the warning episode opened
    also words the stop's new evidence pack, once, after the warning's run has finished."""
    evidence = tmp_path / "evidence.sqlite"
    Cell(evidence).close()
    with served(tmp_path, evidence, provider=Writer(worded_either)) as url:
        post(url, "/api/watch", {"enabled": True, "automatic": True, "limit": 5})
        pusher = Cell(evidence, start=datetime.now(timezone.utc), step=0.001)
        for index in range(20):
            pusher.healthy(index)
        for index in range(1, 16):
            pusher.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, InletPressure=5.2,
                          LineSpeed=20.0)
        pusher.close()
        episode = wait_for(lambda: get(url)["warnings"] and get(url)["warnings"][0], 30)
        warned = wait_for(lambda: (v := detail(url, episode))["explanation"] and v["explanation"]["writer"] == "model"
                          and v, 60)
        stop(evidence, hours=7.0, start=datetime.now(timezone.utc))
        wait_for(lambda: [i for i in get(url)["incidents"] if i["id"] == episode["id"]], 30)  # the watch synced it
        shown = wait_for(lambda: (v := incident(url, episode["id"]))["kind"] == "fault" and v["explanation"]
                         and v["explanation"]["pack_id"] == v["evidence_pack"]["id"]
                         and v["investigation"]["runs"] and v["investigation"]["runs"][0]["status"] == "completed"
                         and len(v["investigation"]["runs"]) == 2 and v, 60)
        attempts = get(url, "/api/agents")["watch"]["attempts"]
    assert [a["incident_id"] for a in attempts] == [episode["id"]]  # one attempt for the record
    assert attempts[0]["run_id"] == shown["investigation"]["runs"][0]["id"]
    run = shown["investigation"]["runs"][0]["result"]  # the newest run worded the stop pack, and its path is shown
    assert run["kind"] == "explanation" and run["pack_id"] == shown["evidence_pack"]["id"]
    assert shown["explanation"]["path"] == run["path"]
    assert shown["before_stop"]["explanation"] == warned["explanation"]
    assert sum(a["action"] == "automatic stop claim" for a in shown["activity"]) == 1


# ---- A stop after a closed warning: a new incident episode that refers back --------------------------------------

def test_a_stop_after_a_closed_warning_opens_a_new_incident_episode_that_refers_back_and_leaves_it_closed(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        closed = close(url, episode, outcome="false_warning")
        stop(evidence)
        [fault] = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
        shown = incident(url, fault["id"])
        german = get(url, f"/api/incidents/{fault['id']}?lang=de")
        packed = wait_for(lambda: (v := incident(url, fault["id"]))["evidence_pack"] and v, 30)  # warning caught up
        after = detail(url, episode)
        # Restarted, then a second stop: only the first stop after the close refers back.
        pusher = Cell(evidence, start=datetime.now(timezone.utc))
        pusher.machine_clock += timedelta(hours=7.4)
        pusher.sample(Running=True, FaultCode=0, StrokeTime=460.0)
        pusher.sample(Running=False, FaultCode=104, StrokeTime=1180.0)
        pusher.close()
        second = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault" and i["id"] != fault["id"]], 30)
        again = incident(url, second[0]["id"])
        listed = get(url)

    # A new record: the closed warning episode is never reopened, and its close stands unchanged.
    assert fault["id"] != episode["id"]
    assert [w["id"] for w in listed["warnings"]] == [episode["id"]]
    team = ("version", "status", "outcome", "resolution_note", "references", "warnings", "activity", "title")
    assert {key: after[key] for key in team} == {key: closed[key] for key in team}
    assert after["status"] == "resolved" and after["outcome"]["code"] == "false_warning"
    # The stop refers back to it, naming the close outcome and how long before the stop it was closed.
    back = shown["prior_warning"]
    assert back["id"] == episode["id"] and back["href"] == f"/?view=warnings&event={episode['id']}"
    assert back["outcome"] == closed["outcome"] and back["hours"] >= 0
    assert back["label"].startswith("A warning on this station was closed as false warning ")
    assert back["label"].endswith(" h earlier")
    # Worded from the close outcome's code, in each language (review of spec #83).
    zurück = german["prior_warning"]
    assert zurück["label"].startswith("Eine Warnung an dieser Station wurde vor ") and zurück["label"].endswith(
        " h als Fehlwarnung geschlossen")
    assert zurück["outcome"]["label"] == "Fehlwarnung" and german["untranslated"] == []
    # Not taken over: no warning anchor, nothing marked "before the stop".
    assert shown["warned"] is None and shown["anchors"] is None and shown["before_stop"] is None
    # #97: its early-warning section still names the forecast its fault report ended (the inference), beside the
    # person's close (the back-reference); no "warned N h ahead" of its own.
    early = packed["early_warning"]
    assert packed["warned"] is None and early["state"] == "warned"
    assert early["label"].startswith("Early warning before this incident · straight-line trend ")
    assert all(w["lead_hours"] > 0 for w in early["warnings"])
    assert again["prior_warning"] is None


def test_a_stop_with_no_warning_opens_a_normal_incident_episode(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    pusher = Cell(evidence)
    for index in range(5):
        pusher.healthy(index)
    pusher.sample(Running=False, FaultCode=104, StrokeTime=1180.0)
    pusher.close()
    with served(tmp_path, evidence) as url:
        [fault] = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
        shown = wait_for(lambda: (v := incident(url, fault["id"]))["evidence_pack"] and v, 30)
        listed = get(url)
    assert listed["warnings"] == [] and fault["title"] == "Fault code 104 reported"
    assert (shown["warned"], shown["anchors"], shown["prior_warning"], shown["before_stop"]) == (None, None, None, None)
    assert all(not a["asked_before_stop"] for a in shown["follow_up"]["answers"])
    assert shown["early_warning"]["state"] == "none"  # #97: nothing taken over, nothing warned
    assert shown["early_warning"]["label"] == "No early warning before this incident"


def test_a_warning_read_only_after_its_stop_joins_that_incident_episode_one_record(tmp_path):
    """The early warning ran behind the sync: the stop opened its incident episode first. The warning, read later,
    joins it (warned N h ahead) instead of opening a warning episode about a stop that already happened."""
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence)  # rising strokes, then fault 104, all at once
    with application(evidence, tmp_path / "workflow.sqlite", inference_path=tmp_path / "inferences.sqlite",
                     workspace_config=workspace(ENDPOINTS), procedure_catalog=catalog_file(tmp_path),
                     baseline=healthy_bands(), explanations=True, investigation_config={}) as url:  # no early warning
        [fault] = [i for i in incidents(url) if i["kind"] == "fault"]
    with served(tmp_path, evidence) as url:  # the early warning on, reading the same evidence
        shown = wait_for(lambda: incidents(url) and (v := incident(url, fault["id"]))["warned"] and v, 30)
        listed = get(url)
    assert listed["warnings"] == [] and [i["id"] for i in listed["incidents"] if i["kind"] == "fault"] == [fault["id"]]
    assert shown["warned"]["lead_hours"] > 0
    assert shown["warned"]["label"] == f"Warned {shown['warned']['lead_hours']:g} h ahead"
    assert [a["role"] for a in shown["anchors"]] == ["warning", "stop"]
    assert shown["before_stop"] is None  # no warning episode was open: nothing was explained or asked before it
    assert any(a["action"] == "warned" for a in shown["activity"])


def test_a_warning_read_before_its_stop_in_the_same_pass_takes_the_stop_over(tmp_path, model_dir):
    """The early warning ran ahead of the sync: the sync reads the warning and its stop in one pass, the warning
    first (it keeps its place among the reports), so its warning episode becomes the stop's incident episode."""
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence)
    workflow = run_layers(tmp_path, evidence, model_dir)
    listed = workflow.view()
    [fault] = [i for i in listed["incidents"] if i["kind"] == "fault"]
    record_ = workflow.team_record(fault["id"])
    assert listed["warnings"] == []
    actions = [a["action"] for a in reversed(record_["activity"])]
    assert actions[0] == "detected" and actions[-1] == "stopped" and "warned" not in actions
    assert record_["warned_by"]["warnings"]


OLD_KEYS = """
CREATE TABLE evidence_packs (
    incident_id TEXT PRIMARY KEY, pack_id TEXT NOT NULL, payload_json TEXT NOT NULL, built_at TEXT NOT NULL);
CREATE TABLE written_explanations (
    incident_id TEXT NOT NULL, language TEXT NOT NULL, pack_id TEXT NOT NULL, run_id TEXT NOT NULL,
    writer TEXT NOT NULL, model_id TEXT, fallback_reason TEXT, payload_json TEXT NOT NULL, written_at TEXT NOT NULL,
    PRIMARY KEY (incident_id, language));
"""


def test_an_inference_store_from_before_the_takeover_still_shows_its_packs_and_takes_a_stop_over(tmp_path):
    """A file kept one evidence pack and one explanation per language per record; it opens with every row kept."""
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    rising(evidence)
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        before = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        before = detail(url, episode)
    with closing(sqlite3.connect(inferences)) as db:  # the keys before #87, every row kept
        for table in ("evidence_packs", "written_explanations"):
            db.execute(f"ALTER TABLE {table} RENAME TO {table}_now")
        db.executescript(OLD_KEYS + "INSERT INTO evidence_packs SELECT * FROM evidence_packs_now;"
                         "INSERT INTO written_explanations SELECT * FROM written_explanations_now;"
                         "DROP TABLE evidence_packs_now; DROP TABLE written_explanations_now;")
        db.commit()
    with served(tmp_path, evidence) as url:
        assert detail(url, episode) == before
        stop(evidence)
        shown = wait_for(lambda: incidents(url) and (v := incident(url, episode["id"]))["evidence_pack"] and v, 30)
    assert shown["before_stop"]["evidence_pack"] == before["evidence_pack"]
    assert [a["mark"] for a in shown["follow_up"]["answers"]] == [ASKED_BEFORE_STOP]


# ---- The served Workspace -----------------------------------------------------------------------------------------

def test_the_workspace_shows_the_takeover_and_the_back_reference(tmp_path):
    playwright()
    taken = tmp_path / "taken"
    taken.mkdir()
    rising(taken / "evidence.sqlite")
    with served(taken, taken / "evidence.sqlite", provider=Writer(follow_up=answers)) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        stop(taken / "evidence.sqlite")
        wait_for(lambda: incidents(url) and incident(url, episode["id"])["evidence_pack"], 30)
        run_check("takeover-check.cjs", url, "takeover", episode["id"])
    closed = tmp_path / "closed"
    closed.mkdir()
    rising(closed / "evidence.sqlite")
    with served(closed, closed / "evidence.sqlite") as url:
        [episode] = opened(url)
        close(url, episode, outcome="false_warning")
        stop(closed / "evidence.sqlite")
        [fault] = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
        run_check("takeover-check.cjs", url, "closed", fault["id"], episode["id"])


# ---- Model rule 2: no leakage --------------------------------------------------------------------------------------

def test_the_stop_pack_holds_nothing_after_the_fault_report_and_the_warning_pack_is_unchanged(tmp_path, model_dir):
    scenario = load_scenario("air-leak")
    full = tmp_path / "full"
    full.mkdir()
    record(full / "evidence.sqlite", scenario)
    warned = warned_pack(full, full / "evidence.sqlite", model_dir)  # before the sync reads the stop
    workflow = run_layers(full, full / "evidence.sqlite", model_dir)  # then the stop, the repair, the restart
    stopped = workflow.detail(warned["id"])

    # The same record, with a stop pack; its warning pack unchanged, kept "before the stop".
    assert stopped["kind"] == "fault" and stopped["id"] == warned["id"]
    assert stopped["before_stop"]["evidence_pack"] == warned["evidence_pack"]
    assert stopped["before_stop"]["explanation"] == warned["explanation"]
    pack = stopped["evidence_pack"]
    [fault] = [e for e in pack["evidence"] if e["role"] == "fault"]
    assert not [e for e in pack["evidence"] if e["role"] == "warning"]
    # The recording runs on after the fault (the repair, the restart). None of it is in the stop pack.
    moment, known = instant(fault["source_timestamp"]), instant(fault["received_at"]) + ARRIVAL
    with closing(sqlite3.connect(full / "evidence.sqlite")) as db:
        later = [row for row, at in db.execute("SELECT id, received_at FROM observations") if instant(at) > known]
    assert len(later) > 100
    assert all(instant(e["source_timestamp"]) <= moment and instant(e["received_at"]) <= known
               for e in pack["evidence"])

    # The same evidence cut off when the fault was reported gives the same stop pack and the same words.
    cut = tmp_path / "cut"
    cut.mkdir()
    with closing(sqlite3.connect(full / "evidence.sqlite")) as source, \
            closing(sqlite3.connect(cut / "evidence.sqlite")) as copy:
        source.backup(copy)
        copy.executemany("DELETE FROM observations WHERE id=?", [(row,) for row in later])
        copy.commit()
    first = warned_pack(cut, cut / "evidence.sqlite", model_dir)
    known_then = run_layers(cut, cut / "evidence.sqlite", model_dir).detail(first["id"])
    assert as_known(known_then) == as_known(stopped)
    assert as_known(known_then["before_stop"]) == as_known(warned)

    # No truth, scenario name or injected fault identity.
    text = json.dumps([pack, stopped["before_stop"]])
    assert scenario["name"] not in text and not [f["id"] for f in scenario["faults"] if f'"{f["id"]}"' in text]
    assert "injected" not in text.lower() and "scenario" not in text.lower()


# ---- #97: after a takeover the early-warning section describes the warning taken over -----------------------------

def stop_then_fault(path, hours=7.0):
    """The pusher stops (Running false), then reports fault 104 on its next sample, 12 min of machine time later:
    the early warning ends on the stop, before the fault report it warned of."""
    pusher = Cell(path, start=datetime.now(timezone.utc))
    pusher.machine_clock += timedelta(hours=hours)
    pusher.sample(Running=False, StrokeTime=1180.0)
    pusher.sample(FaultCode=104)
    pusher.close()


def test_after_a_takeover_the_early_warning_section_describes_the_warning_taken_over(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        stop_then_fault(evidence)
        shown = wait_for(lambda: incidents(url) and (v := incident(url, episode["id"]))["warned"]
                         and v["warned"]["warning"]["state"] != "holds" and v["evidence_pack"] and v, 30)
    warned, early = shown["warned"], shown["early_warning"]
    assert warned["warning"]["state"] == "stop" and warned["label"] == f"Warned {warned['lead_hours']:g} h ahead"
    # One account: the early-warning section describes the warning taken over, with the same lead.
    assert early["state"] == "warned"
    assert early["label"].startswith("Early warning before this incident · ")
    assert max(w["lead_hours"] for w in early["warnings"]) == warned["lead_hours"]
    assert [w["method"] for w in early["warnings"]][0] == "straight-line trend"
    # The stop pack says the same.
    assert shown["evidence_pack"]["forecast"]["state"] == "warned"
    assert shown["evidence_pack"]["forecast"]["label_text"] == early["label"]
