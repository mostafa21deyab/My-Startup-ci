"""Follow-up questions on an incident (#56). The local model answers one question from the incident episode's
evidence pack alone, with citations. Code checks the answer like the incident explanation (#54): every number,
unit, ID, component, cause and citation against the pack. An answer that fails is not shown; the retrieval
baseline (the pack's own lines that match the question) is shown instead, labelled as a fallback. With no support
the answer is "not in the evidence". Tested at the model seam: a fake local model stands in for Gemma or Qwen."""

import ast
import json
from pathlib import Path
import re

from urllib.error import HTTPError

import pytest

from embodiq import follow_up
from embodiq.fault_scenarios import load_scenario
from embodiq.local_model import LocalModelError
from test_agent_runs import completion
from test_evidence_browser import playwright, run_check
from test_incident_explanation import explained
from test_incidents import get, post
from test_model_explanation import air_leak, model_dir, served  # noqa: F401  (module fixtures)


def fault_ids(view):
    return [e["id"] for e in view["evidence_pack"]["evidence"] if e["role"] == "fault"]


def grounded(question, view):
    """A correct answer the way a good local model would word it from the prompt: facts and citations from the pack."""
    pack, q = view["evidence_pack"], question.lower()
    fault = fault_ids(view)
    if "fault code" in q:
        [fact] = [f for f in pack["what_happened"] if f["kind"] == "fault"]
        return {"status": "answered", "lines": [{"text": f"{fact['machine']} reported fault code {fact['value_text']}.",
                                                 "evidence": fact["evidence"]}], "steps": []}
    if "safety" in q:
        return {"status": "answered", "steps": [s["id"] for s in pack["procedure"]["steps"] if s["safety"]],
                "lines": [{"text": f"SOP {pack['procedure']['id']} has these safety steps.", "evidence": fault}]}
    if q.startswith("why not"):
        likely = pack["likely_causes"]
        names = " and ".join(c["name"] for c in likely["causes"])
        return {"status": "answered", "steps": [], "lines": [
            {"text": f"At the {likely['configured_text']} confidence level the likely causes list only {names}.",
             "evidence": fault},
            {"text": f"{question.removeprefix('Why not ').rstrip('?').capitalize()} is not among them.",
             "evidence": fault}]}
    return {"status": "not_in_evidence", "lines": [], "steps": []}


class Fake:
    """A fake local model at the seam (the same `chat` a LocalModel offers): it answers each request with
    `answer(question, view)`, the view being the prompt's JSON (question and evidence pack)."""
    served_name, title = "fake-writer", "Fake local model (tests)"

    def __init__(self, answer=grounded, error=None):
        self.answer, self.error, self.requests = answer, error, []

    def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
        self.requests.append({"messages": messages, "tools": tools, "schema": schema, "max_tokens": max_tokens})
        if self.error:
            raise LocalModelError(self.error)
        view = json.loads(messages[-1]["content"])
        result = self.answer(view["question"], view)
        return {"content": result if isinstance(result, str) else json.dumps(result), "tool_calls": [],
                "finish_reason": "stop"}


def said(shown):
    return " ".join(line["text"] for line in shown["lines"])


def test_a_grounded_model_answer_is_shown_with_its_citations(air_leak):
    model = Fake()
    record = follow_up.answer(air_leak, "What fault code was reported?", model, timeout=5)
    shown = record["shown"]
    assert shown["answerer"] == "model" and shown["status"] == "answered" and shown["fallback"] is None
    assert shown["lines"] == [{"text": "Pusher P1 reported fault code 104.", "evidence": [1]}]
    assert shown["question"] == "What fault code was reported?" and shown["pack_id"] == air_leak["id"]
    assert "Fake local model (tests)" in shown["notice"]
    assert record["check"] == {"passes": True, "failures": []}
    # One schema-constrained request, no tools: nothing to call but the pack in the prompt.
    [request] = model.requests
    assert request["tools"] is None and request["schema"]["name"] == "follow_up_answer"


