"""The local model words the evidence pack into the incident explanation (#54). Code checks every number, unit,
component, SOP, step and evidence ID against the pack, and the safety steps word for word. Any failure shows the
fixed template instead, labelled as a template fallback with the reason. Tested at the model seam: a fake local
model stands in for Gemma or Qwen."""

import ast
from contextlib import ExitStack
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

from embodiq import writer
from embodiq.explanation import score, template
from embodiq.language import localize
from embodiq.fault_scenarios import load_scenario
from embodiq.likely_causes import train
from embodiq.packaging_demo import workspace
from embodiq.truth import read_run
from conftest import FakeChatModel
from test_agent_runs import completion, provider, wait_run
from test_evidence_browser import playwright, run_check
from test_incident_explanation import ENDPOINTS, explained
from test_incidents import application, get, post
from test_likely_causes import single
from test_offline_demo import offline
from test_packaging_demo import get as get_json, truth_shown, wait_for as wait_log


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("likely-causes")
    train(1200, seed=3, out=out)
    return out


@pytest.fixture(scope="module")
def air_leak(tmp_path_factory, model_dir):
    """The air-leak episode's evidence pack: one likely cause (fitting leak), the tagged SOP with 2 safety steps."""
    _, [detail] = explained(tmp_path_factory.mktemp("air-leak"), load_scenario("air-leak"), model_dir)
    return detail["evidence_pack"]


def worded(view):
    """A correct answer, worded from the prompt's view of the pack the way a good local model would: other words
    than the template's, every fact and citation from the pack."""
    fault = [e["id"] for e in view["evidence"] if e["role"] == "fault"]
    what = []
    for fact in view["what_happened"]:
        if fact["kind"] == "fault":
            what.append({"text": f"The {fact['machine']} reported fault code {fact['value_text']}.",
                         "evidence": fact["evidence"]})
        elif fact["from"]:
            what.append({"text": f"On the {fact['machine']}, {fact['signal']} moved from {fact['from']['text']} "
                                 f"to {fact['to']['text']}.", "evidence": fact["evidence"]})
    for d in view["deviations"]:
        what.append({"text": f"{d['signal']} on the {d['machine']} was {d['value_text']}, {d['direction']} its "
                             f"healthy band of {d['band_text']}.", "evidence": d["evidence"]})
    likely = view["likely_causes"]
    measured = likely["measured"]["text"] if likely["measured"] else "not measured"
    causes = [{"text": f"Confidence level {likely['configured_text']}; {measured}.", "evidence": fault}]
    causes += [{"text": f"Likely cause: {c['name']}. This is an inference, not a confirmed cause.",
                "evidence": fault} for c in likely["causes"]]
    where = [{"text": f"Check {w['name']} on the {w['machine']}: {w['location']}.", "evidence": fault}
             for w in view["where_to_fix"]] or [{"text": f"No component is named. Start at the {view['machine']}.",
                                                 "evidence": fault}]
    procedure = view["procedure"]
    return {"what_happened": what, "likely_causes": causes, "where_to_fix": where,
            "checklist": [{"text": f"Follow approved SOP {procedure['id']} version {procedure['version']}.",
                           "evidence": fault}],
            "steps": [{"id": s["id"], "instruction": s["instruction"]} for s in procedure["steps"]]}


