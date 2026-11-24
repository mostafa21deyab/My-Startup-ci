"""The bridge (#71, spec #62): MetroPT-3's training split sets what it can on the simulated air supply, and nothing
more.

MetroPT-3 is a metro train's air production unit, not a packaging cell's compressor. So no value is copied blindly:
each one is **measured** on the training split (rows before `metropt3.SPLIT_AT`; no held-out row, no recorded
fault is read), then **transferred** to the cell by a stated rule, `kept` (the same physical quantity in the same
unit) or `scaled` (a ratio carried over to the cell's own end points). Method, values and rules are recorded in the
research note "Simulator parameters and wear ranges" (Q7 addendum, 2026-11-24) before any model ran on the
calibrated simulator; `CALIBRATED` holds the committed values and `physics_cell.PARAMETERS` uses them.

Calibrated (status "calibrated" in the parameter table):
- `air_line_pressure_noise`: the air line's pressure sensor noise (HeaderPressure, ReceiverPressure, the whole-cell
  decay), kept in bar: robust sd of the second differences of TP3 within unloaded stretches, / √6.
- `load_pressure`: the compressor's load point, scaled: the train's load point sits a share f of the way from its
  low-pressure limit (LPS 7 bar) to its unload point; the cell's sits the same share from its own limit (header set
  point + regulator headroom) to its unload point (kept at the SX 3 rating, assumed).
- `network_leak`: the leak share of the compressor's delivery, kept as a share: DOE's load/unload timing method
  (leak % = loaded time / cycle time with no air demand) on the train's lowest-demand cycles (the 10th percentile of
  the per-cycle loaded share; a train always uses some air, so this is an upper bound).

Measured but not transferred (shown side by side): the full duty and the unloaded decay rate in bar/min follow from
each system's own consumption and storage volume (the cell's come from its physics, its 5.7 l/s compressor and its
270 L receiver, K1). Everything else on the air supply stays as the parameter table says (`not_calibrated`).

Numbers here are real analogue (measured on a train's air unit) or simulated; none is a measurement of a packaging
cell.
"""

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from statistics import median

import numpy as np

from . import metropt3

# Committed calibration: `calibrate(load("metropt-3"))` on the real training split, rounded as `transfer` rounds
# (tests/test_air_bridge.py checks the two agree when the dataset is set up).
CALIBRATED = {"air_line_pressure_noise": 0.0012, "load_pressure": 6.72, "network_leak": 4.7}
MIN_DECAY_ROWS = 30  # an unloaded stretch needs this many rows (≈ 5 min) for its decay slope
SETTLE_ROWS = 3  # rows skipped right after unloading (≈ 30 s: the pressure settles after the unload valve opens)
LEAK_QUANTILE = 0.10  # lowest-demand cycles: the 10th percentile of the per-cycle loaded share
SOURCE = "MetroPT-3 training split (bridge #71; research note Q7 addendum)"
LABEL = "real analogue: measured on MetroPT-3's training split (a metro train's air production unit)"


def _iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def _quantiles(values):
    values = sorted(values)
    pick = lambda q: values[min(len(values) - 1, int(q * len(values)))]  # noqa: E731
    return {"median": float(median(values)), "p10": float(pick(0.10)), "p90": float(pick(0.90)), "n": len(values)}


def _segments(times, loaded, gap):
    """Runs of one compressor state inside stretches without a collection gap: (start, end, loaded, complete).
    `end` is the first row of the next run; complete runs have a neighbour run on both sides."""
    out, start = [], 0
    for i in range(1, len(times) + 1):
        edge = i == len(times) or times[i] - times[i - 1] > gap
        if edge or loaded[i] != loaded[start]:
            complete = (start > 0 and times[start] - times[start - 1] <= gap and not edge)
            out.append((start, i, bool(loaded[start]), complete))
            start = i
    return out