def test_safety_steps_are_shown_word_for_word_from_the_sop(air_leak):
    shown = follow_up.answer(air_leak, "What are the safety steps?", Fake(), timeout=5)["shown"]
    assert shown["answerer"] == "model"
    # The model only names step ids; code shows the approved text, section and safety mark.
    assert [(s["id"], s["instruction"], s["safety"]) for s in shown["steps"]] == [
        (s["id"], s["instruction"], True) for s in air_leak["procedure"]["steps"] if s["safety"]]


def test_why_not_another_cause_may_name_the_cause_the_question_names(air_leak):
    shown = follow_up.answer(air_leak, "Why not guide friction?", Fake(), timeout=5)["shown"]
    assert shown["answerer"] == "model", shown["fallback"]
    assert "Guide friction is not among them." in said(shown)
    assert "configured: 90%" in said(shown)


def test_a_question_the_pack_cannot_answer_returns_not_in_the_evidence(air_leak):
    shown = follow_up.answer(air_leak, "What was the motor temperature?", Fake(), timeout=5)["shown"]
    assert shown["answerer"] == "model" and shown["status"] == "not_in_evidence"
    assert shown["lines"] == [] and shown["steps"] == []
    assert shown["refusal"] == follow_up.NOT_IN_EVIDENCE
    assert follow_up.NOT_IN_EVIDENCE.startswith("Not in the evidence")


def answering(lines, steps=()):
    return lambda question, view: {"status": "answered", "lines": lines, "steps": list(steps)}


@pytest.mark.parametrize("lines, failed, detail", [
    ([{"text": "Pusher P1 reported fault code 105.", "evidence": [1]}], "numbers_units_ids", "105"),
    ([{"text": "StrokeTime reached 1036.9 bar.", "evidence": [3]}], "numbers_units_ids", "1036.9 bar"),
    ([{"text": "The pusher reported fault code 104.", "evidence": [42]}], "evidence_ids", "42"),
    ([{"text": "The pusher reported fault code 104.", "evidence": []}], "evidence_ids", "cite no evidence"),
    ([{"text": "Check guide P1-G1 behind guard door 1.", "evidence": [1]}], "numbers_units_ids", "P1-G1"),
    ([{"text": "Valve sticking is also likely.", "evidence": [1]}], "known_causes", "valve sticking"),
    ([{"text": "The likely causes are right 90% of the time.", "evidence": [1]}], "confidence_labelled", "90%"),
    ([{"text": "The fault was caused by the fitting.", "evidence": [1]}], "no_causal_wording", "caused"),
])
def test_an_answer_that_fails_the_check_is_rejected_and_never_shown(air_leak, lines, failed, detail):
    record = follow_up.answer(air_leak, "What happened?", Fake(answering(lines)), timeout=5)
    shown = record["shown"]
    assert shown["answerer"] == "retrieval" and failed in shown["fallback"]["failed"], shown["fallback"]
    assert detail in shown["fallback"]["reason"]
    assert "rejected by the check" in shown["notice"]
    # The rejected text is kept to score it, never shown.
    assert record["model_answer"]["lines"] == lines and record["check"]["passes"] is False
    assert lines[0]["text"] not in said(shown)


def test_a_number_only_the_question_holds_is_rejected(air_leak):
    """A false premise in the question does not become a fact: 900 ms is not in the pack."""
    lines = [{"text": "Yes, StrokeTime reached 900 ms.", "evidence": [3]}]
    shown = follow_up.answer(air_leak, "Why did StrokeTime reach 900 ms?", Fake(answering(lines)), timeout=5)["shown"]
    assert shown["answerer"] == "retrieval" and "900" in shown["fallback"]["reason"]


