"""Multi-seed evaluation: the full story and healthy runs replayed offline over several seeds, scored by the
scorecard's own sections, each model beside its simple baseline, median and spread across seeds. The fast suite
runs one seed of each with the fake TSPulse scorer and fake forecaster at their seams; the real command
(`python -m embodiq evaluate-seeds`) runs five of each with the real models when set up."""

import json
import subprocess
import sys

from embodiq.fault_scenarios import load_scenario
from embodiq.multi_seed import evaluate, record, spread
from embodiq.truth import read_run
from test_early_warning import FakeForecaster
from test_tspulse import HEALTH


def test_a_replay_writes_truth_on_the_replay_clock_and_evidence_as_collected(tmp_path):
    paths = record(tmp_path, load_scenario("air-leak"), 45)
    run = read_run(paths["truth"])
    assert run["started_at"].startswith("2026-01-01T06:00:00") and run["ended_at"] > run["started_at"]
    [fault] = run["injected_faults"]
    assert fault["id"] == "A1" and run["started_at"] < fault["began_at"] < run["ended_at"]


def test_the_report_has_every_seed_and_the_median_and_spread_of_each_comparison(tmp_path):
    out = tmp_path / "report.json"
    evaluate(out, story_seeds=(47,), healthy_seeds=(45,), case_seeds=(), cause_seeds=(), health=HEALTH,
             forecaster=FakeForecaster(), workdir=tmp_path / "runs")
    report = json.loads(out.read_text())
    streams = report["streams"]
    assert streams["story_seeds"] == [47] and streams["healthy_seeds"] == [45]
    [story], [healthy] = streams["per_seed"]["story"], streams["per_seed"]["healthy"]
    for method in ("bands", "tspulse"):
        faults = story[method]["faults"]
        assert set(faults) == {"A1", "B1", "C1", "D1", "E1", "E2"}
        for fault in faults.values():
            # Declared at the persist-th report, so never earlier than its first report outside healthy.
            if fault["lead_hours"] is not None:
                assert fault["first_report_lead_hours"] >= fault["lead_hours"]
        summary = streams["summary"]["deviations"][method]
        assert summary["false_positives_healthy"]["values"] == [healthy[method]["deviations"]]  # all false: no fault
        assert summary["lead_hours"]["A1"]["values"] == [faults["A1"]["lead_hours"]]
    warnings = streams["summary"]["early_warning"]
    assert set(warnings) == {"trend", "chronos"} and set(warnings["trend"]["lead_hours"]) <= {"A1", "C1", "D1"}
    assert warnings["trend"]["false_warnings_healthy"]["n"] == 1
    assert isinstance(streams["baseline_wins"], list)
    assert "not evidence about a real machine" in report["note"]


def test_spread_is_the_median_and_range_of_the_seeds_that_have_a_value():
    assert spread([1.0, None, 3.0, 2.0]) == {"median": 2.0, "low": 1.0, "high": 3.0, "n": 3, "missing": 1,
                                              "values": [1.0, None, 3.0, 2.0]}
    assert spread([None])["median"] is None


def test_evaluate_seeds_is_a_command():
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--help"], capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0 and "--story-seeds" in result.stdout and "--out" in result.stdout


def test_a_stream_method_without_its_baseline_fails_the_benchmark_on_either_cell(tmp_path):
    # Owner rule (always a baseline), review S6: the simulated streams enforce it as the dataset sections do.
    import pytest
    from embodiq.multi_seed import MissingBaseline, evaluate_streams
    for cell in ("legacy", "physics"):
        with pytest.raises(MissingBaseline, match="tspulse.*bands"):
            evaluate_streams((47,), (45,), health=HEALTH, workdir=tmp_path / cell, cell=cell, methods=("tspulse",))
        with pytest.raises(MissingBaseline, match="chronos.*trend"):
            evaluate_streams((47,), (45,), forecaster=FakeForecaster(), workdir=tmp_path / cell, cell=cell,
                             methods=("bands", "chronos"))
        assert not (tmp_path / cell).exists()  # refused before any run was played
