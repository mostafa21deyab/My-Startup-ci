"""The simulated packaging cell's simulators, selectable by name.

- "physics" (the default, spec #62 review S3, stories 7-9): the physics cell (`embodiq.physics_cell`, #69, #70):
  published equations and a real part set; plays healthy scenarios and physics fault scenarios (starting part
  ages, events, conditions; `embodiq.physics_faults`), and gives their recorded faults (`recorded_faults`) for the
  truth store.
- "legacy": the first simulator (`embodiq.packaging`, #45): small fictional physics, its own fault scenarios.
  Earlier runs and results reproduce on it; choose it by name (`--simulator legacy`).

Both have the same stations, sources and namespaces and the same interface: `play(scenario, seed, run_seconds)`,
`plan`, `STATIONS` (each with its own signal list), `SIGNAL_TYPES`, `PERIOD`, `NAMESPACE`, `PALLETIZER`,
`TRANSFER_TIMEOUT`, `TIMEOUT_MS`, `station_server` and `write_sample`. Callers that write or band a station's
signals take them from the selected simulator; what differs between the two (how a run's faults reach the truth
store, which scenarios each plays, its default scenario) is asked here, never switched on the name (review T9).
"""

from importlib import import_module

SIMULATORS = {"legacy": "embodiq.packaging", "physics": "embodiq.physics_cell"}
DEFAULT = "physics"
# How a simulator's fault scenarios reach the truth store: "injected" faults (the legacy cell: onset and repair)
# or "recorded" faults (the physics cell: began, ② out of spec, ③ stop, repaired; `recorded_faults`).
TRUTH = {"legacy": "injected", "physics": "recorded"}
# The scenario format each plays with faults (a healthy scenario, with no faults, plays on both).
FORMATS = {"legacy": None, "physics": "physics"}
DEFAULT_SCENARIOS = {"legacy": "full-story", "physics": "physics-demo"}  # the benchmark keeps physics-story
# Q17 (owner): every simulated run is labelled so, on the demo output, the live board and the scorecard.
LABEL = "simulated, physics simplified"


def simulator(name=DEFAULT):
    """The simulator module named `name`."""
    if name not in SIMULATORS:
        raise ValueError(f"Unknown simulator {name!r}; choose one of: {', '.join(SIMULATORS)}")
    return import_module(SIMULATORS[name])


def default_scenario(name=DEFAULT):
    """The fault scenario the demo plays on `name` unless the presenter names another."""
    simulator(name)
    return DEFAULT_SCENARIOS[name]


def plays(name, scenario):
    """Whether simulator `name` plays `scenario`: any healthy one, or a fault scenario in its own format."""
    simulator(name)
    return not scenario["faults"] or scenario.get("format") == FORMATS[name]


def run_scenario(name, scenario):
    """The scenario as the truth store records a run of it: the legacy cell's runs keep their record unchanged,
    another simulator's name the simulator that played them."""
    return scenario if TRUTH[name] == "injected" else dict(scenario, simulator=name)


def recorded_faults(name, scenario, seed, run_seconds):
    """id -> recorded fault of a run (the truth store only), or None for a simulator whose faults are injected (or
    a scenario with no faults)."""
    if TRUTH[name] != "recorded" or not scenario["faults"]:
        return None
    return {f["id"]: f for f in simulator(name).recorded_faults(scenario, seed, run_seconds)}
