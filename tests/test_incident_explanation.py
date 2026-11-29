"""Incident explanation (#53): an evidence pack built by code alone for each fault incident episode, and a fixed
template that words it: what happened (with numbers), likely causes, where to fix, and the incident checklist from
the approved SOP found by tag lookup, its safety steps copied verbatim."""

import ast
from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

import pytest

from embodiq import explanation
from embodiq.baseline import Evaluator, healthy_bands
from embodiq.early_warning import Watcher
from embodiq.explanation import ARRIVAL, Explainer, allowed, planned_sop, score, template, unsupported
from embodiq.language import localize
from embodiq.store import instant
from embodiq.fault_scenarios import load_scenario
from embodiq.likely_causes import LikelyCauses, Namer, train
from embodiq.packaging import STATIONS
from embodiq.packaging_demo import procedure_catalog, workspace
from embodiq.procedures import find_procedure, read_catalog
from embodiq.unfamiliar import first_checks
from embodiq.workflow import Workflow
from test_evidence_browser import playwright, run_check
from test_incidents import application, get, post
from test_likely_causes import record, single, wait_for

ENDPOINTS = {station: f"opc.tcp://127.0.0.1:4851/embodiq/{station}/" for station in STATIONS}


def incident(station="pusher", kind="fault"):
    return {"source": STATIONS[station]["source"], "endpoint": ENDPOINTS[station], "kind": kind,
            "demo_metadata": True}


@pytest.fixture
def catalog(tmp_path):
    path = tmp_path / "procedures.json"
    path.write_text(json.dumps(procedure_catalog(ENDPOINTS)))
    return path


def test_the_demo_catalog_holds_fictional_sops_in_a_manufacturer_language_tagged_by_known_cause_and_component(catalog):
    items = read_catalog(catalog)
    assert all(item["fictional"] and item["language"] == "de" for item in items)
    tags = {(tag.get("known_cause"), tag.get("component")) for item in items if item["status"] == "approved"
            for tag in item["tags"]}
    assert {("A", "P1-F2"), ("B", "P1-S2"), ("C", "S1-G1"), ("D", "AL-K1")} <= tags
    [first_checks] = [item for item in items if {"first_checks": True} in item["tags"]]
    assert first_checks["status"] == "approved"
    assert any(step.get("safety") for item in items for step in item["steps"])


def test_the_tag_lookup_finds_the_approved_sop_for_a_known_cause_and_component(catalog):
    items = read_catalog(catalog)
    found = find_procedure(items, incident(), "A", "P1-F2")
    assert found["status"] == "approved" and {"known_cause": "A", "component": "P1-F2"} in found["tags"]
    # The compressor SOP serves both pneumatic stations: one shared cause on the air line.
    assert find_procedure(items, incident("sealer"), "D", "AL-K1")["id"] == find_procedure(
        items, incident(), "D", "AL-K1")["id"]


def test_a_withdrawn_sop_is_never_selected(catalog):
    items = read_catalog(catalog)
    withdrawn = [item for item in items if item["status"] == "withdrawn"]
    assert withdrawn, "the demo catalog keeps a withdrawn version to prove it is never picked"
    for item in withdrawn:
        for tag in item["tags"]:
            found = find_procedure(items, incident(), tag.get("known_cause"), tag.get("component"))
            assert found is None or found["status"] == "approved"
    # Only a withdrawn SOP carries the tag: the lookup falls back to the generic first-checks SOP.
    only_withdrawn = [item for item in items if item["id"] != withdrawn[0]["id"] or item["status"] == "withdrawn"]
    tag = withdrawn[0]["tags"][0]
    fallback = find_procedure(only_withdrawn, incident(), tag["known_cause"], tag["component"])
    assert {"first_checks": True} in fallback["tags"]


def test_with_no_known_cause_the_lookup_gives_the_generic_first_checks_sop(catalog):
    items = read_catalog(catalog)
    assert {"first_checks": True} in find_procedure(items, incident())["tags"]
    assert {"first_checks": True} in find_procedure(items, incident("sealer"), "E", "S1-V1")["tags"]
    assert find_procedure(items, incident("infeed")) is None  # no SOP applies to the infeed conveyor


# ---- The evidence pack and the template ---------------------------------------------------------------------------

