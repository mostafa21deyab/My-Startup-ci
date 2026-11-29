"""Likely causes: a gradient-boosted tree model trained on generated incidents names the known causes the evidence
supports for each fault incident episode, as a class-conditional conformal list with a stated confidence level. Stored as
an inference beside the observations (ADR 0001), read per incident episode through `for_incident`."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import subprocess
import sys
import time
from urllib.request import urlopen

from asyncua import ua
import pytest

from embodiq.fault_scenarios import load_scenario, parse_scenario
from embodiq.inferences import read_inferences, read_model
from embodiq.likely_causes import (DEFAULT_CONFIDENCE_LEVEL, LikelyCauses, ModelMissing, Namer,
                                   check_confidence_level, for_incident, history_from_evidence, split_by_run,
                                   train)
from embodiq.packaging import NAMESPACE, PERIOD, SIGNAL_TYPES, STATIONS, play
from embodiq.packaging_demo import procedure_catalog, workspace
from embodiq.store import Store
from embodiq.truth import TruthStore
from embodiq.workflow import Workflow
from test_evidence_browser import playwright, run_check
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


def episodes(tmp_path, scenario, seed=None, drop=(), model_dir=None,
             confidence_level=DEFAULT_CONFIDENCE_LEVEL, run_seconds=60):
    """Record a scenario, open its incident episodes, name their likely causes. Returns fault episodes oldest
    first, each with its likely causes."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    evidence, inferences = tmp_path / "evidence.sqlite", tmp_path / "inferences.sqlite"
    record(evidence, scenario, seed, run_seconds=run_seconds, drop=drop)
    workflow = Workflow(evidence, tmp_path / "workflow.sqlite")
    while workflow.sync(2000)["sync"]["more"]:
        pass
    namer = Namer(workflow, evidence, inferences, LikelyCauses(model_dir, confidence_level))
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


def test_training_generates_fits_calibrates_and_measures_held_out_confidence_level(model_dir):
    model = LikelyCauses(model_dir)
    card = model.card
    assert card["causes"] == ["A", "B", "C", "D"]  # E, the unfamiliar one, is never trained
    split = card["split"]
    assert split["by"] == "played run" and split["fit"] + split["calibrate"] + split["test"] == TINY
    assert 720 <= split["fit"] <= 722 and 238 <= split["test"] <= 240
    held_out = model.held_out()
    assert held_out["confidence_level"] == 0.9 and held_out["incidents"] == split["test"]
    # Regression bound, not a quality claim: quality is measured and reported (scorecard, notes), never asserted.
    # This only catches a broken pipeline (far below what the same seed gave when written).
    assert held_out["listed"] >= 80
    assert held_out["single"] >= 50
    assert model.held_out(0.95)["listed"] >= model.held_out(0.8)["listed"]


def test_each_fault_incident_episode_gets_likely_causes_stored_as_an_inference(tmp_path, model_dir):
    found, inferences = episodes(tmp_path, single("B", "pusher", onset_hours=12, mode="dead"), model_dir=model_dir)
    assert len(found) == 1
    causes = found[0]["likely_causes"]
    assert causes["confidence_level"] == 0.9 and causes["label"] == "Likely causes · confidence level 90% (setting)"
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


def test_confidence_level_is_a_setting(tmp_path, model_dir):
    found, _ = episodes(tmp_path, load_scenario("air-leak"), model_dir=model_dir, confidence_level=0.8)
    assert found[0]["likely_causes"]["confidence_level"] == 0.8
    assert found[0]["likely_causes"]["label"] == "Likely causes · confidence level 80% (setting)"
    for wrong in (1, 1.2, 0.2, "0.9", None):
        with pytest.raises(ValueError):
            check_confidence_level(wrong)


def test_a_missing_model_says_how_to_train_one(tmp_path):
    with pytest.raises(ModelMissing, match="train-likely-causes"):
        LikelyCauses(tmp_path / "nowhere")


def test_the_incident_episode_shows_its_likely_causes_through_the_dashboard(tmp_path, model_dir):
    evidence, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    record(evidence, load_scenario("air-leak"))
    with application(evidence, workflow, inference_path=tmp_path / "inferences.sqlite",
                     likely_causes={"model": model_dir, "confidence_level": 0.9}) as url:
        while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
            pass
        incident = next(i for i in get(url)["incidents"] if i["kind"] == "fault")
        wait_for(lambda: get(url, f"/api/incidents/{incident['id']}")["likely_causes"])
        detail = get(url, f"/api/incidents/{incident['id']}")
    assert [c["cause"] for c in detail["likely_causes"]["causes"]] == ["A"]
    assert detail["likely_causes"]["confidence_level"] == 0.9


