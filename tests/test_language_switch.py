"""EN/DE language switch (#55): the incident explanation in the viewer's language, the same facts in both.

Seams: the template and the check (`explanation.template`, `writer.check`, `explanation.score`) on real evidence
packs; the writer's fake local model (`writer.write`); the incident detail API; the workspace page in Chromium."""

import ast
import json
from pathlib import Path
import re

import pytest

from embodiq import language, writer
from embodiq.explanation import score, template
from embodiq.fault_scenarios import load_scenario
from embodiq.language import localize
from conftest import FakeChatModel
from test_model_explanation import air_leak, model_dir, worded_de  # noqa: F401  (module fixtures)


def lines(explanation):
    return [line for s in explanation["sections"] for line in s["lines"]]


def text(explanation):
    return " ".join(line["text"] for line in lines(explanation))


def numbers(explanation, decimal, pack):
    """Every number the lines state, as written with `decimal` as the decimal mark, in a common form. The SOP
    version is an ID ("1.1" in both languages), not a number."""
    found = re.findall(rf"\d+(?:{re.escape(decimal)}\d+)?",
                       text(explanation).replace(f"ersion {pack['procedure']['version']}", ""))
    return sorted(n.replace(decimal, ".") for n in found)


def test_the_german_template_states_the_same_numbers_ids_and_citations_as_the_english(air_leak):
    en, de = template(air_leak), template(air_leak, "de")
    assert template(air_leak, "de") == de, "deterministic"
    assert (en["language"], de["language"]) == ("en", "de")
    # Same sections, line for line, citing the same evidence.
    assert [(s["id"], [line["evidence"] for line in s["lines"]]) for s in de["sections"]] == [
        (s["id"], [line["evidence"] for line in s["lines"]]) for s in en["sections"]]
    # Same numbers, with the German decimal comma.
    assert numbers(de, ",", air_leak) == numbers(en, ".", air_leak)
    deviation = air_leak["deviations"][0]
    assert deviation["value_text"].replace(".", ",") in text(de)  # e.g. 470,4 ms
    assert deviation["value_text"] not in text(de)
    # Same component, SOP and step IDs; German names and locations.
    assert "Verschraubung P1-F2: hinter Schutztür 2 (Schieber P1)." in text(de)
    assert air_leak["procedure"]["id"] in text(de)
    assert "eingestellt: 90 %" in text(de)
    assert "Eine Schlussfolgerung aus der Evidenz, keine bestätigte Ursache." in text(de)
    # SOP and viewer share the language: steps verbatim, safety steps marked.
    [checklist] = [s for s in de["sections"] if s["id"] == "checklist"]
    assert [(s["id"], s["instruction"], s["safety"]) for s in checklist["steps"]] == [
        (s["id"], s["instruction"], s["safety"]) for s in air_leak["procedure"]["steps"]]
    # No English left in the German lines.
    assert not re.search(r"\b(the|behind|fitting|reported|configured|Pusher)\b", text(de)), text(de)


def test_the_check_applies_in_german(air_leak):
    de = template(air_leak, "de")
    assert writer.check(de, air_leak, "de") == {"passes": True, "failures": []}
    assert score(de, air_leak, "de")["passes"]
    # The English template is not a German explanation: its decimal points and English names fail the check.
    failed = {f["check"] for f in writer.check(template(air_leak), air_leak, "de")["failures"]}
    assert "numbers_units_ids" in failed and "confidence_labelled" in failed


# ---- The writer in German, at the fake local model seam ------------------------------------------------------------

Fake = FakeChatModel  # the shared fake local model at the writer seam


