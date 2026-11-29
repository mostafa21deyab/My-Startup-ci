"""`embodiq rehearse`: the full-story offline rehearsal (#60), as the presenter would run it.

1. Readiness: every one-time setup piece is checked first (Python lzma, Mosquitto, the local language model in its
   loopback runtime, TSPulse and Chronos weights, the trained likely-causes model). A missing piece stops the
   rehearsal before anything starts, with the command that sets it up and its size. Nothing fails silently.
2. Network block: the rehearsal re-runs itself under macOS `sandbox-exec` (outbound network denied except
   localhost; `embodiq.offline`), so the demo and every child it starts run with the OS refusing external hosts.
   Inside, it first proves the block: an external host by address and by name must be refused by policy, and the
   loopback model runtime must answer. Without a usable `sandbox-exec` it falls back to the weaker in-process guard
   and says so.
3. The story: `embodiq demo --packaging --live-investigation` plays the full-story scenario with the real local
   models. The driver reads the demo's narration as it is printed and checks, at once, that the dashboard's public
   API already shows each step's evidence. It polls the API to record where and when each layer first appears. It
   acts as the presenter and a viewer would: records the confirmed cause of the third stop (so case memory has a
   case), asks follow-up questions, and asks for the other explanation language once the site's runs are done.
   While the run is live it snapshots every page and API route and checks none shows the injected-fault truth
   (`embodiq.leak_check`, the end-to-end tests' checks).
4. Output, in the rehearsal directory: `checklist.md` (pass/fail, every line), `checklist.json` (the raw record)
   and `rehearsal.log` (the demo's output, timestamped, with the driver's own actions).

The driver only reads what a viewer can reach. It never opens the truth store.
"""
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import sys
from threading import Thread
import time
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import offline
from .language import LANGUAGES, NAMES

from .simulators import DEFAULT as DEFAULT_SIMULATOR

LAYERS = ("deviations", "likely_causes", "unfamiliar_pattern", "explanation_site", "explanation_on_request",
          "follow_ups", "early_warning", "case_match", "scorecard")
LAYER_TITLES = {"deviations": "Deviations", "likely_causes": "Likely causes", "unfamiliar_pattern": "Unfamiliar pattern",
                "explanation_site": "Explanation, site language", "explanation_on_request": "Explanation, on request",
                "follow_ups": "Follow-up answer", "early_warning": "Early warning", "case_match": "Case match",
                "scorecard": "Scorecard"}
# The story each simulated cell's demo plays, as the presenter runs it (docs/REHEARSAL.md):
# - physics (the default, review S3): physics-demo at its seed 47 stops 4 times (sealer E1 valve sticking at 4.6 h,
#   pusher C1 guide friction at 26.2 h, sealer U1 flow control at 30.0 h, pusher B1 end sensor at 39.6 h).
# - legacy: the full story (#60), 6 stops.
# `confirmed`: the presenter's script. Maintenance records a stop's confirmed cause before that station stops again,
# so case memory has a confirmed case to compare with (a human record of the real repair, as in the story; never
# read from the truth). Whether a later episode then matches it is the model's answer, not the script's.
# `unfamiliar`: "flagged" when the story expects the unfamiliar check to flag an episode (the legacy cell); "ran"
# when it only has to run on every episode (the physics cell: it is known weak there, P77).
# `case_match`: "matched" when the story expects a case match; "compared" when case memory only has to compare.
_VALVE = {"known_cause": "sealer:E", "fix": "Cleaned and lubricated the valve", "minutes": 25,
          "actor": "Demo maintenance"}
STORIES = {
    "physics": {"simulator": "physics", "scenario": "physics-demo", "episodes": 4,
                "confirmed": {"episode": 1, **_VALVE}, "unfamiliar": "ran", "case_match": "compared"},
    "legacy": {"simulator": "legacy", "scenario": "full-story", "episodes": 6,
               "confirmed": {"episode": 3, **_VALVE}, "unfamiliar": "flagged", "case_match": "matched"},
}


def story(simulator=DEFAULT_SIMULATOR):
    """The story the rehearsal plays on `simulator`'s cell."""
    return STORIES[simulator]


def demo_command(chosen, run_seconds, language, likely_causes_dir, seed=None):
    """The demo the rehearsal runs, as the presenter would: the story's cell and scenario, the local models on."""
    command = [sys.executable, "-m", "embodiq", "demo", "--packaging", "--simulator", chosen["simulator"],
               "--fault-scenario", chosen["scenario"], "--live-investigation", "--language", language,
               "--run-seconds", f"{run_seconds:g}", "--duration", "3600", "--likely-causes-model",
               str(likely_causes_dir)]
    return command + (["--seed", str(seed)] if seed is not None else [])


def episode_opened(line):
    """{"number", "of"} when a narrated line says an incident episode opened (`packaging_demo.narrate`'s wording;
    the first line names no total), else None."""
    if re.match(r"Step \d+: fault 104 opened an incident episode in the workspace", line):
        return {"number": 1, "of": None}
    if m := re.search(r"Its own incident episode opened \((\d+) of (\d+)\)", line):
        return {"number": int(m[1]), "of": int(m[2])}
    return None


# ---- 1. Readiness -------------------------------------------------------------------------------------------------

def _size(size):
    return f"{size / 1e9:.1f} GB" if size >= 1e8 else f"{size / 1e6:.0f} MB"