def test_a_line_speed_with_no_healthy_reference_is_named_in_the_likely_causes_not_silently_replaced(model_dir):
    from embodiq.likely_causes import history_from_samples
    samples = list(play(load_scenario("air-leak"), None, 60))
    fault = next(i for i, s in enumerate(samples) if s["stations"]["pusher"]["FaultCode"])
    history = history_from_samples(samples, fault)
    history["pusher-sim"]["LineSpeed"] = [(t, 23.0) for t, _ in history["pusher-sim"]["LineSpeed"]]  # unbanded
    named = LikelyCauses(model_dir).name(history, "pusher-sim")
    used = "median of the other line speeds' healthy values"
    assert named["reference_fallbacks"] == [
        {"source": "pusher-sim", "signal": signal, "line_speed": 23.0, "used": used}
        for signal in ("InletPressure", "StrokeTime")]
    healthy = LikelyCauses(model_dir).name(history_from_samples(samples, fault), "pusher-sim")
    assert healthy["reference_fallbacks"] == []


class SwappedLikelyCauses:
    """Another likely-causes model behind the small interface (`embodiq.likely_causes.LikelyCausesModel`): no
    card, no sklearn, no conformal internals. It always names guide friction."""
    id, version, title, confidence_level = "swapped-likely-causes", "s1", "Swapped likely causes · fixed answer", 0.8

    def name(self, history, source):
        from embodiq.likely_causes import SOURCES, cause_view
        assert history[source], "named from the evidence up to the fault"
        return {"confidence_level": self.confidence_level, "measured": None, "missing_sensors": [], "features": {},
                "causes": [cause_view("C", SOURCES[source], 0.7)]}

    def params(self):
        return {"measures": self.held_out()}

    def held_out(self, confidence_level=None):
        return {"confidence_level": confidence_level or self.confidence_level, "incidents": 0}


def test_the_dashboard_takes_any_likely_causes_model_behind_the_small_interface(tmp_path):
    evidence, workflow, inferences = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite", tmp_path / "i.sqlite"
    record(evidence, load_scenario("air-leak"))
    with application(evidence, workflow, inference_path=inferences, likely_causes=SwappedLikelyCauses()) as url:
        while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
            pass
        incident = next(i for i in get(url)["incidents"] if i["kind"] == "fault")
        wait_for(lambda: get(url, f"/api/incidents/{incident['id']}")["likely_causes"])
        named = get(url, f"/api/incidents/{incident['id']}")["likely_causes"]
    assert [c["cause"] for c in named["causes"]] == ["C"] and named["confidence_level"] == 0.8
    assert named["model"]["version"] == "s1" and named["inference"] == "Swapped likely causes · fixed answer"
    assert read_model(inferences, "likely-causes", "s1")["params"]["measures"]["confidence_level"] == 0.8


class BrokenLikelyCauses(SwappedLikelyCauses):
    def name(self, history, source):
        raise RuntimeError("likely-causes model crashed")


def test_a_model_worker_error_is_logged_and_shown_on_the_agents_api_and_the_scorecard(tmp_path, caplog):
    evidence, workflow, truth_path = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite", tmp_path / "t.db"
    scenario = load_scenario("air-leak")
    with TruthStore(truth_path) as truth, application(
            evidence, workflow, inference_path=tmp_path / "i.sqlite", truth_path=truth_path,
            likely_causes=BrokenLikelyCauses()) as url:
        run = truth.start_run(scenario, seed=1, run_seconds=60)
        record(evidence, scenario)
        while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
            pass

        def broken():
            return [w for w in get(url, "/api/agents")["model_workers"] if w["state"] == "error"]
        wait_for(broken)
        [worker] = broken()
        truth.end_run(run)
        card = get(url, "/api/scorecard")
        page = urlopen(url + "/scorecard").read().decode()
    assert worker["worker"] == "Likely causes" and "likely-causes model crashed" in worker["error"]
    assert worker["errors"] >= 1 and worker["since"]
    assert any("Likely causes" in r.getMessage() and "likely-causes model crashed" in r.getMessage()
               for r in caplog.records)  # one log line, with the traceback
    [section] = [s for s in card["sections"] if s["id"] == "model-workers"]
    rows = {row["worker"]: row for row in section["rows"]}
    assert rows["Likely causes"]["state"] == "error" and "likely-causes model crashed" in rows["Likely causes"]["error"]
    assert "Model workers" in page and "likely-causes model crashed" in page