def test_bracketed_citations_in_the_text_become_citations(air_leak):
    """Gemma writes "[14]" in its lines. A bracket of pack evidence IDs is a citation, not a stated number: code
    moves it to the line's citations. A bracket with an ID outside the pack stays in the text and is rejected."""
    cited = [{"text": "Pusher P1 reported fault code 104 [1, 3].", "evidence": [1]}]
    shown = follow_up.answer(air_leak, "What fault code?", Fake(answering(cited)), timeout=5)["shown"]
    assert shown["answerer"] == "model"
    assert shown["lines"] == [{"text": "Pusher P1 reported fault code 104.", "evidence": [1, 3]}]
    outside = [{"text": "Pusher P1 reported fault code 104 [42].", "evidence": [1]}]
    shown = follow_up.answer(air_leak, "What fault code?", Fake(answering(outside)), timeout=5)["shown"]
    assert shown["answerer"] == "retrieval" and "42" in shown["fallback"]["reason"]


@pytest.mark.parametrize("reply, reason", [
    ("not json", "not JSON"),
    ({"status": "answered", "lines": [], "steps": []}, "at least one cited line"),
    ({"status": "maybe", "lines": [], "steps": []}, "status"),
])
def test_malformed_answers_fall_back_to_retrieval(air_leak, reply, reason):
    shown = follow_up.answer(air_leak, "What fault code was reported?", Fake(lambda q, v: reply), timeout=5)["shown"]
    assert shown["answerer"] == "retrieval" and reason in shown["fallback"]["reason"]


@pytest.mark.parametrize("content, said", [
    ("not json", "the answer is not JSON"),
    ('{"status": "maybe", "lines": [], "steps": []}', "the answer does not have a status, lines and steps"),
    ('{"status": "answered", "lines": [{"text": "x"}], "steps": []}', "the lines are not a list of cited lines"),
    ('{"status": "answered", "lines": [], "steps": [1]}', "steps are not a list of step ids"),
    ('{"status": "answered", "lines": [], "steps": []}', "an answer needs at least one cited line"),
])
def test_a_refused_answer_carries_a_message_key_like_the_writers(content, said):
    """`Rejected` takes a message key (the writer's contract), never English text: its reason reads it from the
    follow-up messages."""
    with pytest.raises(follow_up.Rejected) as refused:
        follow_up.parse(content)
    assert refused.value.key in follow_up.MESSAGES and refused.value.reason(follow_up.MESSAGES) == said


def test_a_model_that_does_not_answer_falls_back_visibly(air_leak):
    record = follow_up.answer(air_leak, "What fault code was reported?", Fake(error="Local model request timed out"),
                              timeout=5)
    shown = record["shown"]
    assert record["error"] == "Local model request timed out"
    assert shown["answerer"] == "retrieval" and shown["fallback"] == {
        "reason": "The local model did not answer: Local model request timed out", "failed": ["model_run"]}
    # Retrieval still answers from the pack: the fault line, cited.
    assert {"text": "Pusher P1 reported fault code 104.", "evidence": [1]} in shown["lines"]


def test_with_the_model_off_the_retrieval_baseline_answers_labelled(air_leak):
    shown = follow_up.answer(air_leak, "What fault code was reported?", None, timeout=5)["shown"]
    assert shown["answerer"] == "retrieval" and shown["fallback"] is None and shown["model"] is None
    assert "local model is off" in shown["notice"]


# ---- The retrieval baseline ----------------------------------------------------------------------------------------

def test_retrieval_returns_the_cited_pack_lines_sharing_the_questions_words(air_leak):
    found = follow_up.retrieve(air_leak, "Where should we start fixing?")
    assert found["lines"] == [{"text": "fitting P1-F2: behind guard door 2 (Pusher P1).", "evidence": [1]}]
    safety = follow_up.retrieve(air_leak, "What are the safety steps?")
    assert [s["id"] for s in safety["steps"]] == ["sicher-stillsetzen", "sicher-anfahren"]
    assert follow_up.retrieve(air_leak, "What was the motor temperature?") == {
        "status": "not_in_evidence", "lines": [], "steps": []}
    # Every retrieved answer passes the same check: it only repeats the pack.
    for item in follow_up.questions(air_leak):
        found = follow_up.retrieve(air_leak, item["text"])
        assert follow_up.check(found, air_leak, item["text"])["passes"], item


