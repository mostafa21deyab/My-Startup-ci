"""Confirmed causes recorded at incident resolution, through the public local HTTP application.

A confirmed cause is a human record (glossary): the known cause(s) or "Other" free text, the fix, the time taken, the
name and the time. It is kept in the team workflow store apart from observations and inferences (ADR 0001), and a
mistaken one is corrected by a new linked record, never overwritten."""

from datetime import datetime, timezone
from urllib.error import HTTPError

import pytest

from embodiq.store import Store
from test_incidents import application, get, post, report

PUSHER = {"assets": [{"source": "pusher-sim", "endpoint": "local", "name": "Pusher P1", "demo": True,
                      "response_team": "Packaging cell response (demo)"}]}


def pusher_incident(tmp_path, source="pusher-sim"):
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    store = Store(path)
    report(store, 104, source=source)
    store.close()
    return path, workflow


def opened(url):
    [incident] = post(url, "/api/incidents/sync", {})["incidents"]
    return get(url, f"/api/incidents/{incident['id']}")


def test_a_pusher_incident_offers_the_known_causes_of_its_station_and_the_shared_air_line(tmp_path):
    path, workflow = pusher_incident(tmp_path)
    with application(path, workflow, workspace_config=PUSHER) as url:
        detail = opened(url)
    assert [cause["name"] for cause in detail["known_causes"]] == [
        "Pusher P1 · fitting leak", "Pusher P1 · extended end sensor dead or shifted", "Pusher P1 · guide friction",
        "Air line · compressor pressure drop", "Pusher P1 · valve sticking"]
    assert detail["confirmed_cause"] is None and detail["confirmed_cause_history"] == []


def resolve(url, detail, actor="Technician Bo", note="Replaced the part; cell running", **body):
    return post(url, f"/api/incidents/{detail['id']}/transition",
                {"version": detail["version"], "actor": actor, "status": "resolved", "note": note, **body})


def test_resolving_records_known_and_other_causes_with_the_fix_time_taken_name_and_time(tmp_path):
    path, workflow = pusher_incident(tmp_path)
    with application(path, workflow, workspace_config=PUSHER) as url:
        detail = opened(url)
        before = datetime.now(timezone.utc)
        resolved = resolve(url, detail, confirmed_cause={
            "causes": [{"known_cause": "pusher:A"}, {"other": "  Tube chafed on the guard  "}],
            "fix": "Replaced fitting and tube", "time_taken_minutes": 40})
    assert resolved["status"] == "resolved" and resolved["resolution_note"] == "Replaced the part; cell running"
    record = resolved["confirmed_cause"]
    assert record["causes"] == [
        {"known_cause": "pusher:A", "cause": "A", "station": "pusher", "name": "Pusher P1 · fitting leak"},
        {"other": "Tube chafed on the guard", "name": "Other: Tube chafed on the guard"}]
    assert (record["fix"], record["time_taken_minutes"]) == ("Replaced fitting and tube", 40)
    assert record["recorded_by"] == "Technician Bo"
    assert before <= datetime.fromisoformat(record["recorded_at"]) <= datetime.now(timezone.utc)
    assert (record["corrects"], record["corrected_by"], record["current"]) == (None, None, True)
    assert resolved["confirmed_cause_history"] == [record]
    assert resolved["activity"][0]["action"] == "confirmed cause recorded"


def refused(call):
    with pytest.raises(HTTPError) as error:
        call()
    return error.value.code


def test_resolving_with_no_cause_found_keeps_the_actor_and_note_rules_and_bad_causes_are_refused(tmp_path):
    path, workflow = pusher_incident(tmp_path)
    good = {"causes": [{"known_cause": "pusher:A"}], "fix": "Replaced fitting", "time_taken_minutes": 30}
    with application(path, workflow, workspace_config=PUSHER) as url:
        detail = opened(url)
        assert refused(lambda: resolve(url, detail, note=" ", confirmed_cause=good)) == 400
        assert refused(lambda: resolve(url, detail, actor=" ", confirmed_cause=good)) == 400
        for bad in ({"known_cause": "sealer:A"}, {"known_cause": "pusher:Z"}, {"other": " "}, {"other": "x" * 201},
                    {"known_cause": "pusher:A", "other": "both"}, "pusher:A"):
            assert refused(lambda: resolve(url, detail, confirmed_cause=good | {"causes": [bad]})) == 400, bad
        for bad in ({"causes": []}, {"causes": [{"known_cause": "pusher:A"}] * 2}, {"fix": ""},
                    {"time_taken_minutes": 0}, {"time_taken_minutes": 2.5}, {"time_taken_minutes": True}):
            assert refused(lambda: resolve(url, detail, confirmed_cause=good | bad)) == 400, bad
        assert refused(lambda: resolve(url, detail, confirmed_cause={"causes": good["causes"]})) == 400
        assert refused(lambda: post(url, f"/api/incidents/{detail['id']}/transition", {
            "version": detail["version"], "actor": "Bo", "status": "acknowledged", "confirmed_cause": good})) == 400
        unchanged = get(url, f"/api/incidents/{detail['id']}")
        assert (unchanged["version"], unchanged["status"], unchanged["confirmed_cause_history"]) == (
            detail["version"], "open", [])
        resolved = resolve(url, detail, note="Checked fittings, valve and sensor; nothing found")
    assert (resolved["status"], resolved["resolution_note"]) == (
        "resolved", "Checked fittings, valve and sensor; nothing found")
    assert resolved["confirmed_cause"] is None and resolved["confirmed_cause_history"] == []