def wait_for(check, seconds=30):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "not in time"
        time.sleep(0.2)


def test_the_scorecard_counts_listed_single_two_or_fewer_misses_and_unfamiliar_catches(tmp_path, model_dir):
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
    for fault in ("E1", "E2"):  # never trained: caught as an unfamiliar pattern, never counted as listed
        assert rows[fault]["trained"] == "No (unfamiliar)" and rows[fault]["unfamiliar"] == "Yes"
        assert rows[fault]["result"] == "Unfamiliar pattern caught"
        assert rows[fault]["likely_causes"] == "Unfamiliar pattern" and rows[fault]["set_size"] == 0
    assert set(trained) >= {"A1", "B1"}
    assert all(rows[f]["result"] in ("Listed", "Missed") for f in trained)
    measures = {m["label"]: m["value"] for m in section["measures"]}
    assert measures["Confidence level (configured)"] == 90 and measures["Incident episodes named (trained causes)"] == len(trained)
    listed = sum(rows[f]["result"] == "Listed" for f in trained)
    sizes = [rows[f]["set_size"] for f in trained]
    assert measures["Known cause listed"] == round(100 * listed / len(trained), 1)
    assert measures["Misses"] == len(trained) - listed
    assert measures["Single cause"] == round(100 * sizes.count(1) / len(trained), 1)
    assert measures["Two or fewer"] == round(100 * sum(1 <= n <= 2 for n in sizes) / len(trained), 1)
    held = LikelyCauses(model_dir).held_out()
    assert measures["Held-out incidents (measured)"] == held["incidents"]
    assert measures["Held-out known cause listed (measured)"] == held["listed"]
    low, high = held["listed_ci"]
    assert measures["Held-out known cause listed, 95% interval"] == f"{low:g}–{high:g}%"
    # Top pick (the most supported cause, listed first) is computed on the same held-out incidents, with its N.
    assert measures["Held-out top pick (measured)"] == held["top_pick"]
    assert measures["Held-out top pick, 95% interval"] == "{:g}–{:g}%".format(*held["top_pick_ci"])
    # The nearest-centroid baseline side by side: on this run's episodes and on the same held-out incidents.
    simple_held = LikelyCauses(model_dir).held_out_baseline()
    for label, key in (("listed", "listed"), ("single cause", "single"), ("top pick", "top_pick")):
        assert measures[f"Nearest-centroid baseline held-out {label}"] == simple_held[key]
        assert measures[f"Nearest-centroid baseline held-out {label}, 95% interval"] == "{:g}–{:g}%".format(
            *simple_held[f"{key}_ci"])
    assert all(rows[f]["centroid_result"] in ("Listed", "Missed") for f in trained)
    centroid_listed = sum(rows[f]["centroid_result"] == "Listed" for f in trained)
    assert measures["Nearest-centroid baseline known cause listed"] == round(100 * centroid_listed / len(trained), 1)
    assert measures["Nearest-centroid baseline misses"] == len(trained) - centroid_listed
    assert "Nearest-centroid baseline" in page
    assert measures["Incident episodes of the unfamiliar cause"] == 2 and measures["Unfamiliar catches"] == 2
    assert measures["False unfamiliar flags"] == 0
    # Confident wrong: an unfamiliar (E) episode that was given a known cause gets its own count, here and held out.
    given = sum(rows[f]["result"] == "Named a known cause" for f in ("E1", "E2"))
    assert measures["Unfamiliar episodes given a known cause (confident wrong)"] == given == 0
    assert measures["Baseline: unfamiliar episodes given a known cause"] == 2 - measures["Baseline unfamiliar catches"]
    check = LikelyCauses(model_dir).card["unfamiliar"]["measures"]
    assert measures["Held-out unfamiliar given a known cause (confident wrong)"] == round(100 - check["caught"], 1)
    assert "confident wrong" in page
    # Regression bound, not a quality claim: quality is measured and reported (scorecard, notes), never asserted.
    # This only catches a broken pipeline (far below what the same seed gave when written).
    assert measures["Held-out unfamiliar catches"] >= 80 and measures["Held-out false unfamiliar flags"] <= 5
    # The simple baseline (top cause probability below a threshold), scored on the same incidents.
    simple = LikelyCauses(model_dir).card["unfamiliar"]["baseline"]["measures"]
    assert measures["Baseline held-out unfamiliar catches"] == simple["caught"]
    assert measures["Baseline held-out false unfamiliar flags"] == simple["false_flags"]
    assert measures["Baseline unfamiliar catches"] == sum(rows[f]["baseline"] == "Yes" for f in ("E1", "E2"))
    assert all(rows[f]["baseline"] in ("Yes", "No") for f in trained)
    assert "Unfamiliar catches" in page and "False unfamiliar flags" in page and "Baseline: unfamiliar" in page
    assert "Confidence level (configured)" in page and "Held-out known cause listed (measured)" in page
    assert "Likely causes" in page and "Two or fewer" in page


