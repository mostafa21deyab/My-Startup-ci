"""Warning episodes (#75): an early warning opens a team record, a warning episode ("may stop"), beside incident
episodes ("stopped"). It holds the explanation and follow-up questions before the stop. Owner decisions 2026-11-24:
D1 a new record; D2 the explanation is written when it opens (template at once, the local model's text when it passes
the check); D3 it stays open for a person, who closes it with an outcome. Spec #83 (#84) changes: five close outcomes
(fixed with a confirmed cause, false warning, sensor issue, change of operation, other with a note), and no likely
cause named on a warning episode. What a stop does to it (ADR 0008, #87) is in test_stop_takeover.py.

Tested at the public dashboard HTTP boundary and in the served Workspace. Only the external model is substituted: a
fake forecaster at the Chronos seam and a fake local model at the writer seam, as the other tests do.
"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import sqlite3
from urllib.error import HTTPError

import pytest

from embodiq import writer
from embodiq.baseline import healthy_bands
from embodiq.explanation import ARRIVAL, score
from embodiq.fault_scenarios import load_scenario
from embodiq.likely_causes import train
from embodiq.packaging_demo import procedure_catalog, workspace
from embodiq.store import instant
from conftest import FakeChatModel
from test_early_warning import TEST_LEVELS, FakeForecaster, slowing
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_incident_explanation import ENDPOINTS, as_known
from test_incidents import application, get, post
from test_likely_causes import record
from test_tspulse import Cell

PUSHER = "pusher-sim"
NO_LIKELY = ("This explanation names no likely cause. At the warning time a likely cause is shown only beside it, as an "
             "inference by the nearest match rule or the warning time model, with its measured numbers.")


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("likely-causes")
    train(1200, seed=3, out=out)
    return out


def anchor(view):
    return [e["id"] for e in view["evidence"] if e["role"] == "warning"]


def worded(view):
    """A correct answer to a warning pack, as a good local model would word it from the prompt: other words than
    the template's, every fact and citation from the pack."""
    cited = anchor(view)
    forecast = view["forecast"]
    what = [{"text": f"The {view['machine']} may stop within {forecast['horizon_text']}. It has not stopped.",
             "evidence": cited},
            {"text": f"{forecast['label_text']}.", "evidence": cited}]
    for fact in view["what_happened"]:
        if fact.get("from"):
            what.append({"text": f"On the {fact['machine']}, {fact['signal']} moved from {fact['from']['text']} to "
                                 f"{fact['to']['text']}.", "evidence": fact["evidence"]})
    likely = view["likely_causes"]
    causes = [{"text": "No likely causes were named.", "evidence": cited}]
    if likely:
        measured = likely["measured"]["text"] if likely["measured"] else "not measured at the warning time"
        causes = [{"text": f"Confidence level {likely['configured_text']}; {measured}.", "evidence": cited}]
        causes += [{"text": f"Likely cause: {c['name']}. This is an inference, not a confirmed cause.",
                    "evidence": cited} for c in likely["causes"]]
    where = [{"text": f"Check {w['name']} on the {w['machine']}: {w['location']}.", "evidence": cited}
             for w in view["where_to_fix"]] or [{"text": f"No component is named. Start at the {view['machine']}.",
                                                 "evidence": cited}]
    procedure = view["procedure"]
    checklist = (f"Plan approved SOP {procedure['id']} version {procedure['version']}." if procedure
                 else "No approved SOP applies.")
    return {"what_happened": what, "likely_causes": causes, "where_to_fix": where,
            "checklist": [{"text": checklist, "evidence": cited}],
            "steps": [{"id": s["id"], "instruction": "" if s["safety"] else s["instruction"]}
                      for s in (procedure or {}).get("steps", [])]}


def answered(question, view):
    """A grounded follow-up answer from a warning pack."""
    pack = view["evidence_pack"]
    if "stop" in question.lower():
        forecast = pack["forecast"]
        return {"status": "answered", "steps": [], "lines": [
            {"text": f"{forecast['label_text']}.", "evidence": anchor(pack)}]}
    return {"status": "not_in_evidence", "lines": [], "steps": []}


