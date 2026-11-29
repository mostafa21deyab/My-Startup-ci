"""`embodiq demo --packaging`: the simulated packaging cell plays one seeded fault scenario on the live board.

Real processes throughout: one OPC UA server and collector per station (infeed, pusher, sealer, air line), a
Mosquitto broker on a free loopback port, the simulated robot as palletizer (a Sparkplug B edge node) with
Embodiq's MQTT recorder as its Primary Host, and the dashboard. Each step is announced only after the demo has
seen its evidence through the dashboard's public HTTP API.

The injected faults go only to the truth store (`truth.sqlite`, see `embodiq.truth`), never to evidence or the
workflow store. Deviations from the healthy baseline and the likely causes of each fault incident episode go to
the inference store (`inferences.sqlite`, see `embodiq.inferences`); both are inferred from evidence alone. Only the dashboard's scorecard reads the truth, through `truth.read_run`, so nothing is reachable until
the run ends (when playback ends, or on Ctrl-C).
"""

import asyncio
import json
from contextlib import AsyncExitStack, ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from threading import Event, Thread
import time
from urllib.error import HTTPError

from .baseline import healthy_bands
from .broker import accepting, find_mosquitto, free_port, mosquitto
from .collector import collect
from .dashboard import make_server
from .demo import DemoStopped, request
from .fault_scenarios import load_scenario
from .mqtt_recorder import HOST_ID
from .packaging import NAMESPACE, PALLETIZER, PERIOD, STATIONS, TRANSFER_TIMEOUT
from . import simulators
from .simulators import DEFAULT as DEFAULT_SIMULATOR, simulator as select_simulator
from .robot import SimulatedRobot
from .robot_demo import ROBOT_LOGIN, Recorder, _until
from .truth import TruthStore
from . import tspulse

LOCATION = "Packaging cell 1 (fictional)"
LABELS = {"infeed": "Conveyor · OPC UA", "pusher": "Pneumatic station · OPC UA",
          "sealer": "Pneumatic station · OPC UA", "air-line": "Compressed air · OPC UA"}


def areas():
    """The static area config: one area, one line, every station in cell order. Each machine's label says the cell
    is simulated, physics simplified (Q17)."""
    machines = [{"id": spec["source"], "name": spec["name"], "source_label": f"{LABELS[station]} · {simulators.LABEL}"}
                for station, spec in STATIONS.items()]
    machines.insert(3, {"id": PALLETIZER["source"], "name": PALLETIZER["name"],
                        "source_label": f"Robot · Sparkplug B over MQTT · {simulators.LABEL}"})
    return [{"name": "Packaging", "lines": [{"name": "Cell 1", "machines": machines}]}]


def workspace(endpoints):
    return {"assets": [{"source": STATIONS[station]["source"], "endpoint": endpoint, "name": STATIONS[station]["name"],
                        "location": LOCATION, "demo": True, "response_team": "Packaging cell response (demo)",
                        "stakeholders": ["Demo operators", "Demo maintenance"]}
                       for station, endpoint in endpoints.items()]}


CATALOG = Path(__file__).resolve().parent.parent / "examples" / "procedures.packaging.json"


def procedure_catalog(endpoints):
    """The fictional demo SOP catalog (German, tagged by known cause and component), with each station's endpoint
    for this run filled in: `{pusher}` in an applicability endpoint becomes the pusher's."""
    catalog = json.loads(CATALOG.read_text())
    for item in catalog["procedures"]:
        for asset in item["applicability"].get("assets", [item["applicability"]]):
            asset["endpoint"] = asset["endpoint"].format(**endpoints)
    return catalog


class Palletizer(Thread):
    """The public simulated robot as palletizer: picks while the cell runs, reports stopped when it stops."""

    def __init__(self, broker, period=0.5):
        super().__init__(daemon=True, name="embodiq-packaging-palletizer")
        self.robot = SimulatedRobot(broker, *ROBOT_LOGIN, primary_host=HOST_ID)
        self.period, self.mode = period, "picking"
        self.stopping, self.error = Event(), None

    def run(self):
        try:
            self.robot.start()
            while not self.stopping.wait(self.period):
                self.robot.clear() if self.mode == "picking" else self.robot.stop_machine()
                self.robot.tick()
        except Exception as error:  # surfaced by the demo driver
            self.error = error
        finally:
            self.robot.stop()


def machines(url):
    return {m["id"]: m for m in request(url, "/api/live?lang=en")["machines"]}


def fault_episodes(url):
    """Fault incident episodes per source, oldest first."""
    episodes = {}
    for incident in reversed(request(url, "/api/incidents")["incidents"]):
        if incident["kind"] == "fault":
            episodes.setdefault(incident["source"], []).append(incident)
    return episodes


