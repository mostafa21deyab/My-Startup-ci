"""The benchmark on SKAB (#68, spec #62): a water-loop test rig where the same fault (rotor imbalance) arrives with
different onset profiles, replayed offline through the data contract. Each experiment (one CSV file) is its own
run: fitted on its first 400 rows (SKAB's own protocol), its other rows replayed into a fresh evidence store, its
point labels and changepoint labels kept apart as recorded faults and read only after the run.

Seam 1, the benchmark command (`evaluate-seeds --dataset skab`, `multi_seed.evaluate_dataset`), with the fake
TSPulse scorer at its seam. The fixture is written here in SKAB's real file format (semicolon-separated, the
`datetime` column then eight channels then the two label columns, one row per second, `data/<group>/<n>.csv`)
with values built for known answers: SKAB is GPL-3.0, so no row of it is committed.
- `other/5.csv`, "sharp" rotor imbalance: Accelerometer1RMS jumps from about 0.202 g to about 0.300 g at row 450;
- `other/6.csv`, "linear" rotor imbalance: it climbs 0.001 g per row from row 450.
Both are back to healthy at row 540; 600 rows each, so rows 400-599 are held out.
"""

from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import zipfile

import pytest

from embodiq import multi_seed
from embodiq.datasets import DatasetMissing, Download, load, setup_dataset
from embodiq.multi_seed import evaluate_dataset
from embodiq.store import connect_readonly
from embodiq.truth import RunStillLive, read_run
from test_dataset_benchmark import file_server
from test_tspulse import FakeScorer

COLUMNS = ("Accelerometer1RMS", "Accelerometer2RMS", "Current", "Pressure", "Temperature", "Thermocouple",
           "Voltage", "Volume Flow RateRMS")
HEALTHY = {"Accelerometer1RMS": (0.2, 0.001), "Accelerometer2RMS": (0.27, 0.001), "Current": (2.2, 0.01),
           "Pressure": (0.382638, 0.0),  # constant, as SKAB's quantised pressure often is: no spread, no band
           "Temperature": (89.0, 0.01), "Thermocouple": (29.0, 0.01), "Voltage": (230.0, 0.1),
           "Volume Flow RateRMS": (125.0, 0.1)}
# Changepoint rows per experiment: where the profile starts, ends its transition (linear) and returns.
EXPERIMENTS = {"other/5": {"start": datetime(2020, 2, 8, 16), "onset": "sharp", "changepoints": (450, 540)},
               "other/6": {"start": datetime(2020, 2, 8, 17), "onset": "linear", "changepoints": (450, 490, 540)}}


def vibration(onset, row):
    """Accelerometer1RMS in the faulty rows 450-539 (alternating 0.001 g so every row is a new report)."""
    if onset == "sharp":
        return 0.3 + 0.001 * (row % 2)
    return 0.202 + 0.001 * (row - 449)


def skab_files(directory, experiments=EXPERIMENTS, rows=600, swap_labels=False, held_out_scale=1.0):
    """SKAB-format files under `directory/data`. `swap_labels` moves both label columns 100 rows later without
    touching a value; `held_out_scale` multiplies every held-out channel value (rows 400 on)."""
    for name, spec in experiments.items():
        path = directory / "data" / f"{name}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [";".join(("datetime", *COLUMNS, "anomaly", "changepoint"))]
        for row in range(rows):
            values = {c: base + step * ((row * 7 + i) % 5) for i, (c, (base, step)) in enumerate(HEALTHY.items())}
            if 450 <= row < 540:
                values["Accelerometer1RMS"] = vibration(spec["onset"], row)
            if row >= 400:
                values = {c: v * held_out_scale for c, v in values.items()}
            label_row = row - 100 if swap_labels else row
            anomaly = 1.0 if 450 <= label_row < 540 else 0.0
            changepoint = 1.0 if label_row in spec["changepoints"] else 0.0
            time = spec["start"] + timedelta(seconds=row)
            lines.append(";".join((time.strftime("%Y-%m-%d %H:%M:%S"), *(f"{values[c]:.6f}" for c in COLUMNS),
                                   str(anomaly), str(changepoint))))
        path.write_text("\n".join(lines) + "\n")
    return directory


def rows(report):
    return {row["method"]: row for row in report["rows"]}


