"""`embodiq demo --packaging`: the simulated packaging cell plays a fault scenario (air-leak, full-story), observed through the
demo's public HTTP API against real processes (OPC UA servers and collectors, Mosquitto, the MQTT recorder, the
simulated robot and the dashboard)."""

import json
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from embodiq import machine_map
from embodiq.explanation import score
from embodiq.fault_scenarios import load_scenario
from embodiq.leak_check import ai_made_tables, everything_shown, fetch, get, stored_text, truth_shown, visible  # noqa: F401
from embodiq.likely_causes import train
from embodiq.truth import read_run
from test_german_remainder import untranslated_de

STATIONS = {"infeed-sim": "Infeed conveyor C1", "pusher-sim": "Pusher P1", "sealer-sim": "Case sealer S1",
            "air-line-sim": "Air line · compressor header", "palletizer-sim": "Palletizer robot R1"}
PNEUMATIC = {"Running", "FaultCode", "ValveCommand", "ExtendedSensor", "RetractedSensor", "StrokeTime",
             "LineSpeed", "CycleCount"}


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory):
    """A small likely-causes model, so the demo names likely causes (the presenter trains the full one)."""
    out = tmp_path_factory.mktemp("likely-causes")
    train(1000, seed=3, out=out)
    return str(out)


def wait_for(output, process, text, seconds):
    deadline = time.monotonic() + seconds
    while text not in output.read_text():
        assert process.poll() is None, output.read_text() + process.stderr.read()
        assert time.monotonic() < deadline, f"no {text!r} in time:\n" + output.read_text()
        time.sleep(0.1)


KNOWN_CAUSES = {
    "pusher-sim": ["Pusher P1 · fitting leak", "Pusher P1 · extended end sensor dead or shifted",
                   "Pusher P1 · guide friction", "Air line · compressor pressure drop", "Pusher P1 · valve sticking"],
    "sealer-sim": ["Case sealer S1 · fitting leak", "Case sealer S1 · extended end sensor dead or shifted",
                   "Case sealer S1 · guide friction", "Air line · compressor pressure drop",
                   "Case sealer S1 · valve sticking"]}


def known_causes_by_station(url):
    """The known causes each incident offers: always its station's fixed list."""
    return {(incident["source"], tuple(cause["name"] for cause in get(url, f"/api/incidents/{incident['id']}")[
        "known_causes"])) for incident in get(url, "/api/incidents")["incidents"]}


def post(url, route, body):
    token = get(url, "/api/incidents")["write_token"]
    request = Request(url + route, json.dumps(body).encode(), {"Content-Type": "application/json",
                      "X-Embodiq-Token": token, "Origin": url}, method="POST")
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def hidden(url, route):
    """The status and body of a route that must not exist yet."""
    try:
        with urlopen(url + route, timeout=10) as response:
            return response.status, response.read().decode()
    except HTTPError as error:
        return error.code, error.read().decode()


