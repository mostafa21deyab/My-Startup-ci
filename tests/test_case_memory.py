"""Case memory (#58): a new fault incident episode is compared with earlier ones on its station. A close case (an
episode with a confirmed cause) is a case match showing its cause, fix and time taken; a close episode resolved with
no cause found is a similar episode; a case match soon after that case's fix is a recurrence. Only what the team
had recorded before the new episode opened counts, and nothing reads the truth. Stored as "case_match"
inferences (ADR 0001), read through `for_incident`."""

from datetime import datetime, timedelta, timezone
import json
import re

from asyncua import ua
import pytest

from embodiq import case_memory
from embodiq.case_memory import FeatureBackend, Matcher, TSPulseBackend, calibrate, for_incident
from embodiq.fault_scenarios import parse_scenario
from embodiq.inferences import read_inferences, read_model
from embodiq.packaging import NAMESPACE, SIGNAL_TYPES, STATIONS, play
from embodiq.store import Store
from embodiq.workflow import Workflow
from test_evidence_browser import playwright, run_check
from test_incidents import application, get
from test_likely_causes import wait_for
from test_tspulse import HEALTH

INCIDENTS = case_memory.CALIBRATION_INCIDENTS  # as the demo calibrates: a few seconds
VALVE = "sealer:E"


@pytest.fixture(scope="module")
def memory():
    return calibrate(FeatureBackend(), INCIDENTS)


def valve_sticking(*onsets, machine_hours=40):
    """The sealer valve sticks at each onset (machine hours); maintenance resets the cell 2 h after each fault."""
    return parse_scenario({"name": "valves", "title": "Valve sticking", "machine_hours": machine_hours, "seed": 11,
                           "reset_hours": 2,
                           "faults": [{"id": f"F{n}", "cause": "E", "station": "sealer", "component": "test",
                                       "onset_hours": at, "ramp_hours": 2} for n, at in enumerate(onsets, 1)]})


