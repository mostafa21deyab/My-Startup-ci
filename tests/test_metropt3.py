"""MetroPT-3 through the data contract (#67, spec #62 Track 2): a metro train's air production unit, its four
operator-reported air leaks kept apart as recorded faults, every method beside its simple baselines on the
held-out split.

Seam 1, the benchmark command (`evaluate-seeds --dataset metropt-3`, `multi_seed.evaluate_dataset`), with a fake
forecaster at the Chronos seam. Two fixtures in MetroPT-3's real file format (one CSV: index column stepping by 10,
timestamp, 7 analogue and 8 digital columns):
- `tests/fixtures/metropt-3`: real rows copied from the dataset (see its README): 3 h of the training split and
  6.5 h around the fourth failure window (2020-07-15 14:30-19:00);
- `hand_built`: rows written here with known answers (healthy panel pressure 9.00/9.02 bar, the compressor loaded
  60 s in every 600 s; from 14:40 on the failure day the pressure falls 1 bar/h and the compressor stays loaded).
Existing seam, the packaging demo's network path: the OPC UA smoke test.
"""

from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys

import pytest

from embodiq import metropt3, multi_seed
from embodiq.datasets import DatasetMissing, load
from embodiq.multi_seed import MissingBaseline, evaluate_dataset
from embodiq.store import connect_readonly
from embodiq.truth import RunStillLive, read_run
from test_early_warning import FakeForecaster

FIXTURE = Path(__file__).parent / "fixtures" / "metropt-3"
HEADER = (",timestamp,TP2,TP3,H1,DV_pressure,Reservoirs,Oil_temperature,Motor_current,COMP,DV_eletric,Towers,MPG,"
          "LPS,Pressure_switch,Oil_level,Caudal_impulses")
DECLINE = datetime(2020, 7, 15, 14, 40)  # the hand-built leak: panel pressure falls 1 bar/h from here on
WINDOW = (datetime(2020, 7, 15, 14, 30), datetime(2020, 7, 15, 19, 0))  # failure report 4 on the dataset page


def hand_built(directory, held_out_scale=1.0):
    """Training rows 2020-03-31 18:00-24:00 and held-out rows 2020-07-15 06:00-19:00, every 10 s."""
    directory.mkdir(parents=True, exist_ok=True)
    lines, index = [HEADER], 0
    for first, last in ((datetime(2020, 3, 31, 18), datetime(2020, 4, 1)),
                        (datetime(2020, 7, 15, 6), datetime(2020, 7, 15, 19))):
        when = first
        while when < last:
            seconds = (when - first).total_seconds()
            tp3 = 9.0 + 0.02 * (index % 2)
            loaded = seconds % 600 < 60
            if when >= DECLINE:
                tp3 -= (when - DECLINE).total_seconds() / 3600
                loaded = True
            if when.month == 7:
                tp3 *= held_out_scale
            comp = 0.0 if loaded else 1.0
            lines.append(f"{index * 10},{when:%Y-%m-%d %H:%M:%S},{tp3 - 0.01:.3f},{tp3:.3f},{tp3:.3f},-0.02,{tp3:.3f},"
                         f"60.0,{6.0 if loaded else 0.04},{comp},{1 - comp},1.0,1.0,0.0,1.0,1.0,1.0")
            when += timedelta(seconds=10)
            index += 1
    (directory / metropt3.FILE).write_text("\n".join(lines) + "\n")
    return directory


def rows(report):
    return {row["method"]: row for row in report["rows"]}


def seconds_after(start, seconds):
    return (start + timedelta(seconds=seconds)).isoformat()


