"""The known cause list of the simulated packaging cell: static configuration, the same on every incident episode
whatever happened (GLOSSARY "Known cause list"). Likely causes, confirmed causes, case memory, the incident
explanation and its checks read it from here, never from the fault scenarios that script injected faults."""

from dataclasses import dataclass

PNEUMATIC = ("pusher", "sealer")


@dataclass(frozen=True)
class KnownCause:
    """A known cause, from spec #43. `stations` are where it can act. `trained` is False for the unfamiliar fault,
    which likely-causes training must leave out."""
    letter: str
    failure: str
    development: str  # "gradual", "sudden", "random", or "ramp" (gradual or sudden by its ramp_hours)
    stations: tuple
    trained: bool = True


# Their effects on the simulated cell are in `embodiq.packaging.conditions`.
KNOWN_CAUSES = {
    "A": KnownCause("A", "fitting leak", "gradual", PNEUMATIC),
    "B": KnownCause("B", "extended end sensor dead or shifted", "sudden", PNEUMATIC),
    "C": KnownCause("C", "guide friction", "gradual", PNEUMATIC),
    "D": KnownCause("D", "compressor pressure drop", "ramp", ("air-line",)),
    "E": KnownCause("E", "valve sticking", "random", PNEUMATIC, trained=False),
}
