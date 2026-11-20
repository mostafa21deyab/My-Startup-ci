"""Likely causes: a gradient-boosted tree model trained on generated incidents names the known causes the evidence
supports for each fault incident episode, as a class-conditional conformal list with a stated coverage. Stored as
an inference beside the observations (ADR 0001), read per incident episode through `for_incident`."""

from datetime import datetime, timedelta, timezone
import json
import subprocess
import sys
import time
from urllib.request import urlopen

from asyncua import ua
import pytest

from embodiq.fault_scenarios import load_scenario, parse_scenario
from embodiq.inferences import read_inferences
from embodiq.likely_causes import (DEFAULT_COVERAGE, LikelyCauses, ModelMissing, Namer, check_coverage,
                                   for_incident, train)
from embodiq.packaging import NAMESPACE, PERIOD, SIGNAL_TYPES, STATIONS, play
from embodiq.store import Store
from embodiq.truth import TruthStore
from embodiq.workflow import Workflow
from test_incidents import application, get, post

TINY = 1200  # generated incident episodes for the test model: seconds, not minutes


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    out = tmp_path_factory.mktemp("likely-causes")
    train(TINY, seed=3, out=out)
    return out


def record(path, scenario, seed=None, run_seconds=60, drop=(), truth=None):
    """Write a played scenario to an evidence store as a collector would: change-only reports, the machine clock as
    source timestamp, a receive time per sample. `drop` leaves out (station, signal) pairs: a sensor not fitted.
    With `truth` (store, run id), receive times follow the wall clock and each injected fault's start and repair
    go to the truth store as they play, as the demo does."""
    store = Store(path)
    start = datetime.now(timezone.utc) - timedelta(minutes=10)
    last, received = {}, start
    for sample in play(scenario, seed, run_seconds):
        machine = start + timedelta(hours=sample["machine_hours"])
        if truth:
            for fault in sample["onsets"]:
                truth[0].fault_began(truth[1], fault, sample["machine_hours"])
            for fault_id in sample["repairs"]:
                truth[0].fault_repaired(truth[1], fault_id, sample["machine_hours"])
            received = max(datetime.now(timezone.utc), received)
        else:
            received = start + timedelta(seconds=sample["index"] * PERIOD)
        for station in sorted(STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
            spec = STATIONS[station]
            endpoint = f"opc.tcp://127.0.0.1:4851/embodiq/{station}/"
            for signal, value in sample["stations"][station].items():
                if (station, signal) in drop or last.get((station, signal)) == value:
                    continue
                last[(station, signal)] = value
                received += timedelta(microseconds=10)
                store.observe(spec["source"], endpoint, NAMESPACE.format(station=station), signal, signal,
                              ua.DataValue(ua.Variant(value, SIGNAL_TYPES[signal]), SourceTimestamp=machine,
                                           ServerTimestamp=received),
                              received.isoformat(), session_id="opc-session")
    store.close()


def episodes(tmp_path, scenario, seed=None, drop=(), model_dir=None, coverage=DEFAULT_COVERAGE):
    """Record a scenario, open its incident episodes, name their likely causes. Returns fault episodes oldest
    first, each with its likely causes."""
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    record(evidence, scenario, seed, drop=drop)
    workflow = Workflow(evidence, tmp_path / "workflow.sqlite")
    while workflow.sync(2000)["sync"]["more"]:
        pass
    namer = Namer(workflow, evidence, inferences, LikelyCauses(model_dir, coverage))
    namer.step()
    namer.close()
    faults = [i for i in reversed(workflow.view()["incidents"]) if i["kind"] == "fault"]
    return [i | {"likely_causes": for_incident(inferences, i["id"])} for i in faults], inferences


def names(episode):
    return [cause["cause"] for cause in episode["likely_causes"]["causes"]]


def single(cause, station, **fault):
    return parse_scenario({"name": "one", "title": "One fault", "machine_hours": 48, "seed": 11,
                           "faults": [{"id": "F1", "cause": cause, "station": station, "component": "test",
                                       **fault}]})


def test_training_generates_fits_calibrates_and_measures_held_out_coverage(model_dir):
    model = LikelyCauses(model_dir)
    card = model.card
    assert card["causes"] == ["A", "B", "C", "D"]  # E, the unfamiliar one, is never trained
    assert card["split"] == {"fit": 720, "calibrate": 240, "test": 240}
    held_out = model.held_out()
    assert held_out["coverage"] == 0.9 and held_out["incidents"] == 240
    assert held_out["covered"] >= 80  # conformal: about 90% of held-out incidents hold their true cause
    assert held_out["single"] >= 50
    assert model.held_out(0.95)["covered"] >= model.held_out(0.8)["covered"]


def test_each_fault_incident_episode_gets_likely_causes_stored_as_an_inference(tmp_path, model_dir):
    found, inferences = episodes(tmp_path, single("B", "pusher", onset_hours=12, mode="dead"), model_dir=model_dir)
    assert len(found) == 1
    causes = found[0]["likely_causes"]
    assert causes["coverage"] == 0.9 and causes["label"] == "Likely causes (configured 90% confidence level)"
    assert names(found[0]) == ["B"]
    assert causes["causes"][0]["name"] == "Pusher P1 · extended end sensor dead or shifted"
    stored = read_inferences(inferences, kind="likely_causes")
    assert [i["incident_id"] for i in stored] == [found[0]["id"]]
    assert stored[0]["model"]["id"] == "likely-causes" and stored[0]["source"] == "pusher-sim"
    assert stored[0]["evidence"]["first_observation_id"] <= stored[0]["evidence"]["last_observation_id"]


def test_a_slow_leak_is_named_and_clear_evidence_gives_one_cause(tmp_path, model_dir):
    found, _ = episodes(tmp_path, load_scenario("air-leak"), model_dir=model_dir)
    assert names(found[0]) == ["A"]
    assert found[0]["likely_causes"]["missing_sensors"] == []


def test_likely_causes_still_work_on_the_sealer_with_no_pressure_sensor(tmp_path, model_dir):
    found, _ = episodes(tmp_path, single("C", "sealer", onset_hours=6, ramp_hours=10, severity=1.2),
                        model_dir=model_dir)
    assert found[0]["source"] == "sealer-sim"
    assert "C" in names(found[0])
    assert found[0]["likely_causes"]["missing_sensors"] == ["InletPressure"]


def test_likely_causes_still_work_when_the_pusher_pressure_sensors_report_nothing(tmp_path, model_dir):
    drop = {("pusher", "InletPressure"), ("air-line", "HeaderPressure")}
    found, _ = episodes(tmp_path, load_scenario("air-leak"), drop=drop, model_dir=model_dir)
    assert found[0]["likely_causes"]["missing_sensors"] == ["InletPressure", "HeaderPressure"]
    assert "A" in names(found[0])


def test_a_compressor_drop_that_stops_both_stations_is_one_shared_cause(tmp_path, model_dir):
    found, _ = episodes(tmp_path, single("D", "air-line", onset_hours=10, ramp_hours=0.1, severity=1.5),
                        model_dir=model_dir)
    assert [i["source"] for i in found] == ["pusher-sim", "sealer-sim"]
    for episode, other in zip(found, reversed(found)):
        shared = episode["likely_causes"]["causes"][0]
        assert shared["cause"] == "D" and shared["shared"] is True
        assert shared["name"] == "Air line · compressor pressure drop" and shared["station"] == "air-line"
        assert shared["stations"] == ["Pusher P1", "Case sealer S1"]
        assert episode["likely_causes"]["shared_with"] == [other["id"]]


def test_coverage_is_a_setting(tmp_path, model_dir):
    found, _ = episodes(tmp_path, load_scenario("air-leak"), model_dir=model_dir, coverage=0.8)
    assert found[0]["likely_causes"]["coverage"] == 0.8
    assert found[0]["likely_causes"]["label"] == "Likely causes (configured 80% confidence level)"
    for wrong in (1, 1.2, 0.2, "0.9", None):
        with pytest.raises(ValueError):
            check_coverage(wrong)


def test_a_missing_model_says_how_to_train_one(tmp_path):
    with pytest.raises(ModelMissing, match="train-likely-causes"):
        LikelyCauses(tmp_path / "nowhere")


def test_the_incident_episode_shows_its_likely_causes_through_the_dashboard(tmp_path, model_dir):
    evidence, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    record(evidence, load_scenario("air-leak"))
    with application(evidence, workflow, inference_path=tmp_path / "inferences.sqlite",
                     likely_causes={"model": model_dir, "coverage": 0.9}) as url:
        while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
            pass
        incident = next(i for i in get(url)["incidents"] if i["kind"] == "fault")
        wait_for(lambda: get(url, f"/api/incidents/{incident['id']}")["likely_causes"])
        detail = get(url, f"/api/incidents/{incident['id']}")
    assert [c["cause"] for c in detail["likely_causes"]["causes"]] == ["A"]
    assert detail["likely_causes"]["coverage"] == 0.9


def wait_for(check, seconds=30):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.2)