@pytest.mark.slow
def test_packaging_demo_plays_the_air_leak_to_fault_104_and_hides_the_injected_fault(tmp_path, model_dir):
    output = tmp_path / "demo.log"
    with output.open("w") as out:
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", "legacy",
                                    "--fault-scenario", "air-leak", "--run-seconds", "32", "--duration", "60",
                                    "--likely-causes-model", model_dir],
                                   stdout=out, stderr=subprocess.PIPE, text=True)
        try:
            wait_for(output, process, "Step 4", 120)
            wait_for(output, process, "Likely causes · confidence level", 30)
            # The evidence pack is built after the likely causes, once its other inputs settle (slow on CI runners):
            # wait for the narration to show it, so every route is snapshotted with the pack in it.
            wait_for(output, process, "Incident explanation (template)", 60)
            log = output.read_text()
            url = re.search(r"Live board: (http://127\.0\.0\.1:\d+)", log)[1]
            board, evidence, incidents = get(url, "/api/live"), get(url, "/api/evidence"), get(url, "/api/incidents")
            shown = everything_shown(url)
            offered = known_causes_by_station(url)
            scorecard_while_live = {route: hidden(url, route) for route in ("/scorecard", "/api/scorecard")}
            live_while_checked = "Run ended" not in output.read_text()
            # The response team resolves the stop with a confirmed cause, then corrects it with a linked record.
            [stop] = [i for i in incidents["incidents"] if i["kind"] == "fault"]
            resolved = post(url, f"/api/incidents/{stop['id']}/transition", {
                "version": get(url, f"/api/incidents/{stop['id']}")["version"], "actor": "Demo maintenance",
                "status": "resolved", "note": "Part replaced; cell restarted", "confirmed_cause": {
                    "causes": [{"known_cause": "pusher:B"}], "fix": "Replaced sensor", "time_taken_minutes": 20}})
            corrected = post(url, f"/api/incidents/{stop['id']}/confirmed-cause", {
                "version": resolved["version"], "actor": "Demo planner", "corrects": resolved["confirmed_cause"]["id"],
                "reason": "Sensor tested fine; pusher pressure was low", "confirmed_cause": {
                    "causes": [{"known_cause": "pusher:A"}], "fix": "Replaced fitting", "time_taken_minutes": 35}})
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
    assert "Traceback" not in errors, errors
    steps = [line.split(":")[0] for line in log.splitlines() if line.startswith("Step ")]
    # Step 3 is the early warning when the board shows one before the stop (#60); the run's timing decides.
    warned = "Step 3: Pusher P1 is still Running, and the early warning forecasts timeouts: Early warning · " in log
    assert steps == [f"Step {n}" for n in range(1, 6 if warned else 5)], log
    # The warning opened a warning episode (#75); the demo prints where to read it, before the stop.
    if warned:
        printed = re.search(r"^  Warning episode opened in the workspace, its explanation and follow-up questions "
                            rf"before the stop: {re.escape(url)}/\?view=warnings&event=(\S+)$", log, re.M)
        assert printed, log
        # The pusher stopped while it was open: that same record is now the stop's incident episode (ADR 0008).
        assert [w for w in incidents["warnings"] if w["id"] == printed[1]] == []
        [episode] = [i for i in incidents["incidents"] if i["id"] == printed[1]]
        assert episode["source"] == "pusher-sim" and episode["kind"] == "fault" and episode["warned_by"]["warnings"]
        # Its explanation's path, by the exact name the workspace shows (glossary: template fallback), before the
        # stop: the template at once, the model text only once it passed the check.
        assert re.search(r"^  Warning explanation \(Pusher P1\): (Template|Model text|Template \(model (text "
                         r"rejected|did not answer|not asked): [^)]+\))\.$", log, re.M), log
        assert log.index("  Warning explanation (Pusher P1)") < log.index("Step 4")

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
    [deviation] = [d for d in machines["pusher-sim"]["deviations"]
                   if d["signal"] == "StrokeTime" and d["model"]["id"] == "healthy-bands"]
    assert deviation["label"].startswith("Deviation · StrokeTime ") and deviation["excess"] > 0
    assert deviation["inference"] == "Healthy baseline · median ± 3·MAD bands"
    assert deviation["since"] < faults[0]["recorded_at"]
    detail = json.loads(shown[f"/api/incidents/{faults[0]['id']}"])
    assert "StrokeTime" in {d["signal"] for d in detail["deviations"]}
    assert "Step 2: Pusher P1 is still Running, but its StrokeTime left its healthy baseline" in log

    # The incident episode names its likely causes: an inference from the evidence (model, confidence level, the reports it
    # read), shown in the workspace and narrated, never a statement of which fault was injected.
    named = detail["likely_causes"]
    assert named["label"] == "Likely causes · confidence level 90% (setting)" and named["model"]["id"] == "likely-causes"
    assert named["inference"].startswith("Likely causes · ")
    assert named["evidence"]["first_observation_id"] <= named["evidence"]["last_observation_id"]
    assert "Pusher P1 · fitting leak" in [cause["name"] for cause in named["causes"]]
    assert "  Pusher P1 · Likely causes · confidence level 90% (setting): " in log
    measured = named["measured"]  # what the setting gave on held-out generated incidents, labelled apart
    assert f" Measured {measured['listed']:g}% on {measured['incidents']} held-out generated incidents." in log
    assert "An inference from the evidence, not a confirmed cause." in log
    # The early warning says which path runs: Chronos beside the straight-line trend, or the trend alone.
    assert re.search(r"^Chronos early warning (on: Chronos-Bolt tiny|off, straight-line trend only: )", log, re.M)
    if warned and "Chronos early warning on" in log:
        # K1 (#73, review S2): the chance at any point within the window is not computable from Chronos's quantiles,
        # so it is narrated as the bounds they allow; never a bare "chance within".
        step = next(line for line in log.splitlines() if line.startswith("Step 3: "))
        assert "chance of a timeout at any point (bounds from its quantiles) within 4 h: " in step, step
        assert ", chance within" not in step, step
    assert "likelyCausesSection" in shown["/workspace.js"]

    # The incident explanation (template) words the episode's evidence pack: where to fix is the machine map's
    # component for each shown likely cause, and the checklist is the approved SOP found by its tags, steps verbatim.
    pack = detail["evidence_pack"]
    assert [w["id"] for w in pack["where_to_fix"]] == [
        machine_map.component(c["station"], c["cause"])["id"] for c in pack["likely_causes"]["causes"]
        if machine_map.component(c["station"], c["cause"])]
    assert "P1-F2" in [w["id"] for w in pack["where_to_fix"]]
    top, procedure = pack["where_to_fix"][0], pack["procedure"]
    assert procedure["match"] == "tag" and procedure["tag"] == {"known_cause": top["cause"], "component": top["id"]}
    assert procedure["id"].startswith("fiktiv-p-") and procedure["id"] != "fiktiv-p-verschraubung" or (
        procedure["version"] == "1.1")  # never the withdrawn 1.0
    assert detail["explanation"]["writer"] == "template" and detail["explanation"]["pack_id"] == pack["id"]
    assert f"  Incident explanation (template): where to fix: {top['name']}, {top['location']}" in log
    safety = sum(step["safety"] for step in procedure["steps"])
    assert f"Checklist: approved SOP {procedure['id']} {procedure['version']}, {safety} safety steps verbatim." in log

    # The injected-fault truth is never shown while the run is live, and never stored with evidence, workflow or
    # inference data.
    assert live_while_checked, "the checks must run while the run is still live"
    played = load_scenario("air-leak")
    for route, text in shown.items():
        assert not truth_shown(text, played), (route, truth_shown(text, played))
    # The live log names no scenario: the name is printed only once the run has ended.
    assert not truth_shown(log[:log.index("Run ended")], played)
    assert "Fault scenario: air-leak" in log[log.index("Run ended"):]
    # No scorecard is reachable while the run is live: the routes answer like any unknown route.
    assert scorecard_while_live == {"/scorecard": (404, "Not found"), "/api/scorecard": (404, "Not found")}
    directory = Path(re.search(r"Owned demo data/config: (\S+)", log)[1])
    for name in ("evidence.sqlite", "workflow.sqlite", "inferences.sqlite"):
        assert not truth_shown(stored_text(directory / name, human_records=("confirmed_causes",)), played), name
    assert ai_made_tables(directory / "workflow.sqlite") == []  # owner decision J9: human work only
    # The confirmed-cause form offers each station's fixed known-cause list, whatever was injected.
    assert offered == {("pusher-sim", tuple(KNOWN_CAUSES["pusher-sim"]))}

    # The confirmed cause is a human record: name and time saved; the correction is current, the original kept.
    original, current = corrected["confirmed_cause_history"]
    assert corrected["status"] == "resolved" and corrected["confirmed_cause"] == current
    assert [c["name"] for c in original["causes"]] == ["Pusher P1 · extended end sensor dead or shifted"]
    assert (original["recorded_by"], original["corrected_by"], original["current"]) == (
        "Demo maintenance", current["id"], False)
    assert [c["name"] for c in current["causes"]] == ["Pusher P1 · fitting leak"]
    assert (current["recorded_by"], current["corrects"], current["fix"], current["time_taken_minutes"]) == (
        "Demo planner", original["id"], "Replaced fitting", 35)
    with sqlite3.connect(directory / "evidence.sqlite") as db:  # kept apart from observations (ADR 0001)
        assert "confirmed_causes" not in {row[0] for row in db.execute("SELECT name FROM sqlite_master")}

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
    # Regression bound, not a quality claim: quality is measured and reported (scorecard, notes), never asserted.
    # This only catches a broken pipeline (far below what the same seed gave when written).
    assert row["lead_hours"] > 0 and row["deviation_machine_hours"] < row["incident_machine_hours"]
    measures = {m["label"]: m["value"] for m in bands["measures"]}
    assert measures["Injected faults with a deviation before their incident episode"] == 1
    assert measures["False deviations"] == 0
    assert "Lead time" in page and "False deviations" in page
    # The likely causes are scored too: the known cause listed or not, against the truth, after the run.
    [causes] = [s for s in card["sections"] if s["id"] == "likely-causes"]
    [row] = causes["rows"]
    assert (row["fault"], row["trained"], row["incident_episode"]) == ("A1", "Yes", faults[0]["id"])
    assert row["result"] == "Listed" and "Pusher P1 · fitting leak" in row["likely_causes"]
    measures = {m["label"]: m["value"] for m in causes["measures"]}
    assert measures["Confidence level (configured)"] == 90 and measures["Misses"] == 0
    assert "Single cause" in page and "Two or fewer" in page
    assert verdicts(card, page) == []


