"""`embodiq demo --with-robot`: the five-step cross-source story, observed through the demo's public HTTP API."""

from datetime import datetime
import json
import os
import re
import subprocess
import sys
import time
from urllib.request import urlopen

from embodiq.robot_store import OBSERVED_RECOVERY

CAVEAT = "No causal link established; robot times are publisher-asserted."


def get(url, route):
    with urlopen(url + route, timeout=10) as response:
        return json.load(response)


def at(iso):
    return datetime.fromisoformat(iso)


def test_robot_demo_runs_the_five_step_story_against_real_processes(tmp_path):
    output = tmp_path / "demo.log"
    with output.open("w") as out:
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--with-robot", "--step-seconds", "1.5",
                                    "--duration", "6"], stdout=out, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 90
            while "Step 5" not in output.read_text():
                assert process.poll() is None, output.read_text() + process.stderr.read()
                assert time.monotonic() < deadline, output.read_text()
                time.sleep(0.1)
            log = output.read_text()
            url = re.search(r"Evidence page: (http://127\.0\.0\.1:\d+)", log)[1]
            evidence, timeline = get(url, "/api/evidence"), get(url, "/api/timeline?limit=2000")
            incidents = get(url, "/api/incidents")
            _, errors = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    log = output.read_text()
    assert process.returncode == 0, errors
    assert "Traceback" not in errors
    assert [line.split(":")[0] for line in log.splitlines() if line.startswith("Step ")] == [
        "Step 1", "Step 2", "Step 3", "Step 4", "Step 5"]

    entries = timeline["entries"]
    # 1. Conveyor (OPC UA) and robot (Sparkplug) appear on one timeline.
    assert {"opc_ua", "sparkplug"} <= {e["source_kind"] for e in entries}

    # 2. The robot's fault change, then the conveyor's stop change: that nearby pair carries the cross-source
    # caveat and nothing more. Periodic robot reports that repeat a state carry no caveat.
    fault = next(e for e in entries if e["source_kind"] == "sparkplug" and "FaultCode = 17" in e["summary"])
    stop = next(e for e in entries if e["source_kind"] == "opc_ua" and e["summary"] == "Running = false"
                and at(e["received_at"]) >= at(fault["received_at"]))
    assert fault["state_change"] and stop["state_change"]
    assert fault["caveat"] == stop["caveat"] == CAVEAT
    assert {"source_kind": "opc_ua", "id": stop["id"]} in fault["nearby_other_source"]
    assert {"source_kind": "sparkplug", "id": fault["id"]} in stop["nearby_other_source"]
    repeats = [e for e in entries if e["source_kind"] == "sparkplug" and not e["state_change"]]
    assert repeats and all(e["caveat"] is None for e in repeats)
    assert "robot-sim" not in json.dumps(incidents)  # robot reports never become incidents

    gaps = evidence["robot_coverage"]["gaps"]
    robot_gaps = [g for g in gaps if g["scope"] == "robot"]
    # 3. The robot dropped out: a robot-only gap while the conveyor kept reporting.
    dropout = robot_gaps[0]
    assert dropout["cause"] == "robot_death" and dropout["machine_state"] == "unknown"
    during = [e for e in entries if e["source_kind"] == "opc_ua" and dropout["end"]
              and at(dropout["start"]) < at(e["received_at"]) < at(dropout["end"])]
    assert during, "conveyor kept reporting during the robot-only gap"

    # 4. One rebirth request recovered it: the gap closed on a new birth and the request is confirmed.
    assert not dropout["open"] and dropout["closed_by"] == OBSERVED_RECOVERY
    rebirths = [p for p in evidence["outgoing_publications"] if p["kind"] == "rebirth"]
    assert len(rebirths) == 1
    assert rebirths[0]["decision"] == "allowed" and rebirths[0]["outcome"] == "confirmed"
    assert at(dropout["start"]) < at(rebirths[0]["attempted_at"]) < at(dropout["end"])

    # 5. Embodiq's host restarted: a collector gap stays recorded; held robot data arrived late inside it.
    [restart] = [g for g in gaps if g["scope"] == "collector"]
    assert restart["cause"] == "collector_stopped" and not restart["open"]
    late = evidence["late_reports"]
    assert late and all(r["label"] == "arrived late" and r["time_label"] == "time not verified" for r in late)
    assert any(r["during_recorded_gap"] for r in late)
    assert all(at(r["received_at"]) > at(restart["end"]) for r in late)
    # Late data never shows among live reports.
    assert not {r["id"] for r in late} & {e["id"] for e in entries if e["source_kind"] == "sparkplug"}


def test_robot_demo_explains_a_missing_mosquitto(tmp_path):
    result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--with-robot"], capture_output=True, text=True,
                            timeout=20, env=os.environ | {"MOSQUITTO": str(tmp_path / "no-mosquitto")})
    assert result.returncode == 1
    assert "brew install mosquitto" in result.stderr
    assert "Traceback" not in result.stderr
    assert "Step 1" not in result.stdout
