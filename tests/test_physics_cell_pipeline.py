"""The physics cell (#69) runs through the same pipeline as the legacy cell (owner rule, 2026-11-23): the same demo,
OPC UA servers, collectors, evidence store, offline replay, healthy bands and TSPulse channels. Only its signals
differ, and the evaluators take them from the selected simulator; the legacy cell's bands and channels stay as
they were."""

import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys

import pytest

from embodiq.baseline import banded_signals
from embodiq.fault_scenarios import load_scenario
from embodiq.leak_check import everything_shown, fetch, get, stored_text, truth_shown
from embodiq.likely_causes import train
from embodiq.multi_seed import record
from embodiq.simulators import LABEL, simulator
from embodiq.truth import read_run
from embodiq import tspulse
from test_german_remainder import untranslated_de
from test_packaging_demo import wait_for

PHYSICS = simulator("physics")
NEW_SIGNALS = {"PackMLState", "RetractStrokeTime", "ValveSwitchCount", "CoilFault", "AirFlow", "AirUsed"}


def test_the_bands_and_tspulse_channels_follow_the_selected_cell_and_the_legacy_ones_are_unchanged():
    legacy = {("pusher-sim", "StrokeTime"): "ms", ("pusher-sim", "InletPressure"): "bar",
              ("sealer-sim", "StrokeTime"): "ms", ("air-line-sim", "HeaderPressure"): "bar"}
    assert banded_signals() == legacy and banded_signals("legacy") == legacy
    physics = banded_signals("physics")
    for source in ("pusher-sim", "sealer-sim"):
        for signal_name, unit in (("StrokeTime", "ms"), ("RetractStrokeTime", "ms"), ("InletPressure", "bar"),
                                  ("AirFlow", "l/min")):
            assert physics[(source, signal_name)] == unit
    assert physics[("air-line-sim", "HeaderPressure")] == "bar" and ("air-line-sim", "ReceiverPressure") in physics
    # Counters and totals are integers and the position at a random moment is not banded; nor is line speed.
    assert not {signal_name for _, signal_name in physics} & {"Position", "AirUsed", "ValveSwitchCount", "LineSpeed",
                                                              "CycleCount", "CompressorRunHours"}
    assert tspulse.channels("physics")["sealer-sim"] == ["StrokeTime", "RetractStrokeTime", "InletPressure",
                                                         "AirFlow"]
    assert tspulse.channels()["sealer-sim"] == ["StrokeTime"]


def test_an_offline_replay_writes_every_physics_signal_as_the_collector_would(tmp_path):
    scenario = dict(load_scenario("healthy"), machine_hours=4)
    paths = record(tmp_path, scenario, 45, run_seconds=3, cell="physics")
    with sqlite3.connect(paths["evidence"]) as db:
        rows = db.execute("SELECT source, signal, value_type FROM observations").fetchall()
    seen = {}
    for source, name, kind in rows:
        seen.setdefault(source, {})[name] = kind
    for station, spec in PHYSICS.STATIONS.items():
        assert set(seen[spec["source"]]) == set(spec["signals"])
        for name, (kind, _) in spec["signals"].items():
            assert seen[spec["source"]][name] == kind.name
    run = read_run(paths["truth"])  # the truth says which simulator played; nothing about it reaches evidence
    assert run["scenario"]["simulator"] == "physics" and run["injected_faults"] == []


def test_each_demo_simulator_refuses_the_other_cells_fault_scenario_before_starting_anything():
    for chosen, scenario, other in (("physics", "full-story", "legacy"), ("legacy", "physics-story", "physics")):
        result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", chosen,
                                 "--fault-scenario", scenario], capture_output=True, text=True, timeout=60)
        assert result.returncode == 2
        assert f"is a {other} cell scenario; play it with --simulator {other}" in result.stderr
        assert "Live board" not in result.stdout


@pytest.mark.slow
def test_the_demo_plays_the_physics_cell_through_the_same_servers_collectors_and_dashboard(tmp_path):
    output = tmp_path / "demo.log"
    with output.open("w") as out:
        # No physics case-memory calibration and no physics likely-causes model here: both off, and said so.
        empty = tmp_path / "none"
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", "physics",
                                    "--fault-scenario", "healthy", "--run-seconds", "20", "--duration", "30"],
                                   stdout=out, stderr=subprocess.PIPE, text=True,
                                   env=os.environ | {"EMBODIQ_CASE_MEMORY_DIR": str(empty),
                                                     "EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR": str(empty)})
        try:
            # Fitting the physics bands (12 healthy seeds) and, when set up, the TSPulse limits come first.
            wait_for(output, process, "Run ended", 600)
            url = re.search(r"Live board: (http://127\.0\.0\.1:\d+)", output.read_text())[1]
            board, evidence, incidents = get(url, "/api/live"), get(url, "/api/evidence"), get(url, "/api/incidents")
            process.send_signal(signal.SIGINT)
            wait_for(output, process, "Demo stopped", 60)
            _, errors = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    log = output.read_text()
    assert process.returncode == 0, errors
    assert "Traceback" not in errors, errors
    assert "simulator physics" in log and "Fault scenario: healthy" in log and "Case memory off" in log
    machines = {m["id"]: m for m in board["machines"]}
    assert all(m["reported_state"] == "Running" and m["reporting_status"] == "Reporting" for m in machines.values())
    signals = {}
    for row in evidence["latest"]:
        signals.setdefault(row["source"], set()).add(row["signal"])
    for spec in PHYSICS.STATIONS.values():  # every new signal reached the evidence store over OPC UA
        assert signals[spec["source"]] == set(spec["signals"])
    assert NEW_SIGNALS <= signals["sealer-sim"]
    assert not [i for i in incidents["incidents"] if i["kind"] == "fault"]  # healthy: no fault code, no stop
    latest = {(r["source"], r["signal"]): json.loads(r["value_json"]) for r in evidence["latest"]}
    assert 250 <= latest[("pusher-sim", "StrokeTime")] <= 405 and latest[("pusher-sim", "FaultCode")] == 0