# Spec #43: the scorecard is "measured only, no pass targets" (story 78: so the demo reports honestly instead of
# being tuned to pass). So no pass mark and no verdict on the run or demo. Saying what a model did ("did not
# calibrate", "failed the check") is honest reporting and allowed.
PASS_MARK = re.compile(r"\b(targets?|goals?|pass(ing)? marks?|pass/fail|pass or fail)\b", re.I)
RUN_VERDICT = re.compile(r"\b(run|demo|scenario|scorecard|embodiq) (passed|failed|passes|fails)\b", re.I)
VERDICT = {"pass", "passed", "fail", "failed", "ok", "success", "met", "not met"}


def verdicts(card, page):
    """Pass marks and verdicts in a scorecard: its JSON and its page."""
    def values(item):
        if isinstance(item, dict):
            for value in item.values():
                yield from values(value)
        elif isinstance(item, list):
            for value in item:
                yield from values(value)
        else:
            yield item
    found = [f"verdict value {v!r}" for v in values(card) if isinstance(v, str) and v.strip().lower() in VERDICT]
    for text in (json.dumps(card), page):
        found += [m.group() for pattern in (PASS_MARK, RUN_VERDICT) for m in pattern.finditer(text)]
    return found


def test_the_scorecard_check_allows_model_status_but_no_pass_mark_or_verdict():
    honest = {"sections": [{"note": "Chronos did not calibrate; the local model failed the check 2 times.",
                            "rows": [{"result": "Detected"}, {"result": "Missed"}]}]}
    assert verdicts(honest, "<p>Template fallback: the model's text failed the check.</p>") == []
    assert verdicts({"rows": [{"result": "Pass"}]}, "") == ["verdict value 'Pass'"]
    assert verdicts({"note": "Lead time target: 2 h"}, "") == ["target"]
    assert verdicts({}, "<h1>Demo passed</h1>") == ["Demo passed"]