def warning_episode(url, source):
    """The open warning episode on a source (#75), as the workspace lists it, or None."""
    return next((w for w in request(url, "/api/incidents").get("warnings", [])
                 if w["source"] == source and w["status"] != "resolved"), None)


def warning_explanation(url, identifier):
    """A warning episode's explanation, or None while it is not built yet. When its station stops, the record
    becomes the incident episode (ADR 0008) and the warning route answers 404, possibly between two polls: the
    explanation is then the one the incident route shows before the stop."""
    try:
        return request(url, f"/api/warnings/{identifier}").get("explanation")
    except HTTPError as error:
        if error.code != 404:
            raise
    return (request(url, f"/api/incidents/{identifier}").get("before_stop") or {}).get("explanation")


def shown(url, source, state, code=None):
    """The machine's strip on the live board shows `state` somewhere in its window (it may have changed since)."""
    return any(segment["state"] == state and (code is None or segment["fault_code"] == code)
               for segment in machines(url)[source]["strip"])


STATIONS_BY_SOURCE = {spec["source"]: spec["name"] for spec in STATIONS.values()}


def _reference_line(fallback):
    """A healthy reference taken from other line speeds, as narrated. With no line-speed reading for that source in
    the evidence before the stop, it says so in plain words (the workspace's own wording comes from
    `likely_causes.reference_text`)."""
    if fallback.get("line_speed") is None and fallback.get("used"):
        return (f"No line-speed reading for {fallback['source']} before this stop, so its healthy "
                f"{fallback['signal']} reference is the {fallback['used']}.")
    return fallback["text"]


def likely_causes_line(url, incident):
    """The likely causes the workspace shows for one incident episode, as one line, or None while not named yet."""
    named = request(url, f"/api/incidents/{incident['id']}?lang=en").get("likely_causes")
    if not named:
        return None
    station = STATIONS_BY_SOURCE.get(incident["source"], incident["source"])
    check = named.get("unfamiliar")
    if check and check["flag"]:
        sop = check.get("first_checks")
        steps = f" Generic first checks: {sop['title']}." if sop else " No generic first-checks SOP applies."
        return (f"  {station} · {check['label']}: the evidence fits no known cause, so none is named.{steps} "
                "An inference from the evidence, not a confirmed cause.")
    causes = "; ".join(cause["name"] for cause in named["causes"]) or "no known cause reaches this confidence level"
    hint = "".join(f" {sensor['text']}" for sensor in named.get("separating_sensors", ()))
    hint += "".join(f" {_reference_line(fallback)}" for fallback in named.get("reference_fallbacks", ()))
    measured = named.get("measured")
    held = (f" Measured {measured['listed']:g}% on {measured['incidents']} held-out generated incidents."
            if measured else "")
    return (f"  {station} · {named['label']}: {causes}.{hint}{held} "
            "An inference from the evidence, not a confirmed cause.")


def explanation_line(url, incident):
    """Where to fix and the incident checklist the incident explanation shows, as one line, or None while its
    evidence pack is not built yet."""
    pack = request(url, f"/api/incidents/{incident['id']}").get("evidence_pack")
    if not pack:
        return None
    where = "; ".join(f"{w['name']}, {w['location']}" for w in pack["where_to_fix"]) or "no component named"
    procedure = pack["procedure"]
    checklist = (f"approved SOP {procedure['id']} {procedure['version']}, "
                 f"{sum(step['safety'] for step in procedure['steps'])} safety steps verbatim" if procedure
                 else "procedure needed")
    return f"  Incident explanation (template): where to fix: {where}. Checklist: {checklist}."


def case_memory_line(url, incident):
    """What case memory shows for one incident episode, as one line, or None while not compared yet. A record taken
    over from a warning episode at its stop (ADR 0008) is compared again at the stop (#87): until then it shows its
    warning-time comparison, which is not this stop's."""
    view = request(url, f"/api/incidents/{incident['id']}?lang=en").get("case_memory")
    if not view or view.get("warning_note"):
        return None
    station = STATIONS_BY_SOURCE.get(incident["source"], incident["source"])
    parts = [f"case matches not shown: {view['below_level_short']}"] if view.get("below_level_short") else []
    parts += [f"matches case #{c['case']} ({'; '.join(c['causes'])}; fix: {c['fix']}; "
             f"{c['time_taken_minutes']} min)" for c in view["cases"]]
    if view["disagree"]:
        parts.append("the close cases disagree: " + ", ".join(f"{c['name']} × {c['count']}" for c in view["counts"]))
    parts += [f"similar to an episode resolved with no cause found ({s['resolution_note']})"
              for s in view["similar_episodes"]]
    if view["recurrence"]:
        parts.append(view["recurrence"]["text"])
    found = "; ".join(parts).rstrip(".") if parts else "no earlier episode on this station is close enough"
    return f"  {station} · Case memory: {found}. Inferred from earlier episodes, not a confirmed cause."