def test_a_correct_german_answer_is_shown_labelled_as_model_written(air_leak):
    model = Fake(worded_de)
    record = writer.write(air_leak, model, timeout=5, language="de")
    shown = record["explanation"]
    assert record["check"] == {"passes": True, "failures": []}, record["check"]
    assert (record["language"], shown["language"], shown["writer"]) == ("de", "de", "model")
    assert "Prüfen Sie Verschraubung P1-F2 am Schieber P1: hinter Schutztür 2." in text(shown)
    # Headings are code-owned, in German; the notice says who worded it, in German.
    assert [s["heading"] for s in shown["sections"]] == [s["heading"] for s in template(air_leak, "de")["sections"]]
    assert shown["notice"].startswith("Vom lokalen Modell Fake local model (tests) aus dem Evidenzpaket formuliert.")
    # The prompt asked for German and gave the German texts to copy, with the decimal comma.
    system, user = model.requests[0]["messages"]
    assert "German" in system["content"] and "decimal comma" in system["content"]
    assert "eingestellt: 90 %" in user["content"] and "Verschraubung P1-F2" in user["content"]
    assert record["score"]["passes"], record["score"]


def german(change):
    def answer(view):
        result = worded_de(view)
        change(result, view)
        return result
    return answer


def decimal_point(result, view):
    line, fact = result["what_happened"][1], view["what_happened"][1]
    line["text"] = line["text"].replace(fact["to"]["text"], fact["to"]["text"].replace(",", "."))


def invented(result, view):
    result["what_happened"][1]["text"] += " Danach lag sie bei 2345 ms."


def other_component(result, view):
    result["where_to_fix"][0]["text"] = "Prüfen Sie Führung P1-G1 am Schieber P1: hinter Schutztür 2."


def reworded_safety(result, view):
    safety = next(i for i, s in enumerate(view["procedure"]["steps"]) if s["safety"])
    result["steps"][safety]["instruction"] = "Zelle zuerst ausschalten."


def english_confidence(result, view):
    result["likely_causes"][0]["text"] = "Confidence level configured: 90%."


def causal_de(result, view):
    result["what_happened"][0]["text"] += " Die Undichtigkeit hat den Stopp verursacht."


def wrong_unit_de(result, view):
    result["what_happened"][1]["text"] = result["what_happened"][1]["text"].replace(" ms", " bar")


@pytest.mark.parametrize("change, failed, detail", [
    (invented, "numbers_units_ids", "2345"),
    (decimal_point, "numbers_units_ids", "1036.9"),
    (wrong_unit_de, "numbers_units_ids", "bar"),
    (other_component, "components", "P1-G1"),
    (reworded_safety, "safety_steps", "sicher-stillsetzen"),
    (english_confidence, "confidence_labelled", "eingestellt: 90 %"),
    (causal_de, "no_causal_wording", "verursacht"),
])
def test_a_german_answer_that_fails_the_check_shows_the_german_template_and_says_why_in_german(
        air_leak, change, failed, detail):
    record = writer.write(air_leak, Fake(german(change)), timeout=5, language="de")
    shown = record["explanation"]
    assert shown["writer"] == "template" and shown["language"] == "de"
    assert shown["sections"] == template(air_leak, "de")["sections"]
    assert failed in shown["fallback"]["failed"], shown["fallback"]
    assert shown["fallback"]["reason"].startswith("Der Text des lokalen Modells wurde von der Prüfung abgelehnt")
    assert detail in shown["fallback"]["reason"], shown["fallback"]["reason"]
    assert "wird nicht gezeigt" in shown["notice"]


@pytest.mark.parametrize("language", ["en", "de"])
def test_quoting_the_incident_location_from_the_pack_is_allowed(air_leak, language):
    """Found on the real-model bench: Gemma quoted the incident's location ("Verpackungszelle 1 (fiktiv)"), which the
    prompt shows; its digit was wrongly flagged as an unsupported number."""
    from test_model_explanation import worded

    def located(view):
        result = (worded_de if language == "de" else worded)(view)
        result["what_happened"][0]["text"] += f" {view['machine']}, {view['incident']['location']}."
        return result
    record = writer.write(air_leak, Fake(located), timeout=5, language=language)
    assert record["check"] == {"passes": True, "failures": []}, record["check"]


