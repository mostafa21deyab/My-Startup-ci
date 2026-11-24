"""The fair model setup (#72, spec #62 K1-K4, K11): every learned model beside every simple baseline, each method's
threshold tuned to one false-positive rate on held-out healthy time only, calibration and CPU cost reported.

Seam 1, the benchmark command (`evaluate-seeds --fair`, `fair_setup.evaluate_dataset_fair`), with fakes at the
existing model seams (TSPulse's `ad_scores`, the forecaster's `forecast`). Fixtures are hand-built in the datasets'
real file formats with known answers:
- UCI Hydraulic: 100 cycles, one PS2 value per second (60 per row); healthy PS2 = 100.0-100.4 bar, a valve-lag
  episode reads 20 bar for seconds 9-13 of its cycles. Training split = cycles 1-60; its last 20 % by time (cycles
  49-60) is the validation split, cycles 61-100 the test split.
- MetroPT-3: rows every 10 s, panel pressure 9.00/9.02 bar; a leak lets it fall 1 bar/h inside failure report 4.
"""

from datetime import datetime, timedelta
import json
import sqlite3
import subprocess
import sys

import pytest

from embodiq import fair_setup, metropt3
from embodiq.fair_setup import DETECTION_BASELINES, FORECAST_BASELINES, evaluate_dataset_fair
from embodiq.multi_seed import MissingBaseline
from embodiq.truth import RunStillLive, read_run
from test_metropt3 import HEADER
from test_skab import EXPERIMENTS, skab_files

LAG = (80, 81, 82)  # test cycles with valve lag (73 %)


def uci(directory, lag=LAG, spike=None, held_out_scale=1.0):
    """100 cycles of PS2, one value per second. `spike`: (cycle, seconds, bar) written into a healthy cycle."""
    directory.mkdir(parents=True, exist_ok=True)
    rows, profile = [], []
    for cycle in range(1, 101):
        values = []
        for second in range(60):
            value = 100 + 0.1 * ((cycle * 7 + second) % 5)
            if cycle in lag and 9 <= second <= 13:
                value = 20 + 0.1 * (second % 2)
            if spike and cycle == spike[0] and second in spike[1]:
                value = spike[2] + 0.1 * (second % 2)  # changes every second, so each second is a report
            if cycle > 60:
                value *= held_out_scale
            values.append(f"{value:.3f}")
        rows.append("\t".join(values))
        profile.append(f"100\t{73 if cycle in lag else 100}\t0\t130\t0")
    (directory / "PS2.txt").write_text("\n".join(rows) + "\n")
    (directory / "profile.txt").write_text("\n".join(profile) + "\n")
    return directory


class FakeAD:
    """A stand-in for TSPulse at its anomaly-scoring seam: every head scores the mean square of the newest
    `aggregation_length` standardised values (the forecast head: the newest step's square change). It records the
    length of every window it is given."""

    id, version, title = "fake-ad", "1", "fake anomaly scorer"

    def __init__(self):
        self.lengths, self.calls = [], 0

    def ad_scores(self, windows, aggregation_length=64):
        self.calls += 1
        out = []
        for w in windows:
            self.lengths.append(len(w))
            newest = w[-aggregation_length:]
            square = sum(v * v for row in newest for v in row) / (len(newest) * len(newest[0]))
            out.append({"time": square, "fft": square, "forecast": (w[-1][0] - w[-2][0]) ** 2})
        return out


def rows(report):
    return {row["method"]: row for row in report["rows"]}