def deviation_ahead(board):
    """The deviation from the healthy baseline to announce before the first stop, from the live board alone
    (`machines(url)`, decision time): the earliest banded deviation on any station still reporting Running, or
    None. It never looks at which station the playback will stop, so the story does not pick a true positive."""
    found = [(d["since"], machine["name"], {"machine": machine, "deviation": d}) for machine in board.values()
             if machine.get("reported_state") == "Running"
             for d in machine.get("deviations", ()) if d["model"]["id"] == "healthy-bands"]
    return min(found, key=lambda item: item[:2])[2] if found else None


def warning_ahead(board):
    """The early warning to announce before the first stop, from the live board alone (decision time): the earliest
    one on any station still reporting Running, or None. Like `deviation_ahead`, it never looks at the playback."""
    found = [(machine["early_warning"]["since"], machine["name"], {"machine": machine,
                                                                   "warning": machine["early_warning"]})
             for machine in board.values()
             if machine.get("reported_state") == "Running" and machine.get("early_warning")]
    return min(found, key=lambda item: item[:2])[2] if found else None


async def narrate(url, events, until, wait, likely_causes=False, case_memory=False):
    """Announce each stop and fault reset only after the dashboard shows it. `wait(index)` is how long until
    playback reaches a sample. Before the first stop, the first deviation from the healthy baseline the live board
    shows on any Running station is announced (`deviation_ahead`), then its first early warning (`warning_ahead`),
    each only if the board shows it before the stop; with no warning before the first stop, the first one the board
    shows before a later stop is announced."""
    total = sum(len(stations) for kind, _, stations in events if kind == "stop")
    expected, opened, step, first_episode, announced = {}, 0, 1, True, False

    async def warning_before(label, sources, seconds):
        """Announce the first early warning the board shows on a Running station before this stop, if any."""
        nonlocal step
        warned = {}

        def warning_or_stopped():
            warned.update(warning_ahead(machines(url)) or {})
            return warned or all(shown(url, s, "Faulted", TRANSFER_TIMEOUT) for s in sources)
        await until(warning_or_stopped, f"{label} Faulted with fault 104", seconds)
        if warned:
            step += 1
            # The straight-line headline, then Chronos beside it as a comparison (owner decision Q3).
            print(f"Step {step}: {warned['machine']['name']} is still Running, and the early warning forecasts "
                  f"timeouts: {warned['warning']['label']}. {warned['warning']['detail']}. A forecast of its "
                  "stroke times, not a reported state.", flush=True)
            # The warning opened a warning episode (#75): its explanation and questions, before the stop.
            episode = {}

            def episode_or_stopped():
                episode.update(warning_episode(url, warned["machine"]["id"]) or {})
                return episode or all(shown(url, s, "Faulted", TRANSFER_TIMEOUT) for s in sources)
            await until(episode_or_stopped, f"the warning episode on {warned['machine']['name']}", seconds)
            if episode:
                print(f"  Warning episode opened in the workspace, its explanation and follow-up questions before "
                      f"the stop: {url}/?view=warnings&event={episode['id']}", flush=True)
                # The Live board selects the machine with the newest open episode (#89); the link names it.
                print(f"  On the Live board, {warned['machine']['name']} is selected, with its Signals, Brain, "
                      f"Agent and Chat panels: {url}/live#machine={warned['machine']['id']}", flush=True)
                explained = {}

                def explained_or_stopped():  # the template at once; the path by its exact name (glossary)
                    explained.update(warning_explanation(url, episode["id"]) or {})
                    return explained or all(shown(url, s, "Faulted", TRANSFER_TIMEOUT) for s in sources)
                await until(explained_or_stopped, f"the warning explanation on {warned['machine']['name']}", seconds)
                if explained:
                    print(f"  Warning explanation ({warned['machine']['name']}): {explained['path']['label']}.",
                          flush=True)
        return bool(warned)
    for kind, index, stations in events:
        sources = [STATIONS[station]["source"] for station in stations]
        label = " and ".join(STATIONS[station]["name"] for station in stations)
        seconds = wait(index) + 20
        if kind == "reset":
            def recovered():
                episodes = fault_episodes(url)
                return all(len(episodes.get(s, [])) >= expected[s]
                           and episodes[s][expected[s] - 1].get("recovery") == "reported" for s in sources)
            await until(recovered, f"observed recovery for {label}", seconds)
            step += 1
            print(f"Step {step}: maintenance reset {label}. Fault 104 cleared: the incident episode shows observed "
                  "recovery and the cell runs again.", flush=True)
            continue
        for source in sources:
            expected[source] = expected.get(source, 0) + 1
        opened += len(sources)
        if step == 1:  # the first stop: show it on the live board first
            ahead = {}

            def warned_or_stopped():
                ahead.update(deviation_ahead(machines(url)) or {})
                return ahead or all(shown(url, s, "Faulted", TRANSFER_TIMEOUT) for s in sources)
            await until(warned_or_stopped, f"{label} Faulted with fault 104", seconds)
            if ahead:
                step += 1
                name, deviation = ahead["machine"]["name"], ahead["deviation"]
                print(f"Step {step}: {name} is still Running, but its {deviation['signal']} left its healthy "
                      f"baseline for this line speed. {deviation['label']}. A deviation is an inference from the "
                      "healthy bands, not a reported state.", flush=True)
            announced = await warning_before(label, sources, seconds)
            await until(lambda: all(shown(url, s, "Faulted", TRANSFER_TIMEOUT) for s in sources),
                        f"{label} Faulted with fault 104", seconds)
            around = [spec["source"] for other, spec in STATIONS.items() if other not in (*stations, "air-line")]
            around.append(PALLETIZER["source"])
            await until(lambda: all(shown(url, m, "Stopped") for m in around), f"the stations around {label} Stopped")
            step += 1
            print(f"Step {step}: {label} reported fault 104 (transfer timeout, stroke over 1000 ms). It is Faulted; "
                  "the stations around it report Stopped.", flush=True)
            seconds = 20
        elif not announced:  # a later stop: its early warning, when the board shows one before it (physics-demo)
            announced = await warning_before(label, sources, seconds)
            # The warning can show long before the stop (at slow playback, minutes): wait for the stop's own
            # scheduled time, with the same margin, not a fixed 20 s from the warning.
            seconds = wait(index) + 20
        await until(lambda: all(len(fault_episodes(url).get(s, [])) >= expected[s] for s in sources),
                    f"the fault 104 incident episode for {label}", seconds)
        step += 1
        if first_episode:
            first_episode = False
            print(f"Step {step}: fault 104 opened an incident episode in the workspace: {url}/?view=incidents",
                  flush=True)
        else:
            print(f"Step {step}: {label} reported fault 104 (transfer timeout). Its own incident episode opened "
                  f"({opened} of {total}).", flush=True)
        if likely_causes:
            for source in sources:
                incident = fault_episodes(url)[source][expected[source] - 1]
                lines = []
                await until(lambda: lines.append(likely_causes_line(url, incident)) or lines[-1],
                            f"likely causes for {label}", 20)
                print(lines[-1], flush=True)
        if case_memory:
            for source in sources:
                incident = fault_episodes(url)[source][expected[source] - 1]
                lines = []
                await until(lambda: lines.append(case_memory_line(url, incident)) or lines[-1],
                            f"case memory for {label}", 20)
                print(lines[-1], flush=True)
        for source in sources:
            incident = fault_episodes(url)[source][expected[source] - 1]
            lines = []
            await until(lambda: lines.append(explanation_line(url, incident)) or lines[-1],
                        f"the incident explanation for {label}", 30)
            print(lines[-1], flush=True)


