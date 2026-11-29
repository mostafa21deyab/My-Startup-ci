"""The bridge (#71, spec #62): MetroPT-3's training split sets the simulated air supply, and nothing more.

Seam 1, the benchmark command (`calibrate-air-supply`, `air_bridge.calibrate`): calibration reads only the training
split (no held-out row, no recorded fault). Fixture: `sawtooth`, rows in MetroPT-3's real file format written here
with known answers: the compressor loads at 8.0 bar, unloads at 10.0 bar after 120 s, and the panel pressure falls
back to 8.0 bar over 1080 s (a 1200 s cycle, 10 % loaded), with seeded white noise of 0.005 bar on TP3.

Seam 2, the simulator's sample stream (`simulator("physics").play`): a healthy simulated air supply matches the
calibrated statistics within the tolerances stated in the research note's Q7 addendum
(docs/research/2026-11-22-simulator-parameters-and-wear-ranges.md). Expected values come from that note, the
compressor datasheet (5.7 l/s free air, 270 L receiver: K1) and the published signals, never from the code's own
output.
"""

from datetime import datetime, timedelta
import json
from pathlib import Path
import random
import subprocess
import sys

import pytest

from embodiq import air_bridge, metropt3
from embodiq.datasets import DatasetMissing, load
from embodiq.fault_scenarios import parse_scenario
from embodiq.physics_cell import PARAMETERS
from embodiq.simulators import simulator
from test_metropt3 import HEADER

ROOT = Path(__file__).resolve().parent.parent


def sawtooth(directory, held_out=None):
    """Training rows 2020-03-31 12:00-24:00 and held-out rows 2020-04-01 00:00-06:00, every 10 s. `held_out`:
    "garbage" writes text no parser can read as a number into every held-out value; "half" halves them."""
    directory.mkdir(parents=True, exist_ok=True)
    noise = random.Random(71)
    lines, index = [HEADER], 0
    when, last = datetime(2020, 3, 31, 12), datetime(2020, 4, 1, 6)
    while when < last:
        phase = (when - datetime(2020, 3, 31, 12)).total_seconds() % 1200
        loaded = phase < 120
        tp3 = 8.0 + 2.0 * phase / 120 if loaded else 10.0 - 2.0 * (phase - 120) / 1080
        tp3 += noise.gauss(0, 0.005)
        comp = 0.0 if loaded else 1.0
        values = [f"{tp3 - 0.01:.3f}", f"{tp3:.3f}", f"{tp3:.3f}", "-0.02", f"{tp3:.3f}", "60.0",
                  f"{6.0 if loaded else 0.04}", f"{comp}", f"{1 - comp}", "1.0", "1.0", "0.0", "1.0", "1.0", "1.0"]
        held = when >= metropt3.SPLIT_AT.replace(tzinfo=None)
        if held and held_out == "garbage":
            values = ["held-out"] * len(values)
        elif held and held_out == "half":
            values = [f"{float(v) * 0.5:.3f}" for v in values]
        lines.append(f"{index * 10},{when:%Y-%m-%d %H:%M:%S}," + ",".join(values))
        when += timedelta(seconds=10)
        index += 1
    (directory / metropt3.FILE).write_text("\n".join(lines) + "\n")
    return directory