class Writer(FakeChatModel):
    """The shared fake local model, answering explanation requests with `worded` and follow-ups with `answered`."""

    def __init__(self, explanation=worded, error=None, follow_up=answered):
        super().__init__(explanation, error)
        self.follow_up = follow_up

    def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
        if schema and schema["name"] == "follow_up_answer":
            view = json.loads(messages[-1]["content"])
            self.requests.append({"messages": messages, "schema": schema})
            if self.error:
                return super().chat(messages, timeout=timeout, schema=schema, max_tokens=max_tokens)
            return {"content": json.dumps(self.follow_up(view["question"], view)), "tool_calls": [],
                    "finish_reason": "stop"}
        return super().chat(messages, timeout=timeout, tools=tools, schema=schema, max_tokens=max_tokens)


def catalog_file(tmp_path):
    path = tmp_path / "p.json"
    path.write_text(json.dumps(procedure_catalog(ENDPOINTS)))
    return path


def served(tmp_path, evidence, **options):
    """A dashboard with the early warning (fake forecaster), the healthy baseline, explanations and the demo SOPs.
    Without a fake `provider` the local model is off (never a runtime this machine happens to run)."""
    if "provider" not in options:
        options["investigation_config"] = {}
    return application(evidence, tmp_path / "workflow.sqlite", inference_path=tmp_path / "inferences.sqlite",
                       workspace_config=workspace(ENDPOINTS), procedure_catalog=catalog_file(tmp_path),
                       baseline=healthy_bands(), explanations=True,
                       early_warning={"forecaster": FakeForecaster(), "levels": TEST_LEVELS}, **options)


def warnings(url):
    """Sync, then the warning episodes the workspace lists."""
    return post(url, "/api/incidents/sync", {"limit": 2000})["warnings"]


def opened(url, count=1):
    return wait_for(lambda: len(found := warnings(url)) >= count and found, 30)


def detail(url, warning, language=None):
    return get(url, f"/api/warnings/{warning['id']}" + (f"?lang={language}" if language else ""))


def refused(call):
    with pytest.raises(HTTPError) as error:
        call()
    return error.value.code, json.load(error.value)["error"]


# ---- D1: an early warning opens one warning episode per source ----------------------------------------------------

def test_an_early_warning_opens_one_warning_episode_anchored_to_the_warning_inference(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence) as url:
        wait_for(lambda: len(get(url, "/api/live")["machines"]) and next(
            m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER).get("early_warning"), 30)
        [episode] = opened(url)
        # Both methods warned (straight line and the Chronos seam): one episode on the station, not two.
        wait_for(lambda: len(detail(url, episode)["warning"]["inferences"]) == 2, 30)
        shown = detail(url, episode)
        listing = get(url)
        tile = next(m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER)
        report = get(url, shown["references"][0]["url"])["report"]

    assert episode["kind"] == "warning" and episode["source"] == PUSHER and episode["status"] == "open"
    assert episode["title"] == "Early warning · may stop"
    assert [i for i in listing["incidents"] if i["kind"] == "warning"] == []  # listed apart from incidents
    # Anchored to the warning inference (ADR 0001: an inference, never an observation); its evidence reference is
    # the stroke report the warning opened on, kept for provenance like an incident's (ADR 0002).
    view = shown["warning"]
    assert {w["model"]["id"] for w in view["inferences"]} == {"straight-line-trend", "fake-forecaster"}
    assert view["state"] == "holds" and view["state_label"] == "Forecast holds · the machine may stop"
    assert view["opened"]["label"].startswith("Early warning · ")  # the existing labels, as it opened
    assert "not a reported state" in view["opened"]["inference"]
    [reference] = shown["references"]
    assert reference["kind"] == "observation" and report["signal"] == "StrokeTime"
    # The live board tile's warning links to its warning episode.
    assert tile["early_warning"]["episode"] == {"id": episode["id"],
                                                "href": f"/?view=warnings&event={episode['id']}"}


