"""`embodiq demo --packaging`: the simulated packaging cell plays the air-leak fault scenario, observed through the
demo's public HTTP API against real processes (OPC UA servers and collectors, Mosquitto, the MQTT recorder, the
simulated robot and the dashboard)."""

import base64
import json
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from embodiq.truth import read_run

# Words that would give the injected fault away. None may appear in a page or API response while the run is live.
MARKERS = ("leak", "fitting", "p1-f2", "air-leak", "injected", "scenario")
STATIONS = {"infeed-sim": "Infeed conveyor C1", "pusher-sim": "Pusher P1", "sealer-sim": "Case sealer S1",
            "air-line-sim": "Air line · compressor header", "palletizer-sim": "Palletizer robot R1"}
PNEUMATIC = {"Running", "FaultCode", "ValveCommand", "ExtendedSensor", "RetractedSensor", "StrokeTime",
             "LineSpeed", "CycleCount"}


def fetch(url, route):
    with urlopen(url + route, timeout=10) as response:
        return response.read().decode()


def get(url, route):
    return json.loads(fetch(url, route))


def visible(value):
    """What a page could show: drop raw encoded bytes (base64/hex fields), which no reader sees as text."""
    if isinstance(value, dict):
        return {k: visible(v) for k, v in value.items() if not k.endswith(("_base64", "_hex"))}
    if isinstance(value, list):
        return [visible(v) for v in value]
    return value


def wait_for(output, process, text, seconds):
    deadline = time.monotonic() + seconds
    while text not in output.read_text():
        assert process.poll() is None, output.read_text() + process.stderr.read()
        assert time.monotonic() < deadline, f"no {text!r} in time:\n" + output.read_text()
        time.sleep(0.1)


def everything_shown(url):
    """Every page and API response a viewer can reach in this demo, as text."""
    shown = {route: fetch(url, route) for route in ("/", "/evidence", "/live", "/investigate", "/workspace.js", "/workspace.css",
                                                     "/live.js", "/investigate.js", "/board.js")}
    for route in ("/api/live", "/api/evidence", "/api/workspace", "/api/timeline?limit=2000", "/api/incidents",
                  "/api/overview", "/api/agents", "/api/procedures"):
        shown[route] = json.dumps(visible(get(url, route)))
    board = get(url, "/api/live")
    for incident in get(url, "/api/incidents")["incidents"]:
        detail = get(url, f"/api/incidents/{incident['id']}")
        shown[f"/api/incidents/{incident['id']}"] = json.dumps(visible(detail))
    for machine in board["machines"]:
        for change in machine["strip"][-3:]:
            route = f"/api/investigate?machine={machine['id']}&at={change['changed_at'].replace('+', '%2B')}"
            shown[route] = json.dumps(visible(get(url, route)))
    for row in get(url, "/api/evidence")["recent"]:
        shown[f"/api/observations/{row['id']}"] = json.dumps(visible(get(url, f"/api/observations/{row['id']}")))
    return shown


def stored_text(path):
    """Every text value in an SQLite file (blobs are raw protocol bytes, decoded nowhere as words)."""
    with sqlite3.connect(path) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        return " ".join(str(value) for table in tables for row in db.execute(f'SELECT * FROM "{table}"')
                        for value in row if isinstance(value, str))


def hidden(url, route):
    """The status and body of a route that must not exist yet."""
    try:
        with urlopen(url + route, timeout=10) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