def worded_de(view):
    """A correct German answer (#55), worded from the prompt's German view of the pack the way a good local model
    would: other words than the template's, every fact and citation from the pack, SOP steps (German) word for
    word."""
    fault = [e["id"] for e in view["evidence"] if e["role"] == "fault"]
    what = []
    for fact in view["what_happened"]:
        if fact["kind"] == "fault":
            what.append({"text": f"Der {fact['machine']} meldete den Fehlercode {fact['value_text']}.",
                         "evidence": fact["evidence"]})
        elif fact["from"]:
            what.append({"text": f"Am {fact['machine']} stieg {fact['signal']} von {fact['from']['text']} auf "
                                 f"{fact['to']['text']}.", "evidence": fact["evidence"]})
    for d in view["deviations"]:
        what.append({"text": f"{d['signal']} am {d['machine']} lag bei {d['value_text']}, außerhalb des "
                             f"Normalbereichs von {d['band_text']}.", "evidence": d["evidence"]})
    likely = view["likely_causes"]
    measured = likely["measured"]["text"] if likely["measured"] else "nicht gemessen"
    causes = [{"text": f"Konfidenzniveau {likely['configured_text']}; {measured}.", "evidence": fault}]
    causes += [{"text": f"Wahrscheinliche Ursache: {c['name']}. Das ist eine Schlussfolgerung, keine bestätigte "
                        "Ursache.", "evidence": fault} for c in likely["causes"]]
    where = [{"text": f"Prüfen Sie {w['name']} am {w['machine']}: {w['location']}.", "evidence": fault}
             for w in view["where_to_fix"]] or [{"text": f"Kein Bauteil genannt. Beginnen Sie am {view['machine']}.",
                                                 "evidence": fault}]
    procedure = view["procedure"]
    return {"what_happened": what, "likely_causes": causes, "where_to_fix": where,
            "checklist": [{"text": f"Folgen Sie der freigegebenen SOP {procedure['id']} Version "
                                   f"{procedure['version']}.", "evidence": fault}],
            "steps": [{"id": s["id"], "instruction": s["instruction"]} for s in procedure["steps"]]}


def in_german(messages):
    return "German sentences" in messages[0]["content"]


class Fake(FakeChatModel):
    """The shared fake local model (`conftest.FakeChatModel`) wording the evidence pack, `worded` by default."""

    def __init__(self, answer=worded, error=None):
        super().__init__(answer, error)


def text(explanation):
    return " ".join(line["text"] for s in explanation["sections"] for line in s["lines"])


def test_a_correct_model_answer_is_shown_labelled_as_model_written(air_leak):
    model = Fake()
    record = writer.write(air_leak, model, timeout=5)
    shown = record["explanation"]
    assert record["writer"] == shown["writer"] == "model" and shown["fallback"] is None
    assert shown["model"] == {"served_name": "fake-writer", "title": "Fake local model (tests)"}
    assert "Worded by the local model Fake local model (tests)" in shown["notice"]
    # The model's own words, in the template's four sections, every line citing pack evidence.
    assert "Check fitting P1-F2 on the Pusher P1: behind guard door 2." in text(shown)
    assert [s["id"] for s in shown["sections"]] == [s["id"] for s in template(air_leak)["sections"]]
    assert [s["heading"] for s in shown["sections"]] == [s["heading"] for s in template(air_leak)["sections"]]
    assert record["check"] == {"passes": True, "failures": []}
    # Steps come with the SOP's sections and safety marks; safety steps exactly as approved.
    [checklist] = [s for s in shown["sections"] if s["id"] == "checklist"]
    assert [(s["id"], s["instruction"], s["safety"]) for s in checklist["steps"]] == [
        (s["id"], s["instruction"], s["safety"]) for s in air_leak["procedure"]["steps"]]
    # One schema-constrained request, no tools, thinking settings left to the client.
    [request] = model.requests
    assert request["tools"] is None and request["schema"]["name"] == "incident_explanation"
    # #53's score: the model answer is scored like the template.
    assert record["score"]["passes"], record["score"]


def test_likely_causes_are_always_marked_as_an_inference(air_leak):
    def terse(result, view):
        result["likely_causes"] = [{"text": f"{view['likely_causes']['configured_text']}", "evidence": [1]},
                                   {"text": view["likely_causes"]["measured"]["text"], "evidence": [1]},
                                   {"text": "Pusher P1 · fitting leak", "evidence": [1]}]
    shown = writer.write(air_leak, Fake(tampered(terse)), timeout=5)["explanation"]
    [likely] = [s for s in shown["sections"] if s["id"] == "likely-causes"]
    assert shown["writer"] == "model"
    assert [line["text"] for line in likely["lines"]][-1] == "An inference from the evidence, not a confirmed cause."


def tampered(change):
    def answer(view):
        result = worded(view)
        change(result, view)
        return result
    return answer


def invented_number(result, view):
    result["what_happened"][1]["text"] += " It peaked at 2345 ms."


def number_around_a_literal(result, view):
    result["what_happened"][1]["text"] += " Later it read 11.15 ms."  # holds the SOP version 1.1 inside it


def wrong_component(result, view):
    result["where_to_fix"][0]["text"] = "Check guide P1-G1 on the Pusher P1: behind guard door 2."