def test_a_cleared_forecast_shows_forecast_cleared_stays_open_and_a_repeat_warning_joins_it(tmp_path):
    """D3: the watcher's close rule clears the forecast; the episode stays open for a person. A repeat warning on the
    same station joins the open episode."""
    evidence = tmp_path / "evidence.sqlite"
    pusher = Cell(evidence)
    for index in range(20):
        pusher.healthy(index)
    for index in range(1, 16):
        pusher.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, InletPressure=5.2, LineSpeed=20.0)
    for index in range(40):  # healthy again: the forecast clears
        pusher.healthy(index)
    pusher.close()
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        cleared = wait_for(lambda: (v := detail(url, episode))["warning"]["state"] == "cleared" and v, 30)
        pusher = Cell(evidence)
        pusher.machine_clock += timedelta(hours=20)
        for index in range(1, 16):  # slowing again: a new warning, same station
            pusher.sample(Running=True, FaultCode=0, StrokeTime=451.0 + 30 * index, InletPressure=5.2,
                          LineSpeed=20.0)
        pusher.close()
        joined = wait_for(lambda: warnings(url) and (v := detail(url, episode))["warning"]["state"] == "holds" and v,
                          30)
        assert len(warnings(url)) == 1

    assert cleared["status"] == "open"  # a person closes it, not the forecast
    assert cleared["warning"]["state_label"] == "Forecast cleared · the episode stays open until a person closes it"
    assert len(joined["warning"]["inferences"]) > len(cleared["warning"]["inferences"])
    assert any(a["action"] == "warning joined" for a in joined["activity"])


# ---- D2: the explanation is written when it opens -----------------------------------------------------------------

def rising(path, start=None):
    """`slowing` without the fault, reported from `start` (receive time; default a minute ago)."""
    pusher = Cell(path, start=start)
    for index in range(20):
        pusher.healthy(index)
    for index in range(1, 16):
        pusher.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, InletPressure=5.2, LineSpeed=20.0)
    pusher.close()


def test_the_warning_episode_explains_itself_with_the_template_at_once_and_model_text_once_checked(
        tmp_path, model_dir):
    evidence = tmp_path / "evidence.sqlite"
    # Reported now, with the likely-causes model on: a warning episode still does not wait for it (none is named).
    rising(evidence, datetime.now(timezone.utc))
    model = Writer()
    with served(tmp_path, evidence, likely_causes={"model": model_dir}, provider=model) as url:
        [episode] = opened(url)
        template_shown = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        run = post(url, f"/api/warnings/{episode['id']}/investigations", {"version": template_shown["version"]})
        worded_shown = wait_for(lambda: (v := detail(url, episode))["explanation"]["writer"] == "model" and v, 30)
        german = detail(url, episode, "de")

    pack = template_shown["evidence_pack"]
    assert run["status"] in ("queued", "running", "completed")
    # The template at once, named by its exact path.
    shown = template_shown["explanation"]
    assert shown["writer"] == "template" and shown["path"] == {"code": "template", "label": "Template"}
    assert shown["title"] == "Warning explanation"
    words = [line["text"] for s in shown["sections"] for line in s["lines"]]
    assert words[0] == "Pusher P1 may stop within 8 h: the early warning forecasts timeouts. It has not stopped " \
                       "and reports no fault."
    assert any(w.startswith("Early warning · ") for w in words)  # the warning, as it opened
    assert "An early warning is a forecast from the stroke times reported so far, not a reported state." in words
    assert score(shown, pack)["passes"]
    # The same pack shape as an incident's, built from data up to the warning's open time.
    assert set(pack) >= {"evidence", "what_happened", "deviations", "likely_causes", "where_to_fix", "procedure",
                         "forecast", "case_matches", "similar_episodes"}
    assert pack["incident"]["kind"] == "warning" and pack["forecast"]["state"] == "warning"
    assert [e["role"] for e in pack["evidence"]][0] == "warning"
    assert not [e for e in pack["evidence"] if e["role"] == "fault"]  # no fault report
    # No likely cause on a warning episode (spec #83): the explanation says why.
    assert pack["likely_causes"] is None and pack["where_to_fix"] == []
    assert NO_LIKELY in words
    # The SOP by tag lookup, safety steps in the SOP's approved wording.
    assert pack["procedure"]["id"].startswith("fiktiv-")
    steps = template_shown["explanation"]["sections"][-1]["steps"]
    assert [s["instruction"] for s in steps] == [s["instruction"] for s in pack["procedure"]["steps"]]
    # The local model's text replaces it once it passes the shared check, named "Model text".
    model_shown = worded_shown["explanation"]
    assert model_shown["path"] == {"code": "model_text", "label": "Model text"}
    assert json.loads(model.requests[0]["messages"][-1]["content"]) == writer.view(pack)
    assert "may stop within the horizon" in model.requests[0]["messages"][0]["content"]
    # German as today: the template in German until the model words it.
    assert german["explanation"]["title"] == "Erklärung zur Frühwarnung"
    assert german["explanation"]["sections"][0]["lines"][0]["text"].startswith("Schieber P1 kann innerhalb von 8 h")
    assert score(german["explanation"], pack, "de")["passes"]