def stops(samples):
    """What the narration waits for, in playback order: ("stop", index, stations) when stations start reporting
    fault 104, and ("reset", index, stations) when their fault code returns to 0 after a fault reset."""
    events, active = [], set()
    for sample in samples:
        now = {name for name, report in sample["stations"].items() if report["FaultCode"] == TRANSFER_TIMEOUT}
        if active - now:
            events.append(("reset", sample["index"], sorted(active - now)))
        if now - active:
            events.append(("stop", sample["index"], sorted(now - active)))
        active = now
    return events


def health_model(simulator=None):
    """The local TSPulse health model, or None (the demo then runs with the healthy bands only)."""
    try:
        health = tspulse.load(simulator=simulator)
    except tspulse.Unavailable as error:
        print(f"TSPulse health score off: {error}", flush=True)
        return None
    print(f"TSPulse health score on: {health.model['title']}, loaded from local files.", flush=True)
    return health


def case_memory_model(health, simulator=None):
    """Case memory calibrated on generated incidents of the selected simulator: on the TSPulse fingerprint when
    TSPulse loaded, else on the evidence-features fallback. Says which backend runs, its setting and what was
    measured. The legacy cell's incidents are generated at start (seconds); the physics cell's are played once by
    `calibrate-case-memory` and read from its cache (without one, case memory is off and the log says so)."""
    from .case_memory import FeatureBackend, backend, cached, measured_text, remember
    simulator = simulator or "legacy"
    if simulator == "legacy":
        memory = remember(backend(health))
    else:
        from .model_files import case_memory_dir
        chosen = backend(health) if health is not None else FeatureBackend(simulator=simulator)
        memory = cached(chosen, simulator, case_memory_dir())
        if memory is None:
            print(f"Case memory off: not calibrated on the {simulator} cell's generated incidents yet (for this "
                  f"backend and code); run once: python -m embodiq calibrate-case-memory (CPU, minutes; kept in "
                  f"{case_memory_dir()})", flush=True)
            return None
    card = memory.card
    if card.get("failed"):
        print(f"Case memory: {card['failed']['text']} → evidence-feature fallback. TSPulse held-out (measured, "
              f"threshold {card['failed']['threshold']:g}): {measured_text(card['failed']['measured'])}",
              flush=True)
    if card.get("below_level"):
        print(f"Case memory on: {card['backend']['title']}. {card['below_level']['text']} Distance threshold "
              f"{card['threshold']:g} (setting). {measured_text(card['measured'])}", flush=True)
    else:
        print(f"Case memory on: {card['backend']['title']}. Distance threshold {card['threshold']:g} (calibrated "
              f"setting: at most {card['level']:.0%} wrong case matches). {measured_text(card['measured'])}",
              flush=True)
    return memory