def unknown_evidence(result, view):
    result["likely_causes"][1]["evidence"] = [987654]


def reworded_safety(result, view):
    safety = next(i for i, s in enumerate(view["procedure"]["steps"]) if s["safety"])
    result["steps"][safety]["instruction"] = "Switch the cell off first."


def wrong_unit(result, view):
    result["what_happened"][1]["text"] = result["what_happened"][1]["text"].replace(" ms", " bar")


def unknown_sop(result, view):
    result["checklist"][0]["text"] = "Follow approved SOP fiktiv-x-neu version 1.1."


def other_cause(result, view):
    result["likely_causes"].append({"text": "Guide friction is also possible.", "evidence": result[
        "likely_causes"][0]["evidence"]})


def causal(result, view):
    result["what_happened"][0]["text"] += " The leak caused the stop."


def confidence_unlabelled(result, view):
    result["likely_causes"][0]["text"] = "Likely causes at 90% confidence."


def dropped_step(result, view):
    result["steps"].pop()


@pytest.mark.parametrize("change, failed, detail", [
    (invented_number, "numbers_units_ids", "2345"),
    (number_around_a_literal, "numbers_units_ids", "11.15"),
    (wrong_component, "components", "P1-G1"),
    (unknown_evidence, "evidence_ids", "987654"),
    (reworded_safety, "safety_steps", "sicher-stillsetzen"),
    (wrong_unit, "numbers_units_ids", "431.4 bar"),
    (unknown_sop, "numbers_units_ids", "fiktiv-x-neu"),
    (other_cause, "known_causes", "guide friction"),
    (causal, "no_causal_wording", "caused"),
    (confidence_unlabelled, "confidence_labelled", "configured: 90%"),
    (dropped_step, "steps", None),
])
def test_an_answer_that_fails_the_check_is_rejected_and_the_template_is_shown_labelled(air_leak, change, failed,
                                                                                       detail):
    record = writer.write(air_leak, Fake(tampered(change)), timeout=5)
    shown = record["explanation"]
    assert record["writer"] == shown["writer"] == "template"
    # The template's own words, exactly, with the fallback and its reason on it.
    assert {k: v for k, v in shown.items() if k not in ("fallback", "notice", "model")} == {
        k: v for k, v in template(air_leak).items() if k not in ("fallback", "notice")}
    assert failed in shown["fallback"]["failed"], shown["fallback"]
    assert shown["fallback"]["reason"].startswith("The local model's text was rejected by the check")
    if detail:
        assert detail in shown["fallback"]["reason"], shown["fallback"]["reason"]
    assert "not shown" in shown["notice"] and shown["model"]["served_name"] == "fake-writer"
    # The rejected text is kept for scoring only, never shown.
    assert record["model_explanation"]["writer"] == "model" and record["check"]["passes"] is False


@pytest.mark.parametrize("answer, reason", [
    (lambda view: "not json {", "malformed"),
    (lambda view: {"what_happened": []}, "schema"),
])
def test_malformed_model_output_falls_back_to_the_template(air_leak, answer, reason):
    record = writer.write(air_leak, Fake(answer), timeout=5)
    assert record["writer"] == "template" and record["model_explanation"] is None
    assert record["explanation"]["fallback"]["failed"] == [reason]


def test_a_failed_model_run_falls_back_to_the_template_and_says_why(air_leak):
    record = writer.write(air_leak, Fake(error="Local model request timed out"), timeout=5)
    shown = record["explanation"]
    assert record["writer"] == "template" and record["error"] == "Local model request timed out"
    assert shown["fallback"] == {"reason": "The local model did not answer: Local model request timed out",
                                 "failed": ["model_run"], "kind": "no_answer",
        "detail": "Local model request timed out"}