class Recording:
    """Writes a played scenario to an evidence store in phases, as a collector would. Each phase's receive times
    start after the wall clock, so what the team records between phases comes before the next phase's episodes."""

    def __init__(self, tmp_path, scenario, run_seconds=60):
        self.evidence, self.inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
        self.samples = list(play(scenario, None, run_seconds))
        self.workflow = Workflow(self.evidence, tmp_path / "workflow.sqlite")
        self.machine_start = datetime.now(timezone.utc) - timedelta(days=3)
        self.last, self.done = {}, 0

    def until(self, machine_hours=None):
        """Record the samples up to `machine_hours` (all when None), open their incident episodes."""
        store = Store(self.evidence)
        received = datetime.now(timezone.utc) + timedelta(milliseconds=5)
        while self.done < len(self.samples) and (machine_hours is None
                                                 or self.samples[self.done]["machine_hours"] < machine_hours):
            sample = self.samples[self.done]
            machine = self.machine_start + timedelta(hours=sample["machine_hours"])
            received += timedelta(milliseconds=2)
            for station in sorted(STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
                endpoint = f"opc.tcp://127.0.0.1:4851/embodiq/{station}/"
                for signal, value in sample["stations"][station].items():
                    if self.last.get((station, signal)) == value:
                        continue
                    self.last[(station, signal)] = value
                    received += timedelta(microseconds=10)
                    store.observe(STATIONS[station]["source"], endpoint, NAMESPACE.format(station=station), signal,
                                  signal, ua.DataValue(ua.Variant(value, SIGNAL_TYPES[signal]),
                                                       SourceTimestamp=machine, ServerTimestamp=received),
                                  received.isoformat(), session_id="opc-session")
            self.done += 1
        store.close()
        while self.workflow.sync(2000)["sync"]["more"]:
            pass
        return self.episodes()

    def episodes(self):
        return [i for i in reversed(self.workflow.view()["incidents"]) if i["kind"] == "fault"]

    def match(self, memory):
        """Run case memory over every episode opened so far."""
        matcher = Matcher(self.workflow, self.evidence, self.inferences, memory)
        matcher.step((datetime.now(timezone.utc) + timedelta(hours=1)).isoformat())
        matcher.close()

    def resolve(self, incident, cause=VALVE, note="Valve cleaned", fix="Cleaned and lubricated the valve",
                minutes=25):
        body = {"version": self.workflow.detail(incident["id"])["version"], "actor": "Maintenance",
                "status": "resolved", "note": note}
        if cause:
            body["confirmed_cause"] = {"causes": [{"known_cause": cause}], "fix": fix, "time_taken_minutes": minutes}
        return self.workflow.transition(incident["id"], body)


def shown(recording, incident):
    return for_incident(recording.inferences, incident["id"])


def test_after_a_confirmed_cause_the_next_similar_episode_shows_the_case_match_with_cause_fix_and_time(
        tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.match(memory)
    assert shown(recording, first)["cases"] == []  # nothing on record yet
    recording.resolve(first)
    first, second = recording.until()
    recording.match(memory)
    view = shown(recording, second)
    [case] = view["cases"]
    case_number = recording.workflow.detail(first["id"])["confirmed_cause"]["id"]
    assert case["incident_id"] == first["id"] and case["case"] == case_number
    assert case["causes"] == ["Case sealer S1 · valve sticking"]
    assert case["fix"] == "Cleaned and lubricated the valve" and case["time_taken_minutes"] == 25
    assert view["counts"] == [{"name": "Case sealer S1 · valve sticking", "count": 1}] and view["disagree"] is False
    assert view["similar_episodes"] == []
    assert view["backend"]["id"] == "evidence-features" and view["fallback"] is True
    assert "setting" in view["label"] and "Simulated incidents, not a real factory" in view["measured"]


def test_a_case_match_soon_after_the_case_fix_is_flagged_as_a_recurrence(tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first)
    recording.until()
    recording.match(memory)
    second = recording.episodes()[1]
    recurrence = shown(recording, second)["recurrence"]
    # The cell recovered at machine hour 6.83 and the valve timed out again at 24.0 (this seed's simulation).
    assert recurrence["incident_id"] == first["id"] and recurrence["hours"] == pytest.approx(17.2, abs=0.2)
    assert recurrence["text"].startswith(f"Same pattern returned 17.2 machine hours after case #{recurrence['case']}")


def test_disagreeing_close_cases_are_all_listed_with_a_count_per_cause(tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4, 20, 36, machine_hours=52), run_seconds=80)
    first, second = recording.until(30)
    recording.resolve(first)
    recording.resolve(second, cause="sealer:C", fix="Cleaned the guide rail", minutes=40)
    third = recording.until()[2]
    recording.match(memory)
    view = shown(recording, third)
    assert sorted(case["incident_id"] for case in view["cases"]) == sorted([first["id"], second["id"]])
    assert sorted((c["name"], c["count"]) for c in view["counts"]) == [
        ("Case sealer S1 · guide friction", 1), ("Case sealer S1 · valve sticking", 1)]
    assert view["disagree"] is True


def test_a_resolution_with_no_cause_found_shows_later_only_as_a_similar_episode(tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first, cause=None, note="Restarted, no cause found")
    second = recording.until()[1]
    recording.match(memory)
    view = shown(recording, second)
    assert view["cases"] == [] and view["recurrence"] is None
    [similar] = view["similar_episodes"]
    assert similar["incident_id"] == first["id"] and similar["resolution_note"] == "Restarted, no cause found"


def test_only_what_was_confirmed_before_the_episode_opened_counts_and_no_truth_is_read(tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    second = recording.until()[1]
    recording.resolve(first)  # confirmed after the second episode opened: a later record
    recording.match(memory)
    view = shown(recording, second)
    assert view["cases"] == [] and view["similar_episodes"] == [] and view["recurrence"] is None

    corrected = Recording(tmp_path / "corrected", valve_sticking(4, 22))
    [first] = corrected.until(12)
    corrected.resolve(first, cause="sealer:C", fix="Cleaned the guide rail")
    second = corrected.until()[1]
    record = corrected.workflow.detail(first["id"])["confirmed_cause"]
    corrected.workflow.correct_confirmed_cause(first["id"], {
        "version": corrected.workflow.detail(first["id"])["version"], "actor": "Maintenance",
        "corrects": record["id"], "reason": "It was the valve",
        "confirmed_cause": {"causes": [{"known_cause": VALVE}], "fix": "Cleaned and lubricated the valve",
                            "time_taken_minutes": 25}})
    corrected.match(memory)
    [case] = shown(corrected, second)["cases"]
    assert case["causes"] == ["Case sealer S1 · guide friction"] and case["record"] == record["id"]

    stored = json.dumps([i["payload"] for i in read_inferences(corrected.inferences, kind="case_match")]).lower()
    stored = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<id>", stored)  # ids hold hex
    for word in ("valves", "injected", "scenario", "onset", "\"e\"", "f1", "f2", "truth"):
        assert word not in stored


def test_calibration_states_the_setting_and_measures_held_out_hits_and_misses_beside_the_baseline(memory):
    card = memory.card
    assert card["level"] == 0.1 and card["threshold"] > 0 and card["threshold"] == pytest.approx(memory.threshold, abs=1e-6)
    assert card["causes_calibrated"] == ["A", "B", "C", "D"] and "E" in card["causes_measured"]
    measured = card["measured"]
    model, baseline = measured["model"], measured["baseline"]
    assert model["incidents"] == baseline["incidents"] == card["test_incidents"]  # the same incidents
    for result in (model, baseline):
        assert result["hit"] + result["wrong"] + result["missed"] + result["no_match"] == result["incidents"]
        assert set(result["by_cause"]) == {"A", "B", "C", "D", "E"}
    # Regression bound, not a quality claim: quality is measured and reported (scorecard, notes), never asserted.
    # This only catches a broken pipeline (far below what the same seed gave when written).
    assert model["wrong_share"] < baseline["wrong_share"]
    assert measured["unfamiliar"]["model"]["incidents"] == model["by_cause"]["E"]["incidents"] > 0
    assert card["baseline"]["rule"].startswith("Same station and the same first signal")


def test_the_threshold_method_is_selected_on_the_calibration_incidents_only_blind_to_e_and_the_test_split(memory):
    card = memory.card
    selection = card["selection"]
    assert set(selection["candidates"]) == {"precision", "wrong-rate"}
    assert card["threshold_method"] == selection["method"] in selection["candidates"]
    # Selection uses the calibration incidents only (known causes A-D), halved by played run: never E, never test.
    assert set(selection["causes"]) <= {"A", "B", "C", "D"}
    assert selection["choose_incidents"] + selection["score_incidents"] == card["calibration_incidents"]
    for result in selection["candidates"].values():
        assert result["measured"]["incidents"] == selection["score_incidents"]
    assert "highest found share" in selection["rule"]


def test_the_case_memory_model_is_registered_with_its_setting_and_measures(tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4))
    recording.until()
    recording.match(memory)
    [stored] = read_inferences(recording.inferences, kind="case_match")
    assert stored["model"]["id"] == "case-memory"
    model = read_model(recording.inferences, "case-memory", stored["model"]["version"])
    assert model["params"]["threshold"] == memory.card["threshold"]
    assert model["params"]["measured"]["model"]["incidents"] == memory.card["test_incidents"]


def test_without_tspulse_the_evidence_features_fallback_runs_and_with_it_the_tspulse_fingerprint(tmp_path):
    assert isinstance(case_memory.backend(None), FeatureBackend)
    chosen = case_memory.backend(HEALTH)
    assert isinstance(chosen, TSPulseBackend)
    memory = calibrate(chosen, 200)
    assert memory.card["backend"]["id"] == "tspulse-fingerprint"
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first)
    second = recording.until()[1]
    recording.match(memory)
    view = shown(recording, second)
    assert view["backend"]["id"] == "tspulse-fingerprint" and view["fallback"] is False and view["fingerprint"]
    assert view["backend"]["title"].startswith("TSPulse fingerprint")


