"""Each path that can show a follow-up answer or an incident explanation has one exact name (owner decision J8,
2026-11-23), the same in the UI, the API, the scorecard and the glossary. The retrieval fallback stays; no label
says a bare "fallback".

Follow-up answers: "Model answer", "Evidence lines (model answer rejected: <reason>)", "Evidence lines (model did
not answer: <reason>)", "Not in the evidence". Incident explanations: "Model text", "Template (model text rejected:
<reason>)", "Template (model did not answer: <reason>)", "Template (model not asked: <reason>)", "Template"."""

import pytest

from embodiq import follow_up, writer
from embodiq.explanation import template
from conftest import FakeChatModel
from test_follow_up import Fake, answering
from test_model_explanation import air_leak, invented_number, model_dir, tampered, worded  # noqa: F401


def follow_up_path(pack, question, model):
    return follow_up.answer(pack, question, model, timeout=5)["shown"]["path"]


def test_each_follow_up_path_has_its_exact_name(air_leak):
    assert follow_up_path(air_leak, "What fault code was reported?", Fake()) == {
        "code": "model_answer", "label": "Model answer"}
    rejected = follow_up_path(air_leak, "What happened?", Fake(answering([{"text": "It hit 2345 ms.",
                                                                          "evidence": [3]}])))
    assert rejected["code"] == "evidence_lines_rejected"
    assert rejected["label"].startswith("Evidence lines (model answer rejected: numbers, units and IDs: ")
    assert "2345" in rejected["label"] and rejected["label"].endswith(")")
    assert follow_up_path(air_leak, "What happened?", Fake(error="Local model request timed out")) == {
        "code": "evidence_lines_no_answer",
        "label": "Evidence lines (model did not answer: Local model request timed out)"}
    assert follow_up_path(air_leak, "What happened?", None) == {
        "code": "evidence_lines_no_answer", "label": "Evidence lines (model did not answer: the local model is off)"}
    busy = follow_up.answer(air_leak, "What happened?", Fake(), timeout=5,
                            unavailable="the local model is busy with other runs")["shown"]["path"]
    assert busy["label"] == "Evidence lines (model did not answer: the local model is busy with other runs)"
    assert follow_up_path(air_leak, "What was the motor temperature?", Fake()) == {
        "code": "not_in_evidence", "label": "Not in the evidence"}


def test_a_stored_answer_from_before_j8_gets_the_same_name(air_leak):
    shown = follow_up.answer(air_leak, "What happened?", Fake(error="Local model request timed out"),
                             timeout=5)["shown"]
    old = {key: value for key, value in shown.items() if key != "path"}
    old["fallback"] = {key: value for key, value in old["fallback"].items() if key != "detail"}
    assert follow_up.path(old) == shown["path"]


def explanation_path(record, language="en"):
    return writer.path(record["explanation"], language)


def test_each_explanation_path_has_its_exact_name(air_leak):
    assert explanation_path(writer.write(air_leak, FakeChatModel(worded), timeout=5)) == {
        "code": "model_text", "label": "Model text"}
    rejected = explanation_path(writer.write(air_leak, FakeChatModel(tampered(invented_number)), timeout=5))
    assert rejected["code"] == "template_rejected"
    assert rejected["label"].startswith("Template (model text rejected: numbers, units and IDs: ")
    assert "2345" in rejected["label"]
    assert explanation_path(writer.write(air_leak, FakeChatModel(error="runtime down"), timeout=5)) == {
        "code": "template_no_answer", "label": "Template (model did not answer: runtime down)"}
    refused = writer.missed(air_leak, FakeChatModel(), "Investigation queue is full; try after active work finishes",
                            why="not_asked")
    assert explanation_path(refused) == {
        "code": "template_not_asked",
        "label": "Template (model not asked: Investigation queue is full; try after active work finishes)"}
    assert writer.path(template(air_leak)) == {"code": "template", "label": "Template"}


def test_the_explanation_path_is_named_in_the_viewers_language(air_leak):
    record = writer.write(air_leak, FakeChatModel(error="runtime down"), timeout=5, language="de")
    assert explanation_path(record, "de") == {
        "code": "template_no_answer", "label": "Vorlage (Modell hat nicht geantwortet: runtime down)"}
    assert writer.path(template(air_leak, "de"), "de")["label"] == "Vorlage"


@pytest.mark.parametrize("language", ["en", "de"])
def test_no_path_name_says_a_bare_fallback(air_leak, language):
    records = [writer.write(air_leak, FakeChatModel(error="down"), timeout=5, language=language),
               writer.write(air_leak, FakeChatModel(tampered(invented_number)), timeout=5, language=language)]
    labels = [explanation_path(r, language)["label"] for r in records]
    labels += [follow_up_path(air_leak, "What happened?", m)["label"] for m in (None, Fake(error="down"))]
    for label in labels:
        assert "fallback" not in label.lower() and "ersatz" not in label.lower(), label
