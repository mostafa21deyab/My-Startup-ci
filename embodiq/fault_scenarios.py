"""Fault scenarios for the simulated packaging cell: scripted, seeded sequences of injected faults.

A fault scenario is a small JSON file (built-in ones live in `embodiq/scenarios/`):

    {"name": "air-leak", "title": "...", "machine_hours": 48, "seed": 45,
     "faults": [{"id": "A1", "cause": "A", "station": "pusher", "component": "fitting P1-F2",
                 "onset_hours": 10, "ramp_hours": 26}]}

Each injected fault names a known cause by letter, the station and component it hits, when it begins (machine
hours from the start of the run) and how it develops. `ramp_hours` is how long a gradual fault takes to reach full
`severity` (default 1.0). Later known causes add their own optional fields here (validated per cause).

An injected fault is the experiment's ground truth. The scenario and the faults are never written to evidence or
to the workflow store; the demo records them in the separate truth store (`embodiq.truth`) for the scorecard.
"""

from dataclasses import dataclass
import json
from pathlib import Path

SCENARIO_DIR = Path(__file__).with_name("scenarios")
STATIONS = ("infeed", "pusher", "sealer", "palletizer", "air-line")
PNEUMATIC = ("pusher", "sealer")


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class KnownCause:
    """A known cause the cell can be scripted to produce, from spec #43. `stations` are where it can be injected."""
    letter: str
    failure: str
    development: str  # "gradual", "sudden" or "random": what early warning can expect
    stations: tuple


# Only causes the playback can produce are listed. #47 adds B (end sensor), C (guide friction),
# D (shared compressor drop) and E (valve sticking) with their effects in `embodiq.packaging`.
KNOWN_CAUSES = {
    "A": KnownCause("A", "fitting leak", "gradual", PNEUMATIC),
}
SCENARIO_FIELDS = {"name", "title", "machine_hours", "seed", "faults"}
FAULT_FIELDS = {"id", "cause", "station", "component", "onset_hours", "ramp_hours", "severity"}
REQUIRED_FAULT_FIELDS = {"id", "cause", "station", "component", "onset_hours"}


def known_cause_name(fault):
    """The glossary form of a known cause, component plus failure: "pusher · fitting leak"."""
    return f"{fault['station']} · {KNOWN_CAUSES[fault['cause']].failure}"


def load_scenario(name_or_path):
    """A built-in scenario by name ("air-leak") or a scenario file by path."""
    path = Path(name_or_path)
    if not path.suffix:
        path = SCENARIO_DIR / f"{name_or_path}.json"
        if not path.is_file():
            raise ScenarioError(f"Unknown fault scenario {name_or_path!r}; built in: {', '.join(builtin_scenarios())}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ScenarioError(f"Cannot read fault scenario {path}: {error}") from error
    return parse_scenario(data)


def builtin_scenarios():
    return sorted(path.stem for path in SCENARIO_DIR.glob("*.json"))


def _number(value, what, low=None, high=None):
    if type(value) not in (int, float):
        raise ScenarioError(f"{what} must be a number")
    if (low is not None and value < low) or (high is not None and value > high):
        raise ScenarioError(f"{what} must be between {low} and {high}")
    return value


def parse_scenario(data):
    """Validate a scenario; unknown fields are refused so a typo never silently drops a fault."""
    if not isinstance(data, dict):
        raise ScenarioError("A fault scenario must be a JSON object")
    if extra := set(data) - SCENARIO_FIELDS:
        raise ScenarioError(f"Unknown fault scenario fields: {', '.join(sorted(extra))}")
    if missing := SCENARIO_FIELDS - set(data):
        raise ScenarioError(f"Missing fault scenario fields: {', '.join(sorted(missing))}")
    for field in ("name", "title"):
        if not isinstance(data[field], str) or not data[field].strip():
            raise ScenarioError(f"Fault scenario {field} must be text")
    hours = _number(data["machine_hours"], "machine_hours", 1, 24 * 14)
    if type(data["seed"]) is not int:
        raise ScenarioError("Fault scenario seed must be a whole number")
    if not isinstance(data["faults"], list):
        raise ScenarioError("Fault scenario faults must be a list")
    faults, ids = [], set()
    for fault in data["faults"]:
        if not isinstance(fault, dict):
            raise ScenarioError("Each injected fault must be an object")
        if extra := set(fault) - FAULT_FIELDS:
            raise ScenarioError(f"Unknown injected fault fields: {', '.join(sorted(extra))}")
        if missing := REQUIRED_FAULT_FIELDS - set(fault):
            raise ScenarioError(f"Missing injected fault fields: {', '.join(sorted(missing))}")
        if not isinstance(fault["id"], str) or not fault["id"] or fault["id"] in ids:
            raise ScenarioError("Each injected fault needs its own text id")
        ids.add(fault["id"])
        cause = KNOWN_CAUSES.get(fault["cause"])
        if cause is None:
            raise ScenarioError(f"Unknown known cause {fault['cause']!r}; playable: {', '.join(KNOWN_CAUSES)}")
        if fault["station"] not in STATIONS:
            raise ScenarioError(f"Unknown station {fault['station']!r}")
        if fault["station"] not in cause.stations:
            raise ScenarioError(f"Known cause {cause.letter} cannot be injected on {fault['station']}")
        if not isinstance(fault["component"], str) or not fault["component"].strip():
            raise ScenarioError("Injected fault component must be text")
        if not 0 <= _number(fault["onset_hours"], "onset_hours") < hours:
            raise ScenarioError("Injected fault onset_hours must be within the scenario")
        ramp = _number(fault.get("ramp_hours", 0), "ramp_hours", 0, hours)
        severity = _number(fault.get("severity", 1.0), "severity", 0, 2)
        faults.append({"id": fault["id"], "cause": cause.letter, "station": fault["station"],
                       "component": fault["component"], "onset_hours": fault["onset_hours"],
                       "ramp_hours": ramp, "severity": severity})
    faults.sort(key=lambda fault: (fault["onset_hours"], fault["id"]))
    return {"name": data["name"], "title": data["title"], "machine_hours": hours, "seed": data["seed"],
            "faults": faults}