def status(url, route, method="GET"):
    try:
        with urlopen(Request(url + route, method=method, data=b"{}" if method == "POST" else None,
                             headers={"Content-Type": "application/json"}), timeout=10) as response:
            return response.status
    except HTTPError as error:
        return error.code


@pytest.mark.slow
def test_packaging_demo_plays_the_legacy_full_story_by_name_each_stop_its_own_incident_episode(tmp_path, model_dir):
    output = tmp_path / "demo.log"
    with output.open("w") as out:
        process = subprocess.Popen([sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", "legacy",
                                    "--run-seconds", "30", "--duration", "30", "--likely-causes-model", model_dir],
                                   stdout=out, stderr=subprocess.PIPE, text=True)
        try:
            wait_for(output, process, "(3 of 6)", 120)
            url = re.search(r"Live board: (http://127\.0\.0\.1:\d+)", output.read_text())[1]
            # Maintenance confirms the cause of the third stop (the sealer's) before the sealer stops again.
            third = [i for i in reversed(get(url, "/api/incidents")["incidents"]) if i["kind"] == "fault"][2]
            confirmed = post(url, f"/api/incidents/{third['id']}/transition", {
                "version": get(url, f"/api/incidents/{third['id']}")["version"], "actor": "Demo maintenance",
                "status": "resolved", "note": "Cell restarted", "confirmed_cause": {
                    "causes": [{"known_cause": "sealer:E"}], "fix": "Cleaned and lubricated the valve",
                    "time_taken_minutes": 25}})["confirmed_cause"]
            shown = everything_shown(url)
            offered = known_causes_by_station(url)
            # No control can inject a fault while the run plays: the run is fixed before it starts.
            controls = {(route, method): status(url, route, method) for route in ("/api/inject", "/api/faults",
                        "/api/scenario") for method in ("GET", "POST")}
            live_while_checked = "Run ended" not in output.read_text()
            wait_for(output, process, "Run ended", 120)
            incidents, card = get(url, "/api/incidents")["incidents"], get(url, "/api/scorecard")
            details = {i["id"]: get(url, f"/api/incidents/{i['id']}") for i in incidents}
            named = {key: detail["likely_causes"] for key, detail in details.items()}
            remembered = {key: detail["case_memory"] for key, detail in details.items()}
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
    assert "Fault scenario: full-story (seed 47)" in log
    assert german == {}, german
    steps = [line.split(":")[0] for line in log.splitlines() if line.startswith("Step ")]
    assert steps == [f"Step {n}" for n in range(1, len(steps) + 1)]
    assert "(6 of 6)" in log and log.count("maintenance reset") == 6

    # Each stop opened its own fault 104 incident episode, and each showed observed recovery after the reset.
    faults = [i for i in reversed(incidents) if i["kind"] == "fault"]
    assert len(faults) == 6
    assert {i["source"] for i in faults} == {"pusher-sim", "sealer-sim"}
    assert all(i["title"] == "Fault code 104 reported" and i["recovery"] == "reported" for i in faults)

    assert controls == {(route, method): 404 if method == "GET" else 501 for route, method in controls}
    assert live_while_checked, "the checks must run while the run is still live"
    played = load_scenario("full-story")
    for route, text in shown.items():
        assert not truth_shown(text, played), (route, truth_shown(text, played))
    live_log = log[:log.index("Run ended")]  # names no scenario while the run is live
    assert not truth_shown(live_log, played)
    directory = Path(re.search(r"Owned demo data/config: (\S+)", log)[1])
    for name in ("evidence.sqlite", "workflow.sqlite", "inferences.sqlite"):
        assert not truth_shown(stored_text(directory / name), played), name
    assert offered == {(source, tuple(names)) for source, names in KNOWN_CAUSES.items()}

    # Likely causes come from each episode's evidence, not from the scenario: in the same run, the pusher's first
    # two stops (different evidence) get different likely causes. Each is narrated as an inference.
    assert all(named[i["id"]] for i in faults)
    pusher = [[c["cause"] for c in named[i["id"]]["causes"]] for i in faults if i["source"] == "pusher-sim"]
    assert pusher[0] != pusher[1], pusher

    # Every episode's template explanation passes the checks #54's local-model wording is scored on.
    scores = [score(details[i["id"]]["explanation"], details[i["id"]]["evidence_pack"]) for i in faults]
    assert [s["passed"] for s in scores] == [s["total"] for s in scores], scores
    assert log.count("An inference from the evidence, not a confirmed cause.") == 6

    # The truth: all five causes, the unfamiliar one (E) twice, each repaired by maintenance after its stop.
    truth = read_run(directory / "truth.sqlite")
    assert truth["scenario"]["name"] == "full-story"
    injected = truth["injected_faults"]
    assert [f["id"] for f in injected] == ["A1", "B1", "E1", "C1", "D1", "E2"]
    assert [f["cause"] for f in injected] == ["A", "B", "E", "C", "D", "E"]
    assert all(f["repaired_machine_hours"] > f["began_machine_hours"] >= f["onset_hours"] for f in injected)

    # The scorecard credits each injected fault with its own incident episode.
    [section] = [s for s in card["sections"] if s["id"] == "incident-episodes"]
    assert [(row["fault"], row["result"]) for row in section["rows"]] == [
        (fault, "Detected") for fault in ("A1", "B1", "E1", "C1", "D1", "E2")]
    assert sorted(row["incident_episode"] for row in section["rows"]) == sorted(i["id"] for i in faults)
    assert {m["label"]: m["value"] for m in section["measures"]}["Incident episodes with no injected fault"] == 0

    # The unfamiliar one (E, never trained) is caught as an unfamiliar pattern twice: no known cause is forced on
    # it, the approved generic first-checks SOP is shown instead, and the narration says so.
    unfamiliar = [named[i["id"]] for i in faults if named[i["id"]]["unfamiliar"]["flag"]]
    assert len(unfamiliar) == 2 and all(n["causes"] == [] for n in unfamiliar)
    for check in (n["unfamiliar"] for n in unfamiliar):
        assert check["label"] == "Unfamiliar pattern"
        assert check["first_checks"]["title"] == "FIKTIV: Erstprüfung nach Störung an einer Pneumatikstation"
        assert check["first_checks"]["id"] == "fiktiv-erstpruefung" and check["first_checks"]["steps"]
    assert log.count("Unfamiliar pattern: the evidence fits no known cause, so none is named. Generic first "
                     "checks: FIKTIV: Erstprüfung nach Störung an einer Pneumatikstation.") == 2
    [causes] = [s for s in card["sections"] if s["id"] == "likely-causes"]
    rows = {row["fault"]: row for row in causes["rows"]}
    assert [rows[f]["result"] for f in ("E1", "E2")] == ["Unfamiliar pattern caught"] * 2
    measures = {m["label"]: m["value"] for m in causes["measures"]}
    assert (measures["Unfamiliar catches"], measures["False unfamiliar flags"]) == (2, 0)

    # Case memory, with no retraining: the sealer's second valve stop matches the case confirmed for its first,
    # shows that case's cause, fix and time taken, and flags the return soon after the fix as a recurrence.
    assert third["id"] == faults[2]["id"] and third["source"] == "sealer-sim"
    assert all(remembered[i["id"]] for i in faults)
    last = remembered[faults[5]["id"]]
    [case] = last["cases"]
    assert (case["incident_id"], case["case"]) == (third["id"], confirmed["id"])
    assert case["causes"] == ["Case sealer S1 · valve sticking"]
    assert (case["fix"], case["time_taken_minutes"]) == ("Cleaned and lubricated the valve", 25)
    assert last["recurrence"]["incident_id"] == third["id"] and last["recurrence"]["hours"] <= 48
    assert last["backend"]["id"] in ("evidence-features", "tspulse-fingerprint")
    assert log.count(" · Case memory: ") == 6 and f"matches case #{confirmed['id']}" in log
    assert re.search(r"^Case memory on: (Evidence features|TSPulse fingerprint) · ", log, re.M)
    if "TSPulse health score on:" in log and last["backend"]["id"] == "evidence-features":
        # TSPulse loaded but its similarity did not calibrate: the fallback runs, and says why, everywhere.
        assert re.search(r"^Case memory: TSPulse similarity did not calibrate \(best [\d.]+% wrong over ≥20 pairs "
                         r"vs the 10% wrong-match level\) → evidence-feature fallback\. TSPulse held-out", log, re.M)
        assert last["fallback_reason"].startswith("TSPulse similarity did not calibrate (best ")
    [memory] = [s for s in card["sections"] if s["id"] == "case-memory"]
    rows = {row["fault"]: row for row in memory["rows"]}
    assert (rows["E2"]["result"], rows["E2"]["matched_fault"]) == ("Hit", "E1")
    assert all(rows[f]["result"] == "No earlier case" for f in ("A1", "B1", "E1", "C1", "D1")), rows
    shown_measures = {m["label"]: m["value"] for m in memory["measures"]}
    if "TSPulse health score on:" in log and last["backend"]["id"] == "evidence-features":
        assert shown_measures["Backend fallback"] == last["fallback_reason"]
        assert shown_measures["Uncalibrated backend held-out case matches shown (measured)"] is not None
    assert (shown_measures["Hits"], shown_measures["Wrong matches"], shown_measures["Missed"]) == (1, 0, 0)