def test_each_onset_profile_is_reported_per_method_with_its_delay_false_positives_and_channel(tmp_path):
    report = evaluate_dataset("skab", skab_files(tmp_path / "data"), scorer=FakeScorer(), workdir=tmp_path / "run")
    assert "real analogue" in report["note"].lower() and "water" in report["note"]
    by_onset = report["by_onset"]
    assert set(by_onset) == {"sharp", "linear"}
    sharp, linear = by_onset["sharp"], by_onset["linear"]
    assert sharp["experiment"] == "other/5" and sharp["kind"] == "rotor imbalance"
    assert sharp["onset_class"] == "sudden" and linear["onset_class"] == "gradual"
    for profile in (sharp, linear):
        assert set(profile["methods"]) == {"healthy-bands", "tspulse"}
        assert profile["methods"]["tspulse"]["baseline"] == "healthy-bands"
    bands_sharp, bands_linear = sharp["methods"]["healthy-bands"], linear["methods"]["healthy-bands"]
    # Healthy band of Accelerometer1RMS from rows 0-399: 0.202 ± 3·1.4826·0.001 = 0.19755-0.20645 g.
    # Sharp: out of band from row 450, declared at the 3rd report (row 452): 2 s after the fault began.
    assert bands_sharp["result"] == "Hit" and bands_sharp["delay_seconds"] == 2.0
    # Linear: 0.207 g at row 454 is the first value above 0.20645; declared at row 456: 6 s.
    assert bands_linear["result"] == "Hit" and bands_linear["delay_seconds"] == 6.0
    for result in (bands_sharp, bands_linear):
        assert result["channel"] == "Accelerometer1RMS" and result["false_positives"] == 0
        assert result["healthy_seconds"] == 110  # held-out rows 400-449 and 540-599
    # Pooled rows: N = 2 recorded faults, median delay 4 s (2 and 6), each number labelled, channels named.
    bands = rows(report)["healthy-bands"]
    assert bands["episodes"] == 2 and (bands["hits"], bands["misses"]) == (2, 0)
    assert bands["detection_delay_s"] | {"values": None} == {"median": 4.0, "low": 2.0, "high": 6.0, "n": 2,
                                                              "missing": 0, "values": None}
    assert bands["label"].startswith("real analogue") and "water" in bands["label"]
    assert bands["channels"] == list(COLUMNS)
    assert rows(report)["tspulse"]["runs"] == bands["runs"]


def test_point_labels_and_changepoint_labels_are_kept_apart_as_recorded_faults_hidden_while_models_run(tmp_path):
    probes = []

    class Probe(FakeScorer):
        """The fake scorer, also trying to read each experiment's truth store whenever the model is asked."""

        def errors(self, windows):
            for experiment in ("other-5", "other-6"):
                try:
                    read_run(tmp_path / "run" / experiment / "truth.sqlite")
                    probes.append((experiment, "read"))
                except RunStillLive:
                    probes.append((experiment, "hidden"))
                except sqlite3.OperationalError:
                    probes.append((experiment, "absent"))  # fitting, or not replayed yet
            return super().errors(windows)

    evaluate_dataset("skab", skab_files(tmp_path / "data"), scorer=Probe(), workdir=tmp_path / "run")
    # Each experiment's truth is hidden while its models run; other-5's is readable only once its run ended.
    assert ("other-5", "hidden") in probes and ("other-6", "hidden") in probes and ("other-6", "read") not in probes
    assert probes.index(("other-5", "read")) > max(i for i, p in enumerate(probes) if p == ("other-5", "hidden"))
    for experiment, onset, changepoints in (("other-5", "sharp", [451, 541]), ("other-6", "linear", [451, 491, 541])):
        with closing(connect_readonly(tmp_path / "run" / experiment / "evidence.sqlite")) as db:
            signals = {row[0] for row in db.execute("SELECT DISTINCT signal FROM observations")}
            first = db.execute("SELECT MIN(source_timestamp) FROM observations").fetchone()[0]
        assert signals == set(COLUMNS)  # no label column reaches evidence
        start = EXPERIMENTS[experiment.replace("-", "/")]["start"]
        assert first.startswith((start + timedelta(seconds=400)).strftime("%Y-%m-%dT%H:%M:%S"))  # held-out only
        truth = read_run(tmp_path / "run" / experiment / "truth.sqlite")
        point = [f for f in truth["recorded_faults"] if f["params"]["label"] == "point labels"]
        change = [f for f in truth["recorded_faults"] if f["params"]["label"] == "changepoint labels"]
        assert [(f["kind"], f["where"], f["params"]["rows"], f["params"]["onset"]) for f in point] == [
            ("rotor imbalance", "pump motor rotor", [451, 540], onset)]
        assert point[0]["began_at"].startswith((start + timedelta(seconds=450)).strftime("%Y-%m-%dT%H:%M:%S"))
        assert point[0]["repaired_at"].startswith((start + timedelta(seconds=540)).strftime("%Y-%m-%dT%H:%M:%S"))
        assert [f["params"]["row"] for f in change] == changepoints
        assert {f["kind"] for f in change} == {"changepoint"} and {f["params"]["of"] for f in change} == {point[0]["id"]}