@pytest.mark.parametrize("language, reason", [("en", "section likely_causes is not a list of cited lines"),
                                              ("de", "Abschnitt likely_causes ist keine Liste belegter Zeilen")])
def test_an_empty_section_falls_back_to_the_template_and_says_which(air_leak, language, reason):
    """Found on the real-model bench (Qwen): a section that is not a list of cited lines crashed the writer."""
    def empty(view):
        result = (worded_de if language == "de" else __import__("test_model_explanation").worded)(view)
        result["likely_causes"] = []
        return result
    shown = writer.write(air_leak, Fake(empty), timeout=5, language=language)["explanation"]
    assert shown["writer"] == "template" and shown["fallback"]["failed"] == ["schema"]
    assert reason in shown["fallback"]["reason"]


def test_a_model_runtime_failure_in_german_says_so_in_german(air_leak):
    from embodiq.local_model import LocalModelError

    class Broken(Fake):
        def chat(self, messages, **_):
            raise LocalModelError("Local model request timed out")
    shown = writer.write(air_leak, Broken(None), timeout=5, language="de")["explanation"]
    # The runtime's own error in German too (review of spec #83); a raw model or exception text would stay as is.
    assert shown["fallback"] == {"reason": "Das lokale Modell hat nicht geantwortet: Zeitüberschreitung bei der "
                                           "Anfrage an das lokale Modell",
                                 "failed": ["model_run"], "kind": "no_answer",
                                 "detail": "Zeitüberschreitung bei der Anfrage an das lokale Modell"}

    class Raw(Fake):
        def chat(self, messages, **_):
            raise LocalModelError("upstream said: 502 Bad Gateway")
    raw = writer.write(air_leak, Raw(None), timeout=5, language="de")["explanation"]["fallback"]
    assert raw["detail"] == "upstream said: 502 Bad Gateway"
    assert shown["sections"] == template(air_leak, "de")["sections"]


def test_the_german_prompt_holds_only_the_evidence_pack_in_german(air_leak):
    from test_model_explanation import at, leaves
    before = json.dumps(air_leak, sort_keys=True)
    model = Fake(worded_de)
    writer.write(air_leak, model, timeout=5, language="de")
    shown = localize(air_leak, "de")
    assert json.dumps(air_leak, sort_keys=True) == before, "localize does not change the pack"
    # Every value in the German prompt is the German pack's value at the same place.
    view = json.loads(model.requests[0]["messages"][1]["content"])
    for path, value in leaves(view):
        assert at(shown, path) == value, path
    # The German pack is the same pack: same places, same values, only the shown words and number formats differ.
    worded = {"text", "name", "failure", "machine", "location", "label", "title", "asset_name", "method", "stations"}
    for path, value in leaves(air_leak):
        if not any(isinstance(key, str) and (key in worded or key.endswith("_text")) for key in path):
            assert at(shown, path) == value, path
    assert shown["id"] == air_leak["id"] and shown["evidence"][0]["id"] == air_leak["evidence"][0]["id"]
    # No injected fault, scenario or truth: language.py reads nothing but the pack.
    scenario = load_scenario("air-leak")
    prompt = json.dumps(model.requests[0]["messages"], ensure_ascii=False)
    assert scenario["name"] not in prompt and scenario["title"] not in prompt
    tree = ast.parse(Path(language.__file__).read_text())
    imported = {node.module or alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                for alias in node.names} | {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                                            for alias in node.names}
    # Beside the standard library: the close outcomes' and known causes' fixed words (static configuration) and
    # the writer's path names; never the truth store, the fault scenarios or a model.
    assert imported <= {"copy", "re", "outcomes", "known_causes", "writer"}, imported


# ---- Steps when the viewer's language differs from the SOP's -------------------------------------------------------

