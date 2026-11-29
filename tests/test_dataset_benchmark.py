"""The benchmark on real public data (#66, spec #62): UCI Hydraulic replayed offline through the data contract into a
fresh evidence store, its own truth kept apart as recorded faults, each method beside its simple baseline on the
held-out split.

Seam 1, the benchmark command (`evaluate-seeds --dataset`, `multi_seed.evaluate_dataset`), with the fake TSPulse
scorer at its seam. Two fixtures in UCI Hydraulic's real file format (tab-separated, one cycle per row, 6000 values
per 100 Hz channel; `profile.txt` the cycle-wise conditions):
- `tests/fixtures/uci-hydraulic`: 15 real cycles copied from the dataset (see its README);
- `hand_built`: 15 cycles written here with known answers (healthy PS2 near 100 bar; a valve-lag cycle drops to 20 bar
  for seconds 9-13 of the cycle).
"""

from contextlib import closing, contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Thread
import zipfile

import pytest

from embodiq import multi_seed
from embodiq.datasets import DatasetMissing, Download, load, setup_dataset
from embodiq.inferences import read_inferences
from embodiq.multi_seed import MissingBaseline, evaluate_dataset
from embodiq.store import connect_readonly
from embodiq.truth import RunStillLive, read_run
from test_tspulse import FakeScorer

FIXTURE = Path(__file__).parent / "fixtures" / "uci-hydraulic"
# Valve condition per cycle (%), 100 = optimal switching, 73 = close to total failure. Cycles 1-9 are the training
# split (the first 60% by time), 10-15 held out.
VALVE = [100] * 11 + [73, 80, 90, 100]


def hand_built(directory, valve=VALVE, lag_seconds=range(9, 14), held_out_scale=1.0):
    """15 cycles in the dataset's real format. Healthy PS2 sits between 100.0 and 100.4 bar (every value of one
    second in the training cycles somewhere); a cycle with valve lag reads 20.0 or 20.1 bar during `lag_seconds`.
    Values change every second, as real 1 s means do, so each second is a report. `held_out_scale` multiplies the
    held-out cycles' PS2 (to check the split)."""
    directory.mkdir(parents=True, exist_ok=True)
    rows, profile = [], []
    for cycle, condition in enumerate(valve):
        values = []
        for second in range(60):
            value = 100 + 0.1 * ((cycle * 7 + second) % 5)
            if condition < 100 and second in lag_seconds:
                value = 20 + 0.1 * (second % 2)
            if cycle >= 9:
                value *= held_out_scale
            values += [f"{value:.3f}"] * 100
        rows.append("\t".join(values))
        profile.append(f"100\t{condition}\t0\t130\t0")
    (directory / "PS2.txt").write_text("\n".join(rows) + "\n")
    (directory / "profile.txt").write_text("\n".join(profile) + "\n")
    return directory


def rows(report):
    return {row["method"]: row for row in report["rows"]}


class NewestScorer(FakeScorer):
    """A fake at the TSPulse seam that scores only each window's newest value (its square, in every mode), so a
    held-out healthy second scores at most what a training one did, and 20 bar scores far above it."""

    def errors(self, windows):
        return [[w[-1] ** 2] * 3 for w in windows]


def test_each_method_is_scored_beside_its_baseline_on_the_held_out_split_with_known_answers(tmp_path):
    report = evaluate_dataset("uci-hydraulic", hand_built(tmp_path / "data"), scorer=NewestScorer(),
                              workdir=tmp_path / "run")
    assert report["split"]["train_cycles"] == [1, 9] and report["split"]["held_out_cycles"] == [10, 15]
    assert "not a pneumatic cell" in report["note"] and "real analogue" in report["note"].lower()
    by_method = rows(report)
    assert set(by_method) == {"healthy-bands", "tspulse"}
    learned, baseline = by_method["tspulse"], by_method["healthy-bands"]
    assert learned["role"] == "learned" and learned["baseline"] == "healthy-bands" and baseline["role"] == "baseline"
    assert learned["runs"] == baseline["runs"]
    for row in (learned, baseline):
        assert row["label"].startswith("real analogue")
        assert row["recorded_fault"] == "valve switching lag" and row["channels"] == ["PS2"]
        # One held-out valve-lag episode (cycles 12-14) and three healthy cycles (10, 11, 15): 180 s.
        assert row["episodes"] == 1 and row["healthy_hours"] == 0.05
        # Out of band from second 9 of cycle 12; declared at the 3rd report in a row, second 11.
        assert (row["hits"], row["misses"]) == (1, 0)
        assert row["time_unit"] == "s"
        assert row["detection_delay"] | {"values": None} == {"median": 11.0, "low": 11.0, "high": 11.0, "n": 1,
                                                              "missing": 0, "values": None}
        assert row["false_positives"] == 0 and row["false_positives_per_healthy_hour"] == 0.0
        assert row["deviation_channels"] == ["PS2"]
    # Review T7: each section's counts as structured fields (the rows are pooled from these, not from labels).
    counts = report["sections"]["healthy-bands"]["counts"]
    assert counts | {"healthy_hours": None} == {"recorded": 1, "hits": 1, "misses": 0, "not_scored_cut": 0,
                                                 "not_scored_unseen": 0, "false": 0, "healthy_hours": None,
                                                 "false_before_out_of_spec": None, "channels": ["PS2"]}
    assert counts["healthy_hours"] == 0.05