def test_an_incident_outside_the_packaging_cell_has_no_known_causes_but_takes_other(tmp_path):
    path, workflow = pusher_incident(tmp_path, source="line-a")
    with application(path, workflow) as url:
        detail = opened(url)
        assert detail["known_causes"] == []
        resolved = resolve(url, detail, confirmed_cause={"causes": [{"other": "Motor cable loose"}],
                                                         "fix": "Tightened terminal", "time_taken_minutes": 15})
    assert [cause["name"] for cause in resolved["confirmed_cause"]["causes"]] == ["Other: Motor cable loose"]


def correct(url, detail, corrects, confirmed, actor="Planner Cy", reason="Leak test passed; header pressure was low"):
    return post(url, f"/api/incidents/{detail['id']}/confirmed-cause", {
        "version": detail["version"], "actor": actor, "corrects": corrects, "reason": reason,
        "confirmed_cause": confirmed})


def test_a_correction_is_a_new_linked_record_the_original_stays_readable_and_the_latest_is_current(tmp_path):
    path, workflow = pusher_incident(tmp_path)
    leak = {"causes": [{"known_cause": "pusher:A"}], "fix": "Replaced fitting", "time_taken_minutes": 30}
    drop = {"causes": [{"known_cause": "air-line:D"}], "fix": "Serviced compressor", "time_taken_minutes": 90}
    with application(path, workflow, workspace_config=PUSHER) as url:
        detail = opened(url)
        assert refused(lambda: correct(url, detail, 1, drop)) == 409  # nothing recorded yet
        resolved = resolve(url, detail, confirmed_cause=leak)
        original = resolved["confirmed_cause"]
        assert refused(lambda: correct(url, detail, original["id"], drop)) == 409  # stale incident version
        assert refused(lambda: correct(url, resolved, original["id"], drop, reason=" ")) == 400
        corrected = correct(url, resolved, original["id"], drop)
        assert refused(lambda: correct(url, corrected, original["id"], leak)) == 409  # only the current one
        again = correct(url, corrected, corrected["confirmed_cause"]["id"], drop | {"time_taken_minutes": 95},
                        reason="Time taken was 95 min")
        reopened = post(url, f"/api/incidents/{detail['id']}/transition",
                        {"version": again["version"], "actor": "Bo", "status": "open"})
        assert refused(lambda: resolve(url, reopened, confirmed_cause=leak)) == 409  # correct it instead
    first, second, third = again["confirmed_cause_history"]
    assert first == original | {"corrected_by": second["id"], "current": False}
    assert (second["corrects"], second["corrected_by"], second["current"]) == (first["id"], third["id"], False)
    assert [cause["name"] for cause in second["causes"]] == ["Air line · compressor pressure drop"]
    assert (second["recorded_by"], second["reason"]) == ("Planner Cy", "Leak test passed; header pressure was low")
    assert again["confirmed_cause"] == third
    assert (third["corrects"], third["current"], third["time_taken_minutes"]) == (second["id"], True, 95)
    assert [a["action"] for a in again["activity"][:2]] == ["confirmed cause corrected"] * 2


def test_case_memory_reads_the_current_confirmed_cause_of_each_incident_episode(tmp_path):
    """The read API case memory builds cases from: only incident episodes with a current confirmed cause."""
    from embodiq.workflow import Workflow
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    store = Store(path)
    for source in ("pusher-sim", "sealer-sim", "line-a"):
        report(store, 104, source=source)
    store.close()
    leak = {"causes": [{"known_cause": "pusher:A"}], "fix": "Replaced fitting", "time_taken_minutes": 30}
    with application(path, workflow) as url:
        by_source = {i["source"]: i for i in post(url, "/api/incidents/sync", {})["incidents"]}
        pusher = resolve(url, by_source["pusher-sim"], confirmed_cause=leak)
        corrected = correct(url, pusher, pusher["confirmed_cause"]["id"], leak | {"fix": "Replaced fitting and tube"})
        resolve(url, by_source["sealer-sim"], note="Nothing found")
    reader = Workflow(path, workflow)
    assert reader.confirmed_cause(pusher["id"]) == corrected["confirmed_cause"]
    assert reader.confirmed_cause_history(pusher["id"]) == corrected["confirmed_cause_history"]
    assert reader.confirmed_cause(by_source["sealer-sim"]["id"]) is None
    assert reader.confirmed_cause(by_source["line-a"]["id"]) is None
    [case] = reader.confirmed_incidents()
    assert case["incident"]["id"] == pusher["id"] and case["incident"]["status"] == "resolved"
    assert case["confirmed_cause"]["fix"] == "Replaced fitting and tube"
    assert Workflow(path, tmp_path / "none.sqlite").confirmed_incidents() == []