def test_no_model_input_changes_when_only_the_label_columns_change(tmp_path):
    seen = {}

    class Recording(FakeScorer):
        def __init__(self, key):
            self.key = key

        def errors(self, windows):
            seen.setdefault(self.key, []).append(json.dumps(windows))
            return super().errors(windows)

    first = evaluate_dataset("skab", skab_files(tmp_path / "a"), scorer=Recording("a"), workdir=tmp_path / "run-a")
    # The same channel values, both label columns 100 rows later: the recorded faults move, nothing else.
    second = evaluate_dataset("skab", skab_files(tmp_path / "b", swap_labels=True), scorer=Recording("b"),
                              workdir=tmp_path / "run-b")
    assert seen["a"] == seen["b"]
    assert first["fitted"] == second["fitted"]
    for experiment in ("other-5", "other-6"):
        evidence = []
        for run in ("run-a", "run-b"):
            with closing(connect_readonly(tmp_path / run / experiment / "evidence.sqlite")) as db:
                evidence.append(db.execute("SELECT signal, source_timestamp, value_json FROM observations "
                                           "ORDER BY id").fetchall())
        assert [tuple(r) for r in evidence[0]] == [tuple(r) for r in evidence[1]]
    assert rows(first)["healthy-bands"]["detection_delay_s"] != rows(second)["healthy-bands"]["detection_delay_s"]


def test_the_split_keeps_held_out_rows_out_of_fitting_and_calibration(tmp_path):
    plain = evaluate_dataset("skab", skab_files(tmp_path / "a"), scorer=FakeScorer(), workdir=tmp_path / "run-a")
    shifted = evaluate_dataset("skab", skab_files(tmp_path / "b", held_out_scale=1.5), scorer=FakeScorer(),
                               workdir=tmp_path / "run-b")
    assert plain["fitted"] == shifted["fitted"]
    fitted = plain["fitted"]["other/5 rows 401-600"]
    assert fitted["bands"]["fitted_on"] == "training split, other/5 rows 1-400, outside every recorded rotor imbalance"
    # Pressure is constant in training (as SKAB's quantised pressure often is): no band, named as such.
    assert fitted["bands"]["unbanded"] == ["Pressure"] and fitted["bands"]["bands"] == 7
    assert plain["split"]["experiments"]["other/6"]["train_rows"] == [1, 400]


def test_our_methods_are_scored_on_the_leaderboards_own_metric_beside_its_published_rows(tmp_path):
    report = evaluate_dataset("skab", skab_files(tmp_path / "data"), scorer=FakeScorer(), workdir=tmp_path / "run")
    board = report["leaderboard"]
    assert board["experiments"] == 2 and board["held_out_rows"] == 400 and board["point_labelled_rows"] == 180
    assert board["changepoints"] == 5
    assert set(board["ours"]) == {"healthy-bands", "tspulse"} and board["ours"]["tspulse"]["baseline"] == "healthy-bands"
    bands = board["ours"]["healthy-bands"]
    # Flagged from the declared row to the first row back inside: rows 452-539 and 456-539 of the 90 labelled rows
    # each; nothing flagged outside them. TP 172, FN 8, FP 0, TN 220.
    assert bands["outlier"] == {"f1": 0.98, "far_percent": 0.0, "mar_percent": 4.44, "tp": 172, "fp": 0, "fn": 8,
                                "tn": 220}
    # Windows of 60 s to the right of each changepoint; other/6's windows at 490 and 540 start where the earlier one
    # ends (510, 550). Flag changes: 452 and 540 (other/5), 456 and 540 (other/6). Delays 2, 0, 6 and 30 s; the
    # window from 550 has none.
    assert bands["changepoint"] == {"changepoints": 5, "missed": 1, "false_positives": 0, "mean_delay_seconds": 9.5}
    checks = board["metric_checks"]
    assert checks["Null detector (flags nothing)"] | {"tp": None, "fp": None, "fn": None, "tn": None} == {
        "f1": 0.0, "far_percent": 0.0, "mar_percent": 100.0, "tp": None, "fp": None, "fn": None, "tn": None}
    assert checks["Perfect detector (flags the point labels)"]["f1"] == 1.0
    published = {row["method"]: row for row in board["published"]["outlier"]}
    assert published["Conv-AE"]["f1"] == 0.78 and published["Null detector"]["mar_percent"] == 100.0
    assert "not rerun here" in board["published"]["label"] and "b2c0d46" in board["published"]["source"]
    assert "Conv-AE" in board["above"]["healthy-bands"] and "Perfect detector" not in board["above"]["healthy-bands"]
    assert board["lower_far"]["healthy-bands"] == []  # FAR 0 %: no published row is lower
    assert board["lower_mar"]["healthy-bands"] == ["Perfect detector"]  # MAR 4.44 %: only the perfect one is lower
    sharp = report["by_onset"]["sharp"]["methods"]["healthy-bands"]
    assert (sharp["f1"], sharp["mar_percent"]) == (0.99, 2.22)  # 88 of 90 labelled rows flagged