def forecaster():
    """The local Chronos forecaster, or None (the early warning then runs on the straight-line trend only)."""
    from .early_warning import ChronosForecaster, Unavailable, model_dir
    try:
        chronos = ChronosForecaster(model_dir())
    except Unavailable as error:
        print(f"Chronos early warning off, straight-line trend only: {error}", flush=True)
        return None
    print(f"Chronos early warning on: {chronos.title}, loaded from local files, beside the straight-line trend.",
          flush=True)
    return chronos


# The spec's decision gate: a learned model is kept only where it beats its simple baseline on real data; else the
# simple rule ships. In the benchmark report (`evaluate-seeds --report`, #73 and the owner-decisions rerun) TSPulse
# was not kept on any track and Chronos only on MetroPT-3 with thin evidence (2 of 4 stops), so the simple rules
# lead and the learned models are shown beside them, labelled.
LEADS = ("the simple rules lead (healthy bands for deviations, the straight-line trend for early warnings); TSPulse "
         "and Chronos are shown beside them as comparisons, because the benchmark report did not keep them over "
         "their simple baselines (Chronos only with thin evidence on one real dataset)")


def warning_options(simulator, budget=None):
    """The early warning the dashboard runs: the signal-only gate (owner Q7), its levels tuned to the false-warning
    budget on the simulator's held-out healthy seeds (cached), said with what they are."""
    from .early_warning import BUDGET_PER_HOUR, levels_text, tuned_levels
    chronos = forecaster()
    levels = tuned_levels(simulator, chronos, budget=budget or BUDGET_PER_HOUR,
                          log=lambda message: print(message, flush=True))
    print(f"Early warning: {levels_text(levels)}.", flush=True)
    print(f"Which method leads: {LEADS}", flush=True)
    return {"forecaster": chronos, "levels": {m: levels[m] for m in ("trend", "chronos") if m in levels}}


