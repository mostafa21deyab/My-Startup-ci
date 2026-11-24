"""The physics cell (#69) runs through the same pipeline as the legacy cell (owner rule, 2026-11-23): the same demo,
OPC UA servers, collectors, evidence store, offline replay, healthy bands and TSPulse channels. Only its signals
differ, and the evaluators take them from the selected simulator; the legacy cell's bands and channels stay as
they were."""

import json
import re
import signal
import sqlite3
import subprocess
import sys

import pytest

from embodiq.baseline import banded_signals
from embodiq.fault_scenarios import load_scenario
from embodiq.leak_check import get
from embodiq.multi_seed import record
from embodiq.simulators import simulator
from embodiq.truth import read_run
from embodiq import tspulse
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


def test_the_physics_demo_refuses_a_fault_scenario_before_starting_anything():
    result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", "physics"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "healthy only" in result.stderr and "evaluate-seeds" in result.stderr and "Live board" not in result.stdout


@pytest.mark.slow
def test_the_demo_plays_the_physics_cell_through_the_same_servers_collectors_and_dashboard(tmp_path):
    output = tmp_path / "demo.log"
    with output.open("w") as out:
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", "physics",
                                    "--fault-scenario", "healthy", "--run-seconds", "20", "--duration", "30"],
                                   stdout=out, stderr=subprocess.PIPE, text=True)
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
