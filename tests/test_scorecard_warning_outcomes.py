"""The scorecard's warning outcomes (#88, spec #83): warning episodes counted by how a person closed them (fixed,
false warning, sensor issue, change of operation, other) or still open, beside the simulated false-warning rate per
healthy hour, labelled apart. Stops and warning lead times come from fault reports only: a record that took over a
warning episode (ADR 0008) is one warned stop with its lead time; a stop after a closed warning episode is one
false-warning close plus one stop. Nothing retunes from the counts.

Tested at the public dashboard HTTP boundary, with the fake forecaster at the Chronos seam, as the warning-episode
tests do.
"""

from datetime import datetime, timedelta, timezone
from urllib.request import urlopen

from embodiq.fault_scenarios import load_scenario
from embodiq.store import utc_now
from embodiq.truth import TruthStore
from test_healthy_baseline import wait_for
from test_incidents import get
from test_stop_takeover import incident, incidents, stop
from test_tspulse import Cell
from test_warning_episodes import close, detail, opened, rising, served

OUTCOME_LABELS = ("Closed · Fixed", "Closed · False warning", "Closed · Sensor issue",
                  "Closed · Change of operation", "Closed · Other", "Still open")


def truth_store(path):
    """The truth store of a healthy run that began two minutes ago: the fixtures' reports are received from a minute
    ago, so all fall inside the run, which ends when the test ends it."""
    began = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
    times = iter([began])
    store = TruthStore(path, clock=lambda: next(times, None) or utc_now())
    return store, store.start_run(load_scenario("healthy"), seed=48, run_seconds=60)


def stopped(path):
    """The pusher stops on fault 104 (`stop`), received half a minute ago: after the fixtures' reports, inside the
    run."""
    stop(path, start=datetime.now(timezone.utc) - timedelta(seconds=30))


def sealer_rising(path):
    """The sealer slows like `rising`'s pusher, reported from a minute ago: an early warning on a second station."""
    sealer = Cell(path, station="sealer")
    for index in range(20):
        sealer.healthy(index)
    for index in range(1, 16):
        sealer.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, LineSpeed=20.0)
    sealer.close()


def both_methods(url, episode):
    """The early-warning inferences a warning episode rests on, once both methods (straight line, Chronos seam)
    warned."""
    return wait_for(lambda: len(found := detail(url, episode)["warning"]["inferences"]) == 2 and found, 30)


def section(card):
    [found] = [s for s in card["sections"] if s["id"] == "warning-outcomes"]
    return found


def values(found):
    return {m["label"]: m["value"] for m in found["measures"]}


def test_the_scorecard_counts_warning_episodes_by_close_outcome(tmp_path):
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        sealer_rising(evidence)
        with served(tmp_path, evidence, truth_path=truth_path) as url:
            episodes = {e["source"]: e for e in opened(url, 2)}
            close(url, episodes["pusher-sim"], outcome="false_warning")
            truth.end_run(run)
            card = get(url, "/api/scorecard")

    shown = values(section(card))
    assert {label: shown[label] for label in OUTCOME_LABELS} == {
        "Closed · Fixed": 0, "Closed · False warning": 1, "Closed · Sensor issue": 0,
        "Closed · Change of operation": 0, "Closed · Other": 0, "Still open": 1}
    assert shown["Warning episodes"] == 2


def test_beside_the_outcomes_the_simulated_false_warning_rate_per_healthy_hour_is_shown_labelled_apart(tmp_path):
    """The run is healthy throughout (no injected fault), so every early warning is false on simulation and every
    hour of the run is a healthy hour. The rate is measured on this simulated run; the level and the budget it was
    tuned to are settings; the outcomes are what people recorded. Each says which it is."""
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        sealer_rising(evidence)
        with served(tmp_path, evidence, truth_path=truth_path) as url:
            episodes = opened(url, 2)
            warned = [w for e in episodes for w in both_methods(url, e)]
            truth.end_run(run)
            card = get(url, "/api/scorecard")
            with urlopen(url + "/scorecard") as response:
                page = response.read().decode()

    found = section(card)
    shown = values(found)
    ran = card["run"]
    # 48 machine hours in 60 s: 2880 machine seconds per second of the run.
    hours = (datetime.fromisoformat(ran["ended_at"]) - datetime.fromisoformat(ran["started_at"])).total_seconds() \
        * 2880 / 3600
    trend = sum(w["model"]["id"] == "straight-line-trend" for w in warned)
    chronos = sum(w["model"]["id"] == "fake-forecaster" for w in warned)
    assert trend == chronos == 2  # each method warned once on each station
    assert shown["Healthy hours (simulated, this run)"] == round(hours, 2)
    assert shown["False early warnings · straight-line trend (simulated, this run)"] == trend
    assert shown["False early warnings · Chronos (simulated, this run)"] == chronos
    assert shown["False early warnings per healthy hour · straight-line trend (simulated, this run)"] == round(
        trend / hours, 4)
    assert shown["False early warnings per healthy hour · Chronos (simulated, this run)"] == round(chronos / hours, 4)
    # The settings beside them, each labelled a setting: the level each method opens at, and the budget.
    assert shown["Early-warning level · straight-line trend (configured)"] == 0.5
    assert shown["Early-warning level · Chronos (configured)"] == 0.5
    assert shown["False-warning budget per healthy hour (configured)"] == 0.025
    # Labelled apart: people's outcomes say "recorded by people", the rate "simulated", the settings "configured".
    for label in OUTCOME_LABELS:
        assert "simulated" not in label and "configured" not in label
    assert "recorded by people" in found["note"] and "simulated" in found["note"]
    assert "Warning episodes: close outcomes beside the simulated false-warning rate" in page
    assert "False early warnings per healthy hour · straight-line trend (simulated, this run)" in page