def test_packaging_demo_refuses_an_unknown_fault_scenario_before_starting_anything():
    result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--packaging", "--fault-scenario", "nope"],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "Unknown fault scenario 'nope'; built in: air-leak, full-story, healthy" in result.stderr
    assert "Live board" not in result.stdout


def test_the_presenter_picks_the_scenario_at_start_and_no_option_injects_a_fault():
    result = subprocess.run([sys.executable, "-m", "embodiq", "demo", "--help"], capture_output=True, text=True,
                            timeout=60)
    text = " ".join(result.stdout.split()).replace("- ", "-")
    assert ("default physics-demo on the physics cell, full-story on the legacy cell; built in: air-leak, "
            "full-story, healthy, physics-demo, physics-story") in text
    assert "inject" not in text.lower()


def test_the_narration_picks_the_deviation_to_announce_from_the_live_board_alone():
    """Decision time only: the announced deviation comes from what the board shows now, on any station, never from
    the precomputed playback (which station stops next). Here the sealer deviates first while the pusher, a station
    the playback would stop, shows nothing yet."""
    from embodiq.packaging_demo import deviation_ahead

    def band(since):
        return {"model": {"id": "healthy-bands"}, "signal": "StrokeTime", "since": since, "label": "Deviation · x"}
    board = {"pusher-sim": {"name": "Pusher P1", "reported_state": "Running", "deviations": []},
             "sealer-sim": {"name": "Case sealer S1", "reported_state": "Running",
                            "deviations": [band("2026-11-21T10:00:02+00:00")]},
             "infeed-sim": {"name": "Infeed conveyor C1", "reported_state": "Running",
                            "deviations": [band("2026-11-21T10:00:05+00:00")]},
             "air-line-sim": {"name": "Air line", "reported_state": "Faulted",
                              "deviations": [band("2026-11-21T10:00:00+00:00")]},  # not Running: not announced
             "palletizer-sim": {"name": "Palletizer robot R1", "reported_state": "Running",
                                "deviations": [{"model": {"id": "tspulse"}, "since": "2026-11-21T09:00:00+00:00"}]}}
    found = deviation_ahead(board)
    assert found["machine"]["name"] == "Case sealer S1"  # the earliest banded deviation on a Running station
    assert found["deviation"]["since"] == "2026-11-21T10:00:02+00:00"
    assert deviation_ahead({"pusher-sim": board["pusher-sim"]}) is None