def test_every_threshold_is_tuned_on_validation_healthy_time_only_to_one_false_positive_rate(tmp_path):
    # A healthy validation cycle (55) reads 103.0-103.1 bar for 3 s: at least 2.8 bar over the healthy median, about
    # 19 healthy spreads (MAD 0.1 bar × 1.4826). The budget on 0.2 healthy h at 1 per 40 h is 0 deviations or warnings: every threshold
    # has to sit just above what validation healthy time scored.
    plain = evaluate_dataset_fair("uci-hydraulic", uci(tmp_path / "a", spike=(55, (30, 31, 32), 103.0)),
                                  scorer=FakeAD(), workdir=tmp_path / "run-a")
    by_method = rows(plain)
    assert set(by_method) == {*DETECTION_BASELINES, "tspulse"}
    bands = by_method["bands"]["threshold"]
    assert bands["target_rate"] == 1 / 40 and bands["budget"] == 0
    assert bands["validation_healthy_hours"] == pytest.approx(0.2) and bands["validation_false_positives"] == 0
    assert bands["value"] == pytest.approx(2.8 / (0.1 * 1.4826), rel=0.01)
    assert plain["split"]["validation"] == ["cycles 1-60, last 20% (validation)"]
    # Test PS2 ×1.5: not one threshold moves (nothing of the test split tunes anything).
    scaled = evaluate_dataset_fair("uci-hydraulic", uci(tmp_path / "b", spike=(55, (30, 31, 32), 103.0),
                                                        held_out_scale=1.5), scorer=FakeAD(), workdir=tmp_path / "run-b")
    assert {m: r["threshold"] for m, r in rows(scaled).items()} == {m: r["threshold"] for m, r in by_method.items()}
    # Without the validation spike the bands' threshold falls to the healthy scatter (|z| at most 0.2 / 0.148).
    calm = evaluate_dataset_fair("uci-hydraulic", uci(tmp_path / "c"), scorer=FakeAD(), workdir=tmp_path / "run-c")
    assert rows(calm)["bands"]["threshold"]["value"] < 2
    for row in by_method.values():
        assert row["label"].startswith("real analogue") and row["runs"] == by_method["bands"]["runs"]
        # The lag episode (cycles 80-82) is the one test recorded fault; 37 healthy cycles: 0.62 h.
        assert row["episodes"] == 1 and row["healthy_hours"] == pytest.approx(37 / 60, abs=0.01)


def test_every_learned_model_sits_beside_every_baseline_or_the_benchmark_fails(tmp_path):
    data = uci(tmp_path / "data")
    report = evaluate_dataset_fair("uci-hydraulic", data, scorer=FakeAD(), workdir=tmp_path / "run")
    learned = rows(report)["tspulse"]
    assert learned["role"] == "learned" and learned["family"] == "detection"
    assert {r["method"] for r in report["rows"] if r["role"] == "baseline"} == set(DETECTION_BASELINES)
    # 20 bar for 5 s of each lag cycle: bands, EWMA and CUSUM hit it; the random score is beside them all.
    for method in ("bands", "ewma", "cusum"):
        assert rows(report)[method]["hits"] == 1, method
    with pytest.raises(MissingBaseline, match="tspulse has no cusum"):
        evaluate_dataset_fair("uci-hydraulic", data, scorer=FakeAD(), workdir=tmp_path / "run-2",
                              methods=("bands", "ewma", "random-score", "tspulse"))


def test_tspulse_gets_its_documented_history_and_its_cost_is_reported(tmp_path):
    scorer = FakeAD()
    report = evaluate_dataset_fair("uci-hydraulic", uci(tmp_path / "data"), scorer=scorer, workdir=tmp_path / "run")
    # Never fewer than 512 points of history: each window is 512 points and the newest one.
    assert scorer.lengths and set(scorer.lengths) == {513}
    # The test split starts warm (the last 513 training seconds before it, history only), so it scores every one of
    # its 40 cycles' seconds; the validation cycles 49-60 score from their 513th second.
    assert len(scorer.lengths) == 40 * 60 + (12 * 60 - 512)
    tspulse = rows(report)["tspulse"]
    assert tspulse["threshold"]["head"] == "ensemble"  # no recorded fault in the validation split to pick a head
    assert tspulse["cost"]["scores"] == len(scorer.lengths) and tspulse["cost"]["cpu_seconds"] >= 0
    assert report["cost"]["machine"]["cpus"] and "platform" in report["cost"]["machine"]


def test_recorded_faults_stay_unreadable_while_the_models_score(tmp_path):
    probes = []

    class Probe(FakeAD):
        def ad_scores(self, windows, aggregation_length=64):
            for path in [tmp_path / "run" / "test" / "truth.sqlite"]:
                try:
                    read_run(path)
                    probes.append("read")
                except RunStillLive:
                    probes.append("hidden")
                except sqlite3.OperationalError:
                    probes.append("absent")
            return super().ad_scores(windows, aggregation_length)

    evaluate_dataset_fair("uci-hydraulic", uci(tmp_path / "data"), scorer=Probe(), workdir=tmp_path / "run")
    assert "hidden" in probes and "read" not in probes