def test_packaging_demo_plays_the_air_leak_to_fault_104_and_hides_the_injected_fault(tmp_path):
    output = tmp_path / "demo.log"
    with output.open("w") as out:
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--run-seconds", "32",
                                    "--duration", "60"], stdout=out, stderr=subprocess.PIPE, text=True)
        try:
            wait_for(output, process, "Step 4", 120)
            log = output.read_text()
            url = re.search(r"Live board: (http://127\.0\.0\.1:\d+)", log)[1]
            board, evidence, incidents = get(url, "/api/live"), get(url, "/api/evidence"), get(url, "/api/incidents")
            shown = everything_shown(url)
            scorecard_while_live = {route: hidden(url, route) for route in ("/scorecard", "/api/scorecard")}
            live_while_checked = "Run ended" not in output.read_text()
            wait_for(output, process, "Scorecard: ", 60)
            scorecard_url = re.search(r"Scorecard: (\S+)", output.read_text())[1]
            card, page = get(url, "/api/scorecard"), fetch(url, "/scorecard")
            process.send_signal(signal.SIGINT)
            wait_for(output, process, "Demo stopped", 60)
            _, errors = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    log = output.read_text()
    assert process.returncode == 0, errors
    assert "Traceback" not in errors
    assert [line.split(":")[0] for line in log.splitlines() if line.startswith("Step ")] == [
        "Step 1", "Step 2", "Step 3", "Step 4"]

    # The four stations and the air line are on the live board, placed and named by the static area config.
    machines = {m["id"]: m for m in board["machines"]}
    assert {m: machines[m]["name"] for m in STATIONS} == STATIONS
    assert {(m["area"], m["line"]) for m in machines.values()} == {("Packaging", "Cell 1")}
    assert machines["palletizer-sim"]["source_kind"] == "sparkplug"
    # Fault 104 on the pusher is Faulted; the cell stopped around it (Stopped); the air line keeps running.
    assert (machines["pusher-sim"]["reported_state"], machines["pusher-sim"]["fault_code"]) == ("Faulted", 104)
    assert {machines[m]["reported_state"] for m in ("infeed-sim", "sealer-sim", "palletizer-sim")} == {"Stopped"}
    assert machines["air-line-sim"]["reported_state"] == "Running"
    assert all(m["reporting_status"] == "Reporting" for m in machines.values())

    # Pneumatic stations report their signals (the sealer has no inlet pressure sensor); the header pressure too.
    signals = {}
    for row in evidence["latest"]:
        signals.setdefault(row["source"], set()).add(row["signal"])
    assert signals["pusher-sim"] == PNEUMATIC | {"InletPressure"}
    assert signals["sealer-sim"] == PNEUMATIC
    assert signals["air-line-sim"] == {"Running", "FaultCode", "HeaderPressure"}
    assert {"Running", "FaultCode", "LineSpeed", "CycleCount"} == signals["infeed-sim"]
    stroke = next(r for r in evidence["latest"] if r["source"] == "pusher-sim" and r["signal"] == "StrokeTime")
    assert json.loads(stroke["value_json"]) > 1000

    # Fault 104 opened a live incident episode in the existing workspace, for the pusher only.
    faults = [i for i in incidents["incidents"] if i["kind"] == "fault"]
    assert [(i["source"], i["title"], i["origin"]) for i in faults] == [
        ("pusher-sim", "Fault code 104 reported", "live")]
    assert faults[0]["asset_name"] == "Pusher P1"
    assert incidents["notifications"]

    # Before fault 104, the pusher's stroke time left its healthy baseline for the line speed: a deviation, shown on
    # its tile and in the incident episode, and stored as an inference beside the observations.
    [deviation] = [d for d in machines["pusher-sim"]["deviations"] if d["signal"] == "StrokeTime"]
    assert deviation["label"].startswith("Deviation · StrokeTime ") and deviation["excess"] > 0
    assert deviation["inference"] == "Healthy baseline · median ± 3·MAD bands"
    assert deviation["since"] < faults[0]["recorded_at"]
    detail = json.loads(shown[f"/api/incidents/{faults[0]['id']}"])
    assert "StrokeTime" in {d["signal"] for d in detail["deviations"]}
    assert "Step 2: Pusher P1 is still Running, but its StrokeTime left its healthy baseline" in log

    # The injected fault is never shown while the run is live, and never stored with evidence or workflow data.
    assert live_while_checked, "the checks must run while the run is still live"
    for route, text in shown.items():
        for marker in MARKERS:
            assert marker not in text.lower(), (route, marker)
    # No scorecard is reachable while the run is live: the routes answer like any unknown route.
    assert scorecard_while_live == {"/scorecard": (404, "Not found"), "/api/scorecard": (404, "Not found")}
    directory = Path(re.search(r"Owned demo data/config: (\S+)", log)[1])
    for name in ("evidence.sqlite", "workflow.sqlite", "inferences.sqlite"):
        text = stored_text(directory / name).lower()
        assert not [m for m in MARKERS if m in text], name

    # After the run ended the scorecard can read the truth: the leak began at its scripted onset.
    truth = read_run(directory / "truth.sqlite")
    assert truth["scenario"]["name"] == "air-leak" and truth["run_seconds"] == 32
    [injected] = truth["injected_faults"]
    assert (injected["id"], injected["known_cause"], injected["component"]) == (
        "A1", "pusher · fitting leak", "fitting P1-F2")
    assert injected["began_machine_hours"] >= injected["onset_hours"] == 10

    # After the run the dashboard shows the scorecard: the injected fault, when it began, and the incident episode
    # Embodiq opened for it (measured values only, no pass targets).
    assert scorecard_url == url + "/scorecard"
    assert card["run"]["fault_scenario"] == "air-leak" and card["run"]["machine_hours"] == 48
    [section] = [s for s in card["sections"] if s["id"] == "incident-episodes"]
    [row] = section["rows"]
    assert (row["fault"], row["known_cause"], row["component"], row["result"]) == (
        "A1", "pusher · fitting leak", "fitting P1-F2", "Detected")
    assert row["began_machine_hours"] >= 10 and row["began_at"] == injected["began_at"]
    assert row["incident_episode"] == faults[0]["id"]
    assert row["incident_machine_hours"] > row["began_machine_hours"]
    assert row["hours_to_incident"] > 0
    assert abs(row["hours_to_incident"] - (row["incident_machine_hours"] - row["began_machine_hours"])) <= 0.01
    assert {m["label"]: m["value"] for m in section["measures"]} == {
        "Injected faults": 1, "Detected as an incident episode": 1, "Missed": 0,
        "Incident episodes with no injected fault": 0}
    assert "A1" in page and "fitting P1-F2" in page and "Detected" in page
    # The healthy baseline is scored too: a deviation before the incident episode, and how many were false.
    [bands] = [s for s in card["sections"] if s["id"] == "healthy-baseline"]
    [row] = bands["rows"]
    assert (row["fault"], row["deviation_source"], row["deviation_signal"]) == ("A1", "pusher-sim", "StrokeTime")
    assert row["lead_hours"] > 0 and row["deviation_machine_hours"] < row["incident_machine_hours"]
    measures = {m["label"]: m["value"] for m in bands["measures"]}
    assert measures["Injected faults with a deviation before their incident episode"] == 1
    assert measures["False deviations"] == 0
    assert "Lead time" in page and "False deviations" in page
    for word in ("target", "pass", "fail", "goal"):
        assert word not in page.lower() and word not in json.dumps(card).lower(), word