TRANSLATED = {
    "sicher-stillsetzen": "SAFETY: Stop the cell at the main switch and lock it against restart. Shut off compressed "
                          "air at the maintenance valve and check at the residual pressure gauge that 0 bar is "
                          "present before opening the guard door.",
    "lecksuche": "Check the fitting on the cylinder supply line with leak detection spray. Bubbles show a leak.",
    "tauschen": "Replace the leaking fitting with the spare part from the parts list, tighten by hand and then a "
                "quarter turn.",
    "sicher-anfahren": "SAFETY: Close the guard door. Switch on compressed air slowly through the soft start valve. "
                       "Trigger the test stroke only from the operating area.",
    "nachweis": "Compare stroke time and inlet pressure in test mode with the values before the fault and enter "
                "them in the fault report.",
}


def translated(view, safety=False):
    """The model's answer with English steps: non-safety steps phrased in English, safety steps copied in the SOP's
    approved German wording (spec story 33), or, with `safety`, translated too (which the check rejects)."""
    from test_model_explanation import worded
    result = worded(view)
    result["steps"] = [{"id": s["id"], "instruction": TRANSLATED[s["id"]] if safety or not s["safety"]
                        else s["instruction"]} for s in view["procedure"]["steps"]]
    return result


def test_an_english_viewer_gets_non_safety_steps_in_english_and_safety_steps_only_in_the_approved_german(air_leak):
    model = Fake(translated)
    record = writer.write(air_leak, model, timeout=5)
    shown = record["explanation"]
    assert record["check"] == {"passes": True, "failures": []}, record["check"]
    [checklist] = [s for s in shown["sections"] if s["id"] == "checklist"]
    approved = {s["id"]: s for s in air_leak["procedure"]["steps"]}
    for step in checklist["steps"]:
        assert "original" not in step and "original_language" not in step
        if approved[step["id"]]["safety"]:
            # Only the approved wording, word for word, in the SOP's language: never model-phrased.
            assert step["instruction"] == approved[step["id"]]["instruction"] and "language" not in step
        else:
            assert step["instruction"] == TRANSLATED[step["id"]] and step["language"] == "en"
    assert "safety steps are shown only in the SOP's approved wording (de)" in shown["notice"]
    request = model.requests[0]["messages"][0]["content"]
    assert "in English, translated faithfully" in request and "safety step (safety: true) by its id only" in request
    assert record["score"]["passes"], record["score"]


@pytest.mark.parametrize("viewer", ["en", "de"])
def test_a_model_that_rewords_or_translates_a_safety_step_is_rejected_in_both_languages(air_leak, viewer):
    def rewords(view):
        result = translated(view, safety=True) if viewer == "en" else worded_de(view)
        if viewer == "de":
            first = next(i for i, s in enumerate(view["procedure"]["steps"]) if s["safety"])
            result["steps"][first]["instruction"] = result["steps"][first]["instruction"].replace(
                "Zelle am Hauptschalter", "Die Zelle am Hauptschalter")
        return result
    shown = writer.write(air_leak, Fake(rewords), timeout=5, language=viewer)["explanation"]
    assert shown["writer"] == "template" and "safety_steps" in shown["fallback"]["failed"]
    safety = [s["id"] for s in air_leak["procedure"]["steps"] if s["safety"]]
    assert all(i in shown["fallback"]["reason"] for i in (safety if viewer == "en" else safety[:1]))
    # The shown template keeps every safety step in the approved wording.
    [checklist] = [s for s in shown["sections"] if s["id"] == "checklist"]
    approved = {s["id"]: s["instruction"] for s in air_leak["procedure"]["steps"]}
    assert all(s["instruction"] == approved[s["id"]] for s in checklist["steps"] if s["safety"])


def test_the_score_does_not_count_a_phrased_safety_step_as_approved(air_leak):
    from embodiq.explanation import steps_as_approved
    steps = [{"id": s["id"], "instruction": TRANSLATED[s["id"]], "safety": s["safety"]}
             for s in air_leak["procedure"]["steps"]]
    assert not steps_as_approved(steps, air_leak["procedure"], "en")
    for step, approved in zip(steps, air_leak["procedure"]["steps"]):
        if approved["safety"]:
            step["instruction"] = approved["instruction"]
    assert steps_as_approved(steps, air_leak["procedure"], "en")