def test_the_train_command_writes_a_model(tmp_path):
    result = subprocess.run([sys.executable, "-m", "embodiq", "train-likely-causes", "--simulator", "legacy", "--incidents", "300",
                             "--out", str(tmp_path / "model")], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    assert "confidence level" in result.stdout
    card = json.loads((tmp_path / "model" / "model.json").read_text())
    assert card["id"] == "likely-causes" and 180 <= card["split"]["fit"] <= 182


def test_valve_sticking_never_trained_shows_unfamiliar_pattern_not_a_known_cause(tmp_path, model_dir):
    found, _ = episodes(tmp_path, single("E", "sealer", onset_hours=10, ramp_hours=2), model_dir=model_dir)
    named = found[0]["likely_causes"]
    assert named["unfamiliar"]["flag"] is True
    assert named["unfamiliar"]["label"] == "Unfamiliar pattern"
    assert named["causes"] == []  # no known cause is forced on it


def test_a_known_cause_is_not_flagged_unfamiliar(tmp_path, model_dir):
    found, _ = episodes(tmp_path, load_scenario("air-leak"), model_dir=model_dir)
    assert found[0]["likely_causes"]["unfamiliar"]["flag"] is False
    assert names(found[0]) == ["A"]


def test_the_split_keeps_both_stations_of_one_scenario_run_in_the_same_split():
    runs = [1, 2, 2, 3, 4, 4, 5, 6, 7, 7, 8, 9, 10, 10, 11, 12, 13, 14, 15, 15]  # a run that stopped both stations
    fit, calibrate, test = split_by_run(runs, seed=3)
    assert sorted(fit + calibrate + test) == list(range(len(runs)))
    sets = [{runs[i] for i in part} for part in (fit, calibrate, test)]
    assert not (sets[0] & sets[1]) and not (sets[0] & sets[2]) and not (sets[1] & sets[2])
    assert 10 <= len(fit) <= 14 and len(calibrate) >= 3 and len(test) >= 3


def test_the_setting_is_shown_beside_what_it_measured_on_held_out_generated_incidents(tmp_path, model_dir):
    found, inferences = episodes(tmp_path, load_scenario("air-leak"), model_dir=model_dir, confidence_level=0.8)
    named, held = found[0]["likely_causes"], LikelyCauses(model_dir, 0.8).held_out()
    assert named["label"] == "Likely causes · confidence level 80% (setting)"
    assert named["measured"]["incidents"] == held["incidents"] > 200
    assert named["measured"]["listed"] == held["listed"]
    assert named["measured"]["text"].startswith(f"Measured {held['listed']:g}% on {held['incidents']} held-out "
                                                "generated incidents (95% CI ")
    # The registered held-out measures are at the configured level, not the training default.
    stored = read_model(inferences, "likely-causes", named["model"]["version"])["params"]["measures"]
    assert stored["confidence_level"] == 0.8 and stored["incidents"] == held["incidents"]


def test_the_simple_baseline_is_scored_beside_the_unfamiliar_check(tmp_path, model_dir):
    card = LikelyCauses(model_dir).card["unfamiliar"]
    check, simple = card["measures"], card["baseline"]["measures"]
    assert "top cause probability" in card["baseline"]["rule"]
    assert simple["known_incidents"] == check["known_incidents"]  # the same held-out incidents
    assert simple["unfamiliar_incidents"] == check["unfamiliar_incidents"]
    found, _ = episodes(tmp_path, single("E", "sealer", onset_hours=10, ramp_hours=2), model_dir=model_dir)
    baseline = found[0]["likely_causes"]["unfamiliar"]["baseline"]
    assert set(baseline) == {"rule", "top_probability", "threshold", "flag"} and type(baseline["flag"]) is bool


def test_no_later_report_or_run_truth_reaches_the_likely_causes(tmp_path, model_dir):
    scenario = load_scenario("air-leak")
    found, inferences = episodes(tmp_path, scenario, model_dir=model_dir, run_seconds=120)
    [stored] = read_inferences(inferences, kind="likely_causes")
    anchor, model = stored["evidence"]["last_observation_id"], LikelyCauses(model_dir)
    full = sqlite3.connect(tmp_path / "evidence.sqlite")
    full.row_factory = sqlite3.Row
    later = "FROM observations WHERE source_timestamp > (SELECT source_timestamp FROM observations WHERE id = ?)"
    assert full.execute(f"SELECT count(*) {later}", (anchor,)).fetchone()[0] > 0
    cut = sqlite3.connect(tmp_path / "cut.sqlite")
    full.backup(cut)
    cut.execute(f"DELETE {later}", (anchor,))  # every report after the timeout's machine time
    cut.commit()
    cut.row_factory = sqlite3.Row
    named = [model.name(history_from_evidence(db, "pusher-sim", anchor), "pusher-sim") for db in (full, cut)]
    assert named[0] == named[1]  # the reports after the timeout change nothing
    assert {k: v for k, v in stored["payload"].items() if k in named[0]} == named[0]
    stored = json.dumps(read_inferences(inferences, kind="likely_causes"))
    for leak in (scenario["name"], scenario["title"], '"onset_hours"', '"severity"'):
        assert leak not in stored


def test_with_no_pressure_sensor_an_a_or_c_timeout_names_the_measurement_that_separates_them(tmp_path, model_dir):
    found, _ = episodes(tmp_path / "bare", single("A", "sealer", onset_hours=6, ramp_hours=10, severity=1.0),
                        drop={("air-line", "HeaderPressure")}, model_dir=model_dir)
    named = found[0]["likely_causes"]
    assert named["missing_sensors"] == ["InletPressure", "HeaderPressure"]
    hints = {s["sensor"]: s for s in named["separating_sensors"]}
    assert set(hints) == {"InletPressure", "HeaderPressure"}
    assert sorted(map(sorted, hints["InletPressure"]["separates"])) == [["A", "C"]]
    assert hints["InletPressure"]["text"].startswith("Inlet pressure at Case sealer S1 is not reported here. "
                                                     "It would tell ")
    fitted, _ = episodes(tmp_path / "fitted", single("A", "sealer", onset_hours=6, ramp_hours=10, severity=1.0),
                         model_dir=model_dir)
    assert fitted[0]["likely_causes"]["separating_sensors"] == []  # header fitted: clear, no hint


ENDPOINTS = {station: f"opc.tcp://127.0.0.1:4851/embodiq/{station}/" for station in STATIONS}  # as `record` writes


def catalog(path, status):
    """The demo's fictional SOPs (the generic first-checks one among them) on the recorded endpoints, every one with
    `status`."""
    data = procedure_catalog(ENDPOINTS)
    for item in data["procedures"]:
        item["status"] = status
    path.write_text(json.dumps(data))
    return path


@contextmanager
def board(tmp_path, model_dir, scenario, status=None):
    """A served demo board (demo assets) with one recorded fault timeout, named. Yields (url, incident). With
    `status`, the generic first-checks SOPs are in the procedure catalog with that status."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    evidence = tmp_path / "evidence.sqlite"
    record(evidence, scenario)
    options = {"procedure_catalog": catalog(tmp_path / "procedures.json", status)} if status else {}
    with application(evidence, tmp_path / "workflow.sqlite", inference_path=tmp_path / "inferences.sqlite",
                     workspace_config=workspace(ENDPOINTS), likely_causes={"model": model_dir}, **options) as url:
        while post(url, "/api/incidents/sync", {"limit": 2000})["sync"]["more"]:
            pass
        incident = next(i for i in get(url)["incidents"] if i["kind"] == "fault")
        wait_for(lambda: get(url, f"/api/incidents/{incident['id']}")["likely_causes"])
        yield url, incident


def valve_sticking():
    return single("E", "sealer", onset_hours=10, ramp_hours=2)


def test_an_unfamiliar_pattern_shows_generic_first_checks_from_the_approved_sop_only(tmp_path, model_dir):
    with board(tmp_path / "approved", model_dir, valve_sticking(), "approved") as (url, incident):
        named = get(url, f"/api/incidents/{incident['id']}")["likely_causes"]
    assert named["unfamiliar"]["flag"] is True and named["causes"] == []
    sop = named["unfamiliar"]["first_checks"]
    # The one generic first-checks SOP: tagged {"first_checks": true}, the evidence pack's fallback too.
    assert (sop["id"], sop["version"], sop["language"]) == ("fiktiv-erstpruefung", "1.0", "de")
    assert sop["title"] == "FIKTIV: Erstprüfung nach Störung an einer Pneumatikstation"
    assert [step["id"] for step in sop["steps"]][:2] == ["sicher-stillsetzen", "meldung"]
    with board(tmp_path / "withdrawn", model_dir, valve_sticking(), "withdrawn") as (url, incident):
        named = get(url, f"/api/incidents/{incident['id']}")["likely_causes"]
    assert named["unfamiliar"]["flag"] is True and named["unfamiliar"]["first_checks"] is None


def test_the_workspace_shows_the_unfamiliar_pattern_and_the_measured_setting_in_a_browser(tmp_path, model_dir):
    playwright()
    with board(tmp_path / "approved", model_dir, valve_sticking(), "approved") as (approved, first), \
            board(tmp_path / "withdrawn", model_dir, valve_sticking(), "withdrawn") as (withdrawn, second), \
            board(tmp_path / "known", model_dir, load_scenario("air-leak")) as (known, third):
        run_check("unfamiliar-check.cjs", approved, first["id"], withdrawn, second["id"], known, third["id"])


def test_held_out_measures_include_top_pick_accuracy_with_its_count_and_interval():
    import numpy as np
    from embodiq.likely_causes import measure
    # Four incidents, true causes A, B, C, D. Most supported (highest p-value) picks: A, B, A, and D, which the
    # unfamiliar check flagged, so it lists no cause and has no top pick.
    p_values = np.array([[0.9, 0.1, 0.0, 0.0], [0.2, 0.8, 0.0, 0.0], [0.7, 0.0, 0.3, 0.0], [0.0, 0.0, 0.0, 0.9]])
    held = measure(p_values, np.array([0, 1, 2, 3]), 0.9, flagged=[False, False, False, True])
    assert held["incidents"] == 4 and held["top_pick"] == 50.0 and held["top_pick_count"] == 2
    assert held["top_pick_ci"] == [15.0, 85.0]
    assert held["single_ci"] is not None


def test_a_nearest_centroid_baseline_is_scored_on_the_same_held_out_incidents_with_the_same_conformal_wrapper(
        tmp_path, model_dir):
    model = LikelyCauses(model_dir)
    held, simple = model.held_out(), model.held_out_baseline()
    assert "nearest" in model.card["cause_baseline"]["rule"].lower()
    assert simple["incidents"] == held["incidents"]  # the same held-out incidents, the same played-run split
    assert simple["confidence_level"] == held["confidence_level"] == 0.9
    for key in ("listed", "listed_ci", "single", "single_ci", "top_pick", "top_pick_ci"):
        assert key in simple
    assert model.held_out_baseline(0.8)["confidence_level"] == 0.8
    # Live, the baseline's list is computed beside the model's for the scorecard; it never changes what is listed.
    found, _ = episodes(tmp_path, load_scenario("air-leak"), model_dir=model_dir)
    baseline = found[0]["likely_causes"]["baseline_causes"]
    assert set(baseline) == {"rule", "causes"} and all(c in "ABCD" for c in baseline["causes"])


def test_the_view_names_the_setting_only_confidence_level_and_reads_payloads_stored_under_the_old_names():
    """GLOSSARY: "coverage" is about collection, never this setting. The view carries no "coverage" key; a payload
    stored before #52 (`coverage`, measured `covered`) still reads under the current names."""
    from embodiq.likely_causes import likely_causes_view
    old = {"id": 1, "incident_id": "i1", "started_at": "2026-11-20T00:00:00+00:00", "evidence": {},
           "model": {"id": "likely-causes", "version": "v0"},
           "payload": {"coverage": 0.9, "causes": [], "missing_sensors": [], "shared_with": [], "features": {},
                       "measured": {"incidents": 200, "covered": 95.0, "covered_ci": [91.2, 97.3]}}}
    view = likely_causes_view(old)
    assert "coverage" not in view and view["confidence_level"] == 0.9
    assert view["measured"]["listed"] == 95.0 and "covered" not in view["measured"]
    assert view["measured"]["text"].startswith("Measured 95% on 200 held-out generated incidents (95% CI 91–97%)")


def test_the_demo_takes_no_coverage_alias_for_the_confidence_level():
    result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--packaging", "--coverage", "0.8"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 2 and "unrecognized arguments: --coverage" in result.stderr
