"""Live wording within the run deadline (#59): an explanation run words only the site's language (one request of
about 50 s on the demo Mac, not one per language); another language is worded on request. A language the local
model did not word in time shows the template labelled as a fallback, with the reason, never as if the model had
not been asked. Tested at the HTTP boundary with a fake local model runtime."""
from contextlib import ExitStack
import time

from embodiq.fault_scenarios import load_scenario
from embodiq.packaging_demo import workspace
from test_agent_runs import completion, provider, wait_run
from test_incident_explanation import ENDPOINTS, explained
from test_incidents import application, get, post
from test_model_explanation import http_answer, in_german, model_dir  # noqa: F401 (fixture)


def served(tmp_path, model_dir, respond, scenario="air-leak", language="de", **limits):
    workflow, faults = explained(tmp_path, load_scenario(scenario), model_dir)
    stack = ExitStack()
    config, requests = stack.enter_context(provider(respond))
    url = stack.enter_context(application(
        workflow.evidence_path, workflow.path, workspace_config=workspace(ENDPOINTS),
        procedure_catalog=tmp_path / "p.json", inference_path=tmp_path / "inferences.sqlite", explanations=True,
        investigation_config=config | limits, language=language))
    return stack, url, faults, requests


def asked(requests):
    return [r for r in requests if r["max_tokens"] != 1]


def test_a_run_words_only_the_site_language_and_another_language_on_request(tmp_path, model_dir):
    stack, url, [fault], requests = served(tmp_path, model_dir, http_answer())
    with stack:
        run = wait_run(url, post(url, f"/api/incidents/{fault['id']}/investigations",
                                 {"version": fault["version"]})["id"])
        german, english = get(url, f"/api/incidents/{fault['id']}"), get(url, f"/api/incidents/{fault['id']}?lang=en")
        live = len(asked(requests))
        # The viewer asks for English: one more run, one more request, in English only.
        again = wait_run(url, post(url, f"/api/incidents/{fault['id']}/investigations",
                                   {"version": fault["version"], "language": "en"})["id"])
        worded = get(url, f"/api/incidents/{fault['id']}?lang=en")
        kept = get(url, f"/api/incidents/{fault['id']}")
    assert live == 1 and in_german(asked(requests)[0]["messages"])
    assert run["status"] == "completed" and set(run["result"]["languages"]) == {"de"}
    assert german["explanation"]["writer"] == "model"
    # Not worded yet in English: the template, labelled as the template (the model was not asked), no fallback.
    assert (english["explanation"]["writer"], english["explanation"]["fallback"]) == ("template", None)
    assert len(asked(requests)) == 2 and not in_german(asked(requests)[1]["messages"])
    assert again["status"] == "completed" and set(again["result"]["languages"]) == {"en"}
    assert worded["explanation"]["writer"] == "model" and worded["explanation"]["language"] == "en"
    # The German wording stays.
    assert kept["explanation"]["writer"] == "model" and kept["explanation"]["language"] == "de"


def test_a_language_outside_the_site_choices_is_refused(tmp_path, model_dir):
    stack, url, [fault], _ = served(tmp_path, model_dir, http_answer())
    with stack:
        for body in ({"version": fault["version"], "language": "fr"}, {"version": fault["version"], "language": 1}):
            try:
                post(url, f"/api/incidents/{fault['id']}/investigations", body)
            except Exception as error:  # urllib HTTPError
                assert getattr(error, "code", None) == 400
            else:
                raise AssertionError("an unknown language was accepted")


def test_the_local_model_is_a_setting_the_command_line_overrides(tmp_path):
    """The default local model is configuration (#59): EMBODIQ_MODEL, or --model on demo and dashboard, which wins.
    A runtime serving only Gemma: asking for Qwen fails before the walkthrough starts, naming Qwen."""
    import os
    import subprocess
    import sys
    from embodiq.local_model import DEFAULT_MODEL, settings
    assert settings({})["model"] == DEFAULT_MODEL
    assert settings({"EMBODIQ_MODEL": "qwen3-4b-instruct-2507"})["model"] == "qwen3-4b-instruct-2507"
    with provider(lambda body, number: (200, completion({"content": "OK"}))) as (config, _):
        environment = os.environ | {"EMBODIQ_MODEL_URL": config["base_url"], "EMBODIQ_MODEL": "gemma-4-e4b"}
        done = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--live-investigation", "--duration", "1",
                               "--model", "qwen3-4b-instruct-2507"], env=environment, capture_output=True,
                              text=True, timeout=60)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "does not serve qwen3-4b-instruct-2507-q4_k_m" in done.stderr