DECLINE = datetime(2020, 7, 15, 14, 40)  # inside failure report 4 (14:30-19:00): TP3 falls 1 bar/h from here


def metropt(directory, train_days=3):
    """Training rows for `train_days` up to 2020-04-01 and held-out rows 2020-07-15 00:00-19:00, every 10 s; panel
    pressure 9.00/9.02 bar (the lowest per 0.2 h step is 9.00), falling 1 bar/h from 14:40 on the failure day."""
    directory.mkdir(parents=True, exist_ok=True)
    lines, index = [HEADER], 0
    for first, last in ((datetime(2020, 4, 1) - timedelta(days=train_days), datetime(2020, 4, 1)),
                        (datetime(2020, 7, 15), datetime(2020, 7, 15, 19))):
        when = first
        while when < last:
            tp3 = 9.0 + 0.02 * (index % 2)
            if when >= DECLINE:
                tp3 -= (when - DECLINE).total_seconds() / 3600
            lines.append(f"{index * 10},{when:%Y-%m-%d %H:%M:%S},{tp3:.3f},{tp3:.3f},{tp3:.3f},-0.02,{tp3:.3f},"
                         f"60.0,0.04,1.0,0.0,1.0,1.0,0.0,1.0,1.0,1.0")
            when += timedelta(seconds=10)
            index += 1
    (directory / metropt3.FILE).write_text("\n".join(lines) + "\n")
    return directory


class Band:
    """A fake forecaster at the Chronos seam: every step's deciles are the last value + `offset` + (level - 0.5) ×
    `width`. It records the length of every context it is given."""

    id, version = "fake-band", "1"

    def __init__(self, size, width, offset=0.0):
        self.size, self.title, self.width, self.offset, self.lengths = size, f"band {size}", width, offset, []

    def forecast(self, context, steps):
        self.lengths.append(len(context))
        levels = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
        return [[context[-1] + self.offset + (level - 0.5) * self.width for level in levels]] * steps


def test_chronos_runs_its_history_sweep_and_its_calibration_is_measured_per_horizon_step(tmp_path):
    wide, high = Band("wide", width=1000.0), Band("high", width=0.1, offset=10.0)
    report = evaluate_dataset_fair("metropt-3", metropt(tmp_path / "data"), forecasters=[wide, high],
                                   workdir=tmp_path / "run")
    by_method = rows(report)
    contexts = fair_setup.SETTINGS["forecast"]["contexts"]
    learned = {f"chronos-{size}-ctx{c}" for size in ("wide", "high") for c in contexts}
    assert learned <= set(by_method)
    assert set(FORECAST_BASELINES) | set(DETECTION_BASELINES) <= set(by_method)
    for name in learned:
        assert by_method[name]["role"] == "learned" and by_method[name]["family"] == "forecast"
        assert by_method[name]["channels"] == ["TP3"] and by_method[name]["threshold"]["target_rate"] == 1 / 40
    # No forecast before one 16-step input patch; never more history than the context setting.
    assert min(wide.lengths) == 16 and max(wide.lengths) <= max(contexts)
    calibration = report["calibration"]
    # The wide band holds every realised step (coverage 1 at each of the 40 steps); its PIT sits in the middle:
    # the realised value equals the median (healthy) or moves by less than 0.4 × width (the 1 bar/h fall).
    wide_cal = calibration["chronos-wide-ctx16"]
    assert wide_cal["horizon_steps"] == 40 and set(wide_cal["share_inside_10_90_per_step"]) == {1.0}
    assert sum(wide_cal["pit_all_steps"][4:6]) == sum(wide_cal["pit_all_steps"]) > 0
    # 10 bar above the series every time: never covered, every realised step below all nine deciles (PIT bin 0).
    high_cal = calibration["chronos-high-ctx40"]
    assert set(high_cal["share_inside_10_90_per_step"]) == {0.0}
    assert high_cal["pit_all_steps"][0] == sum(high_cal["pit_all_steps"]) > 0
    # Baselines with bootstrapped paths are calibrated the same way; the plain straight line has no quantiles.
    assert {"last-value", "drift", "straight-line-bootstrap"} <= set(calibration)
    assert "straight-line-trend" not in calibration and "random-chance" not in calibration
    assert all("not independent" in c["label"] for c in calibration.values())
    for name in learned:
        assert report["cost"]["methods"][name]["scores"] > 0