def test_each_method_beside_its_baselines_on_the_hand_built_leak_with_known_answers(tmp_path):
    report = evaluate_dataset("metropt-3", hand_built(tmp_path / "data"), forecaster=FakeForecaster(spread=1.0),
                              workdir=tmp_path / "run")
    by_method = rows(report)
    assert set(by_method) == {"fixed-threshold", "rolling-z", "duty-change", "straight-line-trend", "chronos"}
    chronos, trend = by_method["chronos"], by_method["straight-line-trend"]
    assert chronos["role"] == "learned" and chronos["baseline"] == "straight-line-trend"
    assert {row["runs"] for row in by_method.values()} == {chronos["runs"]}
    for method, row in by_method.items():
        assert row["label"].startswith("real analogue") and "air production unit" in row["label"]
        assert row["channels"] == (["COMP"] if method == "duty-change" else ["TP3"])
        # Only the fourth window has observations; the other three reports are not scored, not misses.
        assert (row["episodes"], row["not_scored"], row["hits"], row["misses"]) == (1, 3, 1, 0), method
        # 13 h of held-out rows, 4.5 h of them inside the window; the months without rows are not healthy time.
        assert row["healthy_hours"] == 8.5 and row["false_positives"] == 0 and row["false_positives_per_healthy_hour"] == 0
        assert row["hit_share_ci_95"][1] == 100.0 and row["hit_share_ci_95"][0] < 25  # one event: a wide interval
        assert row["lead_to_stop_s"]["n"] == 1
    # Below 7 bar from 16:40 (1 bar/h from 9.0), every row from 16:41:12 (odd rows 0.02 higher): 3rd report.
    threshold = by_method["fixed-threshold"]["detection_delay_s"]["median"]
    assert 2 * 3600 + 11 * 60 <= threshold <= 2 * 3600 + 12 * 60
    assert by_method["fixed-threshold"]["lead_to_stop_s"]["median"] == pytest.approx(4.5 * 3600 - threshold)
    # The compressor stays loaded from 14:41 (it would have unloaded): above its healthy 10 % within a minute.
    assert 11 * 60 <= by_method["duty-change"]["detection_delay_s"]["median"] <= 12 * 60
    # The rolling z-score sees the decline begin against a flat last hour (sd 0.01 bar) within minutes.
    assert 10 * 60 <= by_method["rolling-z"]["detection_delay_s"]["median"] <= 20 * 60
    # The straight line over 4 h turns once 7 of its 21 steps fall (~16:05); it reaches 7 bar within 8 h.
    assert 2.4 * 3600 <= trend["lead_to_stop_s"]["median"] <= 3.2 * 3600
    assert chronos["lead_to_stop_s"]["median"] > trend["lead_to_stop_s"]["median"]
    # The fake forecast warns once its first complete steps fall (~15:12): later than the rolling z-score, and the
    # report says so beside Chronos's own baseline.
    assert any(line.startswith("median detection delay: rolling-z") and "chronos" in line
               for line in report["baseline_wins"])


def test_a_learned_model_without_its_baseline_on_the_same_runs_fails_the_benchmark(tmp_path):
    with pytest.raises(MissingBaseline, match="chronos.*straight-line-trend"):
        evaluate_dataset("metropt-3", hand_built(tmp_path / "data"), forecaster=FakeForecaster(),
                         methods=("fixed-threshold", "chronos"), workdir=tmp_path / "run")


def test_the_failure_window_becomes_a_recorded_fault_kept_apart_and_hidden_while_the_models_run(tmp_path):
    probes = []

    class Probe(FakeForecaster):
        def forecast(self, context, steps):
            try:
                read_run(tmp_path / "run" / "truth.sqlite")
                probes.append("read")
            except RunStillLive:
                probes.append("hidden")
            return super().forecast(context, steps)

    report = evaluate_dataset("metropt-3", FIXTURE, forecaster=Probe(spread=1.0), workdir=tmp_path / "run")
    assert probes and set(probes) == {"hidden"}
    truth = read_run(tmp_path / "run" / "truth.sqlite")
    fourth = next(f for f in truth["recorded_faults"] if f["id"] == "air-leak-4")
    assert (fourth["kind"], fourth["out_of_spec_at"], fourth["stop_at"]) == (
        "air leak", "2020-07-15T14:30:00+00:00", "2020-07-15T19:00:00+00:00")
    assert fourth["began_at"] == fourth["out_of_spec_at"] and fourth["repaired_at"] is None
    assert "not an exact onset" in fourth["params"]["window"]
    assert len(truth["recorded_faults"]) == 4  # all four reports fall in the held-out split
    with closing(connect_readonly(tmp_path / "run" / "evidence.sqlite")) as db:
        signals = {row[0] for row in db.execute("SELECT DISTINCT signal FROM observations")}
    assert signals == {"TP3", "COMP"}  # observations only; no failure table, no window column
    section = report["sections"]["fixed-threshold"]
    assert [r["result"] for r in section["rows"]].count("Not scored (no observations in it)") == 3


def test_the_report_states_the_measured_sample_rate_and_names_the_column(tmp_path):
    report = evaluate_dataset("metropt-3", FIXTURE, forecaster=None, workdir=tmp_path / "run")
    dataset = report["dataset"]
    assert dataset["licence"] == "CC BY 4.0" and "10.24432/C5VW3R" in dataset["citation"]
    rate = dataset["measured_rate"]
    # The fixture's real rows are 9-10 s apart: the documentation's 1 Hz does not hold.
    assert rate["median_seconds"] == 10.0 and rate["hz"] == 0.1 and "1 Hz" in rate["stated"]
    assert dataset["channels"]["TP3"]["unit"] == "bar" and "panel" in dataset["channels"]["TP3"]["replay"]
    assert dataset["channels"]["COMP"]["kind"] == "Boolean"
    assert any("Chronos off" in line for line in report["off"])
    assert set(rows(report)) == {"fixed-threshold", "rolling-z", "duty-change", "straight-line-trend"}
    assert report["fitted"]["early_warning"]["series"]["signal"] == "TP3"
    assert report["fitted"]["early_warning"]["series"]["limit"] == metropt3.LPS_BAR


