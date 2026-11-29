"""Owner decision 2026-11-22 (#43): an explanation run on a fault incident episode claims its investigator queue place
only once the episode's evidence pack exists, so a queue that fills while packs are built cannot use up the
episode's single automatic attempt (ADR 0003 unchanged: the attempt is still spent before dispatch). A claim that is
still rejected shows the template labelled as a fallback, with the reason, never unlabelled.

Seam: the dashboard's HTTP API (automatic watch mode, explanations on) with a fake local model runtime; packs are
built by the server's own explanation worker about 1 s after each episode opens."""
from contextlib import closing
from threading import Event
import time
from urllib.error import HTTPError

import pytest

from embodiq.inferences import written_explanation
from embodiq.store import Store, utc_now
from embodiq.workflow import WorkflowError
from test_agent_runs import completion, provider, wait_run
from test_incidents import application, get, post, report
from test_operations_loop import CONFIG, live_fault


def eventually(predicate, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(.03)
    raise AssertionError("HTTP state did not converge")


def served(tmp_path, respond, **limits):
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    store = Store(path)
    return path, workflow, store, lambda config: application(
        path, workflow, workspace_config=CONFIG, inference_path=tmp_path / "inferences.sqlite", explanations=True,
        investigation_config=config | {"max_pending": 1, "max_concurrent": 1} | limits)


def runtime(release):
    """A fake runtime: the first explanation request waits for `release`; every answer is not JSON, so the writer
    shows the template labelled "rejected by the check" (the model was asked)."""
    def respond(body, number):
        if body["max_tokens"] == 1:
            return 200, completion({"content": "OK"})
        if number == 1:
            release.wait(10)
        return 200, completion({"content": "not json"})
    return respond


def pack_of(url, incident_id):
    return get(url, f"/api/incidents/{incident_id}").get("evidence_pack")


def first_run_holding_the_queue(url, store):
    """A manual run on a first fault episode (once its pack exists) that holds the only queue place."""
    post(url, "/api/incidents/sync", {})
    live_fault(store)
    first = eventually(lambda: [i for i in post(url, "/api/incidents/sync", {})["incidents"] if i["kind"] == "fault"])[0]
    eventually(lambda: pack_of(url, first["id"]))
    detail = get(url, f"/api/incidents/{first['id']}")
    return post(url, f"/api/incidents/{first['id']}/investigations", {"version": detail["version"]})


def next_episode(url, store):
    report(store, 0, at=utc_now())
    live_fault(store, 8)


def attempt(url):
    attempts = get(url, "/api/agents")["watch"]["attempts"]
    return attempts[0] if attempts else None


def test_an_automatic_run_claims_its_queue_place_only_once_the_evidence_pack_exists(tmp_path):
    release = Event()
    path, workflow, store, app = served(tmp_path, None)
    with closing(store), provider(runtime(release)) as (config, requests), app(config) as url:
        held = first_run_holding_the_queue(url, store)
        post(url, "/api/watch", {"enabled": True, "automatic": True, "limit": 5})
        next_episode(url, store)
        # The attempt is spent at once (ADR 0003), while the first run still holds the only queue place.
        spent = eventually(lambda: attempt(url))
        release.set()
        assert wait_run(url, held["id"])["status"] == "completed"
        # The episode's run is claimed once its pack exists, after the queue place freed: it runs, and the model
        # is asked.
        run_id = eventually(lambda: (attempt(url) or {}).get("run_id"))
        run = wait_run(url, run_id)
        final = attempt(url)
        explanation = get(url, f"/api/incidents/{spent['incident_id']}")["explanation"]
    assert run["status"] == "completed", run
    assert final["error"] is None, final
    assert explanation["fallback"]["failed"] == ["malformed"]  # the model was asked; its text was rejected
    assert len([r for r in requests if r["max_tokens"] != 1]) == 2


def test_a_rejected_claim_shows_the_template_labelled_with_the_reason(tmp_path):
    release = Event()
    path, workflow, store, app = served(tmp_path, None)
    with closing(store), provider(runtime(release)) as (config, requests), app(config) as url:
        held = first_run_holding_the_queue(url, store)
        post(url, "/api/watch", {"enabled": True, "automatic": True, "limit": 5})
        next_episode(url, store)
        # The queue is still full when the pack exists: the claim is rejected.
        refused = eventually(lambda: (a := attempt(url)) and a["error"] and a)
        explanation = get(url, f"/api/incidents/{refused['incident_id']}")["explanation"]
        release.set()
        wait_run(url, held["id"])
    assert "queue is full" in refused["error"]
    assert explanation["writer"] == "template"
    assert explanation["fallback"]["failed"] == ["model_run"]
    assert "queue is full" in explanation["fallback"]["reason"]
    assert len([r for r in requests if r["max_tokens"] != 1]) == 1  # never asked
    # The refusal is typed: the record says "not asked" in a code, not only in its words.
    record = written_explanation(tmp_path / "inferences.sqlite", refused["incident_id"])
    assert record["missed"] == "not_asked"


def test_a_full_queue_is_a_typed_refusal():
    from embodiq.agent import QueueFull
    refused = QueueFull()
    assert isinstance(refused, WorkflowError) and refused.status == 409
    assert str(refused) == "Investigation queue is full; try after active work finishes"


def test_a_manual_explanation_run_before_the_pack_exists_is_refused_without_a_queue_place(tmp_path):
    path, workflow, store, app = served(tmp_path, None, deadline_seconds=30)
    with closing(store), provider(runtime(Event())) as (config, requests), app(config) as url:
        post(url, "/api/incidents/sync", {})
        live_fault(store)
        first = [i for i in post(url, "/api/incidents/sync", {})["incidents"] if i["kind"] == "fault"][0]
        if pack_of(url, first["id"]):
            pytest.skip("pack built before the request (slow machine)")
        with pytest.raises(HTTPError) as refused:
            post(url, f"/api/incidents/{first['id']}/investigations", {"version": first["version"]})
        runs = get(url, "/api/agents")["runs"]
    assert refused.value.code == 409
    assert "evidence pack" in refused.value.read().decode()
    assert runs == []