def test_the_narration_picks_the_early_warning_to_announce_from_the_live_board_alone():
    """Found in the #60 rehearsal: the board showed an early warning before the first stop, but no story step said
    so. The warning to announce is the earliest one on a station still Running, from the board at decision time."""
    from embodiq.packaging_demo import warning_ahead

    def warned(since):
        return {"label": "Early warning · timeouts in ~3 h on the straight-line trend", "since": since}
    board = {"pusher-sim": {"name": "Pusher P1", "reported_state": "Running",
                            "early_warning": warned("2026-11-21T10:00:04+00:00")},
             "sealer-sim": {"name": "Case sealer S1", "reported_state": "Running"},
             "air-line-sim": {"name": "Air line", "reported_state": "Faulted",
                              "early_warning": warned("2026-11-21T10:00:00+00:00")}}  # not Running
    found = warning_ahead(board)
    assert found["machine"]["name"] == "Pusher P1" and found["warning"]["since"] == "2026-11-21T10:00:04+00:00"
    assert warning_ahead({"sealer-sim": board["sealer-sim"]}) is None


def test_the_case_memory_line_ends_a_recurrence_with_one_full_stop(monkeypatch):
    """Found in the #60 rehearsal: the recurrence text ends with its own full stop, and the line added another."""
    from embodiq import packaging_demo
    view = {"cases": [{"case": 1, "causes": ["Case sealer S1 · valve sticking"], "fix": "Cleaned the valve",
                       "time_taken_minutes": 25}], "disagree": False, "counts": [], "similar_episodes": [],
            "recurrence": {"text": "Same pattern returned 23 machine hours after case #1's fix: the fix may not have "
                                   "held."}}
    monkeypatch.setattr(packaging_demo, "request", lambda url, route: {"case_memory": view})
    line = packaging_demo.case_memory_line("http://x", {"id": "i", "source": "sealer-sim"})
    assert "held.." not in line and "the fix may not have held. Inferred from earlier episodes" in line