def test_no_likely_cause_is_named_on_a_warning_episode_even_with_the_likely_causes_model_on(tmp_path, model_dir):
    """Spec #83: the likely-causes model is measured at the fault report, not at the warning time, so it never names
    a warning's cause. Without a warning-time model file there is no nearest-match rule either (owner, 2026-11-28),
    so the warning episode names no likely cause anywhere: not in its detail, not in its warning, not in its
    evidence pack or explanation. The API says why."""
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence, likely_causes={"model": model_dir}) as url:
        tile = wait_for(lambda: (m := next(m for m in get(url, "/api/live")["machines"] if m["id"] == PUSHER))
                        .get("early_warning") and m, 30)
        [episode] = opened(url)
        shown = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
    # Owner decisions 2026-11-28 (#85): at warning time only the warning-time model (gate on) or its nearest-match
    # rule names a cause; no model file is loaded here, so neither can, and the tile and the episode say so.
    assert tile["early_warning"]["likely_causes"] is None
    assert tile["early_warning"]["cause"].startswith("No likely cause named at warning time: no warning-time model "
                                                     "file is loaded, so the nearest-match rule is unavailable too")
    names = {"fitting leak", "guide friction", "extended end sensor", "compressor pressure drop"}
    assert shown["likely_causes"] is None
    assert shown["likely_causes_note"] == tile["early_warning"]["cause"]
    for view in (shown["warning"]["opened"], shown["warning"]["current"]):
        assert view["cause"] is None and view["likely_causes"] is None
    text = json.dumps({key: shown[key] for key in ("warning", "evidence_pack", "explanation", "likely_causes")})
    assert not [name for name in names if name in text]
    assert "Likely cause" not in json.dumps(shown["warning"])


def test_a_rejected_model_text_shows_the_template_named_with_the_reason(tmp_path):
    def invented(view):
        answer = worded(view)
        answer["what_happened"][0]["text"] = "The Pusher P1 stroke reached 2345 ms."
        return answer
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence, provider=Writer(invented)) as url:
        [episode] = opened(url)
        ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/investigations", {"version": ready["version"]})
        shown = wait_for(lambda: (v := detail(url, episode))["explanation"]["fallback"] and v, 30)["explanation"]
    assert shown["writer"] == "template" and shown["path"]["code"] == "template_rejected"
    assert shown["path"]["label"].startswith("Template (model text rejected: numbers, units and IDs: ")
    assert "2345" not in json.dumps(shown["sections"])


