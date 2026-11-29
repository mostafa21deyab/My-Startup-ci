"""Leak checks: does any page, API response, log or stored file show the injected-fault truth while a run is live?

Shared by the packaging demo's end-to-end tests and the offline rehearsal (`embodiq rehearse`, #60). Everything here
reads only what a viewer can reach (the dashboard's public HTTP routes) or the demo's own stored files.
"""
import json
import re
from pathlib import Path
import sqlite3
from urllib.request import urlopen

from . import machine_map

# What only the truth store knows: the scenario played, that faults were injected, which ones (their ids, such as
# A1 or E2), their components and the truth's own fields (onsets, repairs). None may appear while the run is live.
# Cause names may: likely causes are an inference Embodiq makes from the evidence, and the known causes a person
# picks from are each station's fixed list.
TRUTH_KEYS = ("injected", "scenario", "onset_hours", "began_machine_hours", "repaired_machine_hours", "repaired_at",
              "ramp_hours",
              # A physics run's recorded faults (#70): starting ages, drawn lives and the out-of-spec and stop marks.
              "starting_age", "life_multiplier", "reference_life", "out_of_spec_at", "out_of_spec_before_run",
              "stop_at", "not_detectable", "would_show", "shown_by", "begins_hours")
MACHINE_IDS = re.compile(r"(conveyor C1|Pusher P1|sealer S1|robot R1)")  # machine names, not fault ids


def truth_shown(text, scenario):
    """The pieces of the injected-fault truth found in `text`. The machine map's component names and locations are
    left out: like each station's known-cause list, the map is static config naming every component a known cause
    can hit, the same whatever was injected."""
    for entry in machine_map.all_text():
        text = re.sub(re.escape(entry), "", text, flags=re.IGNORECASE)
    words = {scenario["name"], scenario["title"].lower(), *TRUTH_KEYS,
             *(fault["component"].lower() for fault in scenario["faults"]),
             *(fault["component"].split()[-1].lower() for fault in scenario["faults"])}
    found = [word for word in words if word in text.lower()]
    ids = {fault["id"] for fault in scenario["faults"]}
    return found + sorted(set(re.findall(r"\b(?:[A-E]|U)[0-9]\b", MACHINE_IDS.sub("", text))) & ids)


def fetch(url, route):
    with urlopen(url + route, timeout=10) as response:
        return response.read().decode()


def get(url, route):
    return json.loads(fetch(url, route))


def visible(value):
    """What a page could show: drop raw encoded bytes (base64/hex fields), which no reader sees as text, and the
    known-cause list for the confirmed-cause form. That list names every cause a station can have, the same on every
    incident on that station whatever was injected, so it gives nothing away."""
    if isinstance(value, dict):
        return {k: visible(v) for k, v in value.items()
                if not k.endswith(("_base64", "_hex")) and k != "known_causes"}
    if isinstance(value, list):
        return [visible(v) for v in value]
    return value


def everything_shown(url):
    """Every page and API response a viewer can reach in the packaging demo, as text, by route."""
    shown = {route: fetch(url, route) for route in ("/", "/evidence", "/live", "/investigate", "/workspace.js",
                                                     "/workspace.css", "/live.js", "/investigate.js", "/board.js", "/ui.js")}
    for route in ("/api/live", "/api/evidence", "/api/workspace", "/api/timeline?limit=2000", "/api/incidents",
                  "/api/overview", "/api/agents", "/api/procedures"):
        shown[route] = json.dumps(visible(get(url, route)))
    board = get(url, "/api/live")
    listed = get(url, "/api/incidents")
    for incident in listed["incidents"]:
        detail = get(url, f"/api/incidents/{incident['id']}")
        shown[f"/api/incidents/{incident['id']}"] = json.dumps(visible(detail))
    for episode in listed.get("warnings", []):  # warning episodes (#75)
        shown[f"/api/warnings/{episode['id']}"] = json.dumps(visible(get(url, f"/api/warnings/{episode['id']}")))
    for machine in board["machines"]:
        for change in machine["strip"][-3:]:
            route = f"/api/investigate?machine={machine['id']}&at={change['changed_at'].replace('+', '%2B')}"
            shown[route] = json.dumps(visible(get(url, route)))
    for row in get(url, "/api/evidence")["recent"]:
        shown[f"/api/observations/{row['id']}"] = json.dumps(visible(get(url, f"/api/observations/{row['id']}")))
    return shown


def stored_text(path, human_records=()):
    """Every text value in an SQLite file (blobs are raw protocol bytes, decoded nowhere as words), except tables of
    human records: a confirmed cause a person recorded may name a known cause; it is not the injected fault."""
    with sqlite3.connect(path) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
                  if row[0] not in human_records]
        return " ".join(str(value) for table in tables for row in db.execute(f'SELECT * FROM "{table}"')
                        for value in row if isinstance(value, str))


def ai_made_tables(workflow_path):
    """Tables and columns in a team workflow file that are not human work (owner decision J9): any table outside
    `workflow.HUMAN_TABLES`, and any model-output column (`workflow.MODEL_OUTPUT_COLUMNS`) as "table.column". An
    empty list when the store holds only human work."""
    from .workflow import HUMAN_TABLES, MODEL_OUTPUT_COLUMNS
    with sqlite3.connect(Path(workflow_path).resolve().as_uri() + "?mode=ro", uri=True) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        found = [name for name in tables if name not in HUMAN_TABLES]
        for table, names in MODEL_OUTPUT_COLUMNS.items():
            if table in tables:
                have = {row[1] for row in db.execute(f'PRAGMA table_info("{table}")')}
                found += [f"{table}.{name}" for name in names if name in have]
        return sorted(found)
