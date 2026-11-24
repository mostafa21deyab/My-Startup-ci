"""The simulated packaging cell's simulators, selectable by name.

- "legacy": the first simulator (`embodiq.packaging`, #45): small fictional physics, its own fault scenarios.
  Earlier runs and results reproduce on it, and it stays the default: switching is an owner decision.
- "physics": the physics cell (`embodiq.physics_cell`, #69, #70): published equations and a real part set; plays
  healthy scenarios and physics fault scenarios (starting part ages, events, conditions; `embodiq.physics_faults`),
  and gives their recorded faults (`recorded_faults`) for the truth store.

Both have the same stations, sources and namespaces and the same interface: `play(scenario, seed, run_seconds)`,
`plan`, `STATIONS` (each with its own signal list), `SIGNAL_TYPES`, `PERIOD`, `NAMESPACE`, `PALLETIZER`,
`TRANSFER_TIMEOUT`, `TIMEOUT_MS`, `station_server` and `write_sample`. Callers that write or band a station's
signals take them from the selected simulator.
"""

from importlib import import_module

SIMULATORS = {"legacy": "embodiq.packaging", "physics": "embodiq.physics_cell"}
DEFAULT = "legacy"


def simulator(name=DEFAULT):
    """The simulator module named `name`."""
    if name not in SIMULATORS:
        raise ValueError(f"Unknown simulator {name!r}; choose one of: {', '.join(SIMULATORS)}")
    return import_module(SIMULATORS[name])