def test_the_time_split_keeps_held_out_rows_out_of_every_fit(tmp_path):
    plain = evaluate_dataset("metropt-3", hand_built(tmp_path / "a"), forecaster=FakeForecaster(),
                             workdir=tmp_path / "run-a")
    shifted = evaluate_dataset("metropt-3", hand_built(tmp_path / "b", held_out_scale=0.5),
                               forecaster=FakeForecaster(), workdir=tmp_path / "run-b")
    assert plain["split"]["train"][1] == plain["split"]["held-out"][0] == "2020-04-01T00:00:00+00:00"
    assert plain["fitted"] == shifted["fitted"]  # held-out pressure ×0.5: the duty band stays the training one
    assert plain["fitted"]["rules"]["duty-change"]["band"]["median"] == 0.1
    with closing(connect_readonly(tmp_path / "run-a" / "evidence.sqlite")) as db:
        first = db.execute("SELECT MIN(source_timestamp) FROM observations").fetchone()[0]
    assert first.startswith("2020-07-15T06:00:00")


def test_no_model_input_changes_when_only_the_recorded_faults_change(tmp_path, monkeypatch):
    seen = {}

    class Recording(FakeForecaster):
        def __init__(self, key):
            super().__init__(spread=1.0)
            self.key = key

        def forecast(self, context, steps):
            seen.setdefault(self.key, []).append(json.dumps(context))
            return super().forecast(context, steps)

    data = hand_built(tmp_path / "data")
    first = evaluate_dataset("metropt-3", data, forecaster=Recording("a"), workdir=tmp_path / "run-a")
    # Same rows, another failure table: the fourth window moved to the healthy morning.
    moved = metropt3.FAILURES[:3] + (("2020-07-15 07:00", "2020-07-15 09:00", None),)
    monkeypatch.setattr(metropt3, "FAILURES", moved)
    second = evaluate_dataset("metropt-3", data, forecaster=Recording("b"), workdir=tmp_path / "run-b")
    assert seen["a"] == seen["b"] and first["fitted"] == second["fitted"]
    assert rows(first)["fixed-threshold"]["hits"] == 1 and rows(second)["fixed-threshold"]["hits"] == 0


def test_a_slice_over_the_real_opc_ua_path_gives_the_same_evidence_as_the_offline_replay(tmp_path):
    smoke = multi_seed.network_smoke("metropt-3", FIXTURE, seconds=120, workdir=tmp_path)
    # 120 s of real rows, 9-10 s apart.
    assert smoke["seconds"] == 120 and 12 <= smoke["samples"] <= 14 and smoke["channels"] == ["TP3", "COMP"]
    assert smoke["observations"]["replayed"] == smoke["observations"]["network"] > 12
    assert smoke["same_evidence"] is True


def test_the_benchmark_command_writes_the_metropt_section(tmp_path):
    out = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--dataset", "metropt-3",
                             "--dataset-dir", str(hand_built(tmp_path / "data")), "--skip-simulator", "--no-tspulse",
                             "--no-chronos", "--out", str(out)], capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stderr
    assert "measured sample spacing median 10.0 s" in result.stdout
    section = json.loads(out.read_text())["datasets"]["metropt-3"]
    assert rows(section)["fixed-threshold"]["hits"] == 1 and "chronos" not in rows(section)


def test_a_missing_dataset_names_its_setup_command(tmp_path):
    with pytest.raises(DatasetMissing, match="setup-dataset metropt-3"):
        evaluate_dataset("metropt-3", tmp_path / "nothing-here", workdir=tmp_path / "run")


def real_dataset():
    try:
        return load("metropt-3")
    except DatasetMissing as error:
        pytest.skip(f"MetroPT-3 not set up here: {error}")


def test_the_real_file_is_sampled_every_10_s_not_at_the_documented_1_hz():
    adapter = real_dataset()
    rate = adapter.measured_rate()
    assert rate["median_seconds"] == 10.0  # research note Q7: median spacing 10 s
    faults = adapter.recorded_faults("held-out")
    assert [f["id"] for f in faults] == ["air-leak-1", "air-leak-2", "air-leak-3", "air-leak-4"]
    assert adapter.recorded_faults("train") == []
    assert adapter.split()["train"][0].startswith("2020-02-01")
