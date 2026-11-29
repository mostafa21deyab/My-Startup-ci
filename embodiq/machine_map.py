"""The machine map of the simulated packaging cell (fictional): where each component a known cause names sits, so an
incident explanation can say where to fix. Static config, the same whatever fault a run injects: like each
station's known-cause list, it names every component a known cause can hit."""

from .packaging import STATIONS

# (station, known cause) -> component id, its name as people say it, and where to find it.
COMPONENTS = {
    ("pusher", "A"): ("P1-F2", "fitting P1-F2", "behind guard door 2"),
    ("pusher", "B"): ("P1-S2", "extended end sensor P1-S2", "cylinder end, behind guard door 2"),
    ("pusher", "C"): ("P1-G1", "guide P1-G1", "pusher rail, behind guard door 1"),
    ("pusher", "E"): ("P1-V1", "valve P1-V1", "valve island V1, cabinet side"),
    ("sealer", "A"): ("S1-F2", "fitting S1-F2", "behind guard door 4"),
    ("sealer", "B"): ("S1-S2", "extended end sensor S1-S2", "cylinder end, behind guard door 4"),
    ("sealer", "C"): ("S1-G1", "guide S1-G1", "flap rail, behind guard door 3"),
    ("sealer", "E"): ("S1-V1", "valve S1-V1", "valve island V1, cabinet side"),
    ("air-line", "D"): ("AL-K1", "compressor AL-K1", "compressor room, east wall"),
}


def component(station, known_cause):
    """{id, name, location, station, machine} for the component a known cause names at a station, or None."""
    found = COMPONENTS.get((station, known_cause))
    if found is None:
        return None
    identifier, name, location = found
    return {"id": identifier, "name": name, "location": location, "station": station,
            "machine": STATIONS[station]["name"]}


def all_text():
    """Every component id, name and location on the map (what a page may show from it, whatever was injected)."""
    return sorted({text for entry in COMPONENTS.values() for text in entry}, key=len, reverse=True)