def test_onset_classes_pool_the_sudden_and_the_gradual_profiles(tmp_path):
    report = evaluate_dataset("skab", skab_files(tmp_path / "data"), scorer=None, workdir=tmp_path / "run")
    classes = report["by_onset_class"]
    assert classes["sudden"]["experiments"] == ["other/5"] and classes["gradual"]["experiments"] == ["other/6"]
    assert classes["sudden"]["methods"]["healthy-bands"]["hits"] == 1
    assert classes["gradual"]["methods"]["healthy-bands"]["delay_seconds"]["median"] == 6.0
    assert any(line.startswith("Onset classes") for line in report["dataset"]["assumed"])
    assert set(rows(report)) == {"healthy-bands"} and any("TSPulse" in line for line in report["off"])


def test_the_benchmark_command_writes_the_skab_section_and_says_the_leaderboard_numbers(tmp_path):
    out = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--dataset", "skab",
                             "--dataset-dir", str(skab_files(tmp_path / "data")), "--skip-simulator",
                             "--no-tspulse", "--out", str(out)], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    section = json.loads(out.read_text())["datasets"]["skab"]
    assert section["leaderboard"]["ours"]["healthy-bands"]["outlier"]["f1"] == 0.98
    assert "skab · healthy-bands on SKAB's outlier metric: F1 0.98" in result.stdout
    assert "skab · sharp onset" in result.stdout and "skab · linear onset" in result.stdout


def test_a_slice_over_the_real_opc_ua_path_gives_the_same_evidence_as_the_offline_replay(tmp_path):
    smoke = multi_seed.network_smoke("skab", skab_files(tmp_path / "data"), seconds=30, workdir=tmp_path / "smoke")
    assert smoke["slice"] == "the first 30 s of other/5 rows 401-600" and smoke["channels"] == list(COLUMNS)
    assert smoke["observations"]["replayed"] == smoke["observations"]["network"] > 30
    assert smoke["same_evidence"] is True and smoke["only_replayed"] == smoke["only_network"] == []


def test_a_missing_dataset_names_its_setup_command(tmp_path):
    with pytest.raises(DatasetMissing, match="setup-dataset skab"):
        evaluate_dataset("skab", tmp_path / "nothing-here", scorer=None, workdir=tmp_path / "run")


def test_setup_unpacks_the_pinned_archive_without_its_folder_prefix_and_records_the_licence(tmp_path):
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("SKAB-x/data/other/5.csv", "datetime;anomaly\n")
        archive.writestr("SKAB-x/LICENSE", "GPL")
    data = bundle.getvalue()
    with file_server({"/skab.zip": data}) as base:
        spec = Download(f"{base}/skab.zip", "skab.zip", len(data), hashlib.sha256(data).hexdigest(),
                        ("SKAB-x/data/other/5.csv", "SKAB-x/LICENSE"), "GPL-3.0 (data use only)",
                        "https://www.gnu.org/licenses/gpl-3.0.html", strip="SKAB-x/")
        assert setup_dataset("skab", tmp_path / "skab", spec, lambda line: None) == 0
    assert (tmp_path / "skab" / "raw" / "data" / "other" / "5.csv").is_file()
    assert (tmp_path / "skab" / "raw" / "LICENSE").read_text() == "GPL"
    assert json.loads((tmp_path / "skab" / "manifest.json").read_text())["licence"].startswith("GPL-3.0")


def real_dataset():
    try:
        return load("skab")
    except DatasetMissing as error:
        pytest.skip(f"SKAB not set up here: {error}")


def test_the_real_dataset_gives_skabs_own_split_and_label_counts():
    adapter = real_dataset()
    runs = adapter.runs()
    assert len(runs) == 34  # README: 34 datasets with collective anomalies (anomaly-free.csv not used)
    changepoints = sum(1 for run in runs for f in run.recorded_faults("held-out") if f["kind"] == "changepoint")
    assert changepoints == 127  # the leaderboard notebooks: "Amount of true anomalies 127" on the test parts
    onsets = {f["params"]["onset"] for run in runs for f in run.recorded_faults("held-out")
              if f["kind"] != "changepoint"} - {None}
    assert onsets == {"sharp", "linear", "step", "impulse", "exponential", "slow", "sudden"}
    assert json.loads((adapter.directory.parent / "manifest.json").read_text())["licence"].startswith("GPL-3.0")