def _seconds(start, end):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def written_line(url, incident, timings=None):
    """Who wrote an incident episode's explanation, once its explanation run finished, one line per language (the
    site's default first; #59: the run words only that one, the others on request); else None. The site language's
    line says how long the run took from its claim (queued, then worded); `timings` collects those seconds."""
    detail = request(url, f"/api/incidents/{incident['id']}")
    runs = detail["investigation"]["runs"]
    if any(run["status"] in ("queued", "running") for run in runs):
        return None
    if not detail.get("explanation"):
        return None
    attempt = next((a for a in request(url, "/api/agents")["watch"]["attempts"]
                    if a["incident_id"] == incident["id"]), None)
    # Its attempt is spent; the run claims its queue place once the evidence pack exists (for a warning episode that
    # became this incident episode, ADR 0008: once the stop's pack exists; its earlier run worded the warning's).
    if (not runs or detail.get("before_stop")) and attempt and not attempt["run_id"] and not attempt["error"]:
        return None
    listing = request(url, "/api/incidents")["languages"]
    lines = []
    for choice in listing["choices"]:
        explained = request(url, f"/api/incidents/{incident['id']}?lang={choice['id']}")["explanation"]
        label = f"  Incident explanation ({incident['asset_name']}, {choice['name']})"
        # Each path by the exact name the workspace shows (owner decision J8).
        named = explained["path"]["label"]
        if explained["writer"] == "model":
            line = (f"{label}: {named}, written by the local model {explained['model']['title']}; it passed the "
                    "check against the evidence pack.")
        elif explained["fallback"]:
            line = f"{label}: {named}."
        elif choice["id"] != listing["site"]:
            line = f"{label}: {named}; the local model words this language on request."
        else:
            # No run at all: say why, from the automatic attempt (ADR 0003: a refused start spends it).
            why = f" Its automatic attempt was spent: {attempt['error']}." if attempt and attempt["error"] else ""
            line = f"{label}: {named}; the local model was not asked.{why}"
        run = runs[0] if runs else None
        if choice["id"] == listing["site"] and run and run.get("started_at") and run.get("finished_at"):
            total, queued = _seconds(run["created_at"], run["finished_at"]), _seconds(run["created_at"],
                                                                                      run["started_at"])
            line += f" Run {run['status']} {total:.0f} s after its claim ({queued:.0f} s waiting for a model slot)."
            if timings is not None:
                timings.append({"total": total, "queued": queued, "status": run["status"]})
        lines.append(line)
    return "\n".join(lines)


async def report_writers(url, until):
    """Wait for every fault episode's explanation run, then say which path wrote each explanation and how long the
    runs took against the run deadline."""
    faults = [i for i in reversed(request(url, "/api/incidents")["incidents"]) if i["kind"] == "fault"]
    timings = []
    for incident in faults:
        lines = []
        await until(lambda: lines.append(written_line(url, incident)) or lines[-1],
                    f"the local model's explanation for {incident['asset_name']}", 400)
        print(written_line(url, incident, timings), flush=True)
    deadline = request(url, "/api/agents")["limits"]["deadline_seconds"]
    if timings:
        print(f"Explanation runs: {sum(t['status'] == 'completed' for t in timings)} of {len(faults)} completed "
              f"within the {deadline:g} s run deadline; longest {max(t['total'] for t in timings):.0f} s from claim, "
              f"longest wait for a model slot {max(t['queued'] for t in timings):.0f} s.", flush=True)


def calibrate_case_memory(incidents, out=None, say=print):
    """`calibrate-case-memory`: play the physics cell's generated incidents (known causes A-E) once, calibrate case
    memory on them with the backend the demo would use (TSPulse when set up, else evidence features) and keep them
    in `out` (default data/models/case-memory), so the physics demo starts with case memory on."""
    import time as clock
    from .case_memory import FeatureBackend, backend, measured_text, remember
    from .model_files import case_memory_dir
    health = health_model("physics")
    chosen = backend(health) if health is not None else FeatureBackend(simulator="physics")
    began = clock.monotonic()
    memory = remember(chosen, incidents, simulator="physics", cache_dir=out or case_memory_dir())
    card = memory.card
    generated = card.get("generated") or {}
    say(f"Case memory calibrated on {card['incidents']} generated physics incidents ({generated.get('played')} runs "
        f"played, {generated.get('cpu_seconds')} s CPU, {clock.monotonic() - began:.0f} s wall): backend "
        f"{card['backend']['title']}, threshold {card['threshold']:g}. {measured_text(card['measured'])}"
        + (f" {card['fallback_reason']} → evidence-feature fallback." if card.get("fallback_reason") else "")
        + (f" {card['below_level']['text']}" if card.get("below_level") else ""))
    say(f"Kept in {out or case_memory_dir()}")
    return memory