def test_a_learned_model_without_its_baseline_on_the_same_runs_fails_the_benchmark(tmp_path):
    with pytest.raises(MissingBaseline, match="tspulse.*healthy-bands"):
        evaluate_dataset("uci-hydraulic", hand_built(tmp_path / "data"), scorer=FakeScorer(), methods=("tspulse",),
                         workdir=tmp_path / "run")
    assert not (tmp_path / "report.json").exists()


def test_recorded_faults_are_stored_apart_and_unreadable_while_the_models_run(tmp_path):
    probes = []

    class Probe(FakeScorer):
        """The fake scorer, also trying to read the truth store each time the model is asked."""

        def errors(self, windows):
            try:
                read_run(tmp_path / "run" / "truth.sqlite")
                probes.append("read")
            except RunStillLive:
                probes.append("hidden")
            except sqlite3.OperationalError:
                probes.append("absent")  # while fitting on the training split: no truth store yet
            return super().errors(windows)

    report = evaluate_dataset("uci-hydraulic", FIXTURE, scorer=Probe(), workdir=tmp_path / "run")
    assert "hidden" in probes and set(probes) <= {"hidden", "absent"}
    with closing(connect_readonly(tmp_path / "run" / "evidence.sqlite")) as db:
        signals = {row[0] for row in db.execute("SELECT DISTINCT signal FROM observations")}
    # Only the dataset's channels and its cycle counter reach evidence; no condition column of profile.txt.
    assert signals == {"PS2", "CycleCount"}
    truth = read_run(tmp_path / "run" / "truth.sqlite")
    kinds = {fault["kind"] for fault in truth["recorded_faults"]}
    assert "valve switching lag" in kinds and "internal pump leakage" in kinds
    valve = [f for f in truth["recorded_faults"] if f["kind"] == "valve switching lag"]
    assert [(f["where"], f["params"]["grades"]) for f in valve] == [("hydraulic valve", [[12, 12, 73], [13, 13, 80],
                                                                                         [14, 14, 90]])]
    assert valve[0]["out_of_spec_at"] is None and valve[0]["stop_at"] is None and valve[0]["repaired_at"]
    assert report["replay"]["evidence_observations"] > 0


def test_no_model_input_changes_when_only_the_held_out_recorded_faults_change(tmp_path):
    seen = {}

    class Recording(FakeScorer):
        def __init__(self, key):
            self.key = key

        def errors(self, windows):
            seen.setdefault(self.key, []).append(json.dumps(windows))
            return super().errors(windows)

    data = hand_built(tmp_path / "a")
    first = evaluate_dataset("uci-hydraulic", data, scorer=Recording("a"), workdir=tmp_path / "run-a")
    # Same observations, other held-out truth: the lag cycles are now recorded as healthy and a healthy one as lag.
    profile = (data / "profile.txt").read_text().split("\n")
    other = tmp_path / "b"
    other.mkdir()
    (other / "PS2.txt").write_text((data / "PS2.txt").read_text())
    swapped = [line.replace("\t73\t", "\t100\t").replace("\t80\t", "\t100\t").replace("\t90\t", "\t100\t")
               for line in profile]
    swapped[9] = swapped[9].replace("100\t100", "100\t73", 1)
    (other / "profile.txt").write_text("\n".join(swapped))
    second = evaluate_dataset("uci-hydraulic", other, scorer=Recording("b"), workdir=tmp_path / "run-b")
    assert seen["a"] == seen["b"]
    assert first["fitted"] == second["fitted"]
    assert rows(first)["healthy-bands"]["hits"] != rows(second)["healthy-bands"]["hits"] or \
        rows(first)["healthy-bands"]["false_positives"] != rows(second)["healthy-bands"]["false_positives"]


