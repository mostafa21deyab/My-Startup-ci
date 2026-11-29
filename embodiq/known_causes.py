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

# A card's short form of a failure (#98) where the glossary's is too long for about 40 characters.
SHORT_FAILURES = {"extended end sensor dead or shifted": "end sensor dead or shifted"}
NONE_NAMED = "No cause named"


def causes_short(causes, unfamiliar=False):
    """Likely causes as a card's short line (#98): the top one's failure, and how many more are listed. The full
    names, numbers and labels stay in the item beside it."""
    if unfamiliar:
        return "Unfamiliar pattern"
    if not causes:
        return NONE_NAMED
    failure = causes[0]["failure"]
    return f"Likely: {SHORT_FAILURES.get(failure, failure)}" + (f" +{len(causes) - 1}" if len(causes) > 1 else "")