def measure(adapter):
    """The air supply's statistics on MetroPT-3's training split: TP3 (panel pressure) and COMP only."""
    times, pressure, loaded = [], [], []
    for sample in adapter.samples("train", ["TP3", "COMP"]):
        times.append(sample.time.timestamp())
        pressure.append(sample.values["TP3"])
        loaded.append(not sample.values["COMP"])  # COMP active = no intake: the compressor is off or unloaded
    if not times:
        raise ValueError("MetroPT-3's training split has no rows")
    t, p = np.array(times), np.array(pressure)
    gap = adapter.gap_seconds
    runs = _segments(t, loaded, gap)
    ends = {start: (start, end) for start, end, is_loaded, complete in runs if complete and not is_loaded}
    load_points, unload_points, on, off, duty, decays, second_diffs = [], [], [], [], [], [], []
    for start, end, is_loaded, complete in runs:
        if not complete:
            continue
        if is_loaded:
            load_points.append(p[start - 1])  # last unloaded row before the compressor loads
            unload_points.append(p[end - 1])  # last loaded row
            on.append(t[end] - t[start])
            if end in ends:
                _, after = ends[end]
                duty.append((t[end] - t[start]) / (t[after] - t[start]))
        else:
            off.append(t[end] - t[start])
            if end - start >= MIN_DECAY_ROWS:
                k = slice(start + SETTLE_ROWS, end)
                slope, _ = np.polyfit(t[k] - t[start], p[k], 1)
                decays.append(float(slope * 60))
            second_diffs.extend(np.diff(p[start:end], 2))
    noise = 1.4826 * float(np.median(np.abs(second_diffs))) / math.sqrt(6)
    first, split = adapter.split()["train"]
    method = {
        "load_point_bar": "TP3 on the last unloaded row before each complete loaded stretch; median",
        "unload_point_bar": "TP3 on the last loaded row of each complete loaded stretch; median",
        "loaded_seconds": "first loaded row to the first unloaded row, complete stretches",
        "unloaded_seconds": "first unloaded row to the next loaded row, complete stretches",
        "loaded_share": "share of rows with COMP inactive (the compressor takes in air)",
        "cycle_loaded_share": "per cycle (a loaded stretch and the unloaded stretch after it): loaded time / cycle",
        "unloaded_decay_bar_min": f"straight-line slope of TP3 over each unloaded stretch of ≥ {MIN_DECAY_ROWS} rows, "
                                  f"its first {SETTLE_ROWS} rows left out",
        "pressure_noise_bar": "1.4826 × median |second difference of TP3| / √6 within unloaded stretches (robust: "
                              "the train's air-use events are left out)"}
    raw = {"load_point_bar": {"value": round(float(median(load_points)), 4), "n": len(load_points)},
           "unload_point_bar": {"value": round(float(median(unload_points)), 4), "n": len(unload_points)},
           "loaded_seconds": _quantiles(on), "unloaded_seconds": _quantiles(off),
           "loaded_share": {"value": round(sum(loaded) / len(loaded), 4), "n": len(loaded)},
           "cycle_loaded_share": {**_quantiles(duty), "p_leak": float(sorted(duty)[int(LEAK_QUANTILE * len(duty))])},
           "unloaded_decay_bar_min": _quantiles(decays),
           "pressure_noise_bar": {"value": round(noise, 5), "n": len(second_diffs),
                                  "resolution_bar": 0.002}}
    units = {"load_point_bar": "bar(g)", "unload_point_bar": "bar(g)", "loaded_seconds": "s",
             "unloaded_seconds": "s", "loaded_share": "-", "cycle_loaded_share": "-",
             "unloaded_decay_bar_min": "bar/min", "pressure_noise_bar": "bar"}
    measured = {name: {**value, "unit": units[name], "method": method[name], "label": LABEL}
                for name, value in raw.items()}
    split_info = {"used": "train", "rule": adapter.split()["rule"], "span": [first, split], "rows": len(times),
                  "first_row": _iso(times[0]), "last_row": _iso(times[-1])}
    return measured, split_info