class WithCovariate(Band):
    """A fake at the Chronos-2 seam: it takes past covariates beside the context and records them."""

    covariates = True

    def __init__(self):
        super().__init__("2", width=1000.0)
        self.given = []

    def forecast_batch(self, contexts, steps, covariates=None):
        self.given += [(len(c), {k: len(v) for k, v in cov.items()}) for c, cov in zip(contexts, covariates)]
        return [self.forecast(c, steps) for c in contexts]


def test_chronos_2_gets_the_compressor_state_as_a_past_covariate_beside_each_context(tmp_path):
    model = WithCovariate()
    report = evaluate_dataset_fair("metropt-3", metropt(tmp_path / "data"), forecasters=[model],
                                   workdir=tmp_path / "run")
    assert model.given and all(set(cov) == {"COMP"} and cov["COMP"] == n for n, cov in model.given)
    assert {f"chronos-2-ctx{c}" for c in fair_setup.SETTINGS["forecast"]["contexts"]} <= set(rows(report))


class HalfChance(Band):
    """A fake whose every forecast puts the median exactly on the limit (TP3 falling to 7 bar): a 50 % chance at
    every step of every assessment, healthy or not."""

    def forecast(self, context, steps):
        self.lengths.append(len(context))
        return [[-7.0 + (level - 0.5) for level in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)]] * steps


def test_a_warning_held_open_all_day_is_not_one_false_warning(tmp_path):
    # Warning on every check opens one warning on the unbroken validation series and holds it: counted on openings
    # alone that is 1 false positive, within the budget of 1 for 48 validation healthy h (10 training days, last 20 %).
    # Counted again every 8 h it stays open it is 6, so the threshold goes above 50 % and the constant chance never
    # warns on the test day.
    report = evaluate_dataset_fair("metropt-3", metropt(tmp_path / "data", train_days=10),
                                   forecasters=[HalfChance("half", 0)], workdir=tmp_path / "run")
    row = rows(report)["chronos-half-ctx16"]
    assert row["threshold"]["validation_healthy_hours"] == pytest.approx(48, abs=0.3)
    assert row["threshold"]["value"] > 0.5 and row["threshold"]["budget"] == 1
    assert row["hits"] == 0 and row["false_positives"] == 0
    assert row["false_positives_counted_as_tuned"]["count"] == 0


def test_evaluate_seeds_fair_writes_the_fair_section(tmp_path):
    out = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--fair", "--dataset", "uci-hydraulic",
                             "--dataset-dir", str(uci(tmp_path / "data")), "--skip-simulator", "--no-tspulse",
                             "--no-chronos", "--out", str(out)], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    fair = json.loads(out.read_text())["fair"]
    section = fair["datasets"]["uci-hydraulic"]
    assert {r["method"] for r in section["rows"]} == set(DETECTION_BASELINES)
    assert any("TSPulse" in line for line in section["off"])
    assert fair["settings"]["target_false_positives_per_healthy_hour"] == 1 / 40
    assert "bands" in result.stdout and "matched" in result.stdout


def test_skab_tunes_each_experiment_on_the_others_and_a_quantised_channel_gets_a_band(tmp_path):
    # Pressure is quantised as SKAB's often is: 0.382638 bar, every 5th row one 0.001 bar step up (MAD 0). In
    # other/6 it drops to 0.370 bar in the faulty rows 450-539, 12.6 steps below; in other/5 a healthy held-out
    # burst (rows 570-572) reads 0.392 bar, 9.4 steps above.
    def pressure(name, row):
        if name == "other/6" and 450 <= row < 540:
            return 0.370 + 0.0001 * (row % 2)
        if name == "other/5" and 570 <= row < 573:
            return 0.392 + 0.0001 * (row % 2)
        return 0.382638 + 0.001 * (row % 5 == 0)

    data = skab_files(tmp_path / "data")
    for name in EXPERIMENTS:
        path = data / "data" / f"{name}.csv"
        lines = path.read_text().splitlines()
        column = lines[0].split(";").index("Pressure")
        for row in range(1, len(lines)):
            cells = lines[row].split(";")
            cells[column] = f"{pressure(name, row - 1):.6f}"
            lines[row] = ";".join(cells)
        path.write_text("\n".join(lines) + "\n")
    report = evaluate_dataset_fair("skab", data, workdir=tmp_path / "run")
    bands = rows(report)["bands"]
    per = bands["threshold"]["per_experiment"]
    # Each experiment's threshold comes from the other one's held-out healthy rows only (leave one out): other/6 is
    # judged with other/5's burst in view (≈ 9.4 steps), other/5 with nothing above the healthy scatter of other/6.
    assert per["other/6 rows 401-600"] == pytest.approx(9.36, abs=0.1)
    assert per["other/5 rows 401-600"] < per["other/6 rows 401-600"]
    assert report["split"]["validation"] == "the other experiments' held-out rows (leave one out)"
    # The quantised Pressure has a band (its MAD floored at its 0.001 bar step), so the bands see its drop.
    assert any(f[1] == "Pressure" for fit in report["fitted"].values() for f in fit["floored_examples"])
    assert bands["hits"] == 2 and bands["episodes"] == 2