def test_the_time_split_keeps_held_out_cycles_out_of_fitting_and_calibration(tmp_path):
    plain = evaluate_dataset("uci-hydraulic", hand_built(tmp_path / "a"), scorer=FakeScorer(),
                             workdir=tmp_path / "run-a")
    shifted = evaluate_dataset("uci-hydraulic", hand_built(tmp_path / "b", held_out_scale=1.5), scorer=FakeScorer(),
                               workdir=tmp_path / "run-b")
    # Held-out PS2 ×1.5: the bands and the TSPulse healthy limits stay those of the training cycles.
    assert plain["fitted"] == shifted["fitted"]
    assert plain["fitted"]["bands"]["fitted_on"] == "training split, cycles 1-9, outside every recorded valve switching lag"
    # The replayed evidence starts at the first held-out cycle.
    evidence = tmp_path / "run-a" / "evidence.sqlite"
    with closing(connect_readonly(evidence)) as db:
        first = db.execute("SELECT value_json FROM observations WHERE signal='CycleCount' ORDER BY id LIMIT 1")
        assert json.loads(first.fetchone()[0]) == 10
    deviations = read_inferences(tmp_path / "run-a" / "inferences.sqlite", kind="deviation", limit=10000)
    assert {d["model"]["id"] for d in deviations} == {"healthy-bands", "tspulse"}


def test_the_real_format_fixture_replays_and_reports_its_channel(tmp_path):
    report = evaluate_dataset("uci-hydraulic", FIXTURE, scorer=FakeScorer(), workdir=tmp_path / "run")
    dataset = report["dataset"]
    assert dataset["licence"] == "CC BY 4.0" and "Helwig" in dataset["citation"]
    assert dataset["channels"]["PS2"]["rate_hz"] == 100 and "1 s mean" in dataset["channels"]["PS2"]["replay"]
    assert any("assumed" in line and "60 s" in line for line in dataset["assumed"])
    assert report["replay"]["held_out_seconds"] == 6 * 60
    for row in report["rows"]:
        assert row["channels"] == ["PS2"] and row["episodes"] == 1


def test_without_tspulse_the_report_says_so_and_keeps_the_baseline(tmp_path):
    report = evaluate_dataset("uci-hydraulic", hand_built(tmp_path / "data"), scorer=None, workdir=tmp_path / "run")
    assert set(rows(report)) == {"healthy-bands"}
    assert any("TSPulse" in line for line in report["off"])


def test_a_missing_dataset_names_its_setup_command(tmp_path):
    with pytest.raises(multi_seed.DatasetMissing, match="setup-dataset uci-hydraulic"):
        evaluate_dataset("uci-hydraulic", tmp_path / "nothing-here", scorer=None, workdir=tmp_path / "run")


def test_evaluate_seeds_takes_a_dataset():
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--help"], capture_output=True,
                            text=True, timeout=60)
    assert result.returncode == 0 and "--dataset" in result.stdout and "--skip-simulator" in result.stdout