def transfer(measured):
    """The cell's calibrated values from the train's statistics, each with its rule, label and why."""
    from .physics_cell import PARAMETERS
    value = lambda name: PARAMETERS[name]["value"]  # noqa: E731
    floor = value("header_set_point") + value("regulator_headroom")
    top = value("unload_pressure")
    lps = metropt3.LPS_BAR
    load, unload = measured["load_point_bar"]["value"], measured["unload_point_bar"]["value"]
    share = (load - lps) / (unload - lps)
    leak = measured["cycle_loaded_share"]["p_leak"]
    return {
        "air_line_pressure_noise": {
            "value": round(float(measured["pressure_noise_bar"]["value"]), 4), "unit": "bar", "transfer": "kept",
            "label": f"{LABEL}; kept",
            "method": measured["pressure_noise_bar"]["method"],
            "why": "a pressure transmitter on a compressed-air supply line reads the same quantity in the same unit; "
                   "TP3 resolves 0.002 bar, so the value is at the sensor's resolution"},
        "load_pressure": {
            "value": round(floor + share * (top - floor), 2), "unit": "bar(g)", "transfer": "scaled",
            "label": f"{LABEL}; scaled",
            "method": f"f = (load point {load:g} − LPS {lps:g}) / (unload point {unload:g} − LPS {lps:g}) = "
                      f"{share:.3f}; cell = {floor:g} + f × ({top:g} − {floor:g})",
            "why": "the train's band (8-10 bar) is set for its brakes; copied as is, or scaled by pressure alone "
                   f"({(unload - load) / unload:.2f} × {top:g}), the load point falls below the {floor:g} bar the "
                   "regulator needs to hold the 6 bar header. What carries over is how much reserve the installer "
                   "keeps between the load point and the consumers' limit"},
        "network_leak": {
            "value": round(leak * 100, 1), "unit": "% of delivery", "transfer": "kept",
            "label": f"{LABEL}; kept as a share",
            "method": f"DOE load/unload timing (leak % = loaded time / cycle with no demand): "
                      f"{LEAK_QUANTILE:.0%} quantile of the per-cycle loaded share, "
                      f"{measured['cycle_loaded_share']['n']} cycles",
            "why": "the train always uses some air, so its quietest cycles give an upper bound of its leak share; a "
                   "share of the compressor's delivery carries over, the train's absolute flow does not"}}


NOT_CALIBRATED = (
    ("unload_pressure", "kept at the SX 3 rating: a compressor unloads at or below its rated pressure; the train's "
                        "unload point is its own compressor's"),
    ("compressor_delivery", "the cell's compressor (Kaeser SX 3, K1), not the train's"),
    ("receiver_volume", "the cell's receiver (K1); the train's reservoir volume is not published"),
    ("pipe_volume", "no data on the cell's pipe network"),
    ("header_set_point", "the cell's regulator setting (task spec); the train has no packaging header"),
    ("regulator_droop", "no regulator in the train data"),
    ("regulator_headroom", "no regulator in the train data"),
    ("regulator_ripple", "per-stroke ripple of the cell's header; the train has no strokes"),
    ("pressure_noise", "station sensors (Festo SPAU class), not on the train's supply line"),
    ("receiver_temperature_drift", "the train data has no stopped-compressor hold"),
    ("duty", "outcome of the cell's own consumption against its compressor; the train's consumption differs "
             "(measured side by side, not set)"),
    ("unloaded_decay", "bar/min follow from each system's consumption and storage volume; only the leak share is "
                       "carried over (measured side by side)"))


def calibrate(adapter):
    """Measure the training split and transfer it to the cell. Reads only `adapter.samples("train", ...)`."""
    from .physics_cell import PARAMETERS
    measured, split_info = measure(adapter)
    calibrated = transfer(measured)
    return {"split": split_info, "measured": measured, "calibrated": calibrated,
            "not_calibrated": [{"name": name, "status": PARAMETERS[name]["status"] if name in PARAMETERS else
                                "outcome", "value": PARAMETERS[name]["value"] if name in PARAMETERS else None,
                                "why": why} for name, why in NOT_CALIBRATED]}