class Unseparating:
    """A fake similarity backend that tells no episode apart: every distance is the same, so calibration finds no
    distance with at most 10% wrong case matches."""
    id, version, title, name = "fake-similarity", "1", "Fake similarity", "Fake"

    def fit(self, _raws):
        return self

    def describe_samples(self, _samples, _source):
        return [1.0]

    def describe(self, _evidence_path, _incident):
        return [1.0]

    def vector(self, raw):
        return raw

    def distance(self, _a, _b):
        return 0.5


class Unrelated(Unseparating):
    """A fake similarity whose distances have nothing to do with the cause: the nearest case is right about as often
    as chance, so no distance keeps shown matches within 10% wrong, though a wrong-rate threshold would exist."""
    id, title, name = "fake-unrelated", "Fake unrelated similarity", "Unrelated"

    def __init__(self):
        import random
        self.rng = random.Random(5)

    def describe_samples(self, _samples, _source):
        return [self.rng.random()]

    def distance(self, a, b):
        return abs(a[0] - b[0])


def test_a_backend_whose_shown_matches_cannot_meet_the_wrong_match_level_falls_back_whatever_the_method():
    # The wrong-match level is about shown matches (at most 10% wrong), so that decides whether a backend
    # calibrated, not whether some threshold method found a distance above 0.
    memory = case_memory.remember(Unrelated(), 200)
    assert memory.card["backend"]["id"] == "evidence-features"
    assert memory.card["failed"]["backend"]["id"] == "fake-unrelated"
    assert memory.card["failed"]["calibration"]["best_wrong_share"] > 10