def test_a_live_warning_episode_is_worded_automatically_like_an_incident(tmp_path):
    """D2: with automatic investigation on, a new live warning episode spends one attempt and its explanation run
    words the pack, as for an incident episode (ADR 0003)."""
    evidence = tmp_path / "evidence.sqlite"
    Cell(evidence).close()  # the collector has started: the evidence file exists
    with served(tmp_path, evidence, provider=Writer()) as url:
        post(url, "/api/watch", {"enabled": True, "automatic": True, "limit": 5})  # attaches before the reports
        pusher = Cell(evidence, start=datetime.now(timezone.utc), step=0.001)
        for index in range(20):
            pusher.healthy(index)
        for index in range(1, 16):
            pusher.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, InletPressure=5.2,
                          LineSpeed=20.0)
        pusher.close()
        episode = wait_for(lambda: get(url)["warnings"] and get(url)["warnings"][0], 30)
        shown = wait_for(lambda: (v := detail(url, episode))["explanation"] and v["explanation"]["writer"] == "model"
                         and v, 60)
        attempts = get(url, "/api/agents")["watch"]["attempts"]
    assert episode["origin"] == "live" and episode["automatic_eligible"] is True
    assert [a["incident_id"] for a in attempts] == [episode["id"]]
    assert shown["explanation"]["path"]["label"] == "Model text"


# ---- Model rule 2: no leakage --------------------------------------------------------------------------------------

def run_layers(tmp_path, evidence, model_dir, until=None):
    """Run each layer over `evidence` in turn, as the server threads do: the healthy baseline, the early warning
    (fake forecaster), the sync that opens episodes (50 reports at a time, stopping once `until(workflow)` holds),
    likely causes, then the evidence packs. Run again on the same directory, each layer reads on from where it
    stopped. Returns the workflow."""
    from embodiq.baseline import Evaluator
    from embodiq.early_warning import Watcher
    from embodiq.explanation import Explainer
    from embodiq.likely_causes import LikelyCauses, Namer
    from embodiq.workflow import Workflow
    inferences = tmp_path / "inferences.sqlite"
    workflow = Workflow(evidence, tmp_path / "workflow.sqlite", workspace(ENDPOINTS), catalog_file(tmp_path),
                        inferences)
    for layer in (Evaluator(evidence, inferences, healthy_bands()),
                  Watcher(evidence, inferences, FakeForecaster(), levels=TEST_LEVELS)):
        while layer.step(limit=500):
            pass
        layer.close()
    while workflow.sync(50)["sync"]["more"] and not (until and until(workflow)):
        pass
    namer = Namer(workflow, evidence, inferences, LikelyCauses(model_dir))
    namer.step()
    namer.close()
    assert Explainer(workflow, evidence, inferences, likely_causes=True, baseline=True).step() >= 1
    return workflow


def warned_pack(tmp_path, evidence, model_dir):
    """`run_layers` until the first warning episode opens (before the sync reads the stop, which would turn it into
    the incident episode, ADR 0008). Returns its detail."""
    workflow = run_layers(tmp_path, evidence, model_dir, until=lambda w: w.view()["warnings"])
    first = min(workflow.view()["warnings"], key=lambda w: instant(w["recorded_at"]))
    return workflow.detail(first["id"])