def test_a_record_that_took_over_its_warning_episode_counts_once_as_one_warned_stop_with_its_lead_time(tmp_path):
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        with served(tmp_path, evidence, truth_path=truth_path) as url:
            [episode] = opened(url)
            stopped(evidence)
            wait_for(lambda: [i for i in incidents(url) if i["id"] == episode["id"] and i["kind"] == "fault"], 30)
            warned = incident(url, episode["id"])["warned"]
            truth.end_run(run)
            card = get(url, "/api/scorecard")

    found = section(card)
    shown = values(found)
    # Not a warning episode any more: no outcome, not still open.
    assert shown["Warning episodes"] == 0 and shown["Still open"] == 0
    assert all(shown[label] == 0 for label in OUTCOME_LABELS)
    # One stop, from its fault report, warned, with the lead time the record shows ("Warned N h ahead").
    assert warned["lead_hours"] > 0
    assert shown["Stops (fault reports)"] == 1
    assert shown["Warned stops (a warning episode was open at the stop)"] == 1
    assert shown["Stops after a closed warning episode"] == 0
    assert shown["Median warning lead to the stop (from fault reports)"] == warned["lead_hours"]
    [row] = found["rows"]
    assert (row["incident_episode"], row["station"], row["warning"], row["lead_hours"]) == (
        episode["id"], "pusher-sim", "Warning episode open at the stop (the same record)", warned["lead_hours"])


def test_a_stop_after_a_closed_warning_counts_as_one_false_warning_close_plus_one_stop(tmp_path):
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        with served(tmp_path, evidence, truth_path=truth_path) as url:
            [episode] = opened(url)
            close(url, episode, outcome="false_warning")
            stopped(evidence)
            [fault] = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
            truth.end_run(run)
            card = get(url, "/api/scorecard")

    found = section(card)
    shown = values(found)
    assert shown["Warning episodes"] == 1 and shown["Closed · False warning"] == 1 and shown["Still open"] == 0
    assert shown["Stops (fault reports)"] == 1
    assert shown["Warned stops (a warning episode was open at the stop)"] == 0
    assert shown["Stops after a closed warning episode"] == 1
    assert shown["Median warning lead to the stop (from fault reports)"] is None
    [row] = found["rows"]
    assert (row["incident_episode"], row["warning"], row["lead_hours"], row["prior_warning"]) == (
        fault["id"], "Warning episode closed before the stop · False warning", None, episode["id"])


def test_recording_outcomes_changes_no_level_threshold_or_rate(tmp_path):
    """Spec #83: nothing retunes automatically from the close counts. Closing warnings (one false warning, one fixed
    with its confirmed cause) changes only the outcome counts; the levels, budget and simulated rate stay, and the
    next early warning opens at the same level, by the same model versions."""
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        sealer_rising(evidence)
        with served(tmp_path, evidence, truth_path=truth_path) as url:
            episodes = {e["source"]: e for e in opened(url, 2)}
            first = both_methods(url, episodes["pusher-sim"])
            truth.end_run(run)
            before = values(section(get(url, "/api/scorecard")))
            close(url, episodes["pusher-sim"], outcome="false_warning")
            known = detail(url, episodes["sealer-sim"])["known_causes"]
            close(url, episodes["sealer-sim"], outcome="fixed", confirmed_cause={
                "causes": [{"known_cause": known[0]["id"]}], "fix": "Tightened the fitting", "time_taken_minutes": 10})
            after = values(section(get(url, "/api/scorecard")))
            # After the run: the pusher's forecast clears, then it slows again and a new early warning opens.
            pusher = Cell(evidence, start=datetime.now(timezone.utc) + timedelta(seconds=1))
            pusher.machine_clock += timedelta(hours=20)
            for index in range(40):
                pusher.healthy(index)
            for index in range(1, 16):
                pusher.sample(Running=True, FaultCode=0, StrokeTime=451.0 + 30 * index, InletPressure=5.2,
                              LineSpeed=20.0)
            pusher.close()
            later = wait_for(lambda: [w for w in opened(url, 3) if w["status"] == "open"], 30)
            again = both_methods(url, later[0])
            last = values(section(get(url, "/api/scorecard")))

    changed = {label for label in before if before[label] != after[label]}
    assert changed == {"Closed · False warning", "Closed · Fixed", "Still open"}
    assert (after["Closed · False warning"], after["Closed · Fixed"], after["Still open"]) == (1, 1, 0)
    settings = [label for label in before if "(configured)" in label or "(simulated, this run)" in label]
    assert len(settings) == 8 and all(last[label] == before[label] for label in settings)
    assert before["Early-warning level · straight-line trend (configured)"] == 0.5
    # The new early warning: the same models at the same versions (a level change would be a new version).
    assert sorted((w["model"]["id"], w["model"]["version"]) for w in again) == sorted(
        (w["model"]["id"], w["model"]["version"]) for w in first)