def test_a_fallback_that_misses_the_wrong_match_level_too_is_said_so_never_labelled_as_meeting_it():
    """The fallback gets the same check as the backend it replaces: when it does not reach the 10% level on its own
    calibration incidents, the card says so with its number, like TSPulse's failure."""
    memory = case_memory.remember(Unseparating(), 200, fallback=Unrelated)
    card = memory.card
    assert card["failed"]["backend"]["id"] == "fake-similarity"  # the chosen one failed first
    below = card["below_level"]
    best = card["calibration"]["best_wrong_share"]
    assert best > 10 and below["best_wrong_share"] == best
    assert below["short"] == f"did not reach the 10% level: {best:g}% wrong"
    assert below["text"] == (f"Case memory did not reach the 10% level: {best:g}% wrong (best over ≥20 calibration "
                             "pairs). Case matches are not shown; similar episodes are shown as context only.")
    # A backend that reaches the level carries no such note.
    assert "below_level" not in case_memory.remember(FeatureBackend(), 200).card


def below_level(memory, best=31.1):
    """`memory` as if its backend had missed the wrong-match level on calibration (same threshold and backend)."""
    text = (f"Case memory did not reach the 10% level: {best:g}% wrong (best over ≥20 calibration pairs). Case "
            "matches are not shown; similar episodes are shown as context only.")
    short = f"did not reach the 10% level: {best:g}% wrong"
    return case_memory.Memory(memory.backend, memory.threshold, memory.card | {
        "below_level": {"text": text, "short": short, "best_wrong_share": best}})


def test_below_the_level_no_case_match_or_recurrence_is_shown_only_similar_episodes_as_context(tmp_path, memory):
    weak = below_level(memory)
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first)
    second = recording.until()[1]
    recording.match(weak)
    view = shown(recording, second)
    assert view["cases"] == [] and view["recurrence"] is None and view["counts"] == []
    assert view["below_level"] == weak.card["below_level"]["text"]
    assert "did not reach the 10% level: 31.1% wrong" in view["label"]
    assert "at most 10% wrong" not in view["label"]
    # The same episodes with the level reached: the case match shows (so it is the level that withholds it).
    again = Recording(tmp_path / "again", valve_sticking(4, 22))
    [one] = again.until(12)
    again.resolve(one)
    two = again.until()[1]
    again.match(memory)
    assert [c["incident_id"] for c in shown(again, two)["cases"]] == [one["id"]]
    # Similar episodes stay, as context: an episode resolved with no cause found.
    similar = Recording(tmp_path / "similar", valve_sticking(4, 22))
    [earlier] = similar.until(12)
    similar.resolve(earlier, cause=None, note="Restarted, no cause found")
    later = similar.until()[1]
    similar.match(weak)
    assert [s["incident_id"] for s in shown(similar, later)["similar_episodes"]] == [earlier["id"]]


def test_the_demo_log_and_the_narration_say_when_case_memory_missed_the_level(monkeypatch, capsys, memory):
    from embodiq import packaging_demo
    weak = below_level(memory)
    monkeypatch.setattr(case_memory, "remember", lambda chosen: weak)
    packaging_demo.case_memory_model(None)
    log = capsys.readouterr().out
    assert "Case memory did not reach the 10% level: 31.1% wrong" in log
    assert "at most 10% wrong" not in log
    view = {"cases": [], "disagree": False, "counts": [], "similar_episodes": [], "recurrence": None,
            "below_level": weak.card["below_level"]["text"], "below_level_short": weak.card["below_level"]["short"]}
    monkeypatch.setattr(packaging_demo, "request", lambda url, route: {"case_memory": view})
    line = packaging_demo.case_memory_line("http://x", {"id": "i", "source": "sealer-sim"})
    assert "case matches not shown: did not reach the 10% level: 31.1% wrong" in line