def test_calibration_reads_only_the_training_split_and_gets_the_known_answers(tmp_path):
    result = air_bridge.calibrate(load("metropt-3", sawtooth(tmp_path / "a")))
    measured, cell = result["measured"], result["calibrated"]
    assert result["split"]["used"] == "train" and result["split"]["rows"] == 12 * 360
    assert result["split"]["last_row"] < metropt3.SPLIT_AT.isoformat()
    # Known answers of the sawtooth (one row every 10 s: points sit within one row of the switch).
    assert measured["load_point_bar"]["value"] == pytest.approx(8.0 + 2.0 * 10 / 1080, abs=0.03)
    assert measured["unload_point_bar"]["value"] == pytest.approx(10.0 - 2.0 * 10 / 120, abs=0.03)
    assert measured["loaded_seconds"]["median"] == pytest.approx(120, abs=10)
    assert measured["unloaded_seconds"]["median"] == pytest.approx(1080, abs=10)
    assert measured["loaded_share"]["value"] == pytest.approx(0.10, abs=0.01)
    assert measured["unloaded_decay_bar_min"]["median"] == pytest.approx(-2.0 / 18, rel=0.05)
    assert measured["pressure_noise_bar"]["value"] == pytest.approx(0.005, rel=0.15)
    # Transferred to the cell: noise kept, load point scaled by its place between the low-pressure limit (LPS 7 bar
    # on the train, header set point 6 + regulator headroom 0.3 bar in the cell) and the unload point (7.5 bar
    # kept at the SX 3 rating), the DOE no-demand leak share kept as a share of the delivery.
    share = (measured["load_point_bar"]["value"] - 7.0) / (measured["unload_point_bar"]["value"] - 7.0)
    assert cell["air_line_pressure_noise"]["value"] == pytest.approx(measured["pressure_noise_bar"]["value"], abs=1e-4)
    assert cell["load_pressure"]["value"] == pytest.approx(6.3 + share * 1.2, abs=0.01)
    assert cell["network_leak"]["value"] == pytest.approx(10.0, abs=0.5)  # % of delivery, every cycle 10 % loaded
    for value in cell.values():
        assert value["transfer"] in {"kept", "scaled"} and value["label"].startswith("real analogue")
        assert value["method"].strip() and value["why"].strip()
    # Everything else on the air supply is listed with its own status (assumed, or a datasheet claim) and why.
    rest = {row["name"]: row for row in result["not_calibrated"]}
    assert set(rest) >= {"unload_pressure", "compressor_delivery", "receiver_volume", "regulator_ripple",
                         "pressure_noise", "duty", "unloaded_decay"}
    assert rest["unload_pressure"]["status"] == "assumed" and rest["compressor_delivery"]["status"] == "claim"
    assert all(row["why"].strip() for row in rest.values())


def test_held_out_rows_and_recorded_faults_never_change_the_calibration(tmp_path, monkeypatch):
    plain = air_bridge.calibrate(load("metropt-3", sawtooth(tmp_path / "a")))
    # Held-out values that no parser could read: calibration never reads them.
    assert air_bridge.calibrate(load("metropt-3", sawtooth(tmp_path / "b", held_out="garbage"))) == plain
    assert air_bridge.calibrate(load("metropt-3", sawtooth(tmp_path / "c", held_out="half"))) == plain
    # A failure report moved into the training split: calibration does not read recorded faults either.
    monkeypatch.setattr(metropt3, "FAILURES", (("2020-03-31 13:00", "2020-03-31 18:00", None),))
    assert air_bridge.calibrate(load("metropt-3", sawtooth(tmp_path / "a"))) == plain