def test_the_template_passes_the_check_on_every_kind_of_pack(tmp_path, model_dir, air_leak):
    """The fallback must itself pass: known cause, no likely causes, a shared air-line cause, unfamiliar."""
    packs = [air_leak, explained(tmp_path / "none", load_scenario("air-leak"))[1][0]["evidence_pack"]]
    packs += [d["evidence_pack"] for d in explained(tmp_path / "shared", single(
        "D", "air-line", onset_hours=10, ramp_hours=0.1, severity=1.5), model_dir)[1]]
    packs += [explained(tmp_path / "e", single("E", "sealer", onset_hours=10, ramp_hours=2), model_dir)[1][0][
        "evidence_pack"]]
    for pack in packs:
        for language in ("en", "de"):  # the German template too, under the German check (#55)
            shown = template(pack, language)
            assert writer.check(shown, pack, language) == {"passes": True, "failures": []}, (pack["id"], language)
            assert score(shown, pack, language)["passes"], (pack["id"], language)
        assert localize(pack, "de")["untranslated"] == [], pack["id"]


# ---- The prompt holds only the evidence pack -----------------------------------------------------------------------

def leaves(value, path=()):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from leaves(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from leaves(child, (*path, index))
    else:
        yield path, value


def at(value, path):
    for key in path:
        value = value[key]
    return value


def test_the_prompt_holds_only_the_evidence_pack_and_no_injected_fault(air_leak):
    model = Fake()
    writer.write(air_leak, model, timeout=5)
    [request] = model.requests
    system, user = request["messages"]
    # The instructions are fixed text, the same for every pack; the only data is the user message.
    assert system == {"role": "system", "content": writer.instructions(air_leak)}
    view = json.loads(user["content"])
    # Every value in the prompt is the pack's own value at the same place: nothing else reaches the model.
    for path, value in leaves(view):
        assert at(air_leak, path) == value, path
    # Case memory's slots (#58) reach the model only as the texts they are shown as.
    cased = json.loads(json.dumps(air_leak)) | {
        "case_matches": [{"incident_id": "x-1", "case": 3, "causes": ["Pusher P1 · fitting leak"], "fix": "Replaced",
                          "time_taken_minutes": 25, "text": "Close to case #3 on this station (...).",
                          "recurrence_text": None}],
        "similar_episodes": [{"incident_id": "x-2", "text": "Similar to an earlier episode resolved with no cause."}]}
    shown = writer.view(cased)
    assert shown["case_matches"] == [{"text": "Close to case #3 on this station (...)."}]
    assert shown["similar_episodes"] == [{"text": "Similar to an earlier episode resolved with no cause."}]
    for path, value in leaves(shown):
        assert at(cased, path) == value, path
    # No injected fault, scenario name or truth: not in the pack, so not in the prompt.
    scenario = load_scenario("air-leak")
    prompt = json.dumps(request["messages"])
    assert scenario["name"] not in prompt and scenario["title"] not in prompt
    assert not [f["id"] for f in scenario["faults"] if f'"{f["id"]}"' in prompt]
    assert not {"onset", "severity", "truth", "injected"} & {key for path, _ in leaves(view) for key in path
                                                              if isinstance(key, str)}
    # The writer reads neither the truth store, the fault scenarios nor the scorecard.
    imported = {node.module for node in ast.walk(ast.parse(Path(writer.__file__).read_text()))
                if isinstance(node, ast.ImportFrom)}
    assert not imported & {"truth", "fault_scenarios", "scorecard"}, imported
    # The schema constrains citations and steps to this pack.
    schema = request["schema"]["schema"]
    line = schema["properties"]["what_happened"]["items"]
    assert set(line["properties"]["evidence"]["items"]["enum"]) == {e["id"] for e in air_leak["evidence"]}
    steps = schema["properties"]["steps"]["items"]["anyOf"]
    assert sorted(i for branch in steps for i in branch["properties"]["id"]["enum"]) == sorted(
        s["id"] for s in air_leak["procedure"]["steps"])


def test_scored_against_the_template_on_the_same_pack(air_leak):
    """`compare` scores the model's answer and the template with #53's `score` on the same packs."""
    rows = writer.compare([air_leak], Fake(tampered(invented_number)), timeout=5)
    [row] = rows["rows"]
    assert row["pack_id"] == air_leak["id"] and row["writer"] == "template"
    assert row["template_score"] == "10/10" and row["model_score"] == "9/10"
    assert rows["summary"] == {"packs": 1, "episodes": {"incident": 1}, "model_written": 0, "fallbacks": 1,
                               "model_failed": 0,
                               "template_scored_higher": 1, "model_scored_higher": 0, "tied": 0,
                               "fallback_reasons": {"numbers_units_ids": 1}}


# ---- Through the investigation flow, at the HTTP boundary ----------------------------------------------------------

def http_answer(answer=worded, german=worded_de):
    """A fake local model runtime's reply: the warm-up gets OK, an explanation request gets `answer(view)`, or
    `german(view)` when it asks for German (#55)."""
    def respond(body, number):
        if body["max_tokens"] == 1:
            return 200, completion({"content": "OK"})
        assert "tools" not in body and body["response_format"]["json_schema"]["name"] == "incident_explanation"
        result = (german if in_german(body["messages"]) else answer)(json.loads(body["messages"][-1]["content"]))
        return 200, completion({"content": result if isinstance(result, str) else json.dumps(result)})
    return respond


def served(tmp_path, model_dir, respond):
    """A dashboard over a recorded air-leak episode (its evidence pack built, with likely causes), explanations on,
    and the investigator on a fake local model runtime."""
    workflow, [fault] = explained(tmp_path, load_scenario("air-leak"), model_dir)
    stack = ExitStack()
    config, requests = stack.enter_context(provider(respond))
    url = stack.enter_context(application(
        workflow.evidence_path, workflow.path, workspace_config=workspace(ENDPOINTS),
        procedure_catalog=tmp_path / "p.json", inference_path=tmp_path / "inferences.sqlite", explanations=True,
        investigation_config=config))
    return stack, url, fault, requests


def explain(url, fault):
    run = post(url, f"/api/incidents/{fault['id']}/investigations", {"version": fault["version"]})
    return wait_run(url, run["id"]), get(url, f"/api/incidents/{fault['id']}")


def test_the_server_takes_any_local_model_behind_the_writer_seam_like_the_other_models(tmp_path, model_dir):
    """Modular (owner rule 4): `make_server(provider=...)` takes a chat model object at the writer seam, as it takes
    a TSPulse, Chronos or likely-causes object; no runtime, no HTTP."""
    workflow, [fault] = explained(tmp_path, load_scenario("air-leak"), model_dir)
    model = Fake()
    with application(workflow.evidence_path, workflow.path, workspace_config=workspace(ENDPOINTS),
                     procedure_catalog=tmp_path / "p.json", inference_path=tmp_path / "inferences.sqlite",
                     explanations=True, provider=model) as url:
        assert get(url, "/api/agents")["availability"] == "configured"
        run, detail = explain(url, fault)
    assert run["status"] == "completed" and detail["explanation"]["writer"] == "model"
    assert detail["explanation"]["model"] == {"served_name": "fake-writer", "title": "Fake local model (tests)"}
    [request] = model.requests
    assert json.loads(request["messages"][-1]["content"]) == writer.view(detail["evidence_pack"])


def test_an_investigation_run_on_a_fault_episode_writes_its_incident_explanation(tmp_path, model_dir):
    stack, url, fault, requests = served(tmp_path, model_dir, http_answer())
    with stack:
        before = get(url, f"/api/incidents/{fault['id']}")
        run, detail = explain(url, fault)
        not_yet = get(url, f"/api/incidents/{fault['id']}?lang=de")
        # German on request (#59): its own run, one request.
        wait_run(url, post(url, f"/api/incidents/{fault['id']}/investigations",
                           {"version": fault["version"], "language": "de"})["id"])
        german = get(url, f"/api/incidents/{fault['id']}?lang=de")
        pack = detail["evidence_pack"]
    # Until the model has written, the template is shown, labelled as the template with no fallback.
    assert before["explanation"] is None or (before["explanation"]["writer"] == "template"
                                             and before["explanation"]["fallback"] is None)
    assert run["status"] == "completed" and run["tool_calls"] == 0 and run["rounds"] == 1
    # The run words the site's default language (English) only (#59); German, asked for, in its own run (#55).
    result = {"writer": "model", "fallback": None, "path": {"code": "model_text", "label": "Model text"},
              "model_score": "10/10", "template_score": "10/10"}
    assert {k: v for k, v in run["result"].items() if k not in ("seconds", "languages")} == {
        "kind": "explanation", "pack_id": pack["id"], **result}
    assert {language: {k: v for k, v in r.items() if k != "seconds"}
            for language, r in run["result"]["languages"].items()} == {"en": result}
    assert (not_yet["explanation"]["writer"], not_yet["explanation"]["fallback"]) == ("template", None)
    shown = detail["explanation"]
    assert shown["writer"] == "model" and shown["pack_id"] == pack["id"] and shown["fallback"] is None
    assert "Check fitting P1-F2 on the Pusher P1: behind guard door 2." in text(shown)
    assert "Prüfen Sie Verschraubung P1-F2 am Schieber P1: hinter Schutztür 2." in text(german["explanation"])
    assert german["language"] == "de" and german["explanation"]["writer"] == "model"
    # One request per language, thinking off, no tools: each prompt holds the pack's view and nothing else.
    english, deutsch = [r for r in requests if r["max_tokens"] != 1]
    assert english["reasoning_effort"] == "none" and english["chat_template_kwargs"] == {"enable_thinking": False}
    assert json.loads(english["messages"][-1]["content"]) == writer.view(pack)
    assert json.loads(deutsch["messages"][-1]["content"]) == writer.view(pack, "de")


def test_a_rejected_answer_shows_the_template_labelled_with_the_reason(tmp_path, model_dir):
    stack, url, fault, _ = served(tmp_path, model_dir, http_answer(tampered(invented_number)))
    with stack:
        run, detail = explain(url, fault)
    shown = detail["explanation"]
    assert run["status"] == "completed" and run["result"]["writer"] == "template"
    assert run["result"]["fallback"]["failed"] == ["numbers_units_ids"]
    assert shown["writer"] == "template" and "2345" in shown["fallback"]["reason"]
    assert "2345" not in text(shown)


def test_a_model_runtime_failure_shows_the_template_and_fails_the_run_visibly(tmp_path, model_dir):
    stack, url, fault, _ = served(tmp_path, model_dir, lambda body, n: (500, {"error": "boom"}))
    with stack:
        run, detail = explain(url, fault)
    assert run["status"] == "failed" and run["error"] == "Local model HTTP request failed"
    assert detail["explanation"]["writer"] == "template"
    assert detail["explanation"]["fallback"] == {
        "reason": "The local model did not answer: Local model HTTP request failed", "failed": ["model_run"], "kind": "no_answer",
        "detail": "Local model HTTP request failed"}


def test_the_incident_shows_which_path_wrote_its_explanation(tmp_path, model_dir):
    for path, answer in (("model", worded), ("fallback", tampered(invented_number))):
        stack, url, fault, _ = served(tmp_path / path, model_dir, http_answer(answer))
        with stack:
            explain(url, fault)
            playwright()
            run_check("writer-check.cjs", url, fault["id"], path)


# ---- The whole demo run: the automatic investigation flow, outbound network blocked --------------------------------

@pytest.mark.slow
def test_the_packaging_demo_words_each_episode_through_the_automatic_flow_offline(tmp_path, model_dir):
    """Full story, 6 fault episodes, German as the site's default language (#55), the investigator on a fake local
    model that invents a number in every second answer in each language: half are shown as model-written, half fall
    back to the template, in both languages, and the scorecard counts both."""
    asked, warned = [], []

    def respond(body, number):
        if body["max_tokens"] == 1:
            return 200, completion({"content": "OK"})
        if (body.get("response_format") or {}).get("json_schema", {}).get("name") != "incident_explanation":
            return 500, {"error": "only explanations in this test"}
        view = json.loads(body["messages"][-1]["content"])
        if body["messages"][0]["content"].startswith("You word the explanation of an early warning"):
            warned.append(body)  # a warning episode's pack (#75), worded automatically like an incident's
            from test_warning_episodes import worded as worded_warning
            return 200, completion({"content": json.dumps(worded_warning(view))})
        asked.append(body)
        german = in_german(body["messages"])
        answer = (worded_de if german else worded)(view)
        if sum(in_german(b["messages"]) == german for b in asked) % 2 == 0:
            answer["what_happened"][1]["text"] += " It peaked at 2345 ms."
        return 200, completion({"content": json.dumps(answer)})
    with provider(respond) as (config, _):
        environment, blocked = offline(tmp_path, config)
        output = tmp_path / "demo.log"
        with output.open("w") as out:
            process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator",
                                        "legacy", "--run-seconds", "30", "--duration", "8", "--likely-causes-model", str(model_dir),
                                        "--live-investigation", "--language", "de"], env=environment, stdout=out,
                                       stderr=subprocess.PIPE, text=True)
            try:
                wait_log(output, process, "Run ended", 400)
                url = re.search(r"Live board: (http://127\.0\.0\.1:\d+)", output.read_text())[1]
                incidents = get_json(url, "/api/incidents")["incidents"]
                details = [get_json(url, f"/api/incidents/{i['id']}") for i in incidents if i["kind"] == "fault"]
                english = [get_json(url, f"/api/incidents/{i['id']}?lang=en") for i in incidents
                           if i["kind"] == "fault"]
                card = get_json(url, "/api/scorecard?lang=en")
                wait_log(output, process, "Demo stopped", 60)
                _, errors = process.communicate(timeout=30)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    log = output.read_text()
    assert process.returncode == 0, errors
    assert "Traceback" not in errors, errors
    assert blocked.read_text() == "", "no outbound connection at runtime"
    assert "Loading local model gemma-4-e4b-it-q4_0" in log

    # Each fault episode was claimed once by the automatic flow and worded from its own evidence pack, in German
    # (the site's default) only: one request per episode (#59); English is worded on request.
    assert len(details) == 6 and len(asked) == 6
    for body in warned:  # warning episodes' packs hold no fault report: the prompt says the machine may stop
        assert "may stop within the horizon" in body["messages"][0]["content"]
    assert all(in_german(b["messages"]) for b in asked)
    assert sorted(json.loads(b["messages"][-1]["content"])["machine"] for b in asked) == sorted(
        localize(d["evidence_pack"], "de")["machine"] for d in details)
    # The site default applies first: the detail without a language is German.
    assert {d["language"] for d in details} == {"de"} and {d["language"] for d in english} == {"en"}
    writers = sorted((d["explanation"]["writer"], bool(d["explanation"]["fallback"])) for d in details)
    assert writers == [("model", False)] * 3 + [("template", True)] * 3
    assert all("nicht im Evidenzpaket: 2345" in d["explanation"]["fallback"]["reason"]
               for d in details if d["explanation"]["fallback"])
    assert [(d["explanation"]["writer"], d["explanation"]["fallback"]) for d in english] == [("template", None)] * 6
    assert log.count("Deutsch): Modelltext, written by the local model") == 3
    assert log.count("Deutsch): Vorlage (Modelltext abgelehnt: ") == 3
    assert "template fallback" not in log.lower()  # each path by its exact name (owner decision J8)
    assert log.count(", Deutsch): ") == 6 and log.count(", English): Template; the local model words this "
                                                         "language on request.") == 6
    assert log.count("s waiting for a model slot).") == 6
    assert "Explanation runs: 6 of 6 completed within the 180 s run deadline" in log

    # The injected faults never reached the model: no scenario name, fault id or truth field in any prompt.
    played = read_run(Path(re.search(r"Owned demo data/config: (\S+)", log)[1]) / "truth.sqlite")["scenario"]
    for body in asked + warned:
        assert not truth_shown(json.dumps(body["messages"], ensure_ascii=False), played)

    # The scorecard: which path ran for each episode, and the model scored against the template on the same packs.
    [section] = [s for s in card["sections"] if s["id"] == "writer"]
    measures = {m["label"]: m["value"] for m in section["measures"]}
    assert measures["Local model"] == "Gemma 4 E4B instruction-tuned, 4-bit QAT"
    assert (measures["Incident explanations · episodes × languages"], measures["Shown: Model text"],
            measures["Shown: Template (model text rejected: <reason>)"],
            measures["Shown: Template (model did not answer: <reason>)"],
            measures["Shown: Template (model not asked: <reason>)"],
            measures["Shown: Template (no run in this language)"]) == (12, 3, 3, 0, 0, 6)
    assert sorted({r["path"].split(" (")[0] for r in section["rows"]}) == ["Modelltext", "Template", "Vorlage"]
    assert measures["Explanations where the template scored higher"] == 3
    assert sorted((r["fault"], r["language"]) for r in section["rows"]) == sorted(
        (fault, language) for fault in ["A1", "B1", "E1", "C1", "D1", "E2"] for language in ("en", "de"))