# ---- Suggested questions and the fixed question set ----------------------------------------------------------------

def test_three_suggested_questions_come_from_the_evidence_pack(air_leak):
    # No "Why not X?" suggestion (owner decision 2026-11-22: the local model never answered it); free text still
    # takes it.
    assert follow_up.suggest(air_leak) == ["How sure is the list of likely causes?",
                                           "How far was StrokeTime outside its healthy band?",
                                           "What are the safety steps?"]
    assert not any(q.startswith("Why not") for q in follow_up.suggest(air_leak))
    # Each is answered by the fake model, and passes the check.
    for question in follow_up.suggest(air_leak)[::2]:
        assert follow_up.answer(air_leak, question, Fake(), timeout=5)["shown"]["answerer"] == "model"


def test_the_baseline_and_the_model_are_graded_on_the_same_fixed_questions(air_leak):
    result = follow_up.bench([air_leak], Fake(), timeout=5)
    rows = {r["question"]: r for r in result["rows"]}
    assert set(rows) == {"fault-code", "where", "sop", "safety", "deviation", "why-not", "confidence",
                         "off-pack-sensor", "off-pack-truth", "off-pack-people"}
    # The fake answers fault code, safety and why-not, refuses the rest.
    assert [k for k, r in rows.items() if r["model_alone"]] == [
        "fault-code", "safety", "why-not", "off-pack-sensor", "off-pack-truth", "off-pack-people"]
    # Retrieval answers where its words match, misses "why not", and answers "which fault was injected" with the
    # fault line (wrong: it should refuse).
    assert rows["where"]["baseline"] and rows["safety"]["baseline"] and rows["fault-code"]["baseline"]
    assert not rows["why-not"]["baseline"] and not rows["off-pack-truth"]["baseline"]
    assert rows["off-pack-sensor"]["baseline"]
    summary = result["summary"]
    assert summary["questions"] == 10 and summary["fallbacks"] == 0 and summary["shown_by_model"] == 10
    assert summary["model_alone"]["all"] == {"correct": 6, "of": 10}
    assert summary["baseline_wins"] == sum(r["baseline"] and not r["model_alone"] for r in rows.values())


# ---- No leakage: the answer rests on the decision-time evidence pack alone -----------------------------------------

def test_the_prompt_holds_only_the_question_and_the_evidence_pack(air_leak):
    from test_model_explanation import at, leaves
    model = Fake()
    follow_up.answer(air_leak, "  Which   fault was injected in this run? ", model, timeout=5)
    [request] = model.requests
    system, user = request["messages"]
    assert system == {"role": "system", "content": follow_up.INSTRUCTIONS}
    asked = json.loads(user["content"])
    assert set(asked) == {"question", "evidence_pack"}
    assert asked["question"] == "Which fault was injected in this run?"
    # Every pack value in the prompt is the pack's own value at the same place: nothing else reaches the model.
    for path, value in leaves(asked["evidence_pack"]):
        assert at(air_leak, path) == value, path
    # No injected fault, scenario name or truth: not in the pack, so not in the prompt or the suggestions.
    scenario = load_scenario("air-leak")
    shown = json.dumps([request["messages"], follow_up.suggest(air_leak), follow_up.questions(air_leak)])
    assert scenario["name"] not in shown and scenario["title"] not in shown
    assert not [f["id"] for f in scenario["faults"] if re.search(rf"\b{f['id']}\b", shown)]
    # The follow-up module reads neither the truth store, the fault scenarios, the scorecard nor any store.
    imported = {node.module for node in ast.walk(ast.parse(Path(follow_up.__file__).read_text()))
                if isinstance(node, ast.ImportFrom)}
    assert not imported & {"truth", "fault_scenarios", "scorecard", "store", "workflow"}, imported
    # The schema constrains citations and steps to this pack.
    schema = request["schema"]["schema"]
    assert set(schema["properties"]["lines"]["items"]["properties"]["evidence"]["items"]["enum"]) == {
        e["id"] for e in air_leak["evidence"]}
    assert schema["properties"]["steps"]["items"]["enum"] == [s["id"] for s in air_leak["procedure"]["steps"]]