@pytest.fixture(scope="module")
def physics_models(tmp_path_factory):
    """A small physics likely-causes model and case-memory calibration, both learnt from the physics cell's own
    generated incidents (the presenter makes the full ones: train-likely-causes, calibrate-case-memory)."""
    root = tmp_path_factory.mktemp("physics-models")
    train(60, seed=3, out=root / "likely-causes", simulator="physics")
    result = subprocess.run([sys.executable, "-m", "embodiq", "calibrate-case-memory", "--incidents", "30", "--out",
                             str(root / "case-memory")], capture_output=True, text=True, timeout=900)
    assert result.returncode == 0, result.stderr
    assert "Case memory calibrated on 30 generated physics incidents" in result.stdout
    return root


@pytest.mark.slow
def test_the_physics_demo_plays_its_default_fault_story_with_models_learnt_on_the_physics_cell(tmp_path,
                                                                                              physics_models):
    output = tmp_path / "demo.log"
    played = load_scenario("physics-demo")
    with output.open("w") as out:
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--run-seconds", "30",
                                    "--duration", "30", "--likely-causes-model",
                                    str(physics_models / "likely-causes")], stdout=out, stderr=subprocess.PIPE,
                                   text=True, env=os.environ | {"EMBODIQ_CASE_MEMORY_DIR": str(
                                       physics_models / "case-memory")})
        try:
            wait_for(output, process, "reported fault 104", 900)
            url = re.search(r"Live board: (http://127\.0\.0\.1:\d+)", output.read_text())[1]
            live_shown, board = everything_shown(url), get(url, "/api/live")
            wait_for(output, process, "Run ended", 300)
            incidents, card = get(url, "/api/incidents")["incidents"], get(url, "/api/scorecard")
            page = fetch(url, "/scorecard")
            details = {i["id"]: get(url, f"/api/incidents/{i['id']}") for i in incidents if i["kind"] == "fault"}
            german = untranslated_de(url, scorecard=True)  # every route's texts in German (#104)
            wait_for(output, process, "Demo stopped", 60)
            _, errors = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    log = output.read_text()
    assert process.returncode == 0, errors
    assert "Traceback" not in errors, errors
    # The physics cell is the default, with its own default story, labelled simulated, physics simplified (Q17).
    assert "simulator physics" in log and "Fault scenario: physics-demo (seed 47)" in log
    assert german == {}, german
    assert f"Simulated packaging cell ({LABEL};" in log and LABEL in page
    assert all(LABEL in m["source_label"] for m in board["machines"])
    # Each stop the physics gives (seed 47: sealer, pusher, sealer, pusher) is narrated and opens its episode.
    faults = [i for i in reversed(incidents) if i["kind"] == "fault"]
    assert len(faults) == 4 and log.count("maintenance reset") == 4
    assert [i["source"] for i in faults] == ["sealer-sim", "pusher-sim", "sealer-sim", "pusher-sim"]
    # Likely causes and case memory ran, learnt from physics incidents (not off, not the legacy cell's).
    assert "Likely causes off" not in log and "Case memory off" not in log
    assert all(detail["likely_causes"] and detail["case_memory"] for detail in details.values())
    assert log.count(" · Case memory: ") == 4
    # Nothing of the truth while live; the recorded faults (② ③) reach the truth store and the scorecard only.
    for route, text in live_shown.items():
        assert not truth_shown(text, played), (route, truth_shown(text, played))
    directory = Path(re.search(r"Owned demo data/config: (\S+)", log)[1])
    for name in ("evidence.sqlite", "workflow.sqlite", "inferences.sqlite"):
        assert not truth_shown(stored_text(directory / name), played), name
    truth = read_run(directory / "truth.sqlite")
    assert truth["scenario"]["simulator"] == "physics" and truth["injected_faults"] == []
    assert {f["id"] for f in truth["recorded_faults"]} == {f["id"] for f in played["faults"]}
    sections = {s["id"]: s for s in card["sections"]}
    assert {"recorded-faults-bands", "recorded-faults-early-warning"} <= set(sections)
    scored = {row["fault"] for row in sections["recorded-faults-bands"]["rows"]}
    assert {"C1", "E1"} <= scored