PHYSICS_STORY = {"format": "physics", "name": "fair-bench", "title": "fair bench", "machine_hours": 12, "seed": 3,
                 "reset_hours": 1, "conditions": {"pack_mass_kg": 4.0},
                 "faults": [{"id": "C1", "kind": "C", "station": "pusher", "component": "guide P1-G1",
                             "starting_age": 2.08}]}


@pytest.mark.slow
def test_the_physics_cell_tunes_on_its_validation_healthy_seeds_and_scores_its_story_seeds(tmp_path):
    story = tmp_path / "story.json"
    story.write_text(json.dumps(PHYSICS_STORY))
    band = Band("wide", width=1000.0)
    report = fair_setup.evaluate_physics_fair([band], run_seconds=15, workdir=tmp_path / "run",
                                              story_scenario=str(story),
                                              seeds={"fit_seeds": [1, 2], "validation_seeds": [401],
                                                     "test_story_seeds": [101], "test_healthy_seeds": [201]})
    by_method = rows(report)
    assert set(DETECTION_BASELINES) | set(FORECAST_BASELINES) <= set(by_method)
    for row in by_method.values():
        assert row["label"].startswith("simulated (physics cell)") and row["time_unit"] == "h"
        assert row["threshold"]["validation_healthy_hours"] == pytest.approx(48.0)
        assert row["healthy_hours"] == pytest.approx(48.0)  # the one healthy test seed
    assert any("TSPulse not run on the physics cell" in line and "512" in line for line in report["off"])
    assert "chronos-wide-ctx16" in by_method and by_method["chronos-wide-ctx16"]["role"] == "learned"


def three_experiments(directory, short_rows=None):
    """SKAB files of other/5, other/6 and other/7 (sharp, faulty rows 450-539); other/7 cut to `short_rows`."""
    from datetime import datetime
    experiments = dict(EXPERIMENTS, **{"other/7": {"start": datetime(2020, 2, 8, 18), "onset": "sharp",
                                                   "changepoints": (450,)}})
    data = skab_files(directory, experiments)
    if short_rows:
        path = data / "data" / "other" / "7.csv"
        path.write_text("\n".join(path.read_text().splitlines()[:short_rows + 1]) + "\n")
    return data


def test_a_run_tspulse_cannot_score_is_said_and_its_baselines_are_compared_on_the_same_runs(tmp_path):
    # Review T1: other/7 has 500 rows, fewer than TSPulse's 512-point history, so TSPulse cannot score it. The
    # report says so, and TSPulse is set beside every baseline on the two experiments it did score, not all three.
    report = evaluate_dataset_fair("skab", three_experiments(tmp_path / "data", 500), scorer=FakeAD(),
                                   workdir=tmp_path / "run")
    tspulse = next(r for r in report["rows"] if r["method"] == "tspulse")
    assert tspulse["scored_runs"] == ["other/5 rows 401-600", "other/6 rows 401-600"]
    assert any("tspulse" in line and "other/7" in line and "512" in line for line in report["off"])
    same = [r for r in report["rows"] if r["runs"] == tspulse["runs"] and r["role"] == "baseline"]
    assert {r["method"] for r in same} == set(DETECTION_BASELINES)
    assert all(r["scored_runs"] == tspulse["scored_runs"] and r["episodes"] == 2 for r in same)
    everything = next(r for r in report["rows"] if r["method"] == "bands" and r["runs"] != tspulse["runs"])
    assert everything["episodes"] == 3 and len(everything["scored_runs"]) == 3