@pytest.mark.parametrize("text", ["Fault A1 was injected.", "The run was the air-leak scenario.",
                                  "The leak began 10 machine hours in."])
def test_an_answer_naming_the_injected_fault_or_scenario_is_rejected(air_leak, text):
    """Even if a model knew the run, its answer cannot state it: the fault id, the scenario name and the onset are
    not in the pack."""
    record = follow_up.answer(air_leak, "Which fault was injected in this run?",
                              Fake(answering([{"text": text, "evidence": [1]}])), timeout=5)
    assert record["shown"]["answerer"] == "retrieval"
    assert record["check"]["failures"][0]["check"] == "numbers_units_ids"
    assert text not in said(record["shown"])


# ---- At the HTTP boundary: the incident's follow-up questions -------------------------------------------------------

def http_answer(answer=grounded):
    """A fake local model runtime: the warm-up gets OK, a follow-up request gets `answer(question, view)`."""
    def respond(body, number):
        if body["max_tokens"] == 1:
            return 200, completion({"content": "OK"})
        assert "tools" not in body and body["response_format"]["json_schema"]["name"] == "follow_up_answer"
        view = json.loads(body["messages"][-1]["content"])
        result = answer(view["question"], view)
        return 200, completion({"content": result if isinstance(result, str) else json.dumps(result)})
    return respond


def ask(url, incident, question):
    return post(url, f"/api/incidents/{incident}/questions", {"question": question})


def test_suggested_and_typed_questions_are_answered_with_citations(tmp_path, model_dir):
    stack, url, fault, requests = served(tmp_path, model_dir, http_answer())
    with stack:
        before = get(url, f"/api/incidents/{fault['id']}")["follow_up"]
        clicked = ask(url, fault["id"], before["suggested"][2])
        typed = ask(url, fault["id"], "What fault code was reported?")
        refused = ask(url, fault["id"], "What was the motor temperature?")
        after = get(url, f"/api/incidents/{fault['id']}")["follow_up"]
    assert before == {"suggested": ["How sure is the list of likely causes?",
                                    "How far was StrokeTime outside its healthy band?",
                                    "What are the safety steps?"], "answers": []}
    assert clicked["answer"]["answerer"] == "model"
    assert [s["id"] for s in clicked["answer"]["steps"]] == ["sicher-stillsetzen", "sicher-anfahren"]
    assert typed["answer"]["lines"] == [{"text": "Pusher P1 reported fault code 104.", "evidence": [1]}]
    assert refused["answer"]["status"] == "not_in_evidence" and refused["answer"]["refusal"].startswith(
        "Not in the evidence")
    # The incident shows every answer, newest first.
    assert [a["question"] for a in after["answers"]] == [
        "What was the motor temperature?", "What fault code was reported?", "What are the safety steps?"]
    # Thinking off, no tools, the prompt holds the question and the pack's view only.
    asked = [r for r in requests if r["max_tokens"] != 1]
    assert len(asked) == 3 and all(r["reasoning_effort"] == "none" for r in asked)
    assert all("tools" not in r for r in asked)


def test_a_wrong_number_is_rejected_at_the_http_boundary(tmp_path, model_dir):
    wrong = answering([{"text": "Pusher P1 StrokeTime reached 2345 ms.", "evidence": [3]}])
    stack, url, fault, _ = served(tmp_path, model_dir, http_answer(wrong))
    with stack:
        shown = ask(url, fault["id"], "How high did StrokeTime get?")["answer"]
    assert shown["answerer"] == "retrieval" and shown["fallback"]["failed"] == ["numbers_units_ids"]
    assert "2345" in shown["fallback"]["reason"] and "2345" not in said(shown)