def test_the_warning_pack_holds_nothing_after_the_warning_opened_and_no_truth(tmp_path, model_dir):
    scenario = load_scenario("air-leak")
    full = tmp_path / "full"
    full.mkdir()
    record(full / "evidence.sqlite", scenario)
    shown = warned_pack(full, full / "evidence.sqlite", model_dir)
    pack = shown["evidence_pack"]
    assert pack["likely_causes"] is None and pack["forecast"]["state"] == "warning"
    [warning] = [e for e in pack["evidence"] if e["role"] == "warning"]
    moment, known = instant(warning["source_timestamp"]), instant(warning["received_at"]) + ARRIVAL
    # The recording runs on after the warning opened (the fault, the repair, the restart). None of it is in the pack.
    with closing(sqlite3.connect(full / "evidence.sqlite")) as db:
        later = [row for row, at in db.execute("SELECT id, received_at FROM observations") if instant(at) > known]
    assert len(later) > 100
    assert all(instant(e["source_timestamp"]) <= moment and instant(e["received_at"]) <= known
               for e in pack["evidence"])
    assert instant(shown["recorded_at"]) <= known  # the episode opened at the warning, not later

    # The same evidence cut off when the warning opened gives the same pack and the same words.
    cut = tmp_path / "cut"
    cut.mkdir()
    with closing(sqlite3.connect(full / "evidence.sqlite")) as source, \
            closing(sqlite3.connect(cut / "evidence.sqlite")) as copy:
        source.backup(copy)
        copy.executemany("DELETE FROM observations WHERE id=?", [(row,) for row in later])
        copy.commit()
    known_then = warned_pack(cut, cut / "evidence.sqlite", model_dir)
    assert as_known(known_then) == as_known(shown)

    # No truth, scenario name or injected fault identity.
    text = json.dumps(pack)
    assert scenario["name"] not in text and not [f["id"] for f in scenario["faults"] if f'"{f["id"]}"' in text]
    assert "injected" not in text.lower() and "scenario" not in text.lower()


# ---- Follow-up questions -------------------------------------------------------------------------------------------

def test_follow_up_questions_work_on_a_warning_episode_with_the_same_rules_and_fallbacks(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence, provider=Writer()) as url:
        [episode] = opened(url)
        ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        asked = post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        off = post(url, f"/api/warnings/{episode['id']}/questions", {"question": "What was the motor temperature?"})
    assert "When could it stop?" in ready["follow_up"]["suggested"]
    assert asked["answer"]["answerer"] == "model" and asked["answer"]["lines"][0]["text"].startswith("Early warning")
    assert off["answer"]["status"] == "not_in_evidence"
    assert [a["question"] for a in asked["follow_up"]["answers"]] == ["When could it stop?"]


def test_a_rejected_follow_up_answer_shows_the_evidence_lines_named_with_the_reason(tmp_path):
    def invented(question, view):
        return {"status": "answered", "steps": [], "lines": [
            {"text": "It will stop in 2345 ms.", "evidence": anchor(view["evidence_pack"])}]}

    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence, provider=Writer(follow_up=invented)) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        shown = post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        view = detail(url, episode)["follow_up"]["answers"][0]
    assert shown["answer"]["answerer"] == "retrieval" and "2345" not in json.dumps(shown["answer"]["lines"])
    assert view["path"]["label"].startswith("Evidence lines (model answer rejected: ")