async def packaging_demo(duration, exit_event, scenario_name=None, seed=None, run_seconds=60,
                         likely_causes=None, warning_budget=None, live_explanation=False, language=None,
                         simulator=DEFAULT_SIMULATOR):
    """`likely_causes`: {"model": trained model directory, "confidence_level": 0.9}. Without a trained model the
    demo runs without likely causes and says how to train one. `warning_budget`: the false warnings per healthy hour
    the early warning's signal-only gate is tuned to (default `early_warning.BUDGET_PER_HOUR`, 1 per 40 h). `live_explanation`: the local model (EMBODIQ_MODEL_URL, EMBODIQ_MODEL) words each fault episode's
    evidence pack through the automatic investigation flow, one attempt per episode; else the template writes.
    `simulator`: which simulated cell plays (`embodiq.simulators`); the same servers, collectors, dashboard and
    evaluators run either way, with that cell's signals, healthy bands, TSPulse limits, likely-causes model and case
    memory (each learnt from that cell's own generated incidents). `scenario_name` defaults to the cell's own
    default scenario. A physics run's recorded faults (② out of spec, ③ stop) go to the truth store only."""
    cell = select_simulator(simulator)
    scenario = load_scenario(scenario_name or simulators.default_scenario(simulator))  # fail before anything starts
    if live_explanation:
        from .demo import local_model_ready
        local_model_ready()  # fails before anything starts when the runtime or model is missing; loads it
    named = None
    if likely_causes:
        from .likely_causes import LikelyCauses, ModelMissing
        try:  # loaded once here; the server takes the model object (the likely-causes model interface)
            named = LikelyCauses(likely_causes["model"], likely_causes.get("confidence_level", 0.9),
                                 simulator=simulator)
        except ModelMissing as error:
            print(f"Likely causes off: {error}", flush=True)
    from .model_files import warning_causes_dir
    from .warning_causes import load as load_warning_causes
    warned = {"model": warning_causes_dir(simulator), "simulator": simulator,
              "confidence_level": (likely_causes or {}).get("confidence_level", 0.9)}
    loaded, shown = load_warning_causes(warned)
    print(f"Warning-time likely causes: {shown['text']}", flush=True)
    warned = loaded or warned  # not loaded: the dashboard says why, as printed here
    find_mosquitto()
    seed = scenario["seed"] if seed is None else seed
    timing = cell.plan(scenario, run_seconds)
    # The whole run is fixed here, before anything starts: nothing can inject a fault while it plays.
    samples = list(cell.play(scenario, seed, run_seconds))
    events = stops(samples)
    # A physics run's recorded faults (ages, drawn lives, signatures: the truth store only) take a no-fault twin
    # play per fault (P36), so they are worked out while the servers start; playback waits for them.
    recorded = {}
    preparing = Thread(target=lambda: recorded.update(
        faults=simulators.recorded_faults(simulator, scenario, seed, run_seconds)), daemon=True,
        name="embodiq-packaging-demo-recorded-faults")
    preparing.start()
    directory = Path(tempfile.mkdtemp(prefix="embodiq-packaging-demo-"))
    evidence, workflow = directory / "evidence.sqlite", directory / "workflow.sqlite"
    broker_port = free_port()
    broker = f"127.0.0.1:{broker_port}"
    endpoints = {station: f"opc.tcp://127.0.0.1:{free_port()}/embodiq/{station}/" for station in STATIONS}
    catalog = directory / "procedures.json"  # the fictional demo SOPs, bound to this run's endpoints
    catalog.write_text(json.dumps(procedure_catalog(endpoints), ensure_ascii=False, indent=1))
    with ExitStack() as sync_stack:
        broker_log = sync_stack.enter_context((directory / "mosquitto.log").open("w"))
        recorder_log = sync_stack.enter_context((directory / "recorder.log").open("w"))
        broker_process = sync_stack.enter_context(mosquitto(broker_port, stdout=broker_log, stderr=broker_log))
        truth = sync_stack.enter_context(TruthStore(directory / "truth.sqlite"))
        async with AsyncExitStack() as stack:
            nodes = {station: await stack.enter_async_context(
                cell.station_server(endpoint, station, samples[0]["stations"][station]))
                for station, endpoint in endpoints.items()}
            await _until(lambda: accepting(broker_port), exit_event, "Mosquitto did not start; see mosquitto.log",
                         checks=[lambda: broker_process.poll() is None or "Mosquitto exited; see mosquitto.log"])
            health = health_model(simulator)
            memory = case_memory_model(health, simulator)
            server = make_server(evidence, 0, workflow_path=workflow, workspace_config=workspace(endpoints),
                                 investigation_config=None if live_explanation else {}, live_areas=areas(),
                                 truth_path=directory / "truth.sqlite", baseline=healthy_bands(simulator),
                                 inference_path=directory / "inferences.sqlite", likely_causes=named,
                                 procedure_catalog=catalog, health=health,
                                 early_warning=warning_options(simulator, warning_budget),
                                 explanations=True, case_memory=memory, language=language,
                                 warning_causes=warned)
            thread = Thread(target=server.serve_forever, daemon=True, name="embodiq-packaging-demo-http")
            thread.start()
            url = f"http://127.0.0.1:{server.server_port}"
            stop = asyncio.Event()
            collectors = [asyncio.create_task(collect(
                evidence, endpoint, STATIONS[station]["source"], stop=stop,
                namespace=NAMESPACE.format(station=station), signals=cell.STATIONS[station]["signals"]))
                for station, endpoint in endpoints.items()]
            recorder = Recorder(evidence, broker, recorder_log, source=PALLETIZER["source"])
            palletizer = Palletizer(broker)
            run, playback = None, None

            async def play_back(run, start):
                """Write each sample on an absolute schedule (no drift); the faulted station reports first."""
                began = asyncio.get_running_loop().time()
                for sample in samples:
                    delay = began + sample["index"] * PERIOD - asyncio.get_running_loop().time()
                    if delay > 0:
                        await asyncio.sleep(delay)
                    truth.write_sample(run, sample, recorded["faults"])
                    source_time = start + timedelta(hours=sample["machine_hours"])
                    now = datetime.now(timezone.utc)
                    for station in sorted(STATIONS, key=lambda name: not sample["stations"][name]["FaultCode"]):
                        await cell.write_sample(nodes[station], sample["stations"][station], source_time, now)
                    palletizer.mode = sample["palletizer"]

            def health():
                if any(task.done() for task in collectors):
                    return "A station collector stopped unexpectedly"
                if broker_process.poll() is not None:
                    return "Mosquitto exited unexpectedly; see mosquitto.log"
                if palletizer.error:
                    return f"The simulated palletizer stopped: {palletizer.error}"
                if palletizer.ident is not None and not palletizer.is_alive():
                    return "The simulated palletizer stopped unexpectedly"
                if recorder.process is not None and not recorder.running():
                    return "The MQTT recorder stopped unexpectedly; see recorder.log"
                if playback is not None and playback.done() and not playback.cancelled() and playback.exception():
                    return f"Playback stopped: {playback.exception()}"
                return True

            async def until(check, what, seconds=20):
                await _until(check, exit_event, what, checks=[health], timeout=seconds)

            try:
                await recorder.start()
                palletizer.start()
                print(f"\nSimulated packaging cell ({simulators.LABEL}; experimental input, not machine "
                      f"evidence), simulator {simulator}\n"
                      f"Live board: {url}/live\nOwned demo data/config: {directory}\n"
                      f"{timing['machine_hours']:g} h of machine time in about {timing['run_seconds']:g} s",
                      flush=True)
                ids = [spec["source"] for spec in STATIONS.values()] + [PALLETIZER["source"]]
                await until(lambda: all(machines(url).get(m, {}).get("reported_state") == "Running" for m in ids),
                            "every station Running on the live board", 30)
                # Real token-checked action attaches the incident baseline before playback begins.
                # With the local model on, automatic mode spends one attempt per incident episode (ADR 0003).
                await asyncio.to_thread(request, url, "/api/watch", {"enabled": True, "automatic": live_explanation,
                                                                    "limit": 20 if live_explanation else 1})
                await asyncio.to_thread(preparing.join)
                start = datetime.now(timezone.utc)
                played = simulators.run_scenario(simulator, scenario)
                run = truth.start_run(played, seed, run_seconds, machine_start=start)
                playback = asyncio.create_task(play_back(run, start))
                print("Step 1: the infeed, pusher, sealer, palletizer and air line appear Running on the live board, "
                      "in area Packaging, line Cell 1.", flush=True)
                began = time.monotonic()
                await narrate(url, events, until, lambda index: max(0, began + index * PERIOD - time.monotonic()),
                              likely_causes=named is not None, case_memory=memory is not None)
                await until(lambda: playback.done(), "the end of playback", timing["run_seconds"] + 20)
                truth.end_run(run)
                if live_explanation:
                    await report_writers(url, until)
                print(f"Run ended: {timing['machine_hours']:g} h of machine time played. The "
                      f"{'injected' if simulators.TRUTH[simulator] == 'injected' else 'recorded'} faults are "
                      f"now shown against what Embodiq showed.\nFault scenario: {scenario['name']} (seed {seed})\n"
                      f"Scorecard: {url}/scorecard", flush=True)
                print("Ctrl-C stops this demo; its evidence remains available.", flush=True)
                held = time.monotonic()
                while duration is None or time.monotonic() - held < duration:
                    await _until(lambda: False, exit_event, None, checks=[health], timeout=0.5)
            except DemoStopped:
                pass
            finally:
                if playback is not None:
                    playback.cancel()
                    await asyncio.gather(playback, return_exceptions=True)
                if run is not None:
                    truth.end_run(run)  # a stopped run has ended too
                palletizer.stopping.set()
                if palletizer.ident is not None:
                    await asyncio.to_thread(palletizer.join, 8)
                await recorder.stop()
                stop.set()
                try:
                    await asyncio.wait_for(asyncio.gather(*collectors), 8)
                finally:
                    await asyncio.to_thread(server.shutdown)
                    server.server_close()
                    thread.join(timeout=3)
                    print(f"Demo stopped. Retained data: {directory}", flush=True)