def test_the_benchmark_command_writes_the_dataset_section(tmp_path):
    out = tmp_path / "report.json"
    result = subprocess.run([sys.executable, "-m", "embodiq", "evaluate-seeds", "--dataset", "uci-hydraulic",
                             "--dataset-dir", str(hand_built(tmp_path / "data")), "--skip-simulator", "--no-tspulse",
                             "--out", str(out)], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    report = json.loads(out.read_text())
    assert "streams" not in report
    [row] = report["datasets"]["uci-hydraulic"]["rows"]
    assert row["method"] == "healthy-bands" and row["hits"] == 1


def test_the_dataset_benchmark_loads_tspulse_the_vendor_way_like_the_demo(tmp_path, monkeypatch):
    # P69, review S9: the non-fair `evaluate-seeds --dataset` path built TSPulse with the checkpoint's random mask.
    from argparse import Namespace
    from embodiq import tspulse
    built = []

    class Loaded(NewestScorer):
        def __init__(self, directory=None, **options):
            built.append(options)

    monkeypatch.setattr(tspulse, "TSPulseScorer", Loaded)
    args = Namespace(report=False, fair=False, no_tspulse=False, no_chronos=True, skip_simulator=True,
                     dataset=["uci-hydraulic"], dataset_dir=str(hand_built(tmp_path / "data")), simulator="legacy",
                     story_seeds="", case_seeds="", cause_seeds="", healthy_seeds="", likely_causes_model=None,
                     out=str(tmp_path / "report.json"), network_smoke_seconds=0, story_scenario=None)
    report = multi_seed.main(args, say=lambda message: None)
    assert built == [{"mask_type": tspulse.MASK_TYPE}] and tspulse.MASK_TYPE == "user"
    assert {r["method"] for r in report["datasets"]["uci-hydraulic"]["rows"]} == {"healthy-bands", "tspulse"}


def test_a_slice_over_the_real_opc_ua_path_gives_the_same_evidence_as_the_offline_replay(tmp_path):
    # The first 30 s of the fixture's held-out split, through an OPC UA server and the collector the demo runs.
    smoke = multi_seed.network_smoke("uci-hydraulic", FIXTURE, seconds=30, workdir=tmp_path)
    assert smoke["seconds"] == 30 and smoke["channels"] == ["CycleCount", "PS2"]
    # Change-only, as the collector stores: PS2 reads 0.0 bar for several seconds of each cycle, so fewer rows.
    assert smoke["observations"]["replayed"] == smoke["observations"]["network"] > 10
    assert smoke["same_evidence"] is True and smoke["only_replayed"] == smoke["only_network"] == []


@contextmanager
def file_server(files):
    """A loopback HTTP server answering GET path -> bytes (404 otherwise)."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = files.get(self.path)
            self.send_response(200 if body is not None else 404)
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_setup_downloads_once_checks_the_checksum_and_records_the_licence(tmp_path):
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("profile.txt", "100\t100\t0\t130\t0\n")
        archive.writestr("PS2.txt", "\t".join(["1.0"] * 6000) + "\n")
        archive.writestr("../outside.txt", "never unpacked")
    data = bundle.getvalue()
    good = hashlib.sha256(data).hexdigest()
    lines = []
    with file_server({"/hydraulic.zip": data}) as base:
        spec = Download(f"{base}/hydraulic.zip", "hydraulic.zip", len(data), "0" * 64, ("profile.txt", "PS2.txt"),
                        "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/")
        assert setup_dataset("uci-hydraulic", tmp_path / "bad", spec, lines.append) == 1
        assert any("checksum" in line for line in lines) and not (tmp_path / "bad" / "hydraulic.zip").exists()
        spec = Download(spec.url, spec.file, spec.size, good, spec.members, spec.licence, spec.licence_url)
        assert setup_dataset("uci-hydraulic", tmp_path / "good", spec, lines.append) == 0
    manifest = json.loads((tmp_path / "good" / "manifest.json").read_text())
    assert manifest["sha256"] == good and manifest["licence"] == "CC BY 4.0" and manifest["size"] == len(data)
    assert (tmp_path / "good" / "raw" / "profile.txt").is_file() and not (tmp_path / "outside.txt").exists()
    lines.clear()  # a second run finds the checked file and downloads nothing (the server is gone)
    assert setup_dataset("uci-hydraulic", tmp_path / "good", spec, lines.append) == 0
    assert any("Already downloaded" in line for line in lines)


def real_dataset():
    try:
        return load("uci-hydraulic")
    except DatasetMissing as error:
        pytest.skip(f"UCI Hydraulic not set up here: {error}")


def test_the_real_dataset_gives_the_documented_valve_conditions_as_recorded_faults():
    adapter = real_dataset()
    assert adapter.cycles == 2205  # documentation.txt: 2205 instances
    split = adapter.split()
    assert split["train_cycles"] == [1, 1323] and split["held_out_cycles"] == [1324, 2205]
    faults = [f for part in ("train", "held-out") for f in adapter.recorded_faults(part)
              if f["kind"] == "valve switching lag"]
    # documentation.txt: 360 cycles each at 90 %, 80 % and 73 % valve condition.
    cycles = {73: 0, 80: 0, 90: 0}
    for fault in faults:
        for first, last, grade in fault["params"]["grades"]:
            cycles[grade] += last - first + 1
    assert cycles == {73: 360, 80: 360, 90: 360}
    assert not any(f["params"]["clipped"] for f in faults)  # the split falls between two valve-lag runs


def test_every_adapter_follows_one_stated_contract_and_names_what_it_is():
    # Review T10/T4: one adapter base with stated defaults, no hasattr/getattr guesses; `system` is required, so no
    # dataset is ever labelled "a hydraulic test rig" by default.
    import pytest
    from embodiq.datasets import Adapter, datasets
    from embodiq.skab import Experiment
    for adapter, _ in datasets().values():
        assert issubclass(adapter, Adapter) and "not a" in adapter.system
    assert issubclass(Experiment, Adapter) and "water" in Experiment.system
    with pytest.raises(TypeError, match="system"):
        type("Unlabelled", (Adapter,), {"name": "x"})
    assert Adapter.methods == ("healthy-bands", "tspulse") and Adapter.period_seconds == 1
