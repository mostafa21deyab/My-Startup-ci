"""The scorecard through the dashboard: hidden until the run ends, then each injected fault against the incident
episodes Embodiq opened (measured values only)."""

from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from embodiq.fault_scenarios import load_scenario
from embodiq.store import Store, utc_now
from embodiq.truth import TruthStore
from test_incidents import application, get, post, report

SEALER_LEAK = {"id": "A2", "cause": "A", "station": "sealer", "component": "fitting S1-F1", "onset_hours": 30}


def status(url, route):
    try:
        with urlopen(url + route) as response:
            return response.status
    except HTTPError as error:
        return error.code


def test_the_scorecard_is_hidden_until_the_run_ends_then_scores_each_injected_fault(tmp_path):
    evidence, workflow, truth_path = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite", tmp_path / "truth.sqlite"
    scenario = load_scenario("air-leak")
    with application(evidence, workflow, truth_path=truth_path) as url:
        assert {status(url, r) for r in ("/scorecard", "/api/scorecard")} == {404}  # no run yet
        with TruthStore(truth_path) as truth:
            run = truth.start_run(scenario, seed=46, run_seconds=60)
            truth.fault_began(run, scenario["faults"][0], machine_hours=10.0)
            store = Store(evidence)
            report(store, 0, source="pusher-sim", at=utc_now())
            report(store, 104, source="pusher-sim", at=utc_now())  # the pusher's fault 104
            report(store, 7, source="infeed-sim", at=utc_now())  # an incident episode no injected fault explains
            truth.fault_began(run, SEALER_LEAK, machine_hours=30.0)  # never shown as an incident episode
            store.close()
            post(url, "/api/incidents/sync", {})
            assert {status(url, r) for r in ("/scorecard", "/api/scorecard")} == {404}  # the run is live
            truth.end_run(run)
        incidents = {i["source"]: i for i in get(url)["incidents"]}
        card = get(url, "/api/scorecard")
        with urlopen(url + "/scorecard") as response:
            page = response.read().decode()

    assert card["run"]["fault_scenario"] == "air-leak" and card["run"]["seed"] == 46
    [section] = [s for s in card["sections"] if s["id"] == "incident-episodes"]
    assert section["id"] == "incident-episodes"
    detected, missed = section["rows"]
    assert (detected["fault"], detected["result"], detected["incident_episode"], detected["incident_title"]) == (
        "A1", "Detected", incidents["pusher-sim"]["id"], "Fault code 104 reported")
    assert detected["began_machine_hours"] == 10.0 and detected["hours_to_incident"] >= 0
    assert (missed["fault"], missed["known_cause"], missed["component"], missed["result"]) == (
        "A2", "sealer · fitting leak", "fitting S1-F1", "Missed")
    assert missed["incident_episode"] is None and missed["hours_to_incident"] is None
    assert {m["label"]: m["value"] for m in section["measures"]} == {
        "Injected faults": 2, "Detected as an incident episode": 1, "Missed": 1,
        "Incident episodes with no injected fault": 1}
    assert "Missed" in page and "fitting S1-F1" in page and "<script" not in page


def test_a_dashboard_without_a_truth_store_has_no_scorecard(tmp_path):
    with application(tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite") as url:
        assert {status(url, r) for r in ("/scorecard", "/api/scorecard")} == {404}