def test_the_scorecard_says_whether_case_memory_reached_the_level():
    from embodiq.scorecard import case_memory_level
    assert case_memory_level({"below_level_short": "did not reach the 10% level: 31.1% wrong"}) == {
        "label": "Wrong-match level reached on calibration", "value": "No: did not reach the 10% level: 31.1% wrong",
        "unit": None}
    assert case_memory_level({"below_level_short": None})["value"] == "Yes"


def test_a_backend_that_does_not_calibrate_falls_back_visibly_to_the_evidence_features(tmp_path):
    memory = case_memory.remember(Unseparating(), 200)
    card = memory.card
    assert card["backend"]["id"] == "evidence-features" and memory.threshold > 0
    failed = card["failed"]
    assert failed["backend"]["id"] == "fake-similarity" and failed["threshold"] == 0 and failed["level"] == 0.1
    best = failed["calibration"]["best_wrong_share"]
    assert best > 10 and failed["calibration"]["least"] == 20
    assert failed["text"] == (f"Fake similarity did not calibrate (best {best:g}% wrong over ≥20 pairs vs the 10% "
                              "wrong-match level)")
    assert failed["measured"]["model"]["shown"] == 0  # its measured failure is kept, not hidden
    assert card["fallback_reason"] == failed["text"]
    # A backend that passes calibration is kept: no fallback, no reason.
    kept = case_memory.remember(FeatureBackend(), 200)
    assert "failed" not in kept.card and "fallback_reason" not in kept.card

    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first)
    second = recording.until()[1]
    recording.match(memory)
    view = shown(recording, second)
    assert view["fallback"] is True and view["fallback_reason"] == failed["text"]
    assert view["backend"]["id"] == "evidence-features"


def served(recording, memory):
    """The workspace server over a recording, case memory comparing on its own thread."""
    return application(recording.evidence, recording.workflow.path, inference_path=recording.inferences,
                       case_memory=memory)


def test_the_served_incident_detail_carries_the_case_memory_compared_on_a_server_thread(tmp_path, memory):
    recording = Recording(tmp_path, valve_sticking(4, 22))
    [first] = recording.until(12)
    recording.resolve(first)
    second = recording.until()[1]
    with served(recording, memory) as url:
        wait_for(lambda: get(url, f"/api/incidents/{second['id']}")["case_memory"])
        view = get(url, f"/api/incidents/{second['id']}")["case_memory"]
    assert [case["incident_id"] for case in view["cases"]] == [first["id"]] and view["recurrence"]


def test_the_workspace_shows_the_case_match_recurrence_and_similar_episode_in_a_browser(tmp_path, memory):
    playwright()
    matched = Recording(tmp_path / "matched", valve_sticking(4, 22))
    [first] = matched.until(12)
    matched.resolve(first)
    second = matched.until()[1]
    similar = Recording(tmp_path / "similar", valve_sticking(4, 22))
    [earlier] = similar.until(12)
    similar.resolve(earlier, cause=None, note="Restarted, no cause found")
    later = similar.until()[1]
    weak = Recording(tmp_path / "weak", valve_sticking(4, 22))
    [weak_first] = weak.until(12)
    weak.resolve(weak_first)
    weak_second = weak.until()[1]
    with served(matched, memory) as one, served(similar, memory) as other, served(weak, below_level(memory)) as low:
        wait_for(lambda: get(one, f"/api/incidents/{second['id']}")["case_memory"])
        wait_for(lambda: get(other, f"/api/incidents/{later['id']}")["case_memory"])
        wait_for(lambda: get(low, f"/api/incidents/{weak_second['id']}")["case_memory"])
        case = matched.workflow.detail(first["id"])["confirmed_cause"]["id"]
        run_check("case-memory-check.cjs", one, second["id"], case, other, later["id"], low, weak_second["id"])