def test_the_viewer_switches_language_in_the_header_and_the_site_default_applies_first(tmp_path, model_dir):
    """At the HTTP boundary and in Chromium: German as the site's default language, the local model (a fake
    runtime) words both languages in one explanation run, and each viewer switches in the workspace header."""
    from contextlib import ExitStack
    from embodiq.packaging_demo import workspace
    from test_agent_runs import provider, wait_run
    from test_evidence_browser import playwright, run_check
    from test_incident_explanation import ENDPOINTS, explained
    from test_incidents import application, get, post
    from test_model_explanation import http_answer
    workflow, [fault] = explained(tmp_path, load_scenario("air-leak"), model_dir)
    with ExitStack() as stack:
        # The model references safety steps by ID only; code inserts the approved German wording (owner decision
        # 2026-11-22), which the English page labels "Safety step — approved wording (German)".
        config, requests = stack.enter_context(provider(http_answer(lambda view: by_reference(view, english=True),
                                                                    by_reference)))
        url = stack.enter_context(application(
            workflow.evidence_path, workflow.path, workspace_config=workspace(ENDPOINTS),
            procedure_catalog=tmp_path / "p.json", inference_path=tmp_path / "inferences.sqlite", explanations=True,
            investigation_config=config, language="de"))
        listing = get(url)
        run = post(url, f"/api/incidents/{fault['id']}/investigations", {"version": fault["version"]})
        run = wait_run(url, run["id"])
        before = get(url, f"/api/incidents/{fault['id']}?lang=en")
        with pytest.raises(Exception, match="400"):
            get(url, f"/api/incidents/{fault['id']}?lang=fr")
        playwright()
        run_check("language-check.cjs", url, fault["id"])  # asks for English in the page (#59)
        default, english = get(url, f"/api/incidents/{fault['id']}"), get(url, f"/api/incidents/{fault['id']}?lang=en")
    assert listing["languages"] == {"site": "de", "choices": [{"id": "de", "name": "Deutsch"},
                                                              {"id": "en", "name": "English"}]}
    # The run words the site's default language only (#59), shown when the viewer has not picked one; English
    # was worded when the viewer asked for it in the page.
    asked = [r for r in requests if r["max_tokens"] != 1]
    assert ["German sentences" in r["messages"][0]["content"] for r in asked] == [True, False]
    assert run["status"] == "completed" and set(run["result"]["languages"]) == {"de"}
    assert (before["explanation"]["writer"], before["explanation"]["fallback"]) == ("template", None)
    assert (default["language"], default["explanation"]["language"], default["explanation"]["writer"]) == (
        "de", "de", "model")
    assert (english["language"], english["explanation"]["language"], english["explanation"]["writer"]) == (
        "en", "en", "model")
    # Same citations, line for line, and same evidence pack in both languages.
    assert default["explanation"]["pack_id"] == english["explanation"]["pack_id"] == default["evidence_pack"]["id"]
    assert sorted({i for line in lines(default["explanation"]) for i in line["evidence"]}) == sorted(
        {i for line in lines(english["explanation"]) for i in line["evidence"]})


def test_a_phrased_step_must_keep_the_approved_numbers_units_and_components(air_leak):

    def invented_step(view):
        result = translated(view)
        result["steps"][2]["instruction"] += " Tighten to 12 Nm."
        return result
    shown = writer.write(air_leak, Fake(invented_step), timeout=5)["explanation"]
    assert shown["writer"] == "template" and "12" in shown["fallback"]["reason"]

    def other_part(view):
        result = translated(view)
        result["steps"][2]["instruction"] += " Then check guide P1-G1."
        return result
    shown = writer.write(air_leak, Fake(other_part), timeout=5)["explanation"]
    assert shown["writer"] == "template" and "P1-G1" in shown["fallback"]["reason"]