def test_with_the_model_off_follow_ups_answer_from_the_evidence_lines_named_so(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        shown = post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        view = detail(url, episode)["follow_up"]["answers"][0]
    assert shown["answer"]["answerer"] == "retrieval"
    assert view["path"]["label"] == "Evidence lines (model did not answer: the local model is off)"


# ---- D3: closed by a person, with an outcome ----------------------------------------------------------------------

def close(url, episode, **body):
    current = detail(url, episode)
    return post(url, f"/api/warnings/{episode['id']}/close",
                {"version": current["version"], "actor": "Technician Bo"} | body)


def test_a_person_closes_a_warning_episode_with_an_outcome(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        assert refused(lambda: close(url, episode, outcome="fixed"))[0] == 400  # fixed needs a confirmed cause
        assert refused(lambda: close(url, episode, outcome="other"))[0] == 400  # other needs a note
        assert refused(lambda: close(url, episode, outcome="later"))[0] == 400
        assert refused(lambda: post(url, f"/api/incidents/{episode['id']}/transition", {
            "version": detail(url, episode)["version"], "actor": "Bo", "status": "resolved", "note": "x"}))[0] == 404
        known = detail(url, episode)["known_causes"]
        closed = close(url, episode, outcome="fixed", note="Tightened the fitting before it stopped",
                       confirmed_cause={"causes": [{"known_cause": known[0]["id"]}], "fix": "Tightened fitting P1-F2",
                                        "time_taken_minutes": 15})
        again = refused(lambda: close(url, episode, outcome="false_warning"))
    assert closed["status"] == "resolved" and closed["outcome"] == {
        "code": "fixed", "label": "Fixed", "note": "Tightened the fitting before it stopped", "by": "Technician Bo",
        "at": closed["outcome"]["at"]}
    # The confirmed cause is the same human record an incident takes (case memory reads it).
    assert closed["confirmed_cause"]["causes"][0]["known_cause"] == known[0]["id"]
    assert closed["confirmed_cause"]["fix"] == "Tightened fitting P1-F2"
    assert again[0] == 409


@pytest.mark.parametrize("outcome, note, label", [("false_warning", None, "False warning"),
                                                   ("sensor_issue", "Stroke sensor P1-S3 loose", "Sensor issue"),
                                                   ("change_of_operation", None, "Change of operation"),
                                                   ("other", "Line stopped for a changeover", "Other")])
def test_the_other_four_outcomes_close_without_a_cause(tmp_path, outcome, note, label):
    """Spec #83: the five close outcomes are fixed (with a confirmed cause), false warning, sensor issue, change of
    operation, and other (with a note). Only fixed records a cause; only other requires a note."""
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence) as url:
        [episode] = opened(url)
        closed = close(url, episode, outcome=outcome, **({"note": note} if note else {}))
    assert closed["status"] == "resolved" and closed["confirmed_cause"] is None
    assert (closed["outcome"]["code"], closed["outcome"]["label"], closed["outcome"]["note"]) == (outcome, label,
                                                                                                  note)


def test_a_warning_closed_as_fixed_is_a_case_the_next_warning_episode_matches(tmp_path):
    """Case memory learns from the confirmed cause on a warning episode: the next warning episode on the station with
    the same evidence shows it as a case match (compared at the warning time)."""
    from embodiq.case_memory import FeatureBackend, calibrate
    memory = calibrate(FeatureBackend())
    evidence = tmp_path / "evidence.sqlite"

    def slows(cell, offset):
        for index in range(20):
            cell.healthy(index)
        for index in range(1, 16):
            cell.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index + offset, InletPressure=5.2,
                        LineSpeed=20.0)

    pusher = Cell(evidence)
    slows(pusher, 0)
    pusher.close()
    with served(tmp_path, evidence, case_memory=memory) as url:
        [first] = opened(url)
        wait_for(lambda: detail(url, first)["case_memory"], 30)
        known = detail(url, first)["known_causes"]
        close(url, first, outcome="fixed", confirmed_cause={
            "causes": [{"known_cause": known[0]["id"]}], "fix": "Tightened fitting P1-F2", "time_taken_minutes": 15})
        # Reported after the fix was recorded: case memory counts only what was confirmed before an episode opened.
        pusher = Cell(evidence, start=datetime.now(timezone.utc))
        pusher.machine_clock += timedelta(hours=30)
        pusher.sample(Running=False, FaultCode=0, StrokeTime=460.0)  # a stop: the series starts again
        slows(pusher, 0.5)
        pusher.close()
        second = wait_for(lambda: [w for w in warnings(url) if w["id"] != first["id"]], 30)[0]
        matched = wait_for(lambda: detail(url, second)["case_memory"], 30)
    assert [c["incident_id"] for c in matched["cases"]] == [first["id"]], matched
    assert matched["cases"][0]["fix"] == "Tightened fitting P1-F2"
    assert "not measured on warning episodes" in matched["warning_note"]


# ---- The served Workspace and the Live board -----------------------------------------------------------------------

def test_the_workspace_lists_warnings_with_explanation_follow_ups_and_the_close_action(tmp_path, model_dir):
    playwright()
    evidence = tmp_path / "evidence.sqlite"
    slowing(evidence, faulted=False)
    with served(tmp_path, evidence, provider=Writer(), likely_causes={"model": model_dir},
                live_areas=[{"name": "Packaging", "lines": [{"name": "Line 1", "machines": [PUSHER]}]}]) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        run_check("warnings-check.cjs", url, episode["id"])