def test_the_case_memory_line_waits_for_a_taken_over_record_to_be_compared_at_its_stop(monkeypatch):
    """Found merging #102: the full story's sixth stop took over the sealer's warning episode (ADR 0008). Case memory
    compares it again at the stop (#87), but the narration printed the warning-time comparison it found first ("no
    earlier episode ... close enough"), not the stop's ("similar to an episode resolved with no cause found")."""
    from embodiq import packaging_demo
    from embodiq.case_memory import WARNING_NOTE
    base = {"cases": [], "disagree": False, "counts": [], "recurrence": None}
    at_warning = base | {"similar_episodes": [], "warning_note": WARNING_NOTE}
    at_stop = base | {"warning_note": None, "similar_episodes": [{"resolution_note": "Restarted, no cause found"}]}
    shown = {"case_memory": at_warning}
    monkeypatch.setattr(packaging_demo, "request", lambda url, route: shown)
    incident = {"id": "i", "source": "sealer-sim"}
    assert packaging_demo.case_memory_line("http://x", incident) is None  # not compared at its stop yet
    shown["case_memory"] = at_stop
    assert "similar to an episode resolved with no cause found (Restarted, no cause found)" in \
        packaging_demo.case_memory_line("http://x", incident)


def test_a_reference_with_no_line_speed_reading_is_narrated_in_plain_words(monkeypatch):
    """Found in the #62 physics demo: "No healthy StrokeTime reference at no line speed for pusher-sim". The stop's
    evidence held no line-speed reading for that source, so the narration says that, then which reference was used."""
    from embodiq import packaging_demo
    used = "median of the other line speeds' healthy values"
    named = {"label": "Likely causes · confidence level 90% (setting)", "unfamiliar": {"flag": False},
             "causes": [{"name": "Case sealer S1 · extended end sensor dead or shifted"}],
             "reference_fallbacks": [
                 {"source": "pusher-sim", "signal": "StrokeTime", "line_speed": None, "used": used,
                  "text": f"No healthy StrokeTime reference at no line speed for pusher-sim: the {used} was used."},
                 {"source": "sealer-sim", "signal": "StrokeTime", "line_speed": 25, "used": used,
                  "text": f"No healthy StrokeTime reference at 25 packs/min for sealer-sim: the {used} was used."}]}
    monkeypatch.setattr(packaging_demo, "request", lambda url, route: {"likely_causes": named})
    line = packaging_demo.likely_causes_line("http://x", {"id": "i", "source": "sealer-sim"})
    assert "at no line speed" not in line
    assert ("No line-speed reading for pusher-sim before this stop, so its healthy StrokeTime reference is the "
            f"{used}.") in line
    assert "No healthy StrokeTime reference at 25 packs/min for sealer-sim" in line  # a known speed: unchanged