TINY = 1200  # generated incident episodes for the test model: seconds, not minutes
BANNED = ("because", "caused", "root cause", "diagnosis", "→", "->", "⇒")


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("likely-causes")
    train(TINY, seed=3, out=out)
    return out


def explained(tmp_path, scenario, model_dir=None, drop=(), evidence=None, warn=False):
    """Record a scenario (or use `evidence`), open its incident episodes, judge the healthy baseline, name likely
    causes (with a model), run the early warning (with `warn`: straight-line trend only), then build each fault
    episode's evidence pack. Returns the workflow and the fault episodes' details."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    inferences, catalog = tmp_path / "inferences.sqlite", tmp_path / "p.json"
    catalog.write_text(json.dumps(procedure_catalog(ENDPOINTS)))
    if evidence is None:
        evidence = tmp_path / "evidence.sqlite"
        record(evidence, scenario, drop=drop)
    workflow = Workflow(evidence, tmp_path / "workflow.sqlite", workspace(ENDPOINTS), catalog)
    while workflow.sync(2000)["sync"]["more"]:
        pass
    evaluator = Evaluator(evidence, inferences, healthy_bands())
    while evaluator.step():
        pass
    evaluator.close()
    if model_dir:
        namer = Namer(workflow, evidence, inferences, LikelyCauses(model_dir))
        namer.step()
        namer.close()
    if warn:
        watcher = Watcher(evidence, inferences, None, likely_causes=model_dir and LikelyCauses(model_dir),
                          sop=planned_sop(catalog), levels={"trend": 0.5})
        while watcher.step(limit=500):
            pass
        watcher.close()
    explainer = Explainer(workflow, evidence, inferences, likely_causes=bool(model_dir), baseline=True,
                          early_warning=warn)
    assert explainer.step() >= 1
    faults = [i for i in reversed(workflow.view()["incidents"]) if i["kind"] == "fault"]
    return workflow, [workflow.detail(i["id"]) for i in faults]


def lines(explanation):
    return [line for section in explanation["sections"] for line in section["lines"]]


def test_an_air_leak_episode_gets_an_evidence_pack_and_a_template_explanation(tmp_path, model_dir, catalog):
    workflow, [detail] = explained(tmp_path, load_scenario("air-leak"), model_dir)
    pack, explanation = detail["evidence_pack"], detail["explanation"]

    # Key observations, each with an evidence ID that opens the original report.
    stroke = [item for item in pack["evidence"] if item["signal"] == "StrokeTime" and item["role"] != "deviation"]
    assert [item["role"] for item in stroke] == ["first", "last"]
    assert any(item["role"] == "deviation" and item["signal"] == "StrokeTime" for item in pack["evidence"])
    assert stroke[0]["value"] < 1000 < stroke[1]["value"] and stroke[1]["unit"] == "ms"
    for item in pack["evidence"]:
        report = workflow.inspect(item["id"])["report"]
        assert (report["source"], report["signal"]) == (item["source"], item["signal"])
        assert report["decoded_datavalue"]["value"] == item["value"]
        assert item["url"] == f"/api/references/{item['id']}"
    assert [item["value"] for item in pack["evidence"] if item["role"] == "fault"] == [104]
    assert any(d["signal"] == "StrokeTime" for d in pack["deviations"])

    # Likely causes at the stated confidence level; where to fix from the machine map; the SOP by tag lookup.
    assert pack["likely_causes"]["confidence_level"] == 0.9
    # Configured and measured confidence are separate, each labelled as what it is.
    assert pack["likely_causes"]["configured_text"] == "configured: 90%"
    held = pack["likely_causes"]["measured"]
    assert held["incidents"] == 240 and held["ci_low"] < held["listed"] < held["ci_high"]
    assert held["text"].startswith("measured on 240 held-out simulated incidents at 90%: ")
    assert [c["cause"] for c in pack["likely_causes"]["causes"]] == ["A"]
    assert pack["where_to_fix"] == [{"cause": "A", "id": "P1-F2", "name": "fitting P1-F2",
                                     "location": "behind guard door 2", "station": "pusher", "machine": "Pusher P1"}]
    procedure = pack["procedure"]
    assert (procedure["id"], procedure["version"], procedure["match"]) == ("fiktiv-p-verschraubung", "1.1", "tag")
    # Slots the later tickets fill: unfamiliar pattern (#52), forecast (#57), case matches (#58).
    assert (pack["unfamiliar_pattern"], pack["forecast"], pack["case_matches"], pack["similar_episodes"]) == (
        None, None, [], [])

    # The template: what happened (with numbers), likely causes, where to fix, the incident checklist.
    assert explanation["writer"] == "template" and explanation["pack_id"] == pack["id"]
    assert [s["heading"] for s in explanation["sections"]] == [
        "What happened", "Likely causes · confidence level 90% (setting)", "Where to fix", "Incident checklist"]
    text = " ".join(line["text"] for line in lines(explanation))
    assert f"from {stroke[0]['text']} to {stroke[1]['text']}" in text
    assert "fitting P1-F2: behind guard door 2 (Pusher P1)" in text
    assert "Pusher P1 · fitting leak" in text
    assert f"Confidence level configured: 90%; {held['text']}." in text
    assert not [word for word in BANNED if word in text.lower()]
    # Every statement cites evidence in the pack; every number, unit and ID in it comes from the pack.
    cited = {item["id"] for item in pack["evidence"]}
    assert all(line["evidence"] and set(line["evidence"]) <= cited for line in lines(explanation))
    assert unsupported(text, pack) == []
    assert unsupported("StrokeTime reached 2345 ms at fitting P9-F9 per SOP fiktiv-x", pack) == [
        "2345", "P9-F9", "fiktiv-x"]
    # The checklist copies the approved SOP's steps verbatim, safety steps marked.
    [source] = [item for item in read_catalog(catalog)
                if (item["id"], item["version"]) == ("fiktiv-p-verschraubung", "1.1")]
    [checklist] = [s for s in explanation["sections"] if s["id"] == "checklist"]
    assert [(s["id"], s["instruction"], s["safety"]) for s in checklist["steps"]] == [
        (s["id"], s["instruction"], s.get("safety", False)) for s in source["steps"]]
    assert sum(s["safety"] for s in checklist["steps"]) == 2
    assert allowed(pack)["safety"] == [s["instruction"] for s in source["steps"] if s.get("safety")]
    # Deterministic: the same pack always gives the same words.
    assert explanation["path"] == {"code": "template", "label": "Template"}  # owner decision J8
    assert template(json.loads(json.dumps(pack))) == {k: v for k, v in explanation.items() if k != "path"}

    # The template is the baseline a model-written explanation (#54) is scored against: it passes every check.
    result = score(explanation, pack)
    assert result["passes"] and result["passed"] == result["total"] == 10, result
    # A wording that invents a number, drops a citation, paraphrases a safety step or reads as causal fails.
    bad = json.loads(json.dumps(explanation))
    [what, _, where, checklist] = bad["sections"]
    what["lines"][0]["text"] += " Stroke reached 2345 ms."
    where["lines"][0]["evidence"] = []
    checklist["steps"][0]["instruction"] = "Maschine ausschalten."
    where["lines"][0]["text"] = "The fitting caused the stop."
    failed = score(bad, pack)
    assert failed["unsupported"] == ["2345"] and failed["uncited"] == ["The fitting caused the stop."]
    assert {name for name, ok in failed["checks"].items() if not ok} == {
        "every_line_cited", "nothing_unsupported", "no_causal_wording", "where_to_fix_named", "steps_verbatim"}


def test_with_no_likely_causes_the_checklist_is_the_generic_first_checks(tmp_path):
    _, [detail] = explained(tmp_path, load_scenario("air-leak"))
    pack, explanation = detail["evidence_pack"], detail["explanation"]
    assert pack["likely_causes"] is None and pack["where_to_fix"] == []
    assert (pack["procedure"]["id"], pack["procedure"]["match"]) == ("fiktiv-erstpruefung", "first_checks")
    text = " ".join(line["text"] for line in lines(explanation))
    assert "No likely causes were named for this incident episode." in text
    assert unsupported(text, pack) == []


def test_a_shared_compressor_drop_points_both_episodes_to_the_compressor(tmp_path, model_dir):
    _, details = explained(tmp_path, single("D", "air-line", onset_hours=10, ramp_hours=0.1, severity=1.5),
                           model_dir)
    assert [d["source"] for d in details] == ["pusher-sim", "sealer-sim"]
    for detail in details:
        pack = detail["evidence_pack"]
        assert pack["where_to_fix"][0]["id"] == "AL-K1" and pack["procedure"]["id"] == "fiktiv-l-kompressor"
        assert any(item["signal"] == "HeaderPressure" for item in pack["evidence"])
    assert "InletPressure" not in {item["signal"] for item in details[1]["evidence_pack"]["evidence"]}


def test_an_unfamiliar_episode_says_so_and_gets_the_one_generic_first_checks_sop(tmp_path, model_dir):
    workflow, [detail] = explained(tmp_path, single("E", "sealer", onset_hours=10, ramp_hours=2), model_dir)
    pack, explanation = detail["evidence_pack"], detail["explanation"]
    assert pack["unfamiliar_pattern"]["label"] == "Unfamiliar pattern" and pack["likely_causes"]["causes"] == []
    # One generic first-checks SOP: the pack's checklist and the likely-causes view's first checks are the same.
    assert (pack["procedure"]["id"], pack["procedure"]["match"]) == ("fiktiv-erstpruefung", "first_checks")
    assert first_checks(detail["response_plan"]["applicable_procedures"])["id"] == pack["procedure"]["id"]
    text = " ".join(line["text"] for line in lines(explanation))
    assert f"Unfamiliar pattern: {pack['unfamiliar_pattern']['text']}" in text
    assert "No known cause reaches" not in text
    assert unsupported(text, pack) == [] and score(explanation, pack)["passes"]


def test_the_pack_holds_the_early_warning_given_before_the_fault(tmp_path, model_dir):
    _, [detail] = explained(tmp_path, load_scenario("air-leak"), model_dir, warn=True)
    pack, explanation = detail["evidence_pack"], detail["explanation"]
    forecast = pack["forecast"]
    assert forecast["state"] == "warned" and forecast["warnings"][0]["method"] == "straight-line trend"
    assert forecast["warnings"][0]["lead_hours"] > 0
    text = " ".join(line["text"] for line in lines(explanation))
    assert f"{forecast['label_text']}." in text
    assert unsupported(text, pack) == [] and score(explanation, pack)["passes"]
    # In German (#55): the early warning's own texts too, the same lead time with the decimal comma.
    german = " ".join(line["text"] for line in lines(template(pack, "de")))
    lead = f"{forecast['warnings'][0]['lead_hours']:.1f}".removesuffix(".0").replace(".", ",")
    assert f"Frühwarnung vor dieser Störung · Geradentrend {lead} h vorher." in german, german
    assert localize(pack, "de")["untranslated"] == [] and score(template(pack, "de"), pack, "de")["passes"]


def test_the_early_warning_plans_the_sop_found_by_the_same_tag_lookup(catalog):
    sop = planned_sop(catalog)
    assert sop("A", "pusher") == {"id": "fiktiv-p-verschraubung", "version": "1.1",
                                  "title": "FIKTIV: Druckluftverschraubung am Zylinder prüfen und tauschen"}
    assert sop("C", "sealer")["id"] == "fiktiv-p-fuehrung" and sop("D", "air-line")["id"] == "fiktiv-l-kompressor"
    assert sop("E", "sealer") is None  # no SOP tagged for it: the warning says "none tagged for this cause yet"
    assert planned_sop(None)("A", "pusher") is None


# ---- Decision time: no truth, no injected-fault identity, nothing from after the fault -----------------------------

def as_known(detail):
    """What an evidence pack and its explanation say, without the ids each run assigns."""
    pack = detail["evidence_pack"]
    return {"evidence": [(e["role"], e["source"], e["signal"], e["value"], e["source_timestamp"])
                         for e in pack["evidence"]],
            "deviations": [{k: v for k, v in d.items() if k not in ("inference_id", "evidence")}
                           for d in pack["deviations"]],
            "likely_causes": pack["likely_causes"] and {k: v for k, v in pack["likely_causes"].items()
                                                        if k != "inference_id"},
            "where_to_fix": pack["where_to_fix"], "procedure": pack["procedure"], "forecast": pack["forecast"],
            "unfamiliar_pattern": pack["unfamiliar_pattern"],
            "lines": [line["text"] for line in lines(detail["explanation"])]}


def test_the_pack_holds_only_what_was_known_when_the_fault_was_reported(tmp_path, model_dir):
    scenario = load_scenario("air-leak")
    _, [full] = explained(tmp_path / "full", scenario, model_dir, warn=True)
    pack = full["evidence_pack"]
    [fault] = [e for e in pack["evidence"] if e["role"] == "fault"]
    # The recording runs on after the fault (the repair, the restart). None of it is in the pack: only reports of
    # the fault's machine instant or before, received with the fault report.
    moment, known = instant(fault["source_timestamp"]), instant(fault["received_at"]) + ARRIVAL
    with closing(sqlite3.connect(tmp_path / "full" / "evidence.sqlite")) as db:
        later = [row for row, at in db.execute("SELECT id, received_at FROM observations") if instant(at) > known]
    assert len(later) > 100
    assert all(instant(e["source_timestamp"]) <= moment and instant(e["received_at"]) <= known
               for e in pack["evidence"])

    # The same evidence cut off when the fault was reported gives the same pack and the same words.
    cut = tmp_path / "cut"
    cut.mkdir()
    with closing(sqlite3.connect(tmp_path / "full" / "evidence.sqlite")) as source, \
            closing(sqlite3.connect(cut / "evidence.sqlite")) as copy:
        source.backup(copy)
        copy.executemany("DELETE FROM observations WHERE id=?", [(row,) for row in later])
        copy.commit()
    _, [known] = explained(cut, scenario, model_dir, evidence=cut / "evidence.sqlite", warn=True)
    assert full["evidence_pack"]["forecast"]["state"] == "warned"
    assert as_known(known) == as_known(full)

    # No injected-fault identity or truth: the pack never names the scenario or its faults, and the explanation
    # module reads neither the truth store nor the fault scenarios.
    text = json.dumps(pack)
    assert scenario["name"] not in text and not [f["id"] for f in scenario["faults"] if f'"{f["id"]}"' in text]
    imported = {node.module for node in ast.walk(ast.parse(Path(explanation.__file__).read_text()))
                if isinstance(node, ast.ImportFrom)}
    assert not imported & {"truth", "fault_scenarios", "scorecard"}, imported


def test_no_layer_that_words_or_names_an_episode_loads_the_fault_scenarios_or_the_truth():
    """No leakage (owner rule 2), through any import: the writer, the follow-up answerer, the explanation, likely
    causes, case memory and confirmed causes read the known cause list (`embodiq.known_causes`), never the module
    that scripts injected faults, and never the truth store."""
    import subprocess
    import sys
    code = ("import sys; import embodiq.writer, embodiq.follow_up, embodiq.explanation, embodiq.likely_causes, "
            "embodiq.case_memory, embodiq.confirmed_causes; "
            "print(sorted(m for m in ('embodiq.fault_scenarios', 'embodiq.truth', 'embodiq.scorecard') "
            "if m in sys.modules))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=True)
    assert result.stdout.strip() == "[]"


def test_the_pack_holds_case_memory_as_known_when_the_episode_opened(tmp_path):
    """Case memory fills the pack's case-match slot: only cases confirmed before the episode opened, from evidence
    up to its fault report. A later correction of that case, or the reports after the fault, change nothing."""
    from test_case_memory import Recording, valve_sticking
    from embodiq.case_memory import FeatureBackend, calibrate
    from embodiq.packaging import TRANSFER_TIMEOUT
    memory = calibrate(FeatureBackend())

    def pack_of(path, cut):
        recording = Recording(path, valve_sticking(4, 22))
        [first] = recording.until(12)
        recording.resolve(first)
        if cut:  # stop with the second fault report: nothing after it is recorded
            fault = next(s["machine_hours"] for s in recording.samples if s["machine_hours"] > 12
                         and s["stations"]["sealer"]["FaultCode"] == TRANSFER_TIMEOUT)
            second = recording.until(fault + 1e-9)[1]
        else:
            second = recording.until()[1]
            record = recording.workflow.detail(first["id"])["confirmed_cause"]
            recording.workflow.correct_confirmed_cause(first["id"], {  # after the second episode opened
                "version": recording.workflow.detail(first["id"])["version"], "actor": "Maintenance",
                "corrects": record["id"], "reason": "It was the guide",
                "confirmed_cause": {"causes": [{"known_cause": "sealer:C"}], "fix": "Cleaned the guide rail",
                                    "time_taken_minutes": 40}})
        explainer = Explainer(recording.workflow, recording.evidence, recording.inferences, case_memory=True)
        settled = (instant(second["recorded_at"]) + timedelta(seconds=2)).isoformat()
        assert explainer.step(settled) == 0  # waits until case memory has compared the episodes
        recording.match(memory)
        assert explainer.step(settled) == 2
        return recording.workflow.detail(second["id"]), first

    full, first = pack_of(tmp_path / "full", cut=False)
    known, _ = pack_of(tmp_path / "cut", cut=True)
    pack = full["evidence_pack"]
    [case] = pack["case_matches"]
    assert case["incident_id"] == first["id"] and case["causes"] == ["Case sealer S1 · valve sticking"]
    assert case["fix"] == "Cleaned and lubricated the valve" and case["time_taken_minutes"] == 25
    assert case["recurrence_text"].startswith("Same pattern returned") and pack["similar_episodes"] == []
    def slots(detail):  # without the incident ids each run assigns
        return [[{k: v for k, v in item.items() if k != "incident_id"} for item in detail["evidence_pack"][slot]]
                for slot in ("case_matches", "similar_episodes")]
    assert slots(full) == slots(known)
    words = [line["text"] for line in lines(full["explanation"])]
    assert f"Case memory: {case['text']}" in words and case["recurrence_text"] in words
    assert [w for w in words if "Case memory" in w] == [w for w in lines_of(known) if "Case memory" in w]
    assert "guide" not in json.dumps(pack).lower()  # the later correction never reaches it
    assert score(full["explanation"], pack)["passes"]
    # In German (#55): the same case number, minutes and fix (a person's words, kept as written), German names.
    german = template(pack, "de")
    words = [line["text"] for line in lines(german)]
    assert (f"Fallgedächtnis: Nahe an Fall #{case['case']} an dieser Station (bestätigte Ursache laut Akte: "
            f"Kartonverschließer S1 · klemmendes Ventil; Behebung: Cleaned and lubricated the valve; 25 min).") in words
    assert any(w.startswith("Dasselbe Muster kam ") for w in words), words
    assert score(german, pack, "de")["passes"] and localize(pack, "de")["untranslated"] == []

    # Pure: a case confirmed at or after the episode opened is left out of the pack, whatever the view holds.
    view = {"cases": [dict(case, opened_at=first["recorded_at"], confirmed_at=full["recorded_at"])],
            "similar_episodes": [], "recurrence": None}
    assert explanation.build_pack(full, pack["evidence"], [], None, [], cases=view)["case_matches"] == []


def lines_of(detail):
    return [line["text"] for line in lines(detail["explanation"])]


# ---- Opening the incident -----------------------------------------------------------------------------------------

def test_opening_the_incident_shows_the_explanation_and_its_citations_open_the_evidence(tmp_path, model_dir):
    workflow, [detail] = explained(tmp_path, load_scenario("air-leak"), model_dir)
    with application(workflow.evidence_path, workflow.path, workspace_config=workspace(ENDPOINTS),
                     procedure_catalog=tmp_path / "p.json", inference_path=tmp_path / "inferences.sqlite",
                     explanations=True) as url:
        shown = get(url, f"/api/incidents/{detail['id']}")
        assert shown["explanation"] == detail["explanation"] and shown["evidence_pack"] == detail["evidence_pack"]
        for item in shown["evidence_pack"]["evidence"]:
            report = get(url, item["url"])["report"]
            assert (report["signal"], report["decoded_datavalue"]["value"]) == (item["signal"], item["value"])
        playwright()
        run_check("explanation-check.cjs", url, detail["id"])


def test_the_server_builds_the_pack_of_a_new_fault_episode(tmp_path):
    evidence, catalog = tmp_path / "evidence.sqlite", tmp_path / "p.json"
    catalog.write_text(json.dumps(procedure_catalog(ENDPOINTS)))
    record(evidence, load_scenario("air-leak"))
    with application(evidence, tmp_path / "workflow.sqlite", workspace_config=workspace(ENDPOINTS),
                     procedure_catalog=catalog, inference_path=tmp_path / "inferences.sqlite",
                     baseline=healthy_bands(), explanations=True) as url:
        while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
            pass
        [fault] = [i for i in get(url)["incidents"] if i["kind"] == "fault"]
        wait_for(lambda: get(url, f"/api/incidents/{fault['id']}")["evidence_pack"], 60)
        shown = get(url, f"/api/incidents/{fault['id']}")
        assert shown["explanation"]["writer"] == "template" and shown["evidence_pack"]["procedure"]["id"] == (
            "fiktiv-erstpruefung")