def test_the_scorecard_counts_listed_single_two_or_fewer_and_misses_over_trained_causes(tmp_path, model_dir):
    evidence, workflow, truth_path = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite", tmp_path / "truth.db"
    scenario = load_scenario("full-story")
    with application(evidence, workflow, inference_path=tmp_path / "inferences.sqlite", truth_path=truth_path,
                     likely_causes={"model": model_dir}) as url:
        with TruthStore(truth_path) as truth:
            run = truth.start_run(scenario, seed=scenario["seed"], run_seconds=60)
            record(evidence, scenario, truth=(truth, run))
            while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
                pass
            faults = [i for i in get(url)["incidents"] if i["kind"] == "fault"]
            wait_for(lambda: all(get(url, f"/api/incidents/{i['id']}")["likely_causes"] for i in faults))
            truth.end_run(run)
        card = get(url, "/api/scorecard")
        page = urlopen(url + "/scorecard").read().decode()
    [section] = [s for s in card["sections"] if s["id"] == "likely-causes"]
    rows = {row["fault"]: row for row in section["rows"]}
    trained = [f for f, row in rows.items() if row["trained"] == "Yes" and row["incident_episode"]]
    assert rows["E1"]["trained"] == "No (unfamiliar)" and rows["E1"]["result"] is None  # listed, never counted
    assert set(trained) >= {"A1", "B1"}
    assert all(rows[f]["result"] in ("Listed", "Missed") for f in trained)
    measures = {m["label"]: m["value"] for m in section["measures"]}
    assert measures["Configured confidence level"] == 90 and measures["Incident episodes named (trained causes)"] == len(trained)
    listed = sum(rows[f]["result"] == "Listed" for f in trained)
    sizes = [rows[f]["set_size"] for f in trained]
    assert measures["Known cause listed"] == round(100 * listed / len(trained), 1)
    assert measures["Misses"] == len(trained) - listed
    assert measures["Single cause"] == round(100 * sizes.count(1) / len(trained), 1)
    assert measures["Two or fewer"] == round(100 * sum(1 <= n <= 2 for n in sizes) / len(trained), 1)
    assert measures["Held-out known cause listed"] >= 80
    assert "Likely causes" in page and "Two or fewer" in page


def test_the_train_command_writes_a_model(tmp_path):
    result = subprocess.run([sys.executable, "-m", "embodiq", "train-likely-causes", "--incidents", "300",
                             "--out", str(tmp_path / "model")], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    assert "coverage" in result.stdout
    card = json.loads((tmp_path / "model" / "model.json").read_text())
    assert card["id"] == "likely-causes" and card["split"]["fit"] == 180