def test_the_bridge_command_writes_the_calibration_report(tmp_path):
    out = tmp_path / "bridge.json"
    done = subprocess.run([sys.executable, "-m", "embodiq", "calibrate-air-supply", "--dataset-dir",
                           str(sawtooth(tmp_path / "data")), "--seeds", "", "--out", str(out)],
                          cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    report = json.loads(out.read_text())
    assert report["calibration"]["split"]["used"] == "train"
    assert set(report["calibration"]["calibrated"]) == {"air_line_pressure_noise", "load_pressure", "network_leak"}
    assert "load_pressure" in done.stdout


def test_the_committed_calibration_is_what_the_real_training_split_gives():
    try:
        adapter = load("metropt-3")
    except DatasetMissing as error:  # CI has no data/
        pytest.skip(f"MetroPT-3 not set up ({error}); the sawtooth fixture tests the method")
    result = air_bridge.calibrate(adapter)
    assert {name: value["value"] for name, value in result["calibrated"].items()} == NOTE
    assert result["split"]["last_row"] < metropt3.SPLIT_AT.isoformat() and result["split"]["rows"] > 400_000


# The calibrated values and tolerances as the research note's Q7 addendum records them (written before any model
# ran on the calibrated simulator), and the cell's datasheet values (K1; pipe volume assumed).
NOTE = {"air_line_pressure_noise": 0.0012, "load_pressure": 6.72, "network_leak": 4.7}
UNLOAD, RIPPLE, DELIVERY_L_S, VOLUME_L, ATM_BAR = 7.5, 0.003, 5.7, 270 + 10, 1.01325
TOLERANCE = {"band_bar": 0.05, "leak_share_pp": 1.0, "decay_bar_min": 0.006, "scatter_rel": 0.25}
SEEDS, HOURS = (301, 302), 240  # 10 days each: the loaded-hours counter counts whole hours


@pytest.fixture(scope="module")
def healthy_air():
    runs = []
    for seed in SEEDS:
        scenario = parse_scenario({"format": "physics", "name": "healthy", "title": "healthy", "seed": seed,
                                   "machine_hours": HOURS, "faults": []})
        runs.append(list(simulator("physics").play(scenario, seed=seed, run_seconds=300)))
    return runs


def test_the_physics_cell_uses_the_calibrated_values_and_the_research_note_records_them():
    note = (ROOT / "docs" / "research" / "2026-11-22-simulator-parameters-and-wear-ranges.md").read_text()
    addendum = note[note.index("## Q7 addendum"):]
    for name, value in NOTE.items():
        assert PARAMETERS[name]["value"] == value and PARAMETERS[name]["status"] == "calibrated"
        assert "MetroPT-3 training split" in PARAMETERS[name]["source"]
        assert f"| `{name}` | {value:g} |" in addendum
    for name, value in TOLERANCE.items():
        assert f"| `{name}` | {value:g} |" in addendum
    assert air_bridge.CALIBRATED == NOTE and air_bridge.TOLERANCE == TOLERANCE


def test_a_healthy_simulated_air_supply_matches_the_calibrated_statistics(healthy_air):
    receiver, leaks, scatter = [], [], []
    for samples in healthy_air:
        shifts = {}
        for sample in samples:
            air = sample["stations"]["air-line"]
            if air["CompressorState"] != 0:  # 0 Stopped: a whole-cell leak-down test holds the compressor
                receiver.append(air["ReceiverPressure"])
            if sample["stations"]["infeed"]["PackMLState"] == 6:  # running: one line speed per 8 h shift
                shifts.setdefault(int(sample["machine_hours"] // 8), []).append(air["HeaderPressure"])
        # Duty: the compressor's loaded share (its loaded-hours counter) is the cell's consumption share (AirUsed
        # against the 5.7 l/s delivery) plus the calibrated leak share.
        last = samples[-1]["stations"]
        used = (last["pusher"]["AirUsed"] + last["sealer"]["AirUsed"]) / (HOURS * 3600 * DELIVERY_L_S)
        loaded = last["air-line"]["CompressorLoadedHours"] / last["air-line"]["CompressorRunHours"]
        leaks.append((loaded - used) * 100)
        scatter += [p - sum(v) / len(v) for v in shifts.values() for p in v]
    # The compressor band: every receiver reading inside load point to unload point, and the readings reach both.
    band = TOLERANCE["band_bar"]
    assert NOTE["load_pressure"] - band < min(receiver) < NOTE["load_pressure"] + band
    assert UNLOAD - band < max(receiver) < UNLOAD + band
    for leak in leaks:  # the counter counts whole hours: up to 1 h of HOURS short
        assert abs(leak - NOTE["network_leak"]) <= 100 / HOURS + TOLERANCE["leak_share_pp"]
    # Header scatter: the calibrated sensor noise with the assumed per-stroke regulator ripple.
    sd = (sum(x * x for x in scatter) / len(scatter)) ** 0.5
    assert sd == pytest.approx((RIPPLE ** 2 + NOTE["air_line_pressure_noise"] ** 2) ** 0.5,
                               rel=TOLERANCE["scatter_rel"])


def test_the_whole_cell_decay_with_no_demand_follows_the_calibrated_leak_share(healthy_air):
    checked = 0
    for samples in healthy_air:
        seen = samples[0]["stations"]["air-line"]["LeakDownRate"]
        for sample in samples[1:]:
            stations = sample["stations"]
            reading = stations["air-line"]["LeakDownRate"]
            if reading == seen:
                continue
            seen = reading
            assert stations["infeed"]["PackMLState"] == 4  # a break: the cell idles, only its standing leaks flow
            standing = stations["pusher"]["AirFlow"] + stations["sealer"]["AirFlow"]  # l/min
            flow = NOTE["network_leak"] / 100 * DELIVERY_L_S * 60 + standing
            assert reading == pytest.approx(flow * ATM_BAR / VOLUME_L, abs=TOLERANCE["decay_bar_min"])
            checked += 1
    assert checked >= 3 * len(SEEDS)