def readiness(likely_causes_dir, tspulse_dir=None, chronos_dir=None, environ=os.environ, simulator=DEFAULT_SIMULATOR):
    """Every one-time setup piece the rehearsal needs on `simulator`'s cell: [{name, ok, detail, fix}]. `fix` is the
    command (with the download size) that sets a missing piece up."""
    import importlib.util
    from . import early_warning, tspulse
    from .local_model import LocalModel, profile, settings
    checks = []

    def check(name, ok, detail, fix=None):
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "fix": None if ok else fix})

    try:
        import lzma  # noqa: F401
        check("Python lzma module", True, f"Python {sys.version.split()[0]} has lzma")
    except ImportError:
        check("Python lzma module", False, f"Python {sys.version.split()[0]} was built without lzma (often a pyenv "
              "build without xz); TSPulse setup and loading need it",
              "use uv's own Python: uv python install 3.10, then uv venv --python 3.10 and "
              "uv sync --group dev --group tspulse --group chronos")
    from .broker import MosquittoMissing, find_mosquitto
    try:
        check("Mosquitto broker", True, find_mosquitto())
    except MosquittoMissing as error:
        check("Mosquitto broker", False, str(error), "brew install mosquitto (one time, about 2 MB)")
    config = settings(environ)
    model = profile(config["model"])
    state = LocalModel(config["base_url"], model).status()
    fix = (f"uv run python -m embodiq setup-model --model {model.id} (one-time download {_size(model.size)}; "
           f"importing it into Ollama keeps a second copy of about the same size)")
    if state["runtime"] != "ready":
        check("Local language model", False, f"no local runtime at {config['base_url']}: "
              f"{(state.get('error') or '').split(';')[0]}", fix + "; then start Ollama (ollama serve)")
    else:
        check("Local language model", state["model"] == "ready",
              f"{config['base_url']} serves {model.served_name}" if state["model"] == "ready" else
              f"{config['base_url']} does not serve {model.served_name}", fix)
    for name, module, package, group in (("TSPulse weights", tspulse, "tsfm_public", "tspulse"),
                                         ("Chronos weights", early_warning, "chronos", "chronos")):
        directory = module.model_dir(tspulse_dir if module is tspulse else chronos_dir)
        missing = [f for f, (size, _) in module.FILES.items()
                   if not (directory / f).is_file() or (directory / f).stat().st_size != size]
        size = _size(sum(size for size, _ in module.FILES.values()))
        command = module.SETUP
        if missing:
            check(name, False, f"missing in {directory}: {', '.join(missing)}",
                  f"{command} --models-dir {directory} (one-time download {size}; the {group} Python group adds "
                  "torch, about 1 GB on disk)")
        elif importlib.util.find_spec(package) is None:
            check(name, False, f"weights in {directory}, but the {group} Python packages are not installed",
                  "uv sync --group dev --group tspulse --group chronos (torch, about 1 GB on disk)")
        else:
            check(name, True, f"{directory} ({size})")
    from .likely_causes import LikelyCauses, ModelMissing
    cost = "about a minute of CPU, 2 MB" if simulator == "legacy" else "about 35 min of CPU (measured 32.6 min)"
    try:
        LikelyCauses(likely_causes_dir, simulator=simulator)
        check(f"Likely-causes model ({simulator} cell)", True, str(likely_causes_dir))
    except (ModelMissing, OSError, ValueError) as error:
        check(f"Likely-causes model ({simulator} cell)", False, str(error).split(";")[0],
              f"uv run python -m embodiq train-likely-causes --simulator {simulator} --out {likely_causes_dir} "
              f"(no download; {cost})")
    if simulator != "legacy":
        # The physics demo's case memory reads the incidents `calibrate-case-memory` played once. A cache made for
        # other code or bands is ignored at start ("Case memory off" in the demo log), so this checks it is there;
        # the rehearsal's "Real local models ran" line checks it loaded.
        # Its private path helper, not a new public one: case_memory.py is part of the cache key (CACHED_CODE).
        from .case_memory import _cache_path
        from .model_files import case_memory_dir
        path = _cache_path(case_memory_dir(), simulator)
        check(f"Case memory ({simulator} cell, calibrated)", path.is_file(),
              f"{path} ({_size(path.stat().st_size)})" if path.is_file() else f"no calibration in {path}",
              "uv run --group tspulse python -m embodiq calibrate-case-memory (no download; about 13 min of CPU, "
              "measured 12.6 min)")
    return checks


# ---- 2. Narration against the evidence on screen ------------------------------------------------------------------

def _faults(get):
    return [i for i in reversed(get("/api/incidents")["incidents"]) if i["kind"] == "fault"]


def _details(get, faults, language=None):
    suffix = f"?lang={language}" if language else ""
    return [get(f"/api/incidents/{i['id']}{suffix}") for i in faults]


def _status(get, route):
    try:
        get(route)
        return 200
    except HTTPError as error:
        return error.code


