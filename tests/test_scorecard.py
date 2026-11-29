"""The scorecard through the dashboard: hidden until the run ends, then each injected fault against the incident
episodes Embodiq opened (measured values only)."""

import re
from urllib.error import HTTPError
from urllib.request import urlopen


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
    assert "Missed" in page and "fitting S1-F1" in page
    # The concept design's shared header needs ui.js (#102); every asset is the dashboard's own, nothing external.
    assert '<script src="/ui.js">' in page
    assert all(link.startswith("/") for link in re.findall(r'(?:src|href)="([^"]*)"', page)), page


def test_a_dashboard_without_a_truth_store_has_no_scorecard(tmp_path):
    with application(tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite") as url:
        assert {status(url, r) for r in ("/scorecard", "/api/scorecard")} == {404}


def test_an_air_line_fault_is_one_fault_detected_by_either_station_and_each_fault_keeps_its_own_episode(tmp_path):
    evidence, workflow, truth_path = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite", tmp_path / "truth.sqlite"
    scenario = load_scenario("full-story")
    a1, b1, _, _, d1, _ = scenario["faults"]
    with application(evidence, workflow, truth_path=truth_path) as url:
        with TruthStore(truth_path) as truth:
            run = truth.start_run(scenario, seed=47, run_seconds=60)
            store = Store(evidence)
            for source in ("pusher-sim", "sealer-sim"):
                report(store, 0, source=source, at=utc_now())
            truth.fault_began(run, a1, machine_hours=2.0)
            report(store, 104, source="pusher-sim", at=utc_now())  # A1's stop
            report(store, 0, source="pusher-sim", at=utc_now())
            truth.fault_repaired(run, "A1", machine_hours=10.0)
            truth.fault_began(run, b1, machine_hours=12.0)  # repaired without ever being shown
            truth.fault_repaired(run, "B1", machine_hours=14.0)
            truth.fault_began(run, d1, machine_hours=31.5)
            report(store, 104, source="sealer-sim", at=utc_now())  # the air line stops both stations at once
            report(store, 104, source="pusher-sim", at=utc_now())
            store.close()
            post(url, "/api/incidents/sync", {})
            truth.end_run(run)
        episodes = [i for i in reversed(get(url)["incidents"]) if i["kind"] == "fault"]
        card = get(url, "/api/scorecard")

    [section] = [s for s in card["sections"] if s["id"] == "incident-episodes"]
    assert [e["source"] for e in episodes] == ["pusher-sim", "sealer-sim", "pusher-sim"]
    rows = {row["fault"]: row for row in section["rows"]}
    assert (rows["A1"]["result"], rows["A1"]["incident_episode"]) == ("Detected", episodes[0]["id"])
    # B1 was repaired before the later pusher episode opened: that episode is not B1's.
    assert (rows["B1"]["result"], rows["B1"]["incident_episode"]) == ("Missed", None)
    # D1 is one fault: detected by the first episode on either station it stopped; the other is D1's too.
    assert (rows["D1"]["result"], rows["D1"]["incident_episode"]) == ("Detected", episodes[1]["id"])
    assert {m["label"]: m["value"] for m in section["measures"]} == {
        "Injected faults": 3, "Detected as an incident episode": 2, "Missed": 1,
        "Incident episodes with no injected fault": 0}


def test_the_writer_section_counts_a_queue_full_refusal_as_not_asked_like_its_label():
    """Found in the #60 rehearsal: the page labels a queue-full refusal "the local model was not asked", but the
    scorecard counted it as "model did not answer". Each path is counted as the page labels it, by the record's
    typed outcome (`missed`), never by matching its error text."""
    from embodiq.scorecard import writer_path

    def stored(missed, error, failed=("model_run",)):
        """A record as stored before J8: its fallback has a reason, no kind and no short detail."""
        return {"writer": "template", "error": error, "missed": missed, "explanation": {
            "writer": "template", "fallback": {"reason": f"The local model ...: {error}", "failed": list(failed)}}}
    refused = stored("not_asked", "Investigation queue is full; try after active work finishes")
    assert writer_path(refused)["code"] == "template_not_asked"
    # The same words in another error are not a queue-full refusal.
    assert writer_path(stored("did_not_answer", "queue is full"))["code"] == "template_no_answer"
    assert writer_path(stored("late", "Investigation deadline exceeded"))["code"] == "template_no_answer"
    assert writer_path(stored(None, None, ["numbers_units_ids"]))["code"] == "template_rejected"
    assert writer_path({"writer": "model", "explanation": {"writer": "model"}}) == {
        "code": "model_text", "label": "Model text"}
    assert writer_path(None) == {"code": "template", "label": "Template"}
    assert writer_path(None, "de") == {"code": "template", "label": "Vorlage"}
