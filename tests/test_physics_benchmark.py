"""The benchmark command on the physics cell's fault runs (#70, spec #62 Seam 1): unlisted faults never enter any
training set, and every recorded fault carries its out-of-spec (②) and stop (③) times, with the not-detectable
ones listed apart. Short runs and the bands baseline only (no real models) keep it in the fast suite."""

import inspect
import json
import subprocess
import sys

import pytest

from embodiq import baseline, physics_cell, tspulse
from embodiq.known_causes import KNOWN_CAUSES
from embodiq.likely_causes import CAUSES
from embodiq.multi_seed import evaluate
from embodiq.physics_faults import UNLISTED
from test_tspulse import FakeScorer

STORY = {"format": "physics", "name": "bench", "title": "bench", "machine_hours": 12, "seed": 3, "reset_hours": 1,
         "conditions": {"pack_mass_kg": 4.0},
         "faults": [{"id": "U1", "kind": "U1", "station": "sealer", "component": "flow control S1-F2",
                     "begins_hours": 3, "direction": "retract", "opening": 0.15},
                    {"id": "U5", "kind": "U5", "station": "pusher", "component": "piston seal P1-K1",
                     "starting_age": 1.0},
                    {"id": "U2", "kind": "U2", "station": "sealer", "component": "filter S1-FR1", "starting_age": 1.3},
                    {"id": "E1", "kind": "E", "station": "pusher", "component": "valve P1-V1", "starting_age": 1.2}]}


def test_unlisted_faults_never_enter_a_training_set_and_recorded_faults_keep_out_of_spec_and_stop(tmp_path,
                                                                                               monkeypatch):
    plays = []
    original = physics_cell._Run.__init__

    def spy(self, scenario, *args, **kwargs):
        callers = {frame.frame.f_globals.get("__name__") for frame in inspect.stack()}
        plays.append(({f["kind"] for f in scenario["faults"]}, callers))
        original(self, scenario, *args, **kwargs)

    monkeypatch.setattr(physics_cell._Run, "__init__", spy)
    # Every training set on this cell: the healthy bands' fit and TSPulse's healthy limits.
    bands = baseline.fit(baseline.simulated_healthy(seeds=(1,), simulator="physics"), baseline.banded_signals(
        "physics"))
    tspulse.calibrate(FakeScorer(), bands, seeds=(2,), simulator="physics")
    story = tmp_path / "bench.json"
    story.write_text(json.dumps(STORY))
    out = tmp_path / "report.json"
    evaluate(out, story_seeds=(101,), healthy_seeds=(), case_seeds=(), cause_seeds=(), cell="physics",
             story_scenario=str(story), run_seconds=15, workdir=tmp_path / "runs")
    report = json.loads(out.read_text())

    training = [kinds for kinds, callers in plays if callers & {"embodiq.baseline", "embodiq.tspulse"}
                and "embodiq.multi_seed" not in callers]
    replayed = [kinds for kinds, callers in plays if "embodiq.multi_seed" in callers]
    assert training and all(not kinds for kinds in training)  # healthy only: no fault at all, unlisted or not
    assert any(set(UNLISTED) & kinds for kinds in replayed)  # the scored replays do play them
    # The known cause list (likely causes, case memory, the incident checklists) never names them.
    assert not set(UNLISTED) & set(KNOWN_CAUSES) and not set(UNLISTED) & set(CAUSES)

    streams = report["streams"]
    assert streams["simulator"] == "physics" and streams["story_scenario"] == str(story)
    # The air supply the runs used: what the MetroPT-3 bridge (#71) calibrated, and what stays assumed or a claim.
    air = streams["air_supply"]
    assert {name for name, p in air.items() if p["status"] == "calibrated"} == {
        "load_pressure", "network_leak", "air_line_pressure_noise"}
    assert air["unload_pressure"]["status"] == "assumed" and air["compressor_delivery"]["status"] == "claim"
    assert all(p["source"] for p in air.values())
    [run] = streams["per_seed"]["story"]
    recorded = {f["id"]: f for f in run["recorded_faults"]}
    assert set(recorded) == {"U1", "U5", "U2", "E1"}
    u1, e1 = recorded["U1"], recorded["E1"]
    assert u1["out_of_spec_hours"] == u1["stop_hours"] == 3.0 and u1["sudden"] and not u1["listed"]
    assert u1["repaired_hours"] == 4.0  # maintenance after reset_hours
    assert recorded["U5"]["out_of_spec_hours"] == 0.0 and recorded["U5"]["stop_hours"] is None
    assert "pusher-sim/LeakDownRetracted" in recorded["U5"]["shown_by"]  # the station test shows it
    # Not detectable: listed apart, with the sensor or test that would show it, and not scored as a miss.
    assert run["not_detectable"] == ["E1"] and "off-time after a rest" in e1["would_show"]
    assert "E1" not in run["methods"]["bands"]["faults"]
    assert set(run["methods"]["bands"]["faults"]) == {"U1", "U5", "U2"}
    assert {"result", "delay_hours", "lead_hours", "signal"} <= set(run["methods"]["bands"]["faults"]["U1"])
    # A sudden fault (② = ③) leaves no window a warning could fall in: counted apart, not as a miss.
    assert run["methods"]["bands"]["faults"]["U1"]["result"].startswith("Not scored (sudden")
    summary = streams["recorded_faults"]
    assert summary["label"] == "simulated (physics cell)"
    assert summary["out_of_spec_and_stop"]["101"]["U1"] == [3.0, 3.0]
    assert summary["not_detectable"]["101"] == [{"id": "E1", "would_show": e1["would_show"]}]
    assert set(summary["methods"]) == {"bands", "trend"}  # the baselines; no learned model ran here


@pytest.mark.slow
def test_evaluate_seeds_on_the_physics_cell_is_a_command_that_scores_its_story_against_recorded_faults(tmp_path):
    story = tmp_path / "bench.json"
    story.write_text(json.dumps(STORY))
    out = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--simulator", "physics",
                             "--story-scenario", str(story), "--story-seeds", "101", "--healthy-seeds", "",
                             "--case-seeds", "", "--cause-seeds", "", "--no-tspulse", "--no-chronos", "--out",
                             str(out)], capture_output=True, text=True, timeout=900)
    assert result.returncode == 0, result.stderr
    assert "scored against recorded faults" in result.stdout
    streams = json.loads(out.read_text())["streams"]
    assert streams["simulator"] == "physics" and streams["story_seeds"] == [101]
    assert streams["recorded_faults"]["out_of_spec_and_stop"]["101"]["U1"] == [3.0, 3.0]