def test_a_run_that_misses_its_deadline_in_the_queue_shows_the_template_labelled_as_a_fallback(tmp_path, model_dir):
    """One model slot and a 3 s run deadline: the second episode's run waits behind a slow first request and misses
    its deadline before the model is asked. Its explanation is the template, labelled with the reason, in the site's
    language."""
    def respond(body, number):
        if body["max_tokens"] == 1:
            return 200, completion({"content": "OK"})
        time.sleep(4)
        return http_answer()(body, number)
    stack, url, faults, requests = served(tmp_path, model_dir, respond, scenario="full-story",
                                          max_concurrent=1, deadline_seconds=3)
    first, second = faults[:2]
    with stack:
        runs = [post(url, f"/api/incidents/{f['id']}/investigations", {"version": f["version"]})
                for f in (first, second)]
        runs = [wait_run(url, run["id"]) for run in runs]
        shown = [get(url, f"/api/incidents/{f['id']}")["explanation"] for f in (first, second)]
        english = get(url, f"/api/incidents/{second['id']}?lang=en")["explanation"]
        run_en = get(url, f"/api/investigations/{runs[1]['id']}?lang=en")
    assert [run["status"] for run in runs] == ["failed", "failed"]
    # The run's error in the site's language (#104), English when asked.
    assert runs[1]["error"].startswith("Zeitlimit der Untersuchung überschritten")
    assert run_en["error"].startswith("Investigation deadline exceeded")
    assert len(asked(requests)) == 1  # the second episode's model was never asked
    for explanation in shown:
        assert explanation["writer"] == "template" and explanation["language"] == "de"
        assert explanation["fallback"]["failed"] == ["model_run"]
    assert "nicht rechtzeitig" in shown[1]["fallback"]["reason"]
    # The other language was not asked for: the template, with no fallback label.
    assert (english["writer"], english["fallback"]) == ("template", None)


def test_one_model_slot_by_default_so_waiting_for_it_does_not_count_against_a_request_timeout(tmp_path, model_dir):
    """The local runtime answers one request at a time (Ollama, OLLAMA_NUM_PARALLEL=1). With one investigator slot
    (the default, owner decision 2026-11-22) the second run waits for the slot, not inside the runtime, so its 3.5 s
    request time-out covers only its own 2 s answer. With two slots it would wait 2 s inside the runtime first."""
    import threading
    serial = threading.Lock()

    def respond(body, number):
        if body["max_tokens"] == 1:
            return 200, completion({"content": "OK"})
        with serial:
            time.sleep(2)
            return http_answer()(body, number)
    stack, url, faults, requests = served(tmp_path, model_dir, respond, scenario="full-story",
                                          request_timeout=3.5, deadline_seconds=60)
    first, second = faults[:2]
    with stack:
        limits = get(url, "/api/agents")["limits"]
        runs = [post(url, f"/api/incidents/{f['id']}/investigations", {"version": f["version"]})
                for f in (first, second)]
        runs = [wait_run(url, run["id"]) for run in runs]
        shown = [get(url, f"/api/incidents/{f['id']}")["explanation"] for f in (first, second)]
    assert [run["status"] for run in runs] == ["completed", "completed"], [run["error"] for run in runs]
    assert limits["max_concurrent"] == 1
    assert [e["writer"] for e in shown] == ["model", "model"]


def test_model_concurrency_is_a_setting(tmp_path):
    import pytest
    from embodiq.agent import Investigations
    from embodiq.local_model import settings
    from embodiq.workflow import Workflow
    assert settings({})["max_concurrent"] == 1
    assert settings({"EMBODIQ_MODEL_CONCURRENCY": "2"})["max_concurrent"] == 2
    for bad in ("0", "x", "9"):
        with pytest.raises(ValueError):
            settings({"EMBODIQ_MODEL_CONCURRENCY": bad})
    workflow = Workflow(tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite")
    assert Investigations(workflow, {"model": "gemma-4-e4b", "max_concurrent": 2}).limits["max_concurrent"] == 2
    assert Investigations(workflow, {"model": "gemma-4-e4b"}).limits["max_concurrent"] == 1