def test_a_phrased_step_may_use_plain_hyphenated_words(air_leak):
    """Found on the real-model bench (Gemma, English steps from the German SOP): "hand-tight" and "leak-detection"
    are plain English words, not IDs. In a phrased step only lower-case letter words pass this way; IDs with digits
    or capitals are still checked, and the explanation's own lines keep the stricter rule."""
    def hyphenated(view):
        result = translated(view)
        result["steps"][1]["instruction"] = result["steps"][1]["instruction"].replace(
            "leak detection spray", "leak-detection spray")
        result["steps"][2]["instruction"] = result["steps"][2]["instruction"].replace("by hand", "hand-tight")
        return result
    record = writer.write(air_leak, Fake(hyphenated), timeout=5)
    assert record["check"] == {"passes": True, "failures": []}, record["check"]


# ---- Code-owned safety steps (owner decision 2026-11-22) -----------------------------------------------------------

def by_reference(view, english=False):
    """The model's answer as the schema now asks: each safety step by its ID only (no instruction text), every other
    step with its instruction (phrased in English for an English viewer)."""
    result = translated(view) if english else worded_de(view)
    result["steps"] = [{"id": s["id"], "instruction": "" if s["safety"] else
                        (TRANSLATED[s["id"]] if english else s["instruction"])} for s in view["procedure"]["steps"]]
    return result


@pytest.mark.parametrize("viewer", ["en", "de"])
def test_code_inserts_each_safety_step_in_the_approved_wording_the_model_references_it_by_id(air_leak, viewer):
    model = Fake(lambda view: by_reference(view, english=viewer == "en"))
    record = writer.write(air_leak, model, timeout=5, language=viewer)
    shown = record["explanation"]
    assert record["check"] == {"passes": True, "failures": []}, record["check"]
    assert shown["writer"] == "model" and shown["fallback"] is None
    [checklist] = [s for s in shown["sections"] if s["id"] == "checklist"]
    approved = {s["id"]: s for s in air_leak["procedure"]["steps"]}
    assert [s["id"] for s in checklist["steps"]] == list(approved)
    for step in checklist["steps"]:
        if approved[step["id"]]["safety"]:
            # The SOP's approved wording, verbatim, in the SOP's language (German), whatever the viewer's.
            assert step["instruction"] == approved[step["id"]]["instruction"] and step["safety"]
            assert "language" not in step and step["instruction"].startswith("SICHERHEIT")
    assert record["score"]["passes"], record["score"]
    # The request tells the model to reference safety steps by ID only, never to write them.
    request = model.requests[0]["messages"]
    assert "by its id only" in request[0]["content"]
    assert "Copy each safety step" not in request[0]["content"]
    # The answer schema leaves no room for safety-step text: a safety step's instruction can only be empty.
    branches = model.schemas[0]["schema"]["properties"]["steps"]["items"]["anyOf"]
    safety = sorted(i for i, s in approved.items() if s["safety"])
    [owned] = [b for b in branches if sorted(b["properties"]["id"]["enum"]) == safety]
    assert owned["properties"]["instruction"] == {"type": "string", "const": ""}
    [rest] = [b for b in branches if b is not owned]
    assert sorted(rest["properties"]["id"]["enum"]) == sorted(set(approved) - set(safety))


@pytest.mark.parametrize("viewer", ["en", "de"])
def test_a_non_safety_step_with_no_instruction_is_rejected(air_leak, viewer):
    def empty(view):
        result = by_reference(view, english=viewer == "en")
        next(s for s in result["steps"] if s["id"] == "lecksuche")["instruction"] = ""
        return result
    shown = writer.write(air_leak, Fake(empty), timeout=5, language=viewer)["explanation"]
    assert shown["writer"] == "template" and "steps" in shown["fallback"]["failed"]
    assert "lecksuche" in shown["fallback"]["reason"]
