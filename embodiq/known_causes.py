"""The known cause list of the simulated packaging cell: static configuration, the same on every incident episode
whatever happened (GLOSSARY "Known cause list"). Likely causes, confirmed causes, case memory, the incident
explanation and its checks read it from here, never from the fault scenarios that script injected faults."""

from dataclasses import dataclass

PNEUMATIC = ("pusher", "sealer")


@dataclass(frozen=True)
class KnownCause:
    """A known cause, from spec #43. `stations` are where it can act. `trained` is False for the unfamiliar fault,
    which likely-causes training must leave out. `short`: its failure on a card's line (#98), per language, short
    enough that "Vermutlich: <it> +4" fits 40 characters."""
    letter: str
    failure: str
    development: str  # "gradual", "sudden", "random", or "ramp" (gradual or sudden by its ramp_hours)
    stations: tuple
    short: dict
    trained: bool = True


# Their effects on the simulated cell are in `embodiq.packaging.conditions`.
KNOWN_CAUSES = {
    "A": KnownCause("A", "fitting leak", "gradual", PNEUMATIC,
                    {"en": "fitting leak", "de": "Verschraubung undicht"}),
    "B": KnownCause("B", "extended end sensor dead or shifted", "sudden", PNEUMATIC,
                    {"en": "end sensor dead or shifted", "de": "Endlagensensor gestört"}),
    "C": KnownCause("C", "guide friction", "gradual", PNEUMATIC,
                    {"en": "guide friction", "de": "Reibung an der Führung"}),
    "D": KnownCause("D", "compressor pressure drop", "ramp", ("air-line",),
                    {"en": "compressor pressure drop", "de": "Druckabfall am Kompressor"}),
    "E": KnownCause("E", "valve sticking", "random", PNEUMATIC,
                    {"en": "valve sticking", "de": "klemmendes Ventil"}, trained=False),
}
NONE_NAMED = "No cause named"


def causes_short(causes, unfamiliar=False):
    """Likely causes as a card's short line (#98): the top one's failure, and how many more are listed. The full
    names, numbers and labels stay in the item beside it."""
    if unfamiliar:
        return "Unfamiliar pattern"
    if not causes:
        return NONE_NAMED
    return f"Likely: {KNOWN_CAUSES[causes[0]['cause']].short['en']}" + (
        f" +{len(causes) - 1}" if len(causes) > 1 else "")


def short_cause(english, language):
    """A known cause's card form in `language`, by its English card form (as `causes_short` writes it); None for
    one that is not a known cause's."""
    return next((c.short[language] for c in KNOWN_CAUSES.values() if c.short["en"] == english), None)