class Narration:
    """Checks each narrated story line against what the dashboard API shows at that moment. Lines are matched by
    their wording in `embodiq.packaging_demo.narrate`; repeated lines count (the n-th "Case memory" line on a station
    needs n episodes on that station with case memory shown)."""

    def __init__(self):
        self.counts = {}

    def _nth(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.counts[key]

    def check(self, line, get):
        """None for a line that is not a story step; else {"line", "claim", "shown", "evidence"}."""
        try:
            found = self._check(line, get)
        except (HTTPError, URLError, OSError, KeyError, ValueError) as error:
            found = (line[:60], False, f"API read failed: {error}")
        if found is None:
            return None
        claim, shown, evidence = found
        return {"line": line, "claim": claim, "shown": bool(shown), "evidence": evidence}

    def _check(self, line, get):
        if re.match(r"Step \d+: the infeed, pusher, sealer, palletizer and air line appear Running", line):
            states = {m["name"]: m["reported_state"] for m in get("/api/live?lang=en")["machines"]}
            return "every station Running", all(s == "Running" for s in states.values()), f"/api/live {states}"
        if m := re.match(r"Step \d+: (.+) is still Running, but its (\w+) left its healthy baseline", line):
            machine = {x["name"]: x for x in get("/api/live?lang=en")["machines"]}.get(m[1], {})
            shown = [d["label"] for d in machine.get("deviations", ())
                     if d["signal"] == m[2] and d["model"]["id"] == "healthy-bands"]
            return f"deviation on {m[1]} {m[2]}", shown, f"/api/live tile {m[1]}: {shown or 'no such deviation'}"
        if m := re.match(r"Step \d+: (.+) is still Running, and the early warning forecasts timeouts", line):
            machine = {x["name"]: x for x in get("/api/live?lang=en")["machines"]}.get(m[1], {})
            warning = (machine.get("early_warning") or {}).get("label")
            return f"early warning on {m[1]}", warning, f"/api/live tile {m[1]}: {warning or 'no early warning'}"
        if m := re.match(r"Step \d+: (.+) reported fault 104 \(transfer timeout, stroke over 1000 ms\)", line):
            board = {x["name"]: x for x in get("/api/live?lang=en")["machines"]}
            names = m[1].split(" and ")
            shown = all(any(s["state"] == "Faulted" and s["fault_code"] == 104 for s in board[n]["strip"])
                        for n in names)
            return f"{m[1]} Faulted 104", shown, "/api/live strip"
        if re.match(r"Step \d+: fault 104 opened an incident episode", line):
            count = len(_faults(get))
            return "first incident episode", count >= 1, f"/api/incidents: {count} fault episode(s)"
        if m := re.search(r"Its own incident episode opened \((\d+) of (\d+)\)", line):
            count = len(_faults(get))
            return f"incident episode {m[1]}", count >= int(m[1]), f"/api/incidents: {count} fault episode(s)"
        if m := re.match(r"Step \d+: maintenance reset (.+?)\. Fault 104 cleared", line):
            faults, shown = _faults(get), True
            for name in m[1].split(" and "):
                n = self._nth(("reset", name))
                recovered = sum(i["asset_name"] == name and i.get("recovery") == "reported" for i in faults)
                shown = shown and recovered >= n
            return f"observed recovery for {m[1]}", shown, "/api/incidents recovery"
        if m := re.match(r"  (.+?) · (Likely causes|Unfamiliar pattern)", line):
            faults = [i for i in _faults(get) if i["asset_name"] == m[1]]
            named = [d.get("likely_causes") for d in _details(get, faults)]
            n = self._nth(("likely", m[1]))
            if m[2] == "Unfamiliar pattern":
                count = sum(bool(x and (x.get("unfamiliar") or {}).get("flag")) for x in named)
                return f"unfamiliar pattern on {m[1]}", count >= 1, f"/api/incidents/<id>: {count} flagged"
            count = sum(bool(x) for x in named)
            return f"likely causes on {m[1]} ({n})", count >= n, f"/api/incidents/<id>: {count} named"
        if m := re.match(r"  (.+?) · Case memory: ", line):
            faults = [i for i in _faults(get) if i["asset_name"] == m[1]]
            views = [d.get("case_memory") for d in _details(get, faults)]
            n = self._nth(("case", m[1]))
            count = sum(bool(v) for v in views)
            shown = count >= n and ("matches case #" not in line or any(v and v["cases"] for v in views))
            return f"case memory on {m[1]} ({n})", shown, f"/api/incidents/<id>: {count} compared"
        if line.startswith("  Incident explanation (template): where to fix"):
            n = self._nth("pack")
            count = sum(bool(d.get("evidence_pack")) for d in _details(get, _faults(get)))
            return f"evidence pack {n}", count >= n, f"/api/incidents/<id>: {count} packs"
        # The narrated path names (owner decision J8): "Model text", "Template (model ...: <reason>)", "Template"
        # in English; "Modelltext", "Vorlage (Modell...: <reason>)", "Vorlage" in German.
        if m := re.match(r"  Incident explanation \((.+), (\w+)\): (Model text|Modelltext|Template \(|Vorlage \(|"
                         r"Template|Vorlage)", line):
            code = next((c for c, name in NAMES.items() if name == m[2]), None)
            path = {"Model text": "model text", "Modelltext": "model text", "Template (": "template, model text not shown",
                    "Vorlage (": "template, model text not shown"}.get(m[3], "template")
            n = self._nth(("written", m[1], m[2], path))
            faults = [i for i in _faults(get) if i["asset_name"] == m[1]]
            shown = [d["explanation"] for d in _details(get, faults, code)]
            kind = {"model text": lambda e: e["writer"] == "model",
                    "template, model text not shown": lambda e: e["writer"] == "template" and e.get("fallback"),
                    "template": lambda e: e["writer"] == "template"}[path]
            count = sum(bool(e and kind(e)) for e in shown)
            return f"{m[1]} explanation {m[2]}: {path}", count >= n, f"/api/incidents/<id>?lang={code}: {count}"
        if line.startswith("Run ended") or line.startswith("Scorecard: "):
            status = _status(get, "/api/scorecard")
            return "scorecard reachable", status == 200, f"/api/scorecard {status}"
        return None


# ---- 3. Where and when each layer appears -------------------------------------------------------------------------

class Tracker:
    """Records the first time and place each layer shows on the dashboard, and each fault episode's layers."""

    def __init__(self, site):
        self.site = site
        self.layers = {name: None for name in LAYERS}
        self.deviation_models = {}
        self.warnings = {}
        self.episodes = {}

    def first(self, name, now, where, what):
        if self.layers[name] is None:
            self.layers[name] = {"t": now, "where": where, "what": what}

    def observe(self, get, now):
        for machine in get("/api/live?lang=en")["machines"]:
            for d in machine.get("deviations", ()):
                model = d["model"]["id"]
                if model not in self.deviation_models:
                    self.deviation_models[model] = {"t": now, "where": f"/live tile {machine['name']}",
                                                    "what": d["label"]}
                self.first("deviations", now, f"/live tile {machine['name']}", f"{d['label']} ({model})")
            if machine.get("early_warning") and machine["name"] not in self.warnings:
                warning = machine["early_warning"]
                self.warnings[machine["name"]] = {"t": now, "what": warning["label"],
                                                  "methods": warning.get("methods")}
                self.first("early_warning", now, f"/live tile {machine['name']}", warning["label"])
        for number, incident in enumerate(_faults(get), 1):
            episode = self.episodes.setdefault(incident["id"], {
                "number": number, "id": incident["id"], "asset": incident["asset_name"], "opened_t": now,
                "likely_causes": None, "unfamiliar": False, "unfamiliar_checked": False, "case_match": False,
                "case_compared": False, "early_warning": None,
                "explanation": {}, "t": {}})
            if all(key in episode["t"] for key in ("likely_causes", "case_memory", "explanation")) \
                    and episode["early_warning"] is not None:
                continue
            detail = get(f"/api/incidents/{incident['id']}?lang=en")
            where = f"workspace incident episode {number} ({incident['asset_name']})"
            named = detail.get("likely_causes")
            if named and "likely_causes" not in episode["t"]:
                episode["t"]["likely_causes"] = now
                episode["likely_causes"] = [c["name"] for c in named["causes"]]
                episode["unfamiliar"] = bool((named.get("unfamiliar") or {}).get("flag"))
                episode["unfamiliar_checked"] = "flag" in (named.get("unfamiliar") or {})
                if episode["unfamiliar"]:
                    self.first("unfamiliar_pattern", now, where, named["unfamiliar"]["label"])
                else:
                    self.first("likely_causes", now, where, "; ".join(episode["likely_causes"]) or "none listed")
            cases = detail.get("case_memory")
            if cases and "case_memory" not in episode["t"]:
                episode["t"]["case_memory"] = now
                episode["case_compared"] = True
            if cases and cases.get("cases") and not episode["case_match"]:
                episode["case_match"] = True
                case = cases["cases"][0]
                self.first("case_match", now, where, f"case #{case['case']}: {'; '.join(case['causes'])}")
            warned = detail.get("early_warning")
            if warned and episode["early_warning"] is None and warned["state"] in ("warned", "not_possible"):
                episode["early_warning"] = warned["label"]
                if warned["state"] == "warned":
                    self.first("early_warning", now, where, warned["label"])
            runs = detail["investigation"]["runs"]
            explained = detail.get("explanation")
            if explained and runs and not any(r["status"] in ("queued", "running") for r in runs) \
                    and "explanation" not in episode["t"]:
                episode["t"]["explanation"] = now
                if explained["writer"] == "model":
                    self.first("explanation_site", now, where, f"{NAMES[self.site]}, written by the local model")

    def explanation(self, get, episode, language):
        shown = get(f"/api/incidents/{episode['id']}?lang={language}")["explanation"]
        fallback = shown.get("fallback")
        reason = fallback.get("reason") if isinstance(fallback, dict) else fallback
        episode["explanation"][language] = {"writer": shown["writer"], "fallback": reason,
                                            "path": (shown.get("path") or {}).get("label"),
                                            "model": (shown.get("model") or {}).get("title")}
        return episode["explanation"][language]


# ---- 4. The checklist ---------------------------------------------------------------------------------------------

def _writers(episodes, language):
    shown = [e["explanation"].get(language) or {"writer": None, "fallback": None} for e in episodes]
    model = sum(s["writer"] == "model" for s in shown)
    labelled = [s.get("path") or s["fallback"] for s in shown if s["writer"] == "template" and s["fallback"]]
    unlabelled = sum(s["writer"] != "model" and not s["fallback"] for s in shown)
    detail = f"{model} of {len(shown)} model-written; {len(labelled)} shown as the template, named with the reason"
    if labelled:
        detail += " (" + "; ".join(labelled) + ")"
    if unlabelled:
        detail += f"; {unlabelled} unlabelled or missing"
    return not unlabelled and bool(shown), detail


def checklist(record):
    """Every line of the rehearsal's pass/fail checklist: [{item, ok, detail}]."""
    lines = []

    def line(item, ok, detail):
        lines.append({"item": item, "ok": bool(ok), "detail": detail})

    network = record["network"]
    blocked = network["external"] and all(e["blocked"] and not e["reached"] for e in network["external"])
    targets = "; ".join(f"{e['target']}: {'reached' if e['reached'] else e['error']}" for e in network["external"])
    loop = network["loopback"]
    detail = (f"{network['method']}. External: {targets}. Loopback {loop['target']}: "
              f"{'answered' if loop['reached'] else loop['error']}")
    os_level = network["method"] == offline.METHOD_SANDBOX
    if not os_level:
        detail += f". Fallback only, {offline.WEAKER}"
    line("Outbound network blocked at OS level", os_level and blocked and loop["reached"], detail)
    story, process = record["story"], record["process"]
    line(f"Story completed ({record.get('scenario', 'full-story')})", story["completed"] and story["episodes"] == story["expected"]
         and process["returncode"] == 0 and not process["traceback"],
         f"{story['episodes']} of {story['expected']} incident episodes; exit code {process['returncode']}; "
         f"{'Traceback in stderr' if process['traceback'] else 'no Traceback'}")
    paths = record["paths"]
    real = (paths.get("tspulse", "").startswith("TSPulse health score on")
            and paths.get("chronos", "").startswith("Chronos early warning on")
            and paths.get("likely_causes", "").startswith("Likely causes on")
            and paths.get("model", "").startswith("Local model loaded")
            and paths.get("case_memory", "").startswith("Case memory on"))
    line("Real local models ran (Gemma, TSPulse, Chronos, likely causes, case memory)", real,
         " · ".join(f"{key}: {value.split('. ')[0]}" for key, value in paths.items()))
    layers, episodes = record["layers"], record["episodes"]

    def where(name):
        found = layers.get(name)
        return f"first at {found['t']:+.1f} s, {found['where']}: {found['what']}" if found else "never shown"

    line("Deviations", layers.get("deviations"), where("deviations"))
    named = sum(bool(e["likely_causes"] is not None and e["likely_causes"] is not False) for e in episodes)
    line("Likely causes", episodes and named == len(episodes),
         f"named on {named} of {len(episodes)} episodes; {where('likely_causes')}")
    expect = record.get("expectations") or {"unfamiliar": "flagged", "case_match": "matched"}
    unfamiliar = sum(e["unfamiliar"] for e in episodes)
    if expect["unfamiliar"] == "flagged":
        line("Unfamiliar pattern", unfamiliar, f"{unfamiliar} episode(s) flagged; {where('unfamiliar_pattern')}")
    else:
        checked = sum(bool(e.get("unfamiliar_checked")) for e in episodes)
        line("Unfamiliar check ran on every episode", episodes and checked == len(episodes),
             f"ran on {checked} of {len(episodes)}; {unfamiliar} of {len(episodes)} flagged (a flag is not expected "
             "on this cell: the check is known weak here, P77)")
    site = record["language"]
    other = next(code for code in LANGUAGES if code != site)
    ok, detail = _writers(episodes, site)
    line(f"Explanation in the site language ({NAMES[site]})", ok, detail)
    ok, detail = _writers(episodes, other)
    line(f"Explanation in {NAMES[other]}, worded on request", ok, detail)
    asked = record["follow_ups"]
    line("Follow-up questions", asked and all(a.get("answerer") for a in asked),
         "; ".join(f"{a['phase']}: {a['answerer']} ({a['status']})" for a in asked) or "none asked")
    line("Early warning", layers.get("early_warning"), where("early_warning"))
    matched = sum(e["case_match"] for e in episodes)
    if expect["case_match"] == "matched":
        line("Case match", matched, f"{matched} episode(s) matched a confirmed case; {where('case_match')}")
    else:
        compared = sum(bool(e.get("case_compared")) for e in episodes)
        line("Case memory compared every episode", episodes and compared == len(episodes),
             f"compared {compared} of {len(episodes)}; {matched} of {len(episodes)} matched a confirmed case "
             f"(a match is not expected; {where('case_match')})")
    card = record["scorecard"]
    line("Scorecard", card["live"] and all(s == 404 for s in card["live"]) and card["after"] == 200
         and card["sections"], f"while live {sorted(set(card['live']))} (hidden), after the run {card['after']}; "
         f"sections: {', '.join(card['sections'])}")
    leaks = record["leaks"]
    found = [f"snapshot at {s['t']:+.1f} s: {s['found']}" for s in leaks["snapshots"] if s["found"]]
    found += [f"live log: {leaks['live_log']}"] if leaks["live_log"] else []
    found += [f"{name}: {words}" for name, words in leaks["stored"].items() if words]
    found += [f"AI-made tables in the team workflow store: {leaks['workflow_ai_tables']}"] \
        if leaks.get("workflow_ai_tables") else []
    live = [s for s in leaks["snapshots"] if s["live"]]
    routes = sum(s.get("routes", 0) for s in live)
    line("The injected fault never shows live", live and not found,
         "; ".join(found) if found else f"{len(live)} live snapshots ({routes} route reads), the live log and the "
         f"stored evidence, workflow and inference files show none of it; the team workflow store holds no "
         f"AI-made table")
    narration = record["narration"]
    early = [n for n in narration if not n["shown"]]
    delay = max((n.get("delay", 0) for n in narration), default=0)
    line("Narration waits for evidence on screen", len(narration) >= 10 and not early,
         (f"announced before the API showed it: {[n['line'] for n in early]}" if early else
          f"{len(narration)} story lines, each already shown by the dashboard API when checked") +
         f"; longest check delay after the line {delay:.2f} s")
    return lines


def gaps(record):
    """What the rehearsal saw that falls short, each on its own line (never hidden behind a pass)."""
    found = []
    for episode in record["episodes"]:
        for language, shown in sorted(episode["explanation"].items()):
            if shown["writer"] != "model":
                named = (shown.get("path") or shown["fallback"]) if shown["fallback"] else "template, unlabelled"
                found.append(f"Episode {episode.get('number', '?')} ({episode['asset']}), {NAMES[language]}: {named}")
    for asked in record["follow_ups"]:
        if asked.get("answerer") != "model":
            found.append(f"Follow-up ({asked['phase']}): {asked.get('path') or asked.get('answerer')}")
    for name, value in record["paths"].items():
        if " off" in value or name == "case_memory_fallback":
            found.append(f"{name}: {value.split(' TSPulse held-out')[0]}")
    return found


def render(record, lines):
    passed = sum(line["ok"] for line in lines)
    out = [f"# Offline rehearsal checklist ({record.get('started', '')})", "",
           f"Simulator {record.get('simulator', '?')}, fault scenario {record.get('scenario', '?')}, playback {record.get('run_seconds', '?')} s, site language "
           f"{NAMES[record['language']]}, model {record.get('model', '?')}. Simulation only: no real-factory claim.",
           "", f"## Result: {passed} of {len(lines)} lines pass", ""]
    out += [f"- {'✅ PASS' if line['ok'] else '❌ FAIL'} · **{line['item']}**: {line['detail']}" for line in lines]
    network = record["network"]
    out += ["", f"## Network block ({network['method']})", ""]
    out += [f"- External {e['target']}: {'REACHED' if e['reached'] else 'refused'}; {e['error']}; "
            f"{'blocked by policy' if e['blocked'] else 'not proof of a block'}" for e in network["external"]]
    loop = network["loopback"]
    out += [f"- Loopback {loop['target']}: {'answered' if loop['reached'] else loop['error']}"]
    scale = record.get("machine_hours_per_second")
    out += ["", "## Layers: where and when", "",
            "t = seconds after Step 1 (playback start); ≈ machine hours from the playback rate. The API is polled "
            "every 1.5 s, so a first-shown time can be up to ~2 s late (narration lines are checked at once).", "",
            "| Layer | First shown | ≈ machine h | Where | What |", "|---|---|---|---|---|"]
    for name in LAYERS:
        found = record["layers"].get(name)
        if found:
            hours = f"{found['t'] * scale:.1f}" if scale and found["t"] <= record.get("run_seconds", 0) else "after run"
            out.append(f"| {LAYER_TITLES[name]} | {found['t']:+.1f} s | {hours} | {found['where']} | {found['what']} |")
        else:
            out.append(f"| {LAYER_TITLES[name]} | never | | | |")
    for model, found in record.get("deviation_models", {}).items():
        out.append(f"| Deviations · {model} | {found['t']:+.1f} s | | {found['where']} | {found['what']} |")
    out += ["", "## Episodes", "", "| # | Station | Opened | Likely causes | Unfamiliar | Case match | Early warning "
            "| " + " | ".join(NAMES[c] for c in LANGUAGES) + " |", "|---|---|---|---|---|---|---|---|---|"]
    for e in record["episodes"]:
        cells = []
        for code in LANGUAGES:
            shown = e["explanation"].get(code) or {}
            cells.append(shown.get("path") or ("model" if shown.get("writer") == "model" else
                                               shown.get("fallback") or shown.get("writer") or "–"))
        causes = "; ".join(e["likely_causes"] or []) if e["likely_causes"] is not None else "–"
        out.append(f"| {e.get('number', '')} | {e['asset']} | {e.get('opened_t', 0):+.1f} s | {causes or 'none'} | "
                   f"{'yes' if e['unfamiliar'] else ''} | {'yes' if e['case_match'] else ''} | "
                   f"{e.get('early_warning') or ''} | " + " | ".join(cells) + " |")
    out += ["", "## Follow-up questions", ""]
    out += [f"- {a['phase']}, episode {a.get('episode')}: \"{a.get('question')}\" → "
            f"{a.get('path') or a.get('answerer')} ({a.get('status')}); {a.get('seconds', 0):.1f} s"
            for a in record["follow_ups"]] or ["- none asked"]
    out += ["", "## Narration against the evidence on screen", ""]
    out += [f"- {'✅' if n['shown'] else '❌'} {n['t']:+.1f} s · {n['claim']} · {n['evidence']}"
            for n in record["narration"]]
    out += ["", "## Gaps seen", ""] + ([f"- ⚠️ {gap}" for gap in gaps(record)] or ["- none"])
    timings = record.get("explanation_runs")
    if timings:
        out += ["", "## Explanation runs", "", f"- {timings}"]
    return "\n".join(out) + "\n"


# ---- The driver ---------------------------------------------------------------------------------------------------

class Driver:
    def __init__(self, directory, run_seconds, language, likely_causes_dir, seed=None, environ=os.environ,
                 chosen=None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.run_seconds, self.language, self.seed = run_seconds, language, seed
        self.story = chosen or story()
        self.likely_causes_dir, self.environ = likely_causes_dir, dict(environ)
        self.log = (self.directory / "rehearsal.log").open("w")
        self.began = time.monotonic()
        self.t0 = None  # Step 1: playback start
        self.url = None
        self.lines = queue.Queue()
        self.text = []
        self.narration, self.tracker = Narration(), Tracker(language)
        self.record = {"simulator": self.story["simulator"], "scenario": self.story["scenario"],
                       "expectations": {k: self.story[k] for k in ("unfamiliar", "case_match")},
                       "confirmed": self.story["confirmed"],
                       "language": language, "run_seconds": run_seconds, "started": datetime.now().isoformat(
            timespec="seconds"), "paths": {}, "follow_ups": [], "narration": [],
            "leaks": {"snapshots": [], "live_log": [], "stored": {}},
            "scorecard": {"live": [], "after": None, "sections": []}}

    def now(self, at=None):
        at = time.monotonic() if at is None else at
        return round(at - (self.t0 if self.t0 is not None else self.began), 2)

    def say(self, text):
        line = f"[{self.now():+8.1f} s] [rehearsal] {text}"
        print(line, flush=True)
        self.log.write(line + "\n")
        self.log.flush()

    def get(self, route):
        with urlopen(self.url + route, timeout=15) as response:
            return json.load(response)

    def post(self, route, body):
        token = self.get("/api/incidents")["write_token"]
        request = Request(self.url + route, json.dumps(body).encode(), {
            "Content-Type": "application/json", "X-Embodiq-Token": token, "Origin": self.url}, method="POST")
        try:
            with urlopen(request, timeout=120) as response:
                return json.load(response)
        except HTTPError as error:
            return {"refused": error.read().decode(), "status": error.code}

    # -- the demo's output --

    def read(self, stream):
        for raw in stream:
            self.lines.put((time.monotonic(), raw.rstrip("\n")))
        self.lines.put((time.monotonic(), None))

    def handle(self, at, line):
        if line.startswith("Step 1:") and self.t0 is None:
            self.t0 = at
        self.text.append(line)
        self.log.write(f"[{self.now(at):+8.1f} s] {line}\n")
        self.log.flush()
        print(line, flush=True)
        if self.url is None and (m := re.search(r"Live board: (http://127\.0\.0\.1:\d+)", line)):
            self.url = m[1]
        if m := re.search(r"([\d.]+) h of machine time in about ([\d.]+) s", line):
            self.record["machine_hours_per_second"] = float(m[1]) / float(m[2])
        for key, prefix in (("tspulse", "TSPulse health score"), ("chronos", "Chronos early warning"),
                            ("case_memory", "Case memory on:"), ("case_memory", "Case memory off"),
                            ("case_memory_fallback", "Case memory: TSPulse"),
                            ("likely_causes", "Likely causes off"), ("model", "Local model loaded"),
                            ("model", "Loading local model")):
            if line.startswith(prefix):
                self.record["paths"][key] = line
        if line.startswith("Explanation runs:"):
            self.record["explanation_runs"] = line
        if self.url and self.t0 is not None:
            checked = self.narration.check(line, self.get)
            if checked:
                checked |= {"t": self.now(at), "delay": round(time.monotonic() - at, 2)}
                self.record["narration"].append(checked)
                if not checked["shown"]:
                    self.say(f"❌ narrated before the dashboard showed it: {checked['claim']} ({checked['evidence']})")

    # -- what the presenter and a viewer do --

    def snapshot(self, why):
        """Every page and API route a viewer can reach, checked for the injected-fault truth while the run is
        live (the scorecard still hidden before and after the reads)."""
        from .fault_scenarios import load_scenario
        from .leak_check import everything_shown, truth_shown
        played = load_scenario(self.story["scenario"])
        before = _status(self.get, "/api/scorecard")
        started = self.now()
        try:
            shown = everything_shown(self.url)
        except (HTTPError, URLError, OSError) as error:
            self.say(f"snapshot ({why}) failed to read a route: {error}")
            return
        after = _status(self.get, "/api/scorecard")
        live = before == after == 404 and not any(t.startswith("Run ended") for t in self.text)
        self.record["scorecard"]["live"] += [before, after] if live else []
        found = {route: words for route, text in shown.items() if (words := truth_shown(text, played))}
        self.record["leaks"]["snapshots"].append({"t": started, "why": why, "routes": len(shown), "live": live,
                                                  "found": found})
        self.say(f"leak snapshot ({why}): {len(shown)} routes, {'live' if live else 'NOT live'}, "
                 f"{'truth shown: ' + str(found) if found else 'no injected-fault truth shown'}")

    def confirm_cause(self):
        """The presenter's script: maintenance records the story's confirmed cause on its episode."""
        confirmed = self.story["confirmed"]
        faults = _faults(self.get)
        incident = faults[confirmed["episode"] - 1]
        version = self.get(f"/api/incidents/{incident['id']}")["version"]
        result = self.post(f"/api/incidents/{incident['id']}/transition", {
            "version": version, "actor": confirmed["actor"], "status": "resolved", "note": "Cell restarted",
            "confirmed_cause": {"causes": [{"known_cause": confirmed["known_cause"]}], "fix": confirmed["fix"],
                                "time_taken_minutes": confirmed["minutes"]}})
        self.record["confirmed_saved"] = "refused" not in result
        self.say(f"presenter: maintenance records the confirmed cause of episode {confirmed['episode']} "
                 f"({incident['asset_name']}): {confirmed['known_cause']}, fix '{confirmed['fix']}' "
                 f"→ {'saved' if 'refused' not in result else result}")

    def ask(self, episode_number, phase, pick=0):
        faults = _faults(self.get)
        incident = faults[episode_number - 1]
        detail = self.get(f"/api/incidents/{incident['id']}")
        if not detail.get("follow_up"):
            self.say(f"viewer: no follow-up questions on episode {episode_number} yet (no evidence pack)")
            return
        question = detail["follow_up"]["suggested"][pick]
        started = time.monotonic()
        result = self.post(f"/api/incidents/{incident['id']}/questions", {"question": question})
        seconds = time.monotonic() - started
        answer = result.get("answer") or {}
        fallback = answer.get("fallback")
        entry = {"phase": phase, "episode": episode_number, "question": question, "t": self.now(),
                 "answerer": answer.get("answerer"), "status": answer.get("status") or result.get("refused"),
                 "path": (answer.get("path") or {}).get("label"),
                 "fallback": (fallback.get("reason") if isinstance(fallback, dict) else fallback) or
                 answer.get("notice") or None, "seconds": seconds}
        self.record["follow_ups"].append(entry)
        if answer:
            self.tracker.first("follow_ups", self.now(), f"workspace incident episode {episode_number}, follow-ups",
                               f"{question} → {answer.get('answerer')}")
        self.say(f"viewer asks on episode {episode_number} ({phase}): {question!r} → {entry['answerer']} "
                 f"({entry['status']}) in {seconds:.1f} s")

    def word_on_request(self, other):
        """A viewer asks for the other language on every episode, one after another (each run waits its turn)."""
        for number, incident in enumerate(_faults(self.get), 1):
            detail = self.get(f"/api/incidents/{incident['id']}")
            result = self.post(f"/api/incidents/{incident['id']}/investigations",
                               {"version": detail["version"], "language": other})
            started = time.monotonic()
            if "refused" in result:
                self.say(f"viewer asks for {NAMES[other]} on episode {number}: refused {result}")
            deadline = started + 300
            while time.monotonic() < deadline:
                runs = self.get(f"/api/incidents/{incident['id']}")["investigation"]["runs"]
                if not any(r["status"] in ("queued", "running") for r in runs):
                    break
                time.sleep(1)
            episode = self.tracker.episodes[incident["id"]]
            shown = self.tracker.explanation(self.get, episode, other)
            if shown["writer"] == "model":
                self.tracker.first("explanation_on_request", self.now(), f"workspace incident episode {number} "
                                   f"({incident['asset_name']}), language switch", f"{NAMES[other]}, model-written")
            self.say(f"viewer asks for {NAMES[other]} on episode {number} ({incident['asset_name']}): "
                     f"{shown.get('path') or shown['writer']} "
                     f"after {time.monotonic() - started:.0f} s")

    # -- the run --

    def run(self):
        command = demo_command(self.story, self.run_seconds, self.language, self.likely_causes_dir, self.seed)
        self.say("starting: " + " ".join(command[1:]))
        confirm_on = self.story["confirmed"]["episode"] if self.story["confirmed"] else None
        errors = (self.directory / "demo-stderr.log").open("w")
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True, bufsize=1,
                                   env=self.environ)
        Thread(target=self.read, args=(process.stdout,), daemon=True).start()
        snapshots, confirmed, asked_live, finished, ended = [], False, False, False, False
        polled = 0.0
        try:
            while True:
                try:
                    at, line = self.lines.get(timeout=0.2)
                except queue.Empty:
                    at, line = None, None
                if at is not None and line is None:
                    break  # the demo exited
                if line is not None:
                    self.handle(at, line)
                    opened = episode_opened(line) if self.url else None
                    if opened and opened["number"] == confirm_on and not confirmed:
                        confirmed = True
                        self.confirm_cause()
                    if opened and (opened["number"] in (1, confirm_on) or opened["number"] == opened["of"]):
                        snapshots.append(self.background(self.snapshot, f"incident episode {opened['number']}"))
                    if opened and opened["of"]:
                        self.record["announced_stops"] = opened["of"]
                    if line.startswith("  Incident explanation (template)") and not asked_live:
                        asked_live = True
                        self.background(self.ask, 1, "while the run is live")
                    if line.startswith("Run ended"):
                        ended = True
                if self.url and self.t0 is not None and time.monotonic() - polled > 1.5 and not finished:
                    polled = time.monotonic()
                    try:
                        self.tracker.observe(self.get, self.now())
                    except (HTTPError, URLError, OSError) as error:
                        self.say(f"poll failed: {error}")
                if ended and not finished and self.lines.empty():
                    if any(t.startswith("Ctrl-C stops this demo") for t in self.text):
                        finished = True
                        for thread in snapshots:
                            thread.join(120)
                        self.after_run()
                        self.say("stopping the demo (Ctrl-C)")
                        process.send_signal(signal.SIGINT)
            process.wait(timeout=90)
        except BaseException:
            if process.poll() is None:
                process.kill()
                process.wait()
            raise
        finally:
            errors.close()
        stderr = (self.directory / "demo-stderr.log").read_text()
        self.record["process"] = {"returncode": process.returncode, "traceback": "Traceback" in stderr}
        self.finish()

    @staticmethod
    def background(target, *args):
        thread = Thread(target=target, args=args, daemon=True)
        thread.start()
        return thread

    def after_run(self):
        """The truth is readable now: the scorecard, the other language on request, a follow-up with the model
        free, and every episode's explanation as finally shown."""
        self.tracker.observe(self.get, self.now())
        other = next(code for code in LANGUAGES if code != self.language)
        for episode in self.tracker.episodes.values():
            self.tracker.explanation(self.get, episode, self.language)
        self.word_on_request(other)
        self.ask(2, "after the run, model free", pick=1)
        self.tracker.observe(self.get, self.now())
        card = self.get("/api/scorecard?lang=en")
        status = _status(lambda route: self.get(route), "/api/scorecard")
        self.record["scorecard"]["after"] = status
        self.record["scorecard"]["sections"] = [s["id"] for s in card["sections"]]
        self.record["scorecard"]["card"] = card
        self.tracker.first("scorecard", self.now(), f"{self.url}/scorecard",
                           f"{len(card['sections'])} sections: " + ", ".join(s["title"] for s in card["sections"]))
        for episode in self.tracker.episodes.values():
            self.tracker.explanation(self.get, episode, self.language)

    def finish(self):
        from .fault_scenarios import load_scenario
        from .leak_check import ai_made_tables, stored_text, truth_shown
        played = load_scenario(self.story["scenario"])
        text = "\n".join(self.text)
        live_log = text[:text.index("Run ended")] if "Run ended" in text else text
        self.record["leaks"]["live_log"] = truth_shown(live_log, played)
        if m := re.search(r"Owned demo data/config: (\S+)", text):
            for name in ("evidence.sqlite", "workflow.sqlite", "inferences.sqlite"):
                path = Path(m[1]) / name
                self.record["leaks"]["stored"][name] = truth_shown(
                    stored_text(path, human_records=("confirmed_causes",)), played) if path.exists() else ["missing"]
            workflow = Path(m[1]) / "workflow.sqlite"
            self.record["leaks"]["workflow_ai_tables"] = ai_made_tables(workflow) if workflow.exists() else ["missing"]
            self.record["demo_directory"] = m[1]
        if "Likely causes off" not in text:
            self.record["paths"]["likely_causes"] = f"Likely causes on: {self.likely_causes_dir}"
        episodes = sorted(self.tracker.episodes.values(), key=lambda e: e["number"])
        self.record["episodes"] = episodes
        self.record["layers"] = self.tracker.layers
        self.record["deviation_models"] = self.tracker.deviation_models
        self.record["warnings"] = self.tracker.warnings
        # The expected count: the story's own at its scenario seed; with another seed, the stops the demo itself
        # counted from its playback (it says "(k of N)"), never the dashboard's own count.
        expected = self.story["episodes"] if self.seed is None else self.record.get("announced_stops", 1)
        self.record["story"] = {"completed": "Run ended" in text and
                                f"Fault scenario: {self.story['scenario']}" in text,
                                "episodes": len(episodes), "expected": expected}
        self.record["model"] = self.environ.get("EMBODIQ_MODEL") or "default (gemma-4-e4b)"
        lines = checklist(self.record)
        self.record["checklist"] = lines
        self.record["gaps"] = gaps(self.record)
        (self.directory / "checklist.json").write_text(json.dumps(self.record, indent=1, ensure_ascii=False,
                                                                   default=str))
        (self.directory / "checklist.md").write_text(render(self.record, lines))
        self.say(f"checklist: {sum(line['ok'] for line in lines)} of {len(lines)} lines pass → "
                 f"{self.directory / 'checklist.md'}")
        self.log.close()
        return all(line["ok"] for line in lines)


# ---- Command ------------------------------------------------------------------------------------------------------

def _inner(args, method):
    """Inside the network block: prove it, then run the story."""
    from .local_model import settings
    base = settings()["base_url"]
    host_port = re.match(r"https?://([^/]+)", base)[1]
    found = offline.probe(host_port)
    driver = Driver(args.out, args.run_seconds, args.language, args.likely_causes_model, args.seed,
                    chosen=story(args.simulator))
    driver.record["network"] = {"method": method, **found}
    for entry in found["external"]:
        driver.say(f"network check: external {entry['target']} → "
                   f"{'REACHED' if entry['reached'] else entry['error']} "
                   f"({'blocked by policy' if entry['blocked'] else 'not proof of a block'})")
    driver.say(f"network check: loopback {found['loopback']['target']} → "
               f"{'answered' if found['loopback']['reached'] else found['loopback']['error']}")
    if not all(e["blocked"] for e in found["external"]):
        driver.say("⚠️ the network block is not proven; the checklist will say so")
    driver.run()
    return 0 if all(line["ok"] for line in driver.record["checklist"]) else 1


def main(args):
    if args.inside:
        return _inner(args, args.inside)
    for name, value in (("EMBODIQ_TSPULSE_DIR", args.tspulse_dir), ("EMBODIQ_CHRONOS_DIR", args.chronos_dir)):
        if value:
            os.environ[name] = str(value)
    from .model_files import likely_causes_dir
    args.likely_causes_model = args.likely_causes_model or str(likely_causes_dir(args.simulator))
    chosen = story(args.simulator)
    print(f"Rehearsal of the {chosen['scenario']} story on the {args.simulator} cell. Readiness (one-time setup "
          "pieces):", flush=True)
    checks = readiness(args.likely_causes_model, args.tspulse_dir, args.chronos_dir, simulator=args.simulator)
    for check in checks:
        print(f"  {'✅' if check['ok'] else '❌'} {check['name']}: {check['detail']}", flush=True)
        if check["fix"]:
            print(f"     Set it up once: {check['fix']}", flush=True)
    missing = [check["name"] for check in checks if not check["ok"]]
    if missing:
        print(f"Rehearsal cannot start: {', '.join(missing)} missing. Run the commands above once (with the "
              "network on), then retry. See docs/REHEARSAL.md.", flush=True)
        return 2
    sandbox = not args.no_sandbox and offline.sandbox_available()
    method = offline.METHOD_SANDBOX if sandbox else offline.METHOD_GUARD
    if sandbox:
        print("  ✅ Network block: macOS sandbox-exec (outbound denied except localhost)", flush=True)
    else:
        print(f"  ⚠️ Network block: sandbox-exec not usable here; falling back to the {offline.METHOD_GUARD} "
              f"({offline.WEAKER})", flush=True)
    if args.check_only:
        return 0
    out = Path(args.out or Path("data") / "rehearsals" / datetime.now().strftime("%Y%m%d-%H%M%S")).resolve()
    command = [sys.executable, "-m", "embodiq", "rehearse", "--inside", method, "--out", str(out),
               "--simulator", args.simulator, "--run-seconds", f"{args.run_seconds:g}", "--language", args.language,
               "--likely-causes-model", str(Path(args.likely_causes_model).resolve())]
    if args.seed is not None:
        command += ["--seed", str(args.seed)]
    environ = dict(os.environ)
    if sandbox:
        command = offline.sandboxed(command)
    else:
        environ = offline.guarded(environ, out)
    print(f"Rehearsal directory: {out}", flush=True)
    return subprocess.run(command, env=environ).returncode