AIR_SUPPLY = ("compressor_delivery", "receiver_volume", "pipe_volume", "unload_pressure", "load_pressure",
              "header_set_point", "regulator_droop", "regulator_headroom", "regulator_ripple", "network_leak",
              "air_line_pressure_noise")


def air_supply():
    """The simulated air supply's parameters as the physics cell uses them, each with its status (calibrated by
    this bridge, a claim, or assumed) and source: for the benchmark report's labels."""
    from .physics_cell import PARAMETERS
    return {name: dict(PARAMETERS[name]) for name in AIR_SUPPLY}


# --- Side by side: the healthy simulated air supply ------------------------------------------------------------
# Stated in the research note's Q7 addendum before the check ran (the leak check's change is logged there).
TOLERANCE = {"band_bar": 0.05, "leak_share_pp": 1.0, "decay_bar_min": 0.006, "scatter_rel": 0.25}


def simulated(seeds, machine_hours=240):
    """Healthy physics runs, read as the published sample stream: the statistics the bridge calibrated."""
    from .fault_scenarios import parse_scenario
    from .physics_cell import PARAMETERS, play
    value = lambda name: PARAMETERS[name]["value"]  # noqa: E731
    receiver, leaks, loaded_shares, decays, expected, scatter = [], [], [], [], [], []
    for seed in seeds:
        scenario = parse_scenario({"format": "physics", "name": "healthy", "title": "healthy", "seed": seed,
                                   "machine_hours": machine_hours, "faults": []})
        samples = list(play(scenario, seed=seed, run_seconds=300))  # 0.2 machine hours per sample
        seen, by_speed = None, {}
        for sample in samples:
            air, stations = sample["stations"]["air-line"], sample["stations"]
            if air["CompressorState"] != 0:
                receiver.append(air["ReceiverPressure"])
            if stations["infeed"]["PackMLState"] == 6:
                shift = int(sample["machine_hours"] // 8)
                by_speed.setdefault(shift, []).append(air["HeaderPressure"])
            if air["LeakDownRate"] != seen and sample["index"]:
                seen = air["LeakDownRate"]
                idle = sum(stations[name]["AirFlow"] for name in ("pusher", "sealer")
                           if stations[name]["PackMLState"] == 4)
                if idle:
                    decays.append(seen)
                    flow = value("network_leak") / 100 * value("compressor_delivery") * 60 + idle  # l/min
                    expected.append(flow * value("atmosphere") / 100 / (value("receiver_volume") + value(
                        "pipe_volume")))
        last = samples[-1]["stations"]
        used = (last["pusher"]["AirUsed"] + last["sealer"]["AirUsed"]) / (
            samples[-1]["machine_hours"] * 3600 * value("compressor_delivery"))
        loaded = last["air-line"]["CompressorLoadedHours"] / last["air-line"]["CompressorRunHours"]
        loaded_shares.append(loaded)
        leaks.append(round((loaded - used) * 100, 2))
        scatter.extend(np.array(v) - np.mean(v) for v in by_speed.values() if len(v) > 2)
    residuals = np.concatenate(scatter)
    return {"seeds": list(seeds), "machine_hours": machine_hours, "samples": len(receiver),
            "receiver_min_bar": min(receiver), "receiver_max_bar": max(receiver),
            "loaded_share": [round(s, 4) for s in loaded_shares], "leak_share_pct": leaks,
            "duty_from": "CompressorLoadedHours / CompressorRunHours (whole hours) at the run's end",
            "no_demand_decay_bar_min": decays, "no_demand_decay_expected_bar_min": [round(e, 4) for e in expected],
            "header_scatter_bar": round(float(residuals.std()), 5),
            "header_scatter_expected_bar": round(math.hypot(value("regulator_ripple"),
                                                            value("air_line_pressure_noise")), 5),
            "label": "simulated: healthy physics cell, published samples (one per 0.2 machine hours)"}


def side_by_side(calibration, sim):
    measured, cell = calibration["measured"], calibration["calibrated"]
    return [
        {"statistic": "air-line pressure noise (bar, sd)", "train": measured["pressure_noise_bar"]["value"],
         "cell_set": cell["air_line_pressure_noise"]["value"], "simulated": sim["header_scatter_bar"],
         "simulated_expected": sim["header_scatter_expected_bar"],
         "note": "simulated header scatter = calibrated sensor noise ⊕ the assumed per-stroke regulator ripple"},
        {"statistic": "load / unload point (bar g)",
         "train": [measured["load_point_bar"]["value"], measured["unload_point_bar"]["value"]],
         "cell_set": [cell["load_pressure"]["value"], None], "simulated": [sim["receiver_min_bar"],
                                                                         sim["receiver_max_bar"]],
         "note": "simulated: lowest and highest ReceiverPressure sample while the compressor runs"},
        {"statistic": "leak share of delivery (%)", "train": cell["network_leak"]["value"],
         "cell_set": cell["network_leak"]["value"], "simulated": sim["leak_share_pct"],
         "note": "simulated: loaded-hours share less the cell's consumption share (AirUsed / 5.7 l/s), per seed"},
        {"statistic": "loaded share (duty)", "train": measured["loaded_share"]["value"], "cell_set": None,
         "simulated": sim["loaded_share"], "note": "not transferred: each system's own consumption"},
        {"statistic": "decay with no demand (bar/min)", "train": None, "cell_set": None,
         "simulated": median(sim["no_demand_decay_bar_min"]) if sim["no_demand_decay_bar_min"] else None,
         "simulated_expected": median(sim["no_demand_decay_expected_bar_min"])
         if sim["no_demand_decay_expected_bar_min"] else None,
         "note": "the cell's whole-cell leak-down at a break: (leak share × 5.7 l/s + standing leaks) × p_atm / 280 L"},
        {"statistic": "unloaded decay (bar/min)", "train": measured["unloaded_decay_bar_min"]["median"],
         "cell_set": None, "simulated": None,
         "note": "not transferred (consumption and volume differ); the cell's is not published at 0.2 h samples"}]


def main(argv=None, out=print):
    parser = argparse.ArgumentParser(prog="python -m embodiq calibrate-air-supply")
    add_arguments(parser)
    return run(parser.parse_args(argv), out)


def add_arguments(parser):
    parser.add_argument("--dataset-dir", help="MetroPT-3's unpacked files (default: data/datasets/metropt-3/raw "
                        "of the main checkout, or EMBODIQ_DATASETS_DIR/metropt-3/raw)")
    parser.add_argument("--seeds", default="301,302", help="Healthy physics seeds for the side-by-side check, "
                        "comma separated (empty: skip)")
    parser.add_argument("--out", default="data/air-supply-bridge.json", help="Report file (JSON)")


def run(args, out=print):
    from .datasets import load
    calibration = calibrate(load("metropt-3", args.dataset_dir))
    report = {"calibration": calibration, "committed": CALIBRATED,
              "committed_matches": {k: v["value"] == CALIBRATED[k] for k, v in calibration["calibrated"].items()}}
    seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    if seeds:
        sim = simulated(seeds)
        report.update(simulated=sim, side_by_side=side_by_side(calibration, sim), tolerance=TOLERANCE)
    for name, value in calibration["calibrated"].items():
        out(f"{name}: {value['value']:g} {value['unit']} ({value['transfer']}); {value['method']}")
    for row in report.get("side_by_side", []):
        out(f"{row['statistic']}: train {row['train']}, cell set {row['cell_set']}, simulated {row['simulated']}")
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=1, default=float))
    out(f"Report: {path}")
    return 0