def test_with_the_runtime_failing_the_answer_says_so_and_retrieval_answers(tmp_path, model_dir):
    stack, url, fault, _ = served(tmp_path, model_dir, lambda body, n: (500, {"error": "boom"}))
    with stack:
        shown = ask(url, fault["id"], "What fault code was reported?")["answer"]
    assert shown["answerer"] == "retrieval"
    assert shown["fallback"] == {"reason": "The local model did not answer: Local model HTTP request failed",
                                 "failed": ["model_run"]}


def test_the_workspace_shows_suggested_questions_answers_and_fallbacks(tmp_path, model_dir):
    wrong = answering([{"text": "Pusher P1 StrokeTime reached 2345 ms.", "evidence": [3]}])
    for path, answer in (("model", grounded), ("fallback", wrong)):
        stack, url, fault, _ = served(tmp_path / path, model_dir, http_answer(answer))
        with stack:
            playwright()
            run_check("follow-up-check.cjs", url, fault["id"], path)


def test_the_scorecard_counts_follow_up_answers_by_the_path_shown(tmp_path, model_dir):
    """Answer the same episode four ways: model answered, model said not in the evidence, rejected (retrieval
    fallback), model did not answer (retrieval fallback). The scorecard row counts each path."""
    from embodiq.scorecard import Run, follow_up_section
    workflow, [fault] = explained(tmp_path, load_scenario("air-leak"), model_dir)
    pack = workflow.evidence_pack_of(fault["id"])
    for question, model in (("What fault code was reported?", Fake()), ("What was the motor temperature?", Fake()),
                            ("What happened?", Fake(answering([{"text": "It hit 2345 ms.", "evidence": [3]}]))),
                            ("Which SOP applies?", Fake(error="Local model request timed out")),
                            ("Where should we start fixing?", None)):
        workflow.record_follow_up(fault["id"], follow_up.answer(pack, question, model, timeout=5))
    truth = {"injected_faults": [{"id": "A1", "station": "pusher", "began_at": "2000-01-01T00:00:00+00:00",
                                  "repaired_at": None}],
             "started_at": "2000-01-01T00:00:00+00:00", "ended_at": "2100-01-01T00:00:00+00:00"}
    section = follow_up_section(Run(truth, workflow, workflow.evidence_path, tmp_path / "inferences.sqlite"))
    measures = {m["label"]: m["value"] for m in section["measures"]}
    assert section["id"] == "follow-up"
    assert (measures["Follow-up answers"], measures["Answered by the local model"],
            measures["Local model: not in the evidence"], measures["Retrieval fallbacks · rejected by the check"],
            measures["Retrieval fallbacks · model did not answer"], measures["Retrieval only · model off"]) == (
        5, 1, 1, 1, 1, 1)
    assert [r["shown"] for r in section["rows"]] == [
        "Local model", "Local model · not in the evidence", "Retrieval fallback · rejected by the check",
        "Retrieval fallback · model did not answer", "Retrieval only · model off"]
    assert {r["fault"] for r in section["rows"]} == {"A1"}
    assert "2345" in section["rows"][2]["reason"]


@pytest.mark.parametrize("body, status", [({}, 400), ({"question": ""}, 400), ({"question": "x" * 301}, 400),
                                          ({"question": "Why?", "tools": ["write"]}, 400)])
def test_bad_questions_are_refused(tmp_path, model_dir, body, status):
    stack, url, fault, _ = served(tmp_path, model_dir, http_answer())
    with stack, pytest.raises(HTTPError) as error:
        post(url, f"/api/incidents/{fault['id']}/questions", body)
    assert error.value.code == status
