"""The languages an incident explanation is shown in (#55): English and German.

The evidence pack is built once, in English (`embodiq.explanation.build_pack`). `localize(pack, language)` gives the
same pack with every shown text in that language: the same structure, the same numbers, IDs, citations and SOP
steps, only the words and the number format changed. It is pure and deterministic: German texts are rendered from
the pack's own values (numbers with the German decimal comma) and a fixed glossary of the simulated cell's names
(machines, components, locations, known causes). Texts other modules wrote (early warning, unfamiliar pattern,
case memory) are matched against the fixed English patterns they are written with; one that matches no pattern
stays in English, unchanged, and is listed in `untranslated`.

The pack id stays the id of the English pack: both languages word the same pack. SOP steps are never translated
here: they stay in the SOP's own language, word for word.

The read routes (#96) word everything else the server writes the same way, at the end, for the viewer's `lang`:
`live` (the live board), `episode` (an incident or warning episode's detail, case memory and agent runs included),
`listing` (the workspace's records) and `scorecard` (its labels, notes and worded values); #104 adds `agents` and
`investigation_run` (agent runs' step logs, constraints and errors) and `reports` (Investigate's Load more page). Codes the pages key off (states, statuses, ids, signal ids, fault codes, a machine's
own word) stay as they are; each German payload lists in `untranslated` the texts it left in English.
"""

import copy
import re

from . import outcomes
from .known_causes import short_cause

LANGUAGES = ("en", "de")
DEFAULT_LANGUAGE = "en"
NAMES = {"en": "English", "de": "Deutsch"}


class UnknownLanguage(ValueError):
    """A language Embodiq does not word texts in: every route answers it the same way (400)."""

    def __init__(self, language):
        super().__init__(f"Unknown language {language!r}; choose one of: {', '.join(LANGUAGES)}")


def checked_language(language):
    """`language` when Embodiq words texts in it, else `UnknownLanguage`."""
    if language not in LANGUAGES:
        raise UnknownLanguage(language)
    return language
UNITS = {"en": {"packs/min": "packs/min", "ms": "ms", "bar": "bar"},
         "de": {"packs/min": "Packungen/min", "ms": "ms", "bar": "bar"}}

# The simulated cell's names in German (fictional, like the cell). English -> German.
GERMAN = {
    # machines (`packaging.STATIONS`) and the shared air line as a cause's place
    "Infeed conveyor C1": "Zuführband C1", "Pusher P1": "Schieber P1", "Case sealer S1": "Kartonverschließer S1",
    "Air line · compressor header": "Druckluftleitung · Kompressorverteiler", "Palletizer robot R1":
        "Palettierroboter R1", "Air line": "Druckluftleitung",
    # components and their locations (`machine_map.COMPONENTS`)
    "fitting P1-F2": "Verschraubung P1-F2", "extended end sensor P1-S2": "Endlagensensor ausgefahren P1-S2",
    "guide P1-G1": "Führung P1-G1", "valve P1-V1": "Ventil P1-V1", "fitting S1-F2": "Verschraubung S1-F2",
    "extended end sensor S1-S2": "Endlagensensor ausgefahren S1-S2", "guide S1-G1": "Führung S1-G1",
    "valve S1-V1": "Ventil S1-V1", "compressor AL-K1": "Kompressor AL-K1",
    "behind guard door 1": "hinter Schutztür 1", "behind guard door 2": "hinter Schutztür 2",
    "behind guard door 4": "hinter Schutztür 4",
    "cylinder end, behind guard door 2": "Zylinderende, hinter Schutztür 2",
    "cylinder end, behind guard door 4": "Zylinderende, hinter Schutztür 4",
    "pusher rail, behind guard door 1": "Schieberschiene, hinter Schutztür 1",
    "flap rail, behind guard door 3": "Klappenschiene, hinter Schutztür 3",
    "valve island V1, cabinet side": "Ventilinsel V1, Schaltschrankseite",
    "compressor room, east wall": "Kompressorraum, Ostwand",
    # known causes' failures (`fault_scenarios.KNOWN_CAUSES`)
    "fitting leak": "Undichtigkeit an der Verschraubung",
    "extended end sensor dead or shifted": "Endlagensensor ausgefahren ausgefallen oder verschoben",
    "guide friction": "Reibung an der Führung", "compressor pressure drop": "Druckabfall am Kompressor",
    "valve sticking": "klemmendes Ventil",
    # other shown names
    "Packaging cell 1 (fictional)": "Verpackungszelle 1 (fiktiv)", "Unfamiliar pattern": "Unbekanntes Muster",
    "straight-line trend": "Geradentrend",
    "Early warning · may stop": "Frühwarnung · Stillstand möglich",  # a warning episode's title (#75)
}

# The glossary's reported states and reporting statuses, by the code the API keeps ("Faulted", ...), as shown.
WORDS = {"de": {"reported_state": {"Faulted": "Störung", "Stopped": "Gestoppt", "Running": "Läuft",
                                   "Unknown": "Unbekannt"},
                "reporting_status": {"Reporting": "Meldet", "Quiet": "Ruhig", "Silent": "Stumm",
                                     "Not listening": "Hört nicht zu"}}}
WORDS["en"] = {axis: {code: code for code in words} for axis, words in WORDS["de"].items()}

# Fixed shown texts other modules write (not names), English -> German.
SHOWN = {
    **WORDS["de"]["reported_state"], **WORDS["de"]["reporting_status"],
    # live board (`live_board`)
    "Episode links unavailable: the team store cannot be read":
        "Episode-Links nicht verfügbar: der Team-Speicher ist nicht lesbar",
    "Quiet · connected, no changes": "Ruhig · verbunden, keine Änderungen", "Embodiq not listening":
        "Embodiq hört nicht zu", "still reports running": "meldet noch Lauf", "reports stopped": "meldet gestoppt",
    "now": "jetzt", "robot": "Roboter", "conveyor": "Förderband", "Conveyor": "Förderband", "Robot": "Roboter",
    "Pneumatic station": "Pneumatikstation", "Compressed air": "Druckluft",
    "Sparkplug B over MQTT": "Sparkplug B über MQTT", "simulated, physics simplified": "simuliert, Physik vereinfacht",
    "Packaging": "Verpackung", "Cell 1": "Zelle 1", "Unassigned": "Nicht zugeordnet", "Inbound": "Wareneingang",
    "Line A": "Linie A",
    # deviations (`baseline`, `tspulse`)
    "above": "über", "below": "unter", "Healthy baseline · median ± 3·MAD bands": "Normalband · Median ± 3·MAD-Bänder",
    "quantile forecast": "Quantilprognose",
}
# Names shown as they are in every language: protocols and model names.
KEPT = {"OPC UA", "TSPulse", "Chronos", "Chronos-2", "Chronos-Bolt small", "Chronos-Bolt base"}

NUMBER = r"\d+(?:\.\d+)?"


def decimal(text, language):
    """`text` with each decimal number written in `language`'s format: 504.5 -> 504,5 in German, and a percent
    sign after a space (90% -> 90 %)."""
    if language == "en":
        return text
    text = re.sub(r"(?<![\w.])(\d+)\.(\d+)(?![\w.])", r"\1,\2", text)
    return re.sub(r"(\d)%", r"\1 %", text)


def english_numbers(text):
    """`text` with German decimal commas as decimal points (504,5 -> 504.5) and "90 %" as "90%"."""
    text = re.sub(r"(?<![\w,])(\d+),(\d+)(?![\w,])", r"\1.\2", text)
    return re.sub(r"(\d) %", r"\1%", text)


def convert(text, source, target):
    """A text's numbers moved from `source`'s format to `target`'s."""
    if source == target or not source or not target:
        return text
    return decimal(english_numbers(text) if source == "de" else text, target)


def name(text, language):
    """A name of the simulated cell in `language`, or the name itself when the glossary has none."""
    return GERMAN.get(text, text) if language == "de" else text


def unit(text, language):
    return UNITS[language].get(text, text)


def _measure(text, language):
    """A number with a unit as shown ("504.5 ms", "25 packs/min") in `language`."""
    found = re.fullmatch(rf"({NUMBER})(?: (packs/min|ms|bar))?", text or "")
    if not found:
        return text
    return " ".join(filter(None, [decimal(found[1], language), found[2] and unit(found[2], language)]))


def _range(text, language):
    found = re.fullmatch(rf"({NUMBER})–({NUMBER}) (packs/min|ms|bar)", text)
    if not found:
        return text
    return f"{decimal(found[1], language)}–{decimal(found[2], language)} {unit(found[3], language)}"


# English patterns of texts other modules write, each with its German form. Groups named n* are numbers.
PATTERNS = [
    (r"Early warning before this incident · (?P<ahead>.+)", "Frühwarnung vor dieser Störung · {ahead}"),
    (r"(?P<method>straight-line trend|Chronos[\w .-]*) (?P<n1>[\d.]+) h ahead", "{method} {n1} h vorher"),
    (r"No advance warning possible · no gradual known cause fits",
     "Keine Vorwarnung möglich · keine allmähliche bekannte Ursache passt"),
    (r"No advance warning possible · the likely cause is sudden",
     "Keine Vorwarnung möglich · die wahrscheinliche Ursache tritt plötzlich auf"),
    (r"No early warning before this incident", "Keine Frühwarnung vor dieser Störung"),
    (r"The evidence fits no known cause, so there is no known trend to forecast\.",
     "Die Evidenz passt zu keiner bekannten Ursache; es gibt keinen bekannten Trend für eine Prognose."),
    (r"A sudden cause gives no trend to forecast\. Run the immediate SOP checks in the response plan\.",
     "Eine plötzliche Ursache zeigt keinen Trend für eine Prognose. Führen Sie die sofortigen SOP-Prüfungen aus dem "
     "Maßnahmenplan aus."),
    (r"Random timeouts give no trend to forecast\.", "Zufällige Zeitüberschreitungen zeigen keinen Trend für eine "
                                                    "Prognose."),
    (r"Early warning · timeouts in ~(?P<n1>[\d.]+) h on the straight-line trend",
     "Frühwarnung · Zeitüberschreitungen in ~{n1} h laut Geradentrend"),
    (r"Early warning · timeouts likely within (?P<n1>[\d.]+) h on the straight-line trend",
     "Frühwarnung · Zeitüberschreitungen wahrscheinlich innerhalb von {n1} h laut Geradentrend"),
    (r"Chronos forecast \(comparison\) · timeouts likely (?P<when>in ~[\d.]+ h|within [\d.]+ h), chance of a "
     r"timeout at any point \(bounds from its quantiles\) within (?P<n1>[\d.]+) h: (?P<n2>[<≥]?\d+(?:–[<≥]?\d+)?)%, "
     r"within (?P<n4>[\d.]+) h: (?P<n5>[<≥]?\d+(?:–[<≥]?\d+)?)% \(Chronos forecast, not calibrated\)",
     "Chronos-Prognose (Vergleich) · Zeitüberschreitungen wahrscheinlich {when}, Wahrscheinlichkeit einer "
     "Zeitüberschreitung zu irgendeinem Zeitpunkt (Grenzen aus ihren Quantilen) innerhalb von {n1} h: {n2} %, "
     "innerhalb von {n4} h: {n5} % (Chronos-Prognose, nicht kalibriert)"),
    (r"Straight-line trend over the last (?P<n1>[\d.]+) h: (?P<trend>~[\d.]+ h|not rising), chance of a timeout at "
     r"any point within (?P<n2>[\d.]+) h: (?P<n3>\d+)% \(bootstrapped residuals, not calibrated\) · beside it, for "
     r"comparison: (?P<chronos>.+)",
     "Geradentrend über die letzten {n1} h: {trend}, Wahrscheinlichkeit einer Zeitüberschreitung zu irgendeinem "
     "Zeitpunkt innerhalb von {n2} h: {n3} % (gebootstrappte Residuen, nicht kalibriert) · daneben zum Vergleich: "
     "{chronos}"),
    (r"Chronos median (?P<median>~[\d.]+ h|> [\d.]+ h) \(10–90%: (?P<low>.+?) to (?P<high>.+?)\), chance of a "
     r"timeout at any point \(bounds from its quantiles\) within (?P<n1>[\d.]+) h: (?P<n2>[<≥]?\d+(?:–[<≥]?\d+)?)%, "
     r"within (?P<n4>[\d.]+) h: (?P<n5>[<≥]?\d+(?:–[<≥]?\d+)?)% \(Chronos forecast, not calibrated\)",
     "Chronos-Median {median} (10–90 %: {low} bis {high}), Wahrscheinlichkeit einer Zeitüberschreitung zu "
     "irgendeinem Zeitpunkt (Grenzen aus ihren Quantilen) innerhalb von {n1} h: {n2} %, innerhalb von {n4} h: "
     "{n5} % (Chronos-Prognose, nicht kalibriert)"),
    (r"Early warning · straight-line trend: (?P<trend>~[\d.]+ h|not rising) \(no warning\) · Chronos forecast warns "
     r"\(comparison, not calibrated\)",
     "Frühwarnung · Geradentrend: {trend} (keine Warnung) · die Chronos-Prognose warnt (Vergleich, nicht kalibriert)"),
    (r"Chronos forecast \(comparison\) · timeouts likely (?P<when>in ~[\d.]+ h|within [\d.]+ h), largest single-step "
     r"chance within (?P<n1>[\d.]+) h: (?P<n2>[<≥]?\d+)%, within (?P<n3>[\d.]+) h: (?P<n4>[<≥]?\d+)% \(Chronos "
     r"forecast, not calibrated\)",
     "Chronos-Prognose (Vergleich) · Zeitüberschreitungen wahrscheinlich {when}, größte Einzelschritt-"
     "Wahrscheinlichkeit innerhalb von {n1} h: {n2} %, innerhalb von {n3} h: {n4} % (Chronos-Prognose, nicht "
     "kalibriert)"),
    (r"Straight-line trend over the last (?P<n1>[\d.]+) h: (?P<trend>~[\d.]+ h|not rising) · beside it, for "
     r"comparison: (?P<chronos>.+)", "Geradentrend über die letzten {n1} h: {trend} · daneben zum Vergleich: {chronos}"),
    (r"Chronos: no forecast yet \(it needs (?P<n1>\d+) steps, (?P<n2>[\d.]+) h of stroke times, since the series "
     r"last restarted\)", "Chronos: noch keine Prognose (sie braucht {n1} Schritte, {n2} h Hubzeiten, seit die Reihe "
     "zuletzt neu begann)"),
    (r"Chronos off", "Chronos aus"),
    (r"Chronos median (?P<median>~[\d.]+ h|> [\d.]+ h) \(10–90%: (?P<low>.+?) to (?P<high>.+?)\), largest "
     r"single-step chance within (?P<n1>[\d.]+) h: (?P<n2>[<≥]?\d+)%, within (?P<n3>[\d.]+) h: (?P<n4>[<≥]?\d+)% "
     r"\(Chronos forecast, not calibrated\)",
     "Chronos-Median {median} (10–90 %: {low} bis {high}), größte Einzelschritt-Wahrscheinlichkeit innerhalb von "
     "{n1} h: {n2} %, innerhalb von {n3} h: {n4} % (Chronos-Prognose, nicht kalibriert)"),
    (r"The evidence fits no known cause \(outlier p-value (?P<n1>[\d.]+), not a probability: the share of "
     r"known-cause calibration incidents at least this far out, below (?P<n2>[\d.]+)\)\. Embodiq has no basis to "
     r"name a cause; it does not mean the cause is new\.",
     "Die Evidenz passt zu keiner bekannten Ursache (Ausreißer p-Wert {n1}, keine Wahrscheinlichkeit: der Anteil "
     "der Kalibrierstörungen mit bekannter Ursache, die mindestens so weit außen liegen, unter {n2}). Embodiq hat "
     "keine Grundlage, eine Ursache zu nennen; das heißt nicht, dass die Ursache neu ist."),
    (r"The evidence fits no known cause \(outlier p-value (?P<n1>[\d.]+), below (?P<n2>[\d.]+)\)\. Embodiq has no "
     r"basis to name a cause; it does not mean the cause is new\.",  # packs built before the p-value gloss
     "Die Evidenz passt zu keiner bekannten Ursache (Ausreißer p-Wert {n1}, unter {n2}). Embodiq hat keine "
     "Grundlage, eine Ursache zu nennen; das heißt nicht, dass die Ursache neu ist."),
    (r"Same pattern returned (?P<n1>[\d.]+) machine hours after case #(?P<n2>\d+)'s fix: the fix may not have "
     r"held\.", "Dasselbe Muster kam {n1} Maschinenstunden nach der Behebung von Fall #{n2} zurück: die Behebung "
                "hat womöglich nicht gehalten."),
    (r"Similar to an earlier episode resolved with no cause found(?: \((?P<note>.*)\))?\.",
     "Ähnlich einer früheren Episode, die ohne gefundene Ursache abgeschlossen wurde{note}."),
    (r"Fault code (?P<n1>\d+) reported", "Fehlercode {n1} gemeldet"),
    (r"in ~(?P<n1>[\d.]+) h", "in ~{n1} h"),
    (r"within (?P<n1>[\d.]+) h", "innerhalb von {n1} h"),
    (r"not rising", "nicht steigend"),
]

SAYS = r"(?P<state>.+) \((?P<thing>robot|conveyor) says (?P<raw_word>.+)\)"
PATTERNS += [
    # The live board's labels (`live_board`): the machine's own word and fault code as sent.
    (SAYS, "{state} ({thing} meldet {raw_word})"),
    (r"Faulted (?P<raw_code>\d+)", "Störung {raw_code}"),
    (r"(?P<word>Silent|Embodiq not listening) · last said (?P<state>\w+) · stale",
     "{word} · zuletzt gemeldet: {state} · veraltet"),
    (r"(?P<word>Silent|Embodiq not listening) · no reports yet", "{word} · noch keine Meldungen"),
    (r"Embodiq not listening(?: to (?P<raw_sources>.+?))? (?P<raw_from>[\d:]+)–(?P<until>[\d:]+|now)",
     lambda p, say: f"Embodiq hört nicht zu{' für ' + p['raw_sources'] if p['raw_sources'] else ''} "
                    f"{p['raw_from']}–{p['until']}"),
    # Deviations and health scores (`baseline.deviation_view`, `tspulse.health_view`): inferences.
    (r"Deviation · (?P<raw_signal>\w+) (?P<n1>-?[\d.]+) (?P<unit_1>\S+), (?P<n2>-?[\d.]+) (?P<unit_2>\S+) "
     r"(?P<side>above|below) its healthy baseline \(healthy (?P<n3>-?[\d.]+)–(?P<n4>-?[\d.]+) (?P<unit_3>\S+)"
     r"(?: at (?P<n5>[\d.]+) packs/min)?\) since (?P<raw_at>[\d:]+)",
     lambda p, say: f"Abweichung · {p['raw_signal']} {p['n1']} {p['unit_1']}, {p['n2']} {p['unit_2']} {p['side']} dem "
                    f"Normalband (Normalband {p['n3']}–{p['n4']} {p['unit_3']}"
                    f"{' bei ' + p['n5'] + ' Packungen/min' if p['n5'] else ''}) seit {p['raw_at']}"),
    (r"Deviation · TSPulse health score (?P<n1>[\d.]+) \(healthy runs ≤ 1\), most unusual (?P<raw_signal>\w+) "
     r"(?P<n2>-?[\d.]+) (?P<unit_1>\S+)(?: at (?P<n3>[\d.]+) packs/min)? since (?P<raw_at>[\d:]+)",
     lambda p, say: f"Abweichung · TSPulse-Zustandswert {p['n1']} (gesunde Läufe ≤ 1), am auffälligsten "
                    f"{p['raw_signal']} {p['n2']} {p['unit_1']}{' bei ' + p['n3'] + ' Packungen/min' if p['n3'] else ''}"
                    f" seit {p['raw_at']}"),
    (r"TSPulse health score (?P<n1>[\d.]+) \(healthy runs ≤ 1\) at (?P<raw_at>[\d:]+), most unusual "
     r"(?P<raw_signal>\w+) (?P<n2>-?[\d.]+) (?P<unit_1>\S+)",
     "TSPulse-Zustandswert {n1} (gesunde Läufe ≤ 1) um {raw_at}, am auffälligsten {raw_signal} {n2} {unit_1}"),
    (r"TSPulse health score · (?P<raw_title>.+)", "TSPulse-Zustandswert · {raw_title}"),
    # The early warning (`early_warning.warning_view`): the forecasters' names as they are.
    (r"forecast of the stroke times by (?P<raw_titles>.+); not a reported state",
     lambda p, say: "Prognose der Hubzeiten durch " + " und ".join(say(t) for t in p["raw_titles"].split(" and "))
                    + "; kein gemeldeter Zustand"),
    (r"Straight-line trend · Theil-Sen over the last (?P<n1>[\d.]+) h", "Geradentrend · Theil-Sen über die letzten "
                                                                       "{n1} h"),
    (r"(?P<raw_title>.+) · quantile forecast", "{raw_title} · Quantilprognose"),
    # Short labels (#98): a card's line, at most about 40 characters in either language; the full text beside it.
    (r"(?P<raw_signal>\w+) (?P<raw_sign>[+−])(?P<n1>[\d.]+) (?P<unit_1>\S+) (?P<side>above|below) band",
     "{raw_signal} {raw_sign}{n1} {unit_1} {side} Normalband"),
    (r"TSPulse score (?P<n1>[\d.]+) \(healthy ≤ 1\)", "TSPulse-Wert {n1} (gesund ≤ 1)"),
    (r"(?P<raw_signal>\w+) unusual \(TSPulse (?P<n1>[\d.]+)\)", "{raw_signal} auffällig (TSPulse {n1})"),
    (r"Timeouts in ~(?P<n1>[\d.]+) h \(straight line\)", "Zeitüberschreitung in ~{n1} h (linear)"),
    (r"Timeouts within (?P<n1>[\d.]+) h \(straight line\)", "Zeitüberschreitung binnen {n1} h (linear)"),
    (r"Chronos warns \(comparison only\)", "Chronos warnt (nur Vergleich)"),
    (r"Likely: (?P<raw_failure>.+?)(?: \+(?P<n1>\d+))?",
     lambda p, say: f"Vermutlich: {short_cause(p['raw_failure'], 'de') or say(p['raw_failure'])}"
                    + (f" +{p['n1']}" if p["n1"] else "")),
]
SHOWN.update({
    "No cause named": "Keine Ursache genannt",
    # the warning-time likely causes' status, short (`warning_causes.load`)
    "Warning-time model names causes": "Warnzeit-Modell nennt Ursachen",
    "Rule names causes (model off)": "Regel nennt Ursachen (Modell aus)",
    "No cause at warning time (model off)": "Keine Ursache zur Warnzeit (Modell aus)",
    "No cause at warning time (no model)": "Keine Ursache zur Warnzeit (kein Modell)",
})


def phrase(text, language):
    """A text another module wrote, in `language`: (text, translated?). A text that matches no pattern, or one
    with a part that matches none, stays as written."""
    if language == "en" or text is None:
        return text, True
    left = []
    german = _german(text, left)
    return (text, False) if left else (german, True)


def _german(text, left):
    """`text` in German, best effort: each piece no pattern matches is kept as written and added to `left`.

    A pattern's groups: n* a number (decimal comma), raw_* kept as sent (signal ids, fault codes, a machine's own
    word, clock times, model names, commands), unit_* a unit, note a person's words (kept, in brackets), any other a
    text worded in turn. A German form is a format string, or a function of (parts, say) for optional parts."""
    if text in GERMAN:
        return GERMAN[text]
    if text in SHOWN:
        return SHOWN[text]
    if text in KEPT or re.fullmatch(r"[\d:.,–\- ]*", text):  # names kept as they are, clock times, bare numbers
        return decimal(text, "de")
    for pattern, german in PATTERNS:
        found = re.fullmatch(pattern, text)
        if not found:
            continue
        parts = {}
        for key, value in found.groupdict().items():
            if value is None:
                parts[key] = ""
            elif key == "note":
                parts[key] = f" ({value})"  # a person's own words: kept as written
            elif key.startswith("raw_"):
                parts[key] = value
            elif key.startswith("unit_"):
                parts[key] = unit(value, "de")
            elif key.startswith("n"):
                parts[key] = decimal(value, "de")
            else:
                parts[key] = _german(value, left)
        return german(parts, lambda piece: _german(piece, left)) if callable(german) else german.format(**parts)
    if re.fullmatch(r"(?:[~>] ?)?[\d.]+ h|", text):
        return decimal(text, "de")
    if " · " in text:  # a label of parts: each part worded on its own
        return " · ".join(_german(part, left) for part in text.split(" · "))
    left.append(text)
    return text


def _measured(measured, language):
    if language == "en":
        return measured["text"]
    return decimal(f"gemessen an {measured['incidents']} zurückgehaltenen simulierten Störungen bei "
                   f"{measured['confidence_level']:.0%}: {measured['listed']:g}% enthielten die wahre bekannte "
                   f"Ursache (KI 95%: {measured['ci_low']:g}–{measured['ci_high']:g}%)", language)


def _case(case, language):
    causes = " + ".join(_cause_name(c, language) for c in case["causes"])
    return (f"Nahe an Fall #{case['case']} an dieser Station (bestätigte Ursache laut Akte: {causes}; Behebung: "
            f"{case['fix']}; {case['time_taken_minutes']} min).")


def _cause_name(text, language):
    """A known cause as listed, "Pusher P1 · fitting leak", in `language`."""
    place, _, failure = text.partition(" · ")
    return f"{name(place, language)} · {name(failure, language)}" if failure else name(text, language)


def localize(pack, language):
    """The evidence pack with every shown text in `language` (see the module docstring). English: the pack itself.
    German: a new pack; the input is not changed. Its `untranslated` lists texts left in English."""
    if checked_language(language) == "en":
        return pack
    shown = copy.deepcopy(pack)
    left = []

    def say(text):
        result, done = phrase(text, language)
        if not done:
            left.append(text)
        return result
    shown["machine"] = name(pack["machine"], language)
    incident = shown["incident"]
    for key in ("asset_name", "location"):
        if incident.get(key):
            incident[key] = name(incident[key], language)
    if incident.get("title"):
        incident["title"] = say(incident["title"])
    for item in shown["evidence"]:
        item["machine"] = name(item["machine"], language)
        if "text" in item:
            item["text"] = _measure(item["text"], language)
    for fact in shown["what_happened"]:
        fact["machine"] = name(fact["machine"], language)
        for key in ("from", "to"):
            if fact.get(key):
                fact[key]["text"] = _measure(fact[key]["text"], language)
        if fact.get("machine_hours_text"):
            fact["machine_hours_text"] = decimal(fact["machine_hours_text"], language)
        if fact.get("value_text"):
            fact["value_text"] = decimal(fact["value_text"], language)
    for d in shown["deviations"]:
        d["machine"] = name(d["machine"], language)
        for key in ("value_text", "excess_text", "line_speed_text"):
            if d.get(key):
                d[key] = _measure(d[key], language)
        d["band_text"] = _range(d["band_text"], language)
    likely = shown["likely_causes"]
    if likely:
        likely["confidence_text"] = decimal(likely["confidence_text"], language)
        likely["configured_text"] = decimal(f"eingestellt: {likely['confidence_text']}", language)
        if likely["measured"]:
            likely["measured"]["text"] = _measured(likely["measured"], language)
        for cause in likely["causes"]:
            cause["name"] = _cause_name(cause["name"], language)
            cause["failure"] = name(cause["failure"], language)
            cause["stations"] = [name(s, language) for s in cause["stations"]]
    for where in shown["where_to_fix"]:
        for key in ("name", "location", "machine"):
            where[key] = name(where[key], language)
    if shown.get("unfamiliar_pattern"):
        check = shown["unfamiliar_pattern"]
        check["label"], check["text"] = say(check["label"]), say(check["text"])
    forecast = shown.get("forecast")
    if forecast:
        forecast["label_text"] = say(forecast["label_text"])
        forecast["detail_text"] = forecast["detail_text"] and say(forecast["detail_text"])
        for warning in forecast["warnings"]:
            warning["method"] = name(warning["method"], language)
            warning["label_text"] = say(warning["label_text"])
    for case in shown.get("case_matches") or []:
        case["causes"] = [_cause_name(c, language) for c in case["causes"]]
        case["text"] = _case(case, language)
        case["recurrence_text"] = case["recurrence_text"] and say(case["recurrence_text"])
    for episode in shown.get("similar_episodes") or []:
        episode["text"] = say(episode["text"])
    shown["untranslated"] = left
    return shown


# ---- What the read routes show (#96): every text the server writes, in the viewer's language ---------------------

def words(language):
    """The reported states and reporting statuses as shown in `language`, by the code the API keeps."""
    return copy.deepcopy(WORDS[language])


class Sayer:
    """Words server texts in one language and keeps each text it could not, for `untranslated`."""

    def __init__(self, language):
        self.language, self.left = checked_language(language), []

    def __call__(self, text):
        if self.language == "en" or not isinstance(text, str) or not text:
            return text
        left = []
        german = _german(text, left)
        self.left += [piece for piece in left if piece not in self.left]
        return german

    def name(self, text):
        """A name of the simulated cell, or a name config gave (an id-like name stays as it is)."""
        if self.language == "en" or not text or re.fullmatch(r"[\w.-]+", text) and not text[0].isupper():
            return text
        return self(text)

    def at(self, item, *keys):
        """Word the texts at `keys` of `item` (a dict), in place."""
        for key in keys:
            if isinstance(item, dict) and item.get(key):
                item[key] = self(item[key])
        return item

    def done(self, shown):
        shown["language"] = self.language
        if self.language != "en":
            shown["untranslated"] = self.left
        return shown


def _summary(area, say):
    """An area's header, "Packaging 1 Faulted · 4 Running", in the viewer's language."""
    counts = area["summary"].removeprefix(area["name"] + " ").split(" · ")
    shown = [f"{n} {say(word)}" for n, _, word in (count.partition(" ") for count in counts)]
    return f"{say.name(area['name'])} " + " · ".join(shown)


def deviation(item, say):
    """A deviation or health score as shown (`baseline.deviation_view`, `tspulse.health_view`), worded in place."""
    return say.at(item, "label", "short_label", "inference")


def early_warning(item, say):
    """An early warning as shown (`early_warning.warning_view`), worded in place: its labels and the causes named at
    its open (the same names as the card's). Methods and models stay as named (the page keys off them)."""
    for cause in item.get("likely_causes") or []:
        say.at(cause, "name", "failure")
        if isinstance(cause.get("stations"), list):
            cause["stations"] = [say.name(s) for s in cause["stations"]]
    return say.at(item, "label", "short_label", "detail", "cause", "cause_short", "inference")


def live(board, language):
    """The live board (`live_board.live_board`) with every text the server wrote in `language`: names, state and
    status labels, deviations, health scores and early warnings. Codes the page keys off (`reported_state`,
    `reporting_status`, ids, signals, fault codes, a machine's own word) stay as they are. Adds `words` (each state
    and status as shown) and `language`; German also lists `untranslated`, the texts left in English."""
    say = Sayer(language)
    shown = copy.deepcopy(board) if language != "en" else dict(board)
    shown["words"] = words(language)
    if language == "en":
        return say.done(shown)
    say.at(shown.get("episode_links") or {}, "label")
    for outage in shown["not_listening"]:
        say.at(outage, "label")
    for area in shown["areas"]:
        area["summary"] = _summary(area, say)
        area["name"] = say.name(area["name"])
        for line in area["lines"]:
            line["name"] = say.name(line["name"])
    for machine in shown["machines"]:
        machine["name"] = say.name(machine["name"])
        for key in ("area", "line"):
            machine[key] = say.name(machine.get(key))
        if machine.get("place"):
            machine["place"] = " · ".join(say.name(part) for part in machine["place"].split(" · "))
        say.at(machine, "source_label", "label", "reporting_label", "motion_note")
        for segment in machine.get("strip", []):
            say.at(segment, "label", "short_label")
        for item in machine.get("deviations", []):
            deviation(item, say)
        if machine.get("health_score"):
            deviation(machine["health_score"], say)
        if machine.get("early_warning"):
            early_warning(machine["early_warning"], say)
    return say.done(shown)


# The warning-time likely causes' gate and who named a cause (`warning_causes`, `early_warning.warning_view`).
RULE_DE = "Nächster-Fall-Regel"
# A measured share as written, "76.5% (95% CI 70.1–82%)": one pattern; `SHARE_TEXT`, the same without its group
# names, sits inside the longer patterns below (a group name may appear once per pattern).
SHARE = r"(?P<n1>[\d.]+)%(?: \(95% CI (?P<n2>[\d.]+)–(?P<n3>[\d.]+)%\))?"
SHARE_TEXT = re.sub(r"\?P<\w+>", "", SHARE)
SHOWN.update({
    "Warning-time likely causes": "Wahrscheinliche Ursachen zur Warnzeit", "inference": "Inferenz",
    "nearest-match rule (the simple rule)": f"{RULE_DE} (die einfache Regel)",
    "nearest-match rule, the simple rule": f"{RULE_DE}, die einfache Regel", "warning-time model": "Warnzeit-Modell",
    "gradient-boosted trees with class-conditional conformal sets, at the early warning's open":
        "Gradient-Boosting-Bäume mit klassenbedingten konformen Mengen, bei Öffnung der Frühwarnung",
    "Nearest centroid: the known cause whose mean fit incident is closest on the same standardised features "
    "(missing = fit mean), with the same conformal wrapper":
        "Nächster Schwerpunkt: die bekannte Ursache, deren mittlere Trainingsstörung auf denselben standardisierten "
        "Merkmalen am nächsten liegt (fehlend = Trainingsmittel), mit derselben konformen Hülle",
    "Named by the nearest-match rule, the simple rule, while the warning-time model is off. The model is shown only "
    "when it clearly beats the rule on the same held-out incidents (paired test, p < 0.05).":
        f"Genannt von der {RULE_DE}, der einfachen Regel, solange das Warnzeit-Modell aus ist. Das Modell wird erst "
        "gezeigt, wenn es die Regel auf denselben zurückgehaltenen Störungen klar schlägt (gepaarter Test, p < 0,05).",
    "No likely cause named at warning time: there was no evidence to name one from":
        "Zur Warnzeit keine wahrscheinliche Ursache genannt: es gab keine Evidenz, aus der eine zu nennen wäre",
    "none named (unfamiliar pattern)": "keine genannt (unbekanntes Muster)", "not named": "nicht genannt",
    "none tagged for this cause yet": "für diese Ursache noch keine hinterlegt",
})


def _causes(text, say):
    """Known causes joined with " or ", each worded (place · failure)."""
    return " oder ".join(say(name_) for name_ in text.split(" or "))


def _plan(text, say):
    """The SOP to plan: its title as approved (an SOP's own words), or why there is none."""
    return say(text) if text in SHOWN else text


PATTERNS += [
    (r"nearest-match rule \((?P<rule>.+)\), at the early warning's open",
     RULE_DE + " ({rule}), bei Öffnung der Frühwarnung"),
    (SHARE,
     lambda p, say: f"{p['n1']} %" + (f" (95 %-KI {p['n2']}–{p['n3']} %)" if p["n2"] else "")),
    (r"No likely cause named at warning time: the warning-time model is off and has no nearest-match rule "
     r"\((?P<measured>.+)\)",
     f"Zur Warnzeit keine wahrscheinliche Ursache genannt: das Warnzeit-Modell ist aus und hat keine {RULE_DE} "
     "({measured})"),
    (r"No likely cause named at warning time: no warning-time model file is loaded, so the nearest-match rule is "
     r"unavailable too \((?P<reason>.+)\)",
     f"Zur Warnzeit keine wahrscheinliche Ursache genannt: keine Warnzeit-Modelldatei geladen, daher ist auch die "
     f"{RULE_DE} nicht verfügbar ({{reason}})"),
    (r"no warning-time likely-causes model is loaded \(train one with: (?P<raw_command>.+)\)",
     "kein Warnzeit-Modell für wahrscheinliche Ursachen geladen (trainieren mit: {raw_command})"),
    (r"No warning-time likely-causes model in (?P<raw_where>.+); run: (?P<raw_command>.+)",
     "Kein Warnzeit-Modell für wahrscheinliche Ursachen in {raw_where}; ausführen: {raw_command}"),
    (r"The warning-time likely-causes model in (?P<raw_where>.+?) learnt from the (?P<raw_a>\S+) cell's incidents, "
     r"not the (?P<raw_b>\S+) cell's; run: (?P<raw_command>.+)",
     "Das Warnzeit-Modell für wahrscheinliche Ursachen in {raw_where} wurde an Störungen der Zelle {raw_a} gelernt, "
     "nicht an denen der Zelle {raw_b}; ausführen: {raw_command}"),
    (r"The warning-time likely-causes model in (?P<raw_where>.+?) was trained with scikit-learn (?P<raw_a>\S+), not "
     r"(?P<raw_b>\S+); run: (?P<raw_command>.+)",
     "Das Warnzeit-Modell für wahrscheinliche Ursachen in {raw_where} wurde mit scikit-learn {raw_a} trainiert, "
     "nicht {raw_b}; ausführen: {raw_command}"),
    (rf"its top pick, (?P<share1>{SHARE_TEXT}), does not beat the nearest-match rule's (?P<share2>{SHARE_TEXT}) on "
     r"the same (?P<n1>\d+) held-out generated incidents",
     f"sein Top-Treffer, {{share1}}, schlägt den der {RULE_DE}, {{share2}}, auf denselben {{n1}} zurückgehaltenen "
     "generierten Störungen nicht"),
    (rf"its top pick, (?P<share1>{SHARE_TEXT}), is not clearly above the nearest-match rule's "
     rf"(?P<share2>{SHARE_TEXT}) on the same (?P<n1>\d+) held-out generated incidents \((?P<n2>\d+) picked right by "
     r"the model only, (?P<n3>\d+) by the rule only: p = (?P<raw_p>[\d.e-]+), needs below (?P<n4>[\d.]+)\)",
     lambda p, say: f"sein Top-Treffer, {p['share1']}, liegt nicht klar über dem der {RULE_DE}, {p['share2']}, auf "
                    f"denselben {p['n1']} zurückgehaltenen generierten Störungen ({p['n2']} nur vom Modell richtig, "
                    f"{p['n3']} nur von der Regel: p = {decimal(p['raw_p'], 'de')}, nötig unter {p['n4']})"),
    (rf"its measured share listed, (?P<share>{SHARE_TEXT}) on (?P<n1>\d+) held-out generated incidents, is below "
     r"the configured confidence level (?P<n2>[\d.]+)%",
     "sein gemessener Anteil gelistet, {share}, auf {n1} zurückgehaltenen generierten Störungen, liegt unter dem "
     "eingestellten Konfidenzniveau {n2} %"),
    (r"measured on (?P<n1>\d+) held-out generated incidents \(simulated\): top pick (?P<n2>[\d.]+)% vs the "
     r"nearest-match rule's (?P<n3>[\d.]+)%, (?P<n4>[\d.]+)% listed the true cause at the configured (?P<n5>[\d.]+)%",
     f"gemessen an {{n1}} zurückgehaltenen generierten Störungen (simuliert): Top-Treffer {{n2}} % gegenüber {{n3}} % "
     f"der {RULE_DE}, {{n4}} % nannten die wahre Ursache bei eingestellten {{n5}} %"),
    (rf"the simple rule, measured on (?P<n1>\d+) held-out generated incidents \(simulated\): top pick "
     rf"(?P<share1>{SHARE_TEXT}), share listed (?P<share2>{SHARE_TEXT}) at the configured (?P<n2>[\d.]+)%",
     "die einfache Regel, gemessen an {n1} zurückgehaltenen generierten Störungen (simuliert): Top-Treffer "
     "{share1}, Anteil gelistet {share2} bei eingestellten {n2} %"),
    (rf"On: top pick (?P<share1>{SHARE_TEXT}) beats the nearest-match rule's (?P<share2>{SHARE_TEXT}) \(p = "
     r"(?P<raw_p>[\d.e-]+)\), and (?P<n1>[\d.]+)% listed the true cause at the configured (?P<n2>[\d.]+)% \(measured "
     r"on (?P<n3>\d+) held-out generated incidents; simulated, not a real factory\)\.",
     lambda p, say: f"An: Top-Treffer {p['share1']} schlägt {p['share2']} der {RULE_DE} (p = "
                    f"{decimal(p['raw_p'], 'de')}), und {p['n1']} % nannten die wahre Ursache bei eingestellten "
                    f"{p['n2']} % (gemessen an {p['n3']} zurückgehaltenen generierten Störungen; simuliert, keine "
                    "echte Fabrik)."),
    (r"Off: the warning-time model names no likely cause\. Its gate is not met: (?P<raw_reasons>.+?)\. Simulated "
     r"incidents, not a real factory\.(?: (?P<meanwhile>Meanwhile .+))?",
     lambda p, say: "Aus: das Warnzeit-Modell nennt keine wahrscheinliche Ursache. Sein Gate ist nicht erfüllt: "
                    + "; und ".join(say(r) for r in p["raw_reasons"].split("; and ")) + ". Simulierte Störungen, "
                    "keine echte Fabrik." + (" " + p["meanwhile"] if p["meanwhile"] else "")),
    (r"Meanwhile the nearest-match rule names the likely cause at warning time, an inference: (?P<measured>.+)\.",
     f"Inzwischen nennt die {RULE_DE} die wahrscheinliche Ursache zur Warnzeit, eine Inferenz: {{measured}}."),
    (r"Off: warning episodes name no likely cause: (?P<reason>.+)\. The nearest-match rule is unavailable too: it "
     r"comes from the same file\.",
     f"Aus: Warnepisoden nennen keine wahrscheinliche Ursache: {{reason}}. Auch die {RULE_DE} ist nicht verfügbar: "
     "sie stammt aus derselben Datei."),
    (r"Likely causes \(inference, (?P<by>.+?), not a confirmed cause\): (?P<raw_named>.+?) · "
     r"(?P<measured>(?:the simple rule, )?measured on .+?) · SOP to plan: (?P<raw_plan>.+)",
     lambda p, say: f"Wahrscheinliche Ursachen (Inferenz, {p['by']}, keine bestätigte Ursache): "
                    f"{_causes(p['raw_named'], say)} · {p['measured']} · SOP zur Planung: {_plan(p['raw_plan'], say)}"),
    (r"Likely causes \(context, not a confirmed cause\): (?P<raw_named>.+?) · SOP to plan: (?P<raw_plan>.+)",
     lambda p, say: f"Wahrscheinliche Ursachen (Kontext, keine bestätigte Ursache): {_causes(p['raw_named'], say)} "
                    f"· SOP zur Planung: {_plan(p['raw_plan'], say)}"),
    (r"Likely cause: (?P<raw_named>.+?) · SOP to plan: (?P<raw_plan>.+)",
     lambda p, say: f"Wahrscheinliche Ursache: {_causes(p['raw_named'], say)} · SOP zur Planung: "
                    f"{_plan(p['raw_plan'], say)}"),
]


# The team record's texts and the episode views around it (`workflow`, `dashboard.episode_detail`).
SHOWN.update({
    "The early warning forecasts timeouts on this station. A forecast, not a reported state: the machine has not "
    "stopped and reports no fault.":
        "Die Frühwarnung sagt Zeitüberschreitungen an dieser Station voraus. Eine Prognose, kein gemeldeter Zustand: "
        "die Maschine ist nicht stehen geblieben und meldet keine Störung.",
    "The source reported a usable nonzero fault code. Physical cause is unresolved.":
        "Die Quelle meldete einen gültigen Fehlercode ungleich null. Die physische Ursache bleibt ungeklärt.",
    "Collection coverage interrupted": "Erfassung unterbrochen",
    "Read-only model investigation; original factual alert retained.":
        "Nur lesende Modelluntersuchung; die ursprüngliche sachliche Meldung bleibt erhalten.",
    "Observation coverage is missing. Machine behavior during the gap is unknown; this does not establish a machine "
    "stop.": "Beobachtungen fehlen. Das Verhalten der Maschine in der Lücke ist unbekannt; das belegt keinen "
             "Maschinenstillstand.",
    "A new early warning on this station joined the open warning episode.":
        "Eine neue Frühwarnung an dieser Station wurde der offenen Warnepisode zugeordnet.",
    "The station stopped while this warning episode was open: it is now the incident episode. The fault report is "
    "its stop anchor; what it held before the stop stays, marked \"before the stop\".":
        "Die Station blieb stehen, während diese Warnepisode offen war: sie ist jetzt die Störungsepisode. Die "
        "Störmeldung ist ihr Stoppanker; was sie vor dem Stillstand enthielt, bleibt, markiert „vor dem Stillstand“.",
    "An early warning on this station had opened before this stop; it was read after the stop, so nothing was "
    "explained or asked before it.":
        "Vor diesem Stillstand hatte sich an dieser Station eine Frühwarnung geöffnet; sie wurde erst nach dem "
        "Stillstand gelesen, daher wurde vorher nichts erklärt oder gefragt.",
    "Procedure needed: ask the response team to find a suitable approved source. No repair steps have been "
    "generated.": "Anweisung nötig: bitten Sie das Reaktionsteam, eine passende freigegebene Quelle zu finden. Es "
                  "wurden keine Reparaturschritte erzeugt.",
    "Run uv run python -m embodiq setup-model and start the local model runtime, then restart.":
        "Führen Sie uv run python -m embodiq setup-model aus und starten Sie die lokale Modell-Laufzeit, dann neu "
        "starten.",
    # close outcomes as labels (the scorecard's counts), from their codes (`outcomes`)
    **{outcomes.label(code): outcomes.label(code, "de") for code in outcomes.CODES},
    # the forecast's state on a warning episode (`early_warning.EPISODE_STATES`)
    "Forecast holds · the machine may stop": "Prognose hält · die Maschine kann stehen bleiben",
    "Forecast cleared · the episode stays open until a person closes it":
        "Prognose aufgehoben · die Episode bleibt offen, bis eine Person sie schließt",
    "Fault reported · the stop it warned of": "Störung gemeldet · der Stillstand, vor dem sie warnte",
    "Forecast ended · the station stopped": "Prognose beendet · die Station blieb stehen",
    "Forecast ended · reports stopped": "Prognose beendet · Meldungen blieben aus",
    # a stop takeover (ADR 0008)
    "Before the stop": "Vor dem Stillstand", "Asked before the stop": "Vor dem Stillstand gefragt",
    "Warned before this stop": "Vor diesem Stillstand gewarnt",
    "Warning anchor · early warning (inference, not a reported state)":
        "Warnanker · Frühwarnung (Inferenz, kein gemeldeter Zustand)",
    "Stop anchor · fault report (observation)": "Stoppanker · Störmeldung (Beobachtung)",
    # suggested follow-up questions (`follow_up.questions`)
    "What fault code was reported?": "Welcher Fehlercode wurde gemeldet?",
    "When could it stop?": "Wann könnte sie stehen bleiben?",
    "Where should we start fixing?": "Wo sollen wir mit der Behebung beginnen?",
    "Which SOP applies?": "Welche SOP gilt?", "What are the safety steps?": "Welche Sicherheitsschritte gibt es?",
    "How sure is the list of likely causes?": "Wie sicher ist die Liste der wahrscheinlichen Ursachen?",
})

SHOWN["The evidence resembles the known causes' training incidents."] = (
    "Die Evidenz ähnelt den Trainingsstörungen der bekannten Ursachen.")
PATTERNS += [
    (r"Warned (?P<n1>[\d.]+) h ahead", "{n1} h vorher gewarnt"),
    (r"(?P<raw_method>[^·]+?) (?P<n1>[\d.]+) h ahead", "{raw_method} {n1} h vorher"),  # another forecaster, by its name
    (r"How far was (?P<raw_signal>\w+) outside its healthy band\?", "Wie weit lag {raw_signal} außerhalb des "
                                                                    "Normalbands?"),
    (r"Why not (?P<failure>.+)\?", "Warum nicht {failure}?"),
    (r"Likely causes · confidence level (?P<n1>[\d.]+)% \(setting\)",
     "Wahrscheinliche Ursachen · Konfidenzniveau {n1} % (Einstellung)"),
    (r"Measured (?P<n1>[\d.]+)% on (?P<n2>\d+) held-out generated incidents(?: \(95% CI (?P<n3>[\d.]+)–"
     r"(?P<n4>[\d.]+)%\))?: the share whose true known cause was listed at this setting\. Simulated incidents, not "
     r"a real factory\.",
     lambda p, say: f"Gemessen {p['n1']} % an {p['n2']} zurückgehaltenen generierten Störungen"
                    + (f" (95 %-KI {p['n3']}–{p['n4']} %)" if p["n3"] else "")
                    + ": der Anteil, bei dem die wahre bekannte Ursache bei dieser Einstellung gelistet war. Simulierte "
                      "Störungen, keine echte Fabrik."),
]


def back_reference(code, hours, language):
    """A stop's back-reference to a closed warning episode (ADR 0008), worded from its close outcome's `code` and
    the machine `hours` between the close and the stop (None: the close came after the report's time)."""
    outcome, shown = outcomes.in_sentence(code, language), hours is not None and decimal(
        f"{hours:.1f}".removesuffix(".0"), language)
    if language == "de":
        when = "" if hours is None else " vor weniger als 0,1 h" if hours < 0.1 else f" vor {shown} h"
        return f"Eine Warnung an dieser Station wurde{when} als {outcome} geschlossen"
    when = "" if hours is None else " less than 0.1 h earlier" if hours < 0.1 else f" {shown} h earlier"
    return f"A warning on this station was closed as {outcome}{when}"


def outcome_view(outcome, language):
    """A close outcome as shown, worded from its code (the record's stored label is not read)."""
    if outcome and outcome.get("code") in outcomes.WORDS:
        outcome["label"] = outcomes.label(outcome["code"], language)
    return outcome


def closed_note(record, language):
    """A closed warning episode's resolution note, worded from its outcome's code; the person's note as written."""
    outcome = record.get("outcome") or {}
    if outcome.get("code") in outcomes.WORDS and record.get("resolution_note") == outcomes.close_text(
            outcome["code"], outcome.get("note")):
        record["resolution_note"] = outcomes.close_text(outcome["code"], outcome.get("note"), language)
    return record


# The team record's activity (`workflow`, `confirmed_causes`, `watch`): each action code as shown, in German.
ACTIONS = {"detected": "erkannt", "warning joined": "Warnung zugeordnet", "warned": "gewarnt",
           "stopped": "gestoppt", "observed recovery": "Erholung beobachtet", "open": "offen",
           "acknowledged": "quittiert", "resolved": "erledigt", "checklist created": "Checkliste erstellt",
           "checklist step updated": "Checklistenschritt geändert",
           "confirmed cause recorded": "bestätigte Ursache erfasst",
           "confirmed cause corrected": "bestätigte Ursache korrigiert",
           "automatic stop claim": "automatischer Versuch für den Stillstand vorgemerkt"}
RUN_STATUSES = {"queued": "in Warteschlange", "running": "läuft", "completed": "abgeschlossen",
                "failed": "fehlgeschlagen"}


def action_label(action, language):
    """An activity's action code as shown in `language` (the code itself stays for the pages and the stores)."""
    if language == "en" or not action:
        return action
    if action.startswith("investigation "):
        status = action.removeprefix("investigation ")
        return "Untersuchung " + RUN_STATUSES.get(status, status)
    return ACTIONS.get(action, action)


def likely(item, say):
    """A likely-causes view (`likely_causes.likely_causes_view`, or the causes named at a warning's open)."""
    say.at(item, "label", "short_label", "note", "measured_text")
    if item.get("measured"):
        say.at(item["measured"], "text")
    for cause in item.get("causes") or []:
        say.at(cause, "name", "failure")
    if item.get("unfamiliar"):
        say.at(item["unfamiliar"], "label", "text")
    if item.get("gate"):
        gate(item["gate"], say)
    likely_hints(item, say)
    return item


def gate(status, say):
    """The warning-time likely causes' status (`warning_causes.load`)."""
    say.at(status, "short", "short_label", "text", "label", "title", "measured_text", "rule_measured_text")
    status["reasons"] = [say(reason) for reason in status.get("reasons") or []]
    if status.get("by"):
        say.at(status["by"], "label", "phrase", "measured_text", "note")
    return status


def episode_view(view, say):
    """A warning episode's forecast (`early_warning.episode_view`)."""
    say.at(view, "state_label")
    for key in ("opened", "current"):
        if view.get(key):
            early_warning(view[key], say)
    return view


def known(text, say):
    """A text a person may have written (an activity note): worded when it is a server text, else kept as written."""
    left = []
    german = _german(text, left) if say.language != "en" and text else text
    return text if left else german


def episode(detail, language):
    """An incident or warning episode as the workspace shows it (`dashboard.episode_detail`), every text the server
    wrote in `language`. The explanation is already in it (#55); the evidence pack stays as built (English); the
    follow-up answers' frames are `follow_up.framed`'s. People's words (notes, outcome notes) stay as written."""
    say = Sayer(language)
    if language == "en":
        return say.done(detail)
    shown = copy.deepcopy(detail)
    say.at(shown, "title", "summary", "likely_causes_note")
    for key in ("asset_name", "location"):
        shown[key] = say.name(shown.get(key))
    closed_note(shown, language)
    for item in shown.get("activity") or []:
        if item.get("action") == "resolved" and item.get("note") == detail.get("resolution_note"):
            item["note"] = shown["resolution_note"]  # the close, worded from its outcome's code
        else:
            item["note"] = known(item.get("note"), say)
        item["action_label"] = action_label(item.get("action"), language)
    if shown.get("response_plan"):
        say.at(shown["response_plan"], "review_task")
    for cause in shown.get("known_causes") or []:
        say.at(cause, "name")
    for item in shown.get("deviations") or []:
        deviation(item, say)
    if shown.get("health_score"):
        deviation(shown["health_score"], say)
    if shown.get("likely_causes"):
        likely(shown["likely_causes"], say)
    if shown.get("likely_causes_gate") and shown["likely_causes_gate"] is not (shown.get("likely_causes") or {}).get(
            "gate"):  # the same status twice (the causes named at a warning's open carry it): worded once
        gate(shown["likely_causes_gate"], say)
    for outcome in [*(shown.get("outcomes") or []), shown.get("outcome") or {}]:
        outcome_view(outcome, language)
    if shown.get("warning"):
        episode_view(shown["warning"], say)
    if shown.get("early_warning"):
        early_warning(shown["early_warning"], say)
        for item in shown["early_warning"].get("warnings") or []:
            say.at(item, "label", "detail")
            item["method"] = item.get("method") and name(item["method"], language)  # a forecaster, by its name
    if shown.get("warned"):
        say.at(shown["warned"], "label")
        if shown["warned"].get("warning"):
            episode_view(shown["warned"]["warning"], say)
    for anchor in shown.get("anchors") or []:
        say.at(anchor, "label")
    if shown.get("prior_warning"):
        back = shown["prior_warning"]
        outcome_view(back["outcome"], language)
        back["label"] = back_reference(back["outcome"]["code"], back["hours"], language)
    if shown.get("before_stop"):
        say.at(shown["before_stop"], "label")
    if shown.get("investigation"):
        say.at(shown["investigation"], "setup")
        for item in shown["investigation"].get("runs") or []:
            agent_run(item, say)
    if shown.get("case_memory"):
        case_memory(shown["case_memory"], say)
    if shown.get("follow_up"):
        shown["follow_up"]["suggested"] = [say(q) for q in shown["follow_up"]["suggested"]]
        for answer in shown["follow_up"]["answers"]:
            say.at(answer, "mark")
    return say.done(shown)


# The likely causes' hints (`likely_causes`, `unfamiliar`).
SHOWN.update({
    "Compressor header pressure on the air line": "Verteilerdruck am Kompressor der Druckluftleitung",
    "Likely causes · gradient-boosted trees with class-conditional conformal sets":
        "Wahrscheinliche Ursachen · Gradient-Boosting-Bäume mit klassenbedingten konformen Mengen",
    "Unfamiliar pattern · distance to known training incidents, conformal outlier p-value":
        "Unbekanntes Muster · Abstand zu bekannten Trainingsstörungen, konformer Ausreißer-p-Wert",
    "Unfamiliar if the top cause probability is below a threshold (calibrated at the same 1%)":
        "Unbekannt, wenn die höchste Ursachenwahrscheinlichkeit unter einer Schwelle liegt (kalibriert bei "
        "denselben 1 %)",
    "median of the other line speeds' healthy values": "Median der gesunden Werte der anderen Bandgeschwindigkeiten",
})
PATTERNS += [
    (r"Inlet pressure at (?P<machine>.+)", "Eingangsdruck am {machine}"),
    (r"Stroke time on (?P<machine>.+)", "Hubzeit am {machine}"),
    (r"(?P<sensor>.+) is not reported here\. It would tell (?P<raw_pairs>.+)\.",
     lambda p, say: f"{p['sensor']} wird hier nicht gemeldet. Er würde "
                    + ", ".join(" von ".join(say(f) for f in pair.split(" from ")) for pair in p["raw_pairs"].split(", "))
                    + " unterscheiden."),
    (r"No healthy (?P<raw_signal>\w+) reference at (?P<speed>no line speed|[\d.]+ packs/min) for (?P<raw_source>\S+): "
     r"the (?P<used>.+) was used\.",
     lambda p, say: f"Keine gesunde {p['raw_signal']}-Referenz bei "
                    + p["speed"]
                    + f" für {p['raw_source']}: verwendet wurde der {p['used']}."),
    (r"no line speed", "keiner Bandgeschwindigkeit"),
    (r"(?P<n1>[\d.]+) packs/min", "{n1} Packungen/min"),
]


def likely_hints(item, say):
    """The likely causes' places, missing-sensor hints, reference fallbacks and models, worded in place."""
    for cause in item.get("causes") or []:
        if isinstance(cause.get("stations"), list):
            cause["stations"] = [say.name(s) for s in cause["stations"]]
    for sensor in item.get("separating_sensors") or []:
        say.at(sensor, "label", "text")
    for fallback in item.get("reference_fallbacks") or []:
        say.at(fallback, "used", "text")
    say.at(item, "inference")
    say.at(item.get("baseline_causes") or {}, "rule")
    unfamiliar = item.get("unfamiliar") or {}
    say.at(unfamiliar, "inference")
    say.at(unfamiliar.get("baseline") or {}, "rule")
    return item


# The scorecard's labels (`scorecard`): section titles, measure and column labels, and the words its rows hold.
SCORECARD = {
    # section titles
    "Injected faults vs incident episodes": "Eingespeiste Fehler gegenüber Störungsepisoden",
    "Healthy baseline bands and TSPulse side by side": "Normalbänder und TSPulse nebeneinander",
    "Likely causes: known cause listed for each incident episode":
        "Wahrscheinliche Ursachen: bekannte Ursache je Störungsepisode gelistet",
    "Early warning: straight-line trend and Chronos side by side": "Frühwarnung: Geradentrend und Chronos nebeneinander",
    "Incident explanation: local model vs template": "Störungserklärung: lokales Modell gegenüber Vorlage",
    "Follow-up answers: local model vs retrieval": "Rückfrage-Antworten: lokales Modell gegenüber Belegsuche",
    "Case memory: case match for each incident episode": "Fallgedächtnis: Falltreffer je Störungsepisode",
    "Warning episodes: close outcomes beside the simulated false-warning rate":
        "Warnepisoden: Abschlussergebnisse neben der simulierten Fehlwarnrate",
    "Model workers: did each layer run without error?": "Modell-Worker: lief jede Schicht fehlerfrei?",
    "Warning-time likely causes: the nearest-match rule names them until the model clearly beats it":
        f"Wahrscheinliche Ursachen zur Warnzeit: die {RULE_DE} nennt sie, bis das Modell sie klar schlägt",
    # measures and columns
    "Asked": "Gefragt", "Began at": "Begann um", "Began": "Begann", "Case match": "Falltreffer",
    "Causes listed": "Gelistete Ursachen", "Chance threshold (configured)": "Wahrscheinlichkeitsschwelle (eingestellt)",
    "Checks met · local model text": "Prüfungen erfüllt · Text des lokalen Modells",
    "Checks met · template, same episodes": "Prüfungen erfüllt · Vorlage, dieselben Episoden",
    "Checks · local model": "Prüfungen · lokales Modell", "Checks · template": "Prüfungen · Vorlage",
    "Component": "Bauteil", "Confidence level (configured)": "Konfidenzniveau (eingestellt)", "Delay": "Verzögerung",
    "Detected as an incident episode": "Als Störungsepisode erkannt", "Deviation at": "Abweichung um",
    "Deviation": "Abweichung", "Deviations": "Abweichungen", "Early warning": "Frühwarnung",
    "Errors seen": "Gesehene Fehler",
    "Explanations where the template scored higher": "Erklärungen, bei denen die Vorlage besser abschnitt",
    "False deviations": "Falsche Abweichungen", "False unfamiliar flags": "Falsche Markierungen als unbekannt",
    "False-warning budget per healthy hour (configured)": "Fehlwarnbudget je gesunder Stunde (eingestellt)",
    "Fault report": "Störmeldung", "First deviation on": "Erste Abweichung an", "Follow-up answers": "Rückfrage-Antworten",
    "Healthy hours (simulated, this run)": "Gesunde Stunden (simuliert, dieser Lauf)", "Healthy hours": "Gesunde Stunden",
    "Held-out known cause listed (measured)": "Zurückgehalten: bekannte Ursache gelistet (gemessen)",
    "Held-out known cause listed, 95% interval": "Zurückgehalten: bekannte Ursache gelistet, 95 %-Intervall",
    "Held-out incidents (measured)": "Zurückgehaltene Störungen (gemessen)",
    "Held-out share listed (measured)": "Zurückgehalten: Anteil gelistet (gemessen)",
    "Held-out share listed · nearest-match rule (measured)":
        f"Zurückgehalten: Anteil gelistet · {RULE_DE} (gemessen)",
    "Held-out top pick (measured)": "Zurückgehalten: Top-Treffer (gemessen)",
    "Held-out top pick · model": "Zurückgehalten: Top-Treffer · Modell",
    "Held-out top pick · nearest-match rule": f"Zurückgehalten: Top-Treffer · {RULE_DE}",
    "Hits": "Treffer", "Incident episode": "Störungsepisode", "Incident episodes compared": "Verglichene Störungsepisoden",
    "Incident episodes named (trained causes)": "Benannte Störungsepisoden (trainierte Ursachen)",
    "Incident episodes of the unfamiliar cause": "Störungsepisoden der unbekannten Ursache",
    "Incident episodes with no injected fault": "Störungsepisoden ohne eingespeisten Fehler",
    "Incident explanations · episodes × languages": "Störungserklärungen · Episoden × Sprachen",
    "Injected fault": "Eingespeister Fehler", "Injected faults": "Eingespeiste Fehler",
    "Injected faults with a deviation before their incident episode":
        "Eingespeiste Fehler mit einer Abweichung vor ihrer Störungsepisode",
    "Kind": "Art", "Known cause listed": "Bekannte Ursache gelistet", "Known cause": "Bekannte Ursache",
    "Language": "Sprache", "Last error text": "Letzter Fehlertext", "Last error": "Letzter Fehler", "Layer": "Schicht",
    "Lead time": "Vorlaufzeit", "Lead to the stop": "Vorlauf bis zum Stillstand",
    "Likely cause at warning time named by": "Wahrscheinliche Ursache zur Warnzeit genannt von",
    "Likely causes": "Wahrscheinliche Ursachen", "Local model": "Lokales Modell", "Machine": "Maschine",
    "Matched case's fault": "Fehler des getroffenen Falls", "Median lead to the stop": "Medianer Vorlauf bis zum Stillstand",
    "Median warning lead to the stop (from fault reports)":
        "Medianer Warnvorlauf bis zum Stillstand (aus Störmeldungen)",
    "Missed": "Verpasst", "Misses": "Verpasst", "Model time": "Modellzeit",
    "Nearest-centroid baseline": "Nächster-Schwerpunkt-Basis", "Nearest-centroid result": "Ergebnis Nächster Schwerpunkt",
    "Nearest-centroid baseline known cause listed": "Nächster-Schwerpunkt-Basis: bekannte Ursache gelistet",
    "Nearest-centroid baseline misses": "Nächster-Schwerpunkt-Basis: verpasst",
    "Nearest-centroid baseline single cause": "Nächster-Schwerpunkt-Basis: eine Ursache",
    "Nearest-centroid baseline held-out incidents": "Nächster-Schwerpunkt-Basis: zurückgehaltene Störungen",
    "Opened as": "Geöffnet als", "Opened": "Geöffnet", "Paired sign test p": "Gepaarter Vorzeichentest p",
    "Question": "Frage", "Result": "Ergebnis", "Right by the model only": "Nur vom Modell richtig",
    "Right by the rule only": "Nur von der Regel richtig", "Shared credit": "Geteilte Anrechnung", "Shown": "Gezeigt",
    "Signal": "Signal", "Similar episodes": "Ähnliche Episoden", "Single cause": "Eine Ursache", "State": "Zustand",
    "Station": "Station", "Still open": "Noch offen", "Stops (fault reports)": "Stillstände (Störmeldungen)",
    "Stops after a closed warning episode": "Stillstände nach einer geschlossenen Warnepisode",
    "Stops warned only after the stop (early warning read late)":
        "Stillstände, erst nach dem Stillstand gewarnt (Frühwarnung spät gelesen)",
    "Time to deviation": "Zeit bis zur Abweichung", "Time to incident episode": "Zeit bis zur Störungsepisode",
    "Time": "Zeit", "Trained": "Trainiert", "Two or fewer": "Zwei oder weniger", "Unfamiliar catches": "Erkannte Unbekannte",
    "Unfamiliar episodes given a known cause (confident wrong)":
        "Unbekannte Episoden mit einer bekannten Ursache (sicher falsch)",
    "Unfamiliar pattern": "Unbekanntes Muster", "Warned ahead": "Vorher gewarnt",
    "Warned stops (a warning episode was open at the stop)":
        "Gewarnte Stillstände (beim Stillstand war eine Warnepisode offen)",
    "Warning episodes": "Warnepisoden", "Warning-time model shown": "Warnzeit-Modell gezeigt",
    "Workers in error now": "Worker jetzt mit Fehler", "Workers": "Worker", "Would show it": "Würde es zeigen",
    "Written by": "Geschrieben von", "Wrong matches": "Falsche Treffer", "Wrong-match level (setting)":
        "Falschtrefferniveau (Einstellung)", "Distance threshold (calibrated setting)":
        "Abstandsschwelle (kalibrierte Einstellung)", "Recurrence window (setting)": "Wiederkehrfenster (Einstellung)",
    "Recurrence": "Wiederkehr", "Baseline case": "Basis-Fall", "Baseline result": "Basis-Ergebnis",
    "Baseline hits": "Basis-Treffer", "Baseline missed": "Basis verpasst", "Baseline wrong matches":
        "Basis: falsche Treffer", "Baseline: unfamiliar": "Basis: unbekannt",
    "Baseline unfamiliar catches": "Basis: erkannte Unbekannte",
    "Baseline false unfamiliar flags": "Basis: falsche Markierungen als unbekannt",
    "Baseline: unfamiliar episodes given a known cause": "Basis: unbekannte Episoden mit einer bekannten Ursache",
    # words the rows hold
    "Detected": "Erkannt", "Listed": "Gelistet", "Flagged unfamiliar": "Als unbekannt markiert",
    "Unfamiliar pattern caught": "Unbekanntes Muster erkannt", "Named a known cause": "Eine bekannte Ursache genannt",
    "bands": "Bänder", "straight-line trend": "Geradentrend", "English": "Englisch", "German": "Deutsch",
    "running": "läuft", "error": "Fehler", "stopped": "gestoppt", "template": "Vorlage", "model": "Modell",
    "Template (no run in this language)": "Vorlage (kein Lauf in dieser Sprache)",
}
SHOWN.update(SCORECARD)
PATTERNS += [
    (r"Closed · (?P<outcome>.+)", "Geschlossen · {outcome}"),
    (r"Early-warning level · (?P<method>.+) \(configured\)", "Frühwarnstufe · {method} (eingestellt)"),
    (r"False early warnings per healthy hour · (?P<method>.+) \(simulated, this run\)",
     "Falsche Frühwarnungen je gesunder Stunde · {method} (simuliert, dieser Lauf)"),
    (r"False early warnings · (?P<method>.+) \(simulated, this run\)",
     "Falsche Frühwarnungen · {method} (simuliert, dieser Lauf)"),
    (r"False warnings · (?P<method>.+)", "Fehlwarnungen · {method}"),
    (r"Gradual faults warned before their incident episode · (?P<method>.+)",
     "Allmähliche Fehler, vor ihrer Störungsepisode gewarnt · {method}"),
    (r"Median lead time · (?P<method>.+)", "Mediane Vorlaufzeit · {method}"),
    (r"Shown: (?P<raw_name>.+)", "Gezeigt: {raw_name}"),
    (r"Lead time · (?P<method>.+)", "Vorlaufzeit · {method}"),
    (r"Deviation · (?P<method>bands|TSPulse)", "Abweichung · {method}"),
]


def scorecard(card, language):
    """The scorecard (`scorecard.scorecard`) with its titles, measure and column labels in `language`, and the
    words its rows hold (results, machine names, paths) where the glossary has them. Values, ids, injected fault
    names and run facts stay as they are. A section's note is long prose: German lists each one it could not word in
    `untranslated`, left in English."""
    say = Sayer(language)
    if language == "en":
        return say.done(card)
    shown = copy.deepcopy(card)
    for section in shown["sections"]:
        say.at(section, "title", "note")
        for item in [*section.get("measures", []), *section.get("columns", [])]:
            say.at(item, "label")
        for item in section.get("measures", []):
            if isinstance(item.get("value"), str):
                item["value"] = known(item["value"], say)
        for row in section.get("rows", []):
            for key, value in row.items():
                if isinstance(value, str):
                    row[key] = known(value, say)
    return say.done(shown)
SHOWN.update({
    "Healthy baseline: deviations before incident episodes": "Normalbänder: Abweichungen vor Störungsepisoden",
    "TSPulse health score: deviations before incident episodes": "TSPulse-Zustandswert: Abweichungen vor Störungsepisoden",
    "Held-out single cause": "Zurückgehalten: eine Ursache", "Held-out top pick": "Zurückgehalten: Top-Treffer",
    "Held-out unfamiliar catches": "Zurückgehalten: erkannte Unbekannte",
    "Held-out false unfamiliar flags": "Zurückgehalten: falsche Markierungen als unbekannt",
    "Held-out unfamiliar given a known cause (confident wrong)":
        "Zurückgehalten: Unbekannte mit einer bekannten Ursache (sicher falsch)",
    "Held-out two or fewer": "Zurückgehalten: zwei oder weniger", "Held-out known cause listed":
        "Zurückgehalten: bekannte Ursache gelistet", "Held-out top pick · model": "Zurückgehalten: Top-Treffer · Modell",
    "Held-out top pick · nearest-match rule": f"Zurückgehalten: Top-Treffer · {RULE_DE}",
    "listed": "gelistet", "single cause": "eine Ursache", "top pick": "Top-Treffer",
})
PATTERNS += [
    (r"(?P<label>.+), 95% interval", "{label}, 95 %-Intervall"),
    (r"Nearest-centroid baseline held-out (?P<label>listed|single cause|top pick)",
     "Nächster-Schwerpunkt-Basis: zurückgehalten {label}"),
    (r"Warning · (?P<method>straight-line trend|Chronos)", "Warnung · {method}"),
]
SHOWN.update({
    "Held-out unfamiliar incidents (measured)": "Zurückgehaltene unbekannte Störungen (gemessen)",
    "Baseline held-out unfamiliar catches": "Basis zurückgehalten: erkannte Unbekannte",
    "Baseline held-out false unfamiliar flags": "Basis zurückgehalten: falsche Markierungen als unbekannt",
    "Held-out share listed": "Zurückgehalten: Anteil gelistet",
    "Baseline held-out case matches shown": "Basis zurückgehalten: gezeigte Falltreffer",
    "Baseline held-out findable cases found": "Basis zurückgehalten: gefundene auffindbare Fälle",
    "Baseline held-out wrong among shown": "Basis zurückgehalten: falsche unter den gezeigten",
    "Held-out case matches shown (measured)": "Zurückgehalten: gezeigte Falltreffer (gemessen)",
    "Held-out findable cases found (measured)": "Zurückgehalten: gefundene auffindbare Fälle (gemessen)",
    "Held-out wrong among shown (measured)": "Zurückgehalten: falsche unter den gezeigten (gemessen)",
    "Wrong-match level reached on calibration": "Bei der Kalibrierung erreichtes Falschtrefferniveau",
})

# The scorecard's section notes (long prose) and the words its measures and rows hold (#104).
SCORECARD_NOTES = {
    "Machine hours at an incident episode are converted from its receive time with the run's time compression.":
        "Maschinenstunden bei einer Störungsepisode werden aus ihrer Empfangszeit mit der Zeitraffung des Laufs "
        "umgerechnet.",
    "Lead time is machine hours from when the first deviation was declared (the report that made it a deviation, so "
    "from when it could be shown live, not its first report outside healthy) to the incident episode. A false "
    "deviation is one no injected fault explains: not on the fault's station or its air line, or not while the "
    "fault acted.":
        "Vorlaufzeit sind Maschinenstunden ab der Erklärung der ersten Abweichung (die Meldung, die sie zur "
        "Abweichung machte, also ab dem Zeitpunkt, ab dem sie live gezeigt werden konnte, nicht ihre erste Meldung "
        "außerhalb des Normalbands) bis zur Störungsepisode. Eine falsche Abweichung ist eine, die kein eingespeister "
        "Fehler erklärt: nicht an der Station des Fehlers oder ihrer Druckluftleitung, oder nicht während der Fehler "
        "wirkte.",
    "The confidence level is a setting (configured); the held-out values are measured on the model's own simulated "
    "test incidents (generated, never trained or calibrated on), at the configured confidence level, with 95% "
    "intervals. Known-cause shares count trained known causes only (A-D). Unfamiliar catches count the untrained "
    "one (E); an E episode given a known cause instead counts as confident wrong. The baseline is a simpler "
    "unfamiliar rule scored on the same incidents: unfamiliar if the top cause probability is below a threshold. "
    "The nearest-centroid baseline is a simpler cause model on the same features, the same played-run split and the "
    "same conformal wrapper, scored on the same episodes and held-out incidents. Both baselines are shown only; they "
    "never change what is listed.":
        "Das Konfidenzniveau ist eine Einstellung (eingestellt); die zurückgehaltenen Werte sind an den eigenen "
        "simulierten Teststörungen des Modells gemessen (generiert, nie zum Training oder zur Kalibrierung genutzt), "
        "beim eingestellten Konfidenzniveau, mit 95 %-Intervallen. Anteile bekannter Ursachen zählen nur trainierte "
        "bekannte Ursachen (A-D). Erkannte Unbekannte zählen die untrainierte (E); eine E-Episode, die stattdessen "
        "eine bekannte Ursache bekommt, zählt als sicher falsch. Die Basis ist eine einfachere Regel für unbekannte "
        "Muster, auf denselben Störungen bewertet: unbekannt, wenn die höchste Ursachenwahrscheinlichkeit unter einer "
        "Schwelle liegt. Die Nächster-Schwerpunkt-Basis ist ein einfacheres Ursachenmodell auf denselben Merkmalen, "
        "derselben Aufteilung der gespielten Läufe und derselben konformen Hülle, bewertet auf denselben Episoden und "
        "zurückgehaltenen Störungen. Beide Basen werden nur gezeigt; sie ändern nie, was gelistet ist.",
    "Same injected faults, same incident episodes, same rules for lead time and false deviations.":
        "Dieselben eingespeisten Fehler, dieselben Störungsepisoden, dieselben Regeln für Vorlaufzeit und falsche "
        "Abweichungen.",
    "Same run, same incident episodes, same rules. Lead time is machine hours from a method's first early warning "
    "on a station the fault acts on to the incident episode. Only a gradual fault (A, C, a slow D) can be warned "
    "of; B and E give no advance warning. A warning no gradual fault explains is a false warning. The chance "
    "threshold is the configured setting, not a measured calibration.":
        "Derselbe Lauf, dieselben Störungsepisoden, dieselben Regeln. Vorlaufzeit sind Maschinenstunden von der "
        "ersten Frühwarnung einer Methode an einer Station, auf die der Fehler wirkt, bis zur Störungsepisode. Nur "
        "vor einem allmählichen Fehler (A, C, ein langsamer D) kann gewarnt werden; B und E erlauben keine "
        "Vorwarnung. Eine Warnung, die kein allmählicher Fehler erklärt, ist eine Fehlwarnung. Die "
        "Wahrscheinlichkeitsschwelle ist die Einstellung (eingestellt), keine gemessene Kalibrierung.",
    "Same evidence packs, same checks (#53's score: sections, citations, nothing unsupported, no causal wording, "
    "likely causes, confidence labelled, where to fix, SOP, steps verbatim). The template meets them by "
    "construction; it is the yardstick. A model text rejected by the check is scored but never shown. A real model "
    "answering is not evidence of quality. One row per episode and language (English, German): the same checks in "
    "each language. The checks are rules, not a reading: no person has rated the text in either language.":
        "Dieselben Evidenzpakete, dieselben Prüfungen (Bewertung aus #53: Abschnitte, Belege, nichts Unbelegtes, "
        "keine kausale Formulierung, wahrscheinliche Ursachen, Konfidenz gekennzeichnet, wo zu beheben ist, SOP, "
        "Schritte wörtlich). Die Vorlage erfüllt sie per Konstruktion; sie ist der Maßstab. Ein von der Prüfung "
        "abgelehnter Modelltext wird bewertet, aber nie gezeigt. Dass ein echtes Modell antwortet, ist kein "
        "Qualitätsnachweis. Eine Zeile je Episode und Sprache (Englisch, Deutsch): dieselben Prüfungen in jeder "
        "Sprache. Die Prüfungen sind Regeln, keine Lektüre: keine Person hat den Text in einer der Sprachen bewertet.",
    "Each answer is checked like the incident explanation. A rejected model answer is never shown; the retrieval "
    "baseline (the evidence pack's own lines that share words with the question) is shown instead. Model vs "
    "retrieval on a fixed question set: scripts/follow-up-bench.py.":
        "Jede Antwort wird wie die Störungserklärung geprüft. Eine abgelehnte Modellantwort wird nie gezeigt; "
        "stattdessen wird die Belegsuche-Basis gezeigt (die eigenen Zeilen des Evidenzpakets, die Wörter mit der "
        "Frage teilen). Modell gegenüber Belegsuche auf einem festen Fragensatz: scripts/follow-up-bench.py.",
    "The distance threshold, its wrong-match level and the recurrence window are settings (calibrated or "
    "configured). The held-out values are measured on the backend's own generated test incidents, not on this run, "
    "each against 8 random earlier episodes on its station. A Hit means the matched case's injected fault had the "
    "same cause; the case's confirmed cause is what the team recorded. The baseline rule is scored on the same "
    "episodes and is shown only.":
        "Die Abstandsschwelle, ihr Falschtrefferniveau und das Wiederkehrfenster sind Einstellungen (kalibriert oder "
        "eingestellt). Die zurückgehaltenen Werte sind an den eigenen generierten Teststörungen des Backends "
        "gemessen, nicht an diesem Lauf, jede gegen 8 zufällige frühere Episoden an ihrer Station. Ein Treffer "
        "heißt, der eingespeiste Fehler des getroffenen Falls hatte dieselbe Ursache; die bestätigte Ursache des "
        "Falls ist das, was das Team aufgezeichnet hat. Die Basisregel wird auf denselben Episoden bewertet und nur "
        "gezeigt.",
    "Close outcomes are recorded by people, counted when this page is read; a warning episode that became the "
    "incident episode when its station stopped counts with the stops, once. The false early warnings per healthy "
    "hour are simulated, measured on this run against its injected or recorded faults: healthy hours are machine "
    "hours outside every fault's time, a false warning one that opened in them. The level and the budget are "
    "settings (configured); nothing is retuned from the outcomes.":
        "Abschlussergebnisse werden von Personen aufgezeichnet und beim Lesen dieser Seite gezählt; eine Warnepisode, "
        "die beim Stillstand ihrer Station zur Störungsepisode wurde, zählt bei den Stillständen, einmal. Die "
        "falschen Frühwarnungen je gesunder Stunde sind simuliert, an diesem Lauf gegen seine eingespeisten oder "
        "aufgezeichneten Fehler gemessen: gesunde Stunden sind Maschinenstunden außerhalb der Zeit jedes Fehlers, "
        "eine Fehlwarnung ist eine, die sich in ihnen öffnete. Die Stufe und das Budget sind Einstellungen "
        "(eingestellt); aus den Ergebnissen wird nichts nachjustiert.",
    "One server thread per layer. An error is also logged with its traceback; the worker keeps trying, so an error "
    "that cleared shows its count and last time.":
        "Ein Server-Thread je Schicht. Ein Fehler wird auch mit seinem Traceback protokolliert; der Worker versucht "
        "es weiter, daher zeigt ein behobener Fehler seine Anzahl und letzte Zeit.",
}
SHOWN.update(SCORECARD_NOTES)
SHOWN.update({
    # measures' and rows' words (`scorecard`)
    "On": "An", "Off": "Aus", "Yes": "Ja", "No": "Nein", "No (unfamiliar)": "Nein (unbekannt)",
    "not run: not set up, straight-line trend only": "nicht gelaufen: nicht eingerichtet, nur Geradentrend",
    "did not calibrate": "nicht kalibriert", "None reach the confidence level": "Keine erreicht das Konfidenzniveau",
    "None (unfamiliar)": "Keine (unbekannt)", "Hit": "Treffer", "Miss": "Verpasst", "Wrong match": "Falscher Treffer",
    "Advance warning possible (gradual)": "Vorwarnung möglich (allmählich)",
    # case memory's backend (`scorecard.case_memory_section`)
    "Backend": "Backend", "Backend fallback": "Backend-Ersatz",
    "Uncalibrated backend best calibration wrong share":
        "Nicht kalibriertes Backend: bester Falschanteil bei der Kalibrierung",
    "Uncalibrated backend calibration pairs": "Nicht kalibriertes Backend: Kalibrierpaare",
    "Uncalibrated backend distance threshold": "Nicht kalibriertes Backend: Abstandsschwelle",
    "Uncalibrated backend held-out case matches shown (measured)":
        "Nicht kalibriertes Backend: zurückgehalten gezeigte Falltreffer (gemessen)",
    "Uncalibrated backend held-out wrong among shown (measured)":
        "Nicht kalibriertes Backend: zurückgehalten falsche unter den gezeigten (gemessen)",
    "Uncalibrated backend held-out findable cases found (measured)":
        "Nicht kalibriertes Backend: zurückgehalten gefundene auffindbare Fälle (gemessen)",
    # the model workers' layers (`workers`)
    "Healthy baseline bands": "Normalbänder", "Incident explanation": "Störungserklärung",
    "Case memory": "Fallgedächtnis", "TSPulse health score": "TSPulse-Zustandswert",
})
SHOWN.update({"deviation": "Abweichung", "early warning": "Frühwarnung"})  # a recorded-fault section's noun
# The physics cell's recorded faults (② out of spec, ③ stop) scored by the final rules (`scorecard.stop_episode_section`)
# and the stops beside the warning outcomes (`scorecard.stop_rows`). German says "bis", never an arrow.
SPEC_STOP = "② außerhalb der Spezifikation bis ③ Stillstand"
SHOWN.update({
    "deviations": "Abweichungen", "early warnings": "Frühwarnungen", "Early warnings": "Frühwarnungen",
    "False early warnings": "Falsche Frühwarnungen",
    "Recorded faults vs healthy-bands deviations (② out of spec → ③ stop)":
        f"Aufgezeichnete Fehler gegenüber Abweichungen der Normalbänder ({SPEC_STOP})",
    "Recorded faults vs early warnings, every method (② out of spec → ③ stop)":
        f"Aufgezeichnete Fehler gegenüber Frühwarnungen, jede Methode ({SPEC_STOP})",
    "Recorded faults": "Aufgezeichnete Fehler", "Recorded fault": "Aufgezeichneter Fehler",
    "Stops scored (② out of spec → ③ stop)": f"Bewertete Stillstände ({SPEC_STOP})",
    "sudden (② = ③, no lead possible)": "plötzlich (② = ③, kein Vorlauf möglich)",
    "Hits another recorded fault's time also holds":
        "Treffer, die auch in die Zeit eines anderen aufgezeichneten Fehlers fallen",
    "Out of spec, no stop in the run": "Außerhalb der Spezifikation, kein Stillstand im Lauf",
    "Not detectable with these sensors": "Mit diesen Sensoren nicht erkennbar",
    "Onset": "Beginn", "② → ③ band": "Band ② bis ③", "② out of spec": "② außerhalb der Spezifikation",
    "③ stop": "③ Stillstand",
    "Miss (sudden: ② = ③, no window)": "Verpasst (plötzlich: ② = ③, kein Fenster)", "Not detectable": "Nicht erkennbar",
    "Not out of spec in the run": "Im Lauf nicht außerhalb der Spezifikation",
    "Not scored (cut by the split)": "Nicht bewertet (durch die Aufteilung abgeschnitten)",
    "Not scored (no observations in it)": "Nicht bewertet (keine Beobachtungen darin)",
    "event at a set hour": "Ereignis zu einer festen Stunde", "wear from a starting age": "Verschleiß ab einem Anfangsalter",
    "sudden (② = ③)": "plötzlich (② = ③)", "under 8 h": "unter 8 h", "8 to 24 h": "8 bis 24 h", "over 24 h": "über 24 h",
    "Warning episode open at the stop (the same record)": "Warnepisode beim Stillstand offen (derselbe Datensatz)",
    "Early warning read only after the stop (no warning episode was open)":
        "Frühwarnung erst nach dem Stillstand gelesen (keine Warnepisode war offen)",
    "Warning episode closed before the stop": "Warnepisode vor dem Stillstand geschlossen",
    "No early warning": "Keine Frühwarnung",
})
PATTERNS += [
    (r"(?P<n1>\d+) of (?P<n2>\d+)", "{n1} von {n2}"),
    (r"Uncalibrated backend: (?P<title>.+)", "Nicht kalibriertes Backend: {title}"),
    (r"Recorded faults vs (?P<plural>deviations|early warnings) \(② out of spec → ③ stop\)",
     "Aufgezeichnete Fehler gegenüber {plural} (" + SPEC_STOP + ")"),
    (r"False (?P<plural>deviations|early warnings) before ② out of spec \(real wear seen early\)",
     "Falsche {plural} vor ② außerhalb der Spezifikation (realer Verschleiß früh gesehen)"),
    (r"False (?P<plural>deviations|early warnings) while a part was out of spec, no stop following",
     "Falsche {plural}, während ein Teil außerhalb der Spezifikation war, ohne folgenden Stillstand"),
    (r"First (?P<noun>deviation|early warning)", "Erste {noun}"),
    (r"No: (?P<short>.+)", "Nein: {short}"),
    (r"No advance warning possible \((?P<raw_kind>\w+)\)", "Keine Vorwarnung möglich ({raw_kind})"),
    (r"(?P<status>.+?) The model is measured on its own held-out generated incidents, each snapshot taken when its "
     r"early warning opened; the rule is scored on the same incidents with the same conformal wrapper\.",
     "{status} Das Modell wird an seinen eigenen zurückgehaltenen generierten Störungen gemessen, jede "
     "Momentaufnahme bei Öffnung ihrer Frühwarnung; die Regel wird auf denselben Störungen mit derselben konformen "
     "Hülle bewertet."),
    (r"Real analogue \(a public dataset replayed from files\), not a simulated cell and not a factory\. A "
     r"(?P<noun>deviation|early warning) counts from when it could first be shown\. Recorded faults of other kinds "
     r"are context only\.",
     "Reales Analogon (ein öffentlicher Datensatz, aus Dateien abgespielt), keine simulierte Zelle und keine Fabrik. "
     "Eine {noun} zählt ab dem Zeitpunkt, ab dem sie zuerst gezeigt werden konnte. Aufgezeichnete Fehler anderer "
     "Art sind nur Kontext."),
    (r"Simulated physics cell, not a real machine\. A (?P<noun>deviation|early warning) counts from when it could "
     r"first be shown, on the sources the recorded fault acts on\. Hit: inside ② out of spec → ③ stop \(lead to "
     r"③\)\. Miss: a stop with none inside; a sudden fault \(② = ③\) is a miss with no lead possible\. Every "
     r"(?P<noun2>deviation|early warning) in no stop window is false, also one before a part's ② \(real wear seen "
     r"early\)\. Not detectable and out-of-spec-without-a-stop faults are counted apart, never scored\.",
     "Simulierte Physikzelle, keine reale Maschine. Eine {noun} zählt ab dem Zeitpunkt, ab dem sie zuerst gezeigt "
     "werden konnte, an den Quellen, auf die der aufgezeichnete Fehler wirkt. Treffer: zwischen ② außerhalb der "
     "Spezifikation und ③ Stillstand (Vorlauf bis ③). Verpasst: ein Stillstand ohne eine dazwischen; ein plötzlicher "
     "Fehler (② = ③) ist verpasst, ohne möglichen Vorlauf. Jede {noun2} außerhalb jedes Stillstandsfensters ist "
     "falsch, auch eine vor dem ② eines Teils (realer Verschleiß früh gesehen). Nicht erkennbare Fehler und Fehler "
     "außerhalb der Spezifikation ohne Stillstand werden getrennt gezählt, nie bewertet."),
]


def listing(view, language):
    """The workspace's records (`workflow.view`): each incident and warning episode's title, summary, machine and
    place, a warning episode's forecast state, and each notification's title and summary in `language`."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(view))
    shown = copy.deepcopy(view)
    for record in [*shown.get("incidents", []), *shown.get("warnings", [])]:
        say.at(record, "title", "summary")
        say.at(record.get("warned_by") or {}, "title")  # a taken-over warning episode's title
        for key in ("asset_name", "location"):
            record[key] = say.name(record.get(key))
        if record.get("forecast"):
            say.at(record["forecast"], "label")
        outcome_view(record.get("outcome"), language)
        closed_note(record, language)
    for notification in shown.get("notifications", []):
        say.at(notification, "title", "summary")
    return say.done(shown)


# The recorded evidence's labels (`/evidence`: `investigation`, `robot_store`, `publish_gate`, `timeline`, `rules`).
SHOWN.update({
    "collector receive / diagnostic time": "Empfangszeit des Collectors / Zeit seiner Statusmeldung",
    "Recorded evidence does not establish current collector or machine health.":
        "Aufgezeichnete Evidenz belegt nicht den aktuellen Zustand von Collector oder Maschine.",
    "Interruption boundaries are detection times, not exact physical event times.":
        "Unterbrechungsgrenzen sind Erkennungszeiten, keine genauen physischen Ereigniszeiten.",
    "Subscription restoration is not proof of complete observation coverage.":
        "Eine wiederhergestellte Subscription beweist keine lückenlose Beobachtung.",
    "Collector status unavailable": "Erfassungsstatus nicht verfügbar",
    "Connection lost (reported)": "Verbindung verloren (gemeldet)", "Collector stopped (reported)":
        "Collector gestoppt (gemeldet)", "Connected (monitored)": "Verbunden (überwacht)",
    "Awaiting subscription monitoring": "Warte auf Subscription-Überwachung",
    "Collector status out of date": "Erfassungsstatus veraltet", "Unknown": "Unbekannt",
    "Fault reported": "Störung gemeldet", "Running (reported)": "Läuft (gemeldet)",
    "Stopped (reported)": "Gestoppt (gemeldet)",
    "Reported state; a stopped report alone does not establish failure.":
        "Gemeldeter Zustand; eine Stopp-Meldung allein belegt keinen Ausfall.",
    "A reported fault does not identify its physical cause.":
        "Eine gemeldete Störung benennt nicht ihre physische Ursache.",
    "A reported fault does not identify its physical cause. Running state is unknown because its report is "
    "missing, ambiguous or unusable.":
        "Eine gemeldete Störung benennt nicht ihre physische Ursache. Der Laufzustand ist unbekannt: seine "
        "Meldung fehlt, ist mehrdeutig oder unbrauchbar.",
    "No usable monitored session": "Keine brauchbare überwachte Sitzung",
    "Multiple signal identities require review": "Mehrere Signalidentitäten müssen geprüft werden",
    "Bad, uncertain or missing values require review": "Schlechte, unsichere oder fehlende Werte müssen geprüft werden",
    "Fault code value requires review": "Fehlercode-Wert muss geprüft werden",
    "Awaiting usable machine data from this subscription": "Warte auf brauchbare Maschinendaten dieser Subscription",
    "Running value requires review": "Laufwert muss geprüft werden",
    "Robot collection gap: reports unavailable (robot death reported)":
        "Erfassungslücke Roboter: Meldungen nicht verfügbar (Robot Death gemeldet)",
    "Robot collection gap: reports missed (Sparkplug sequence gap)":
        "Erfassungslücke Roboter: Meldungen verpasst (Sparkplug-Sequenzlücke)",
    "Robot collection gap: reports not interpretable (no valid birth)":
        "Erfassungslücke Roboter: Meldungen nicht auswertbar (keine gültige Birth)",
    "Collection gap: Embodiq stopped listening (collector interruption, not a robot event)":
        "Erfassungslücke: Embodiq hat aufgehört zuzuhören (Unterbrechung des Collectors, kein Roboterereignis)",
    "Collection gap: Embodiq was not listening (collector stopped on purpose, not a robot event)":
        "Erfassungslücke: Embodiq hat nicht zugehört (Collector absichtlich gestoppt, kein Roboterereignis)",
    "Collection gap: coverage unknown since last activity (Embodiq stopped without recording a stop; not a robot "
    "event)": "Erfassungslücke: Erfassung seit der letzten Aktivität unbekannt (Embodiq stoppte, ohne einen Stopp "
              "aufzuzeichnen; kein Roboterereignis)",
    "Missing robot reports do not establish a robot fault or stop.":
        "Fehlende Robotermeldungen belegen keine Roboterstörung und keinen Stillstand.",
    "Embodiq's own broker connection was lost; the robot may have kept reporting. This is Embodiq not listening, "
    "not a robot state.": "Embodiqs eigene Broker-Verbindung ging verloren; der Roboter hat womöglich weiter "
                          "gemeldet. Das heißt, Embodiq hat nicht zugehört; es ist kein Roboterzustand.",
    "Embodiq was stopped; the robot may have kept reporting. Reports it held and sent later arrive late and do not "
    "fill this gap.": "Embodiq war gestoppt; der Roboter hat womöglich weiter gemeldet. Meldungen, die er hielt und "
                      "später sendete, kommen verspätet an und füllen diese Lücke nicht.",
    "Embodiq's previous session ended without recording a stop (for example a crash). Coverage is unknown from its "
    "last recorded activity until this start; late reports do not fill this gap.":
        "Embodiqs vorige Sitzung endete, ohne einen Stopp aufzuzeichnen (zum Beispiel ein Absturz). Die Erfassung "
        "ist von ihrer letzten aufgezeichneten Aktivität bis zu diesem Start unbekannt; verspätete Meldungen füllen "
        "diese Lücke nicht.",
    "Device command (DCMD) could control machinery": "Gerätebefehl (DCMD) könnte Maschinen steuern",
    "NCMD other than a single Node Control/Rebirth=true could control machinery":
        "Ein NCMD außer einem einzelnen Node Control/Rebirth=true könnte Maschinen steuern",
    "arrived late": "kam verspätet", "time not verified": "Zeit nicht geprüft",
    "Ordered by Embodiq collector receive time (the only clock shared by both sources).":
        "Geordnet nach der Empfangszeit des Embodiq-Collectors (die einzige Uhr, die beide Quellen teilen).",
    "No causal link established; robot times are publisher-asserted.":
        "Kein ursächlicher Zusammenhang belegt; Roboterzeiten sind vom Sender behauptet.",
    "Received: Embodiq collector clock. Source/server timestamps: as reported by the OPC UA server, when provided.":
        "Empfangen: Uhr des Embodiq-Collectors. Quell-/Serverzeitstempel: wie vom OPC-UA-Server gemeldet, falls "
        "vorhanden.",
    "Received: Embodiq collector clock. Payload time: publisher-asserted, the robot's own claim, not verified.":
        "Empfangen: Uhr des Embodiq-Collectors. Payload-Zeit: vom Sender behauptet, die eigene Angabe des Roboters, "
        "nicht geprüft.",
    "Downstream blocked (simulator rule)": "Nachfolger blockiert (Simulatorregel)",
    "Command / feedback mismatch (simulator rule)": "Befehl / Rückmeldung widersprüchlich (Simulatorregel)",
    # the declared simulator rules' details (`rules`): a rule incident's summary and its explanation on /evidence
    "Reported downstream unavailability and stopped state are consistent with the declared simulator interlock. "
    "These are separate reports, not an atomic snapshot or proof of a physical cause.":
        "Gemeldete Nichtverfügbarkeit des Nachfolgers und gestoppter Zustand passen zur deklarierten "
        "Simulatorverriegelung. Es sind getrennte Meldungen, keine atomare Momentaufnahme und kein Beleg für eine "
        "physische Ursache.",
    "A run command is reported with MotorFeedback=false and Running=false after the declared two-second "
    "receive-time settling window. The exact physical cause is unknown; these separate reports do not establish an "
    "atomic snapshot or a mechanical failure.":
        "Ein Laufbefehl wird mit MotorFeedback=false und Running=false gemeldet, nach dem deklarierten "
        "Beruhigungsfenster von zwei Sekunden Empfangszeit. Die genaue physische Ursache bleibt unbekannt; diese "
        "getrennten Meldungen belegen weder eine atomare Momentaufnahme noch einen mechanischen Ausfall.",
    "Collector monitoring record; not an additional machine observation.":
        "Monitoring-Eintrag des Collectors; keine zusätzliche Maschinenbeobachtung.",
    "Subscription session changed; counter continuity unverified":
        "Subscription-Sitzung gewechselt; Zählerkontinuität nicht geprüft",
    "Parcel counter decreased/reset; no negative throughput inferred":
        "Paketzähler gesunken/zurückgesetzt; kein negativer Durchsatz abgeleitet",
    # the team record's recovery notes (`workflow`)
    "Usable zero fault code reported": "Gültiger Fehlercode null gemeldet",
    "Subscription restored; earlier gap remains unknown. Usable reports are required for present machine state.":
        "Subscription wiederhergestellt; die frühere Lücke bleibt unbekannt. Für den aktuellen Maschinenzustand sind "
        "gültige Meldungen nötig.",
    "Usable counter-evidence no longer matches the declared rule. Physical cause and response outcome remain "
    "unresolved.": "Gültige Gegenevidenz passt nicht mehr zur deklarierten Regel. Physische Ursache und Ergebnis der "
                   "Reaktion bleiben ungeklärt.",
})
PATTERNS += [
    (r"(?P<why>.+) is not in the configured publish allowlist", "{why} steht nicht auf der eingestellten "
                                                                "Veröffentlichungs-Positivliste"),
    (r"time not verified, arrived (?P<raw_at>[\d:]+)", "Zeit nicht geprüft, angekommen {raw_at}"),
]


def evidence(payload, language):
    """The recorded evidence (`dashboard.evidence`) with its server-written labels in `language`: limitations,
    collection and machine labels, gap labels and caveats, refused publications, late reports, rule explanations.
    What machines and collectors reported (rows, values, diagnostics) stays exactly as recorded."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(payload))
    shown = copy.deepcopy(payload)
    investigation = shown.get("investigation") or {}
    say.at(investigation.get("window") or {}, "clock")
    investigation["limitations"] = [say(text) for text in investigation.get("limitations") or []]
    for source in investigation.get("sources") or []:
        for item in [*(source.get("explanations") or []), *(source.get("counter_events") or [])]:
            say.at(item, "label", "detail", "timing_basis")
    for source in (shown.get("live") or {}).get("sources") or []:
        say.at(source.get("collection") or {}, "label")
        say.at(source.get("machine") or {}, "label", "detail")
    for gap in (shown.get("robot_coverage") or {}).get("gaps") or []:
        say.at(gap, "label", "detail")
    for publication in shown.get("outgoing_publications") or []:
        say.at(publication, "refusal_reason")
    for report in shown.get("late_reports") or []:
        say.at(report, "label", "time_label")
    return say.done(shown)


def timeline(payload, language):
    """The combined timeline (`timeline.combined_timeline`): its order, caveats and source labels in `language`;
    each entry's summary (what the machine reported) as recorded."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(payload))
    shown = copy.deepcopy(payload)
    say.at(shown, "order", "caveat")
    for entry in shown.get("entries") or []:
        say.at(entry, "source_label", "time_semantics", "caveat")
    return say.done(shown)


# Investigate (`investigate`): one change, its lanes, and what else changed close in time.
SHOWN.update({
    "Close in time; cause not established.": "Zeitlich nah; Ursache nicht belegt.",
    "by arrival (Embodiq receive time)": "nach Ankunft (Empfangszeit von Embodiq)",
    "robot time unverified": "Roboterzeit nicht geprüft",
    # a machine-side gap's kind (`live_board.GAP_WORDS`)
    "robot death reported": "Robot Death gemeldet", "reports missed (sequence gap)": "Meldungen verpasst (Sequenzlücke)",
    "no valid birth": "keine gültige Birth", "connection lost": "Verbindung verloren",
})
PATTERNS += [
    (r"(?P<raw_sign>[+−]?)(?P<n1>[\d.]+) s by arrival", "{raw_sign}{n1} s nach Ankunft"),
    (r"Silent · (?P<kind>.+) (?P<raw_from>[\d:]+)–(?P<until>[\d:]+|now)", "Stumm · {kind} {raw_from}–{until}"),
]


def investigate(view, language):
    """The view of one change (`investigate.investigate`) with the server's words in `language`: names, state and
    gap labels, offsets by arrival and their notes, late and raw reports' labels. States, fault codes, times and
    offsets in seconds stay."""
    say = Sayer(language)
    if language == "en":
        shown = dict(view)
        if shown.get("reports"):
            shown["reports"] = _reports(dict(shown["reports"]), say)
        return say.done(shown)
    shown = copy.deepcopy(view)
    machine = shown.get("machine") or {}
    machine["name"] = say.name(machine.get("name"))
    for key in ("area", "line"):
        machine[key] = say.name(machine.get(key))
    if machine.get("place"):
        machine["place"] = " · ".join(say.name(part) for part in machine["place"].split(" · "))
    say.at(machine, "source_label", "label", "reporting_label")
    say.at(shown.get("selected") or {}, "label")
    lanes = shown.get("lanes") or {}
    for segment in [*lanes.get("reported_state", []), *lanes.get("gaps", [])]:
        say.at(segment, "label", "short_label")
    close = shown.get("close_in_time") or {}
    say.at(close, "caveat", "order")
    for neighbour in close.get("neighbours") or []:
        neighbour["name"], neighbour["area"] = say.name(neighbour.get("name")), say.name(neighbour.get("area"))
        say.at(neighbour, "source_label", "label", "offset", "time_note")
    for row in (close.get("zoom") or {}).get("machines") or []:
        row["name"] = say.name(row.get("name"))
        for segment in row.get("segments") or []:
            say.at(segment, "label", "short_label")
    for late in lanes.get("late_reports") or []:
        say.at(late, "label")
    say.at(shown.get("late_reports") or {}, "notice")
    if shown.get("reports"):
        _reports(shown["reports"], say)
    return say.done(shown)


# The Workspace's own read routes (#100): the recorded source events (`workspace.recorded_workspace`) and the
# configured assets of the overview (`workspace.operations_overview`).
SHOWN.update({
    # recorded source events
    "Machine behavior is unknown during this collection gap.":
        "Das Verhalten der Maschine ist während dieser Erfassungslücke unbekannt.",
    "Missing coverage does not establish a machine stop or failure.":
        "Fehlende Erfassung belegt weder einen Maschinenstillstand noch einen Ausfall.",
    "Reports during the gap are unavailable; restoration does not fill it.":
        "Meldungen aus der Lücke fehlen; die Wiederherstellung füllt sie nicht.",
    "Run command and feedback disagree after the declared settling window.":
        "Laufbefehl und Rückmeldung widersprechen sich nach dem festgelegten Einschwingfenster.",
    "Stopped and downstream-unavailable reports match the declared interlock.":
        "Die Meldungen „gestoppt“ und „Nachfolger nicht verfügbar“ passen zur festgelegten Verriegelung.",
    "The simulator rule identifies a mismatch; its physical cause remains unknown.":
        "Die Simulatorregel erkennt einen Widerspruch; seine physische Ursache bleibt unbekannt.",
    "The declared simulator rule supports a downstream interlock interpretation.":
        "Die festgelegte Simulatorregel stützt die Deutung als Verriegelung durch den Nachfolger.",
    "Exact physical cause and response outcome remain unverified.":
        "Genaue physische Ursache und Ergebnis der Reaktion bleiben ungeprüft.",
    "A missing, bad or uncertain report cannot establish usable machine state.":
        "Eine fehlende, schlechte oder unsichere Meldung kann keinen brauchbaren Maschinenzustand belegen.",
    "Reported quality is source evidence, not proof of a physical cause.":
        "Die gemeldete Qualität ist Evidenz der Quelle, kein Beweis für eine physische Ursache.",
    "A usable report is needed for this signal.": "Für dieses Signal wird eine brauchbare Meldung gebraucht.",
    "The source reported a usable nonzero fault code.": "Die Quelle meldete einen gültigen Fehlercode ungleich null.",
    "The report does not identify a physical cause.": "Die Meldung benennt keine physische Ursache.",
    "Physical cause and response outcome remain unverified.":
        "Physische Ursache und Ergebnis der Reaktion bleiben ungeprüft.",
    # the overview's configured assets
    "No monitored collection reports": "Keine überwachten Erfassungsmeldungen",
    "No usable monitored reports for this configured asset.":
        "Keine brauchbaren überwachten Meldungen für diese eingestellte Anlage.",
    "No early warning holds": "Keine Frühwarnung aktiv",
})
PATTERNS += [
    (r"(?P<raw_signal>\w+) report requires quality review", "{raw_signal}-Meldung muss auf Qualität geprüft werden"),
    # the overview's forecast metric (`early_warning.forecast_metric`)
    (r"(?P<n1>\d+) early warnings? · (?P<raw_methods>.+)",
     lambda p, say: f"{p['n1']} Frühwarnung{'' if p['n1'] == '1' else 'en'} · "
                    + " und ".join(say(method) for method in p["raw_methods"].split(" and "))),
]


def workspace(view, language):
    """The recorded source events (`workspace.recorded_workspace`) with the server's words in `language`: each
    event's title, summary, explanation and what is missing; the rule labels; the current assessment's collection
    and machine labels. The recorded reports, ids, kinds and evidence ids stay as recorded."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(view))
    shown = copy.deepcopy(view)
    for event in shown.get("events") or []:
        say.at(event, "title", "summary", "explanation", "missing")
    for source in (shown.get("live") or {}).get("sources") or []:
        say.at(source.get("collection") or {}, "label")
        say.at(source.get("machine") or {}, "label", "detail")
    return say.done(shown)


def overview(view, language):
    """The overview (`workspace.operations_overview`): each configured asset's name and place, its collection and
    machine labels and the early warning that holds on it, and the forecast metric, in `language`. States, counts
    and ids stay as they are."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(view))
    shown = copy.deepcopy(view)
    for asset in shown.get("assets") or []:
        for key in ("name", "location"):
            asset[key] = say.name(asset.get(key))
        say.at(asset.get("collection") or {}, "label")
        say.at(asset.get("machine") or {}, "label", "detail")
        if asset.get("early_warning"):
            early_warning(asset["early_warning"], say)
    forecast = (shown.get("metrics") or {}).get("forecast")
    if isinstance(forecast, dict):
        say.at(forecast, "label")
    return say.done(shown)


# Investigate's raw reports (`investigate_reports`): the claimed time's basis and note, a robot report with no metric.
SHOWN.update({
    "unverified publisher-asserted": "ungeprüft, vom Sender behauptet", "source": "Quelle",
    "OPC UA source timestamp": "OPC-UA-Quellzeitstempel",
})
NO_METRICS = {"undecodable payload": "nicht dekodierbare Nutzlast", "no metrics": "keine Metriken"}
SHOWN.update(NO_METRICS)
PATTERNS += [
    (r"Showing newest (?P<n1>\d+) late reports\. Older late reports not shown\.",
     "Die neuesten {n1} verspäteten Meldungen. Ältere verspätete Meldungen nicht angezeigt."),
]


def _reports(page, say):
    """One page of raw reports, worded in place: what each report says stays as sent (a robot report with no metric
    says so in the viewer's language); the Load more link asks for the next page in the same language."""
    for row in page.get("reports") or []:
        say.at(row, "claimed_time_basis", "claimed_time_note")
        if row.get("summary") in NO_METRICS:
            row["summary"] = say(row["summary"])
    if page.get("more"):
        page["more"] += "&lang=" + say.language  # one of LANGUAGES, safe in a query as it is
    return page


def reports(page, language):
    """A Load more page of raw reports (`investigate_reports.raw_reports`) in `language`."""
    say = Sayer(language)
    return say.done(_reports(dict(page) if language == "en" else copy.deepcopy(page), say))


# Case memory (`case_memory.case_memory_view`): its model and setting, measures, case matches and similar episodes.
SHOWN.update({
    "Evidence features · likely-causes numbers on a quantile scale, Euclidean distance (TSPulse fallback)":
        "Evidenzmerkmale · Kennzahlen der wahrscheinlichen Ursachen auf einer Quantilskala, euklidischer Abstand "
        "(Ersatz für TSPulse)",
    "Case memory · nearest earlier episodes by fingerprint, calibrated distance threshold":
        "Fallgedächtnis · nächste frühere Episoden nach Fingerabdruck, kalibrierte Abstandsschwelle",
    "TSPulse not loaded": "TSPulse nicht geladen", "n/a": "k. A.",
    "Compared at the warning time, before any fault. The threshold and the measures are from fault incidents; case "
    "matches are not measured on warning episodes.":
        "Zur Warnzeit verglichen, vor jeder Störung. Die Schwelle und die Messwerte stammen aus Störungen; Falltreffer "
        "werden an Warnepisoden nicht gemessen.",
})
PATTERNS += [
    (r"Threshold (?P<n1>[\d.]+) \((?P<setting>.+)\) · recurrence within (?P<n2>\d+) machine hours \(setting\)",
     "Schwelle {n1} ({setting}) · Wiederkehr innerhalb von {n2} Maschinenstunden (Einstellung)"),
    (r"setting: at most (?P<n1>\d+)% wrong case matches on calibration incidents",
     "Einstellung: höchstens {n1} % falsche Falltreffer auf Kalibrierstörungen"),
    (r"setting; (?P<short>.+) on calibration incidents", "Einstellung; {short} auf Kalibrierstörungen"),
    (r"did not reach the (?P<raw_level>\d+)% level: (?P<share>.+)", "erreichte das {raw_level}-%-Niveau nicht: {share}"),
    (r"(?P<n1>[\d.]+)% wrong", "{n1} % falsch"),
    (r"fewer than (?P<n1>\d+) calibration pairs", "weniger als {n1} Kalibrierpaare"),
    (r"Case memory (?P<short>did not reach .+?) \(best over ≥(?P<n1>\d+) calibration pairs\)\. Case matches are not "
     r"shown; similar episodes are shown as context only\.",
     "Das Fallgedächtnis {short} (bestenfalls über ≥{n1} Kalibrierpaare). Falltreffer werden nicht gezeigt; "
     "ähnliche Episoden nur als Kontext."),
    (r"Case memory (?P<short>did not reach .+?)\. Case matches are not shown; similar episodes are shown as context "
     r"only\.", "Das Fallgedächtnis {short}. Falltreffer werden nicht gezeigt; ähnliche Episoden nur als Kontext."),
    (r"(?P<raw_name>.+) similarity did not calibrate \((?P<best>.+) vs the (?P<raw_level>\d+)% wrong-match level\)",
     "Die Ähnlichkeit {raw_name} wurde nicht kalibriert ({best} gegenüber dem Falschtrefferniveau von {raw_level} %)"),
    (r"best (?P<n1>[\d.]+)% wrong over ≥(?P<n2>\d+) pairs", "bestenfalls {n1} % falsch über ≥{n2} Paare"),
    (r"Measured on (?P<n1>\d+) held-out generated incidents, (?P<n2>\d+) earlier episodes each: (?P<n3>\d+) case "
     r"matches shown, (?P<s1>.+?) of them wrong; (?P<s2>.+?) of the findable cases found\. Baseline rule: (?P<n4>\d+) "
     r"shown, (?P<s3>.+?) wrong; (?P<s4>.+?) found\. Simulated incidents, not a real factory\.",
     "Gemessen an {n1} zurückgehaltenen generierten Störungen mit je {n2} früheren Episoden: {n3} Falltreffer "
     "gezeigt, davon {s1} falsch; {s2} der auffindbaren Fälle gefunden. Basisregel: {n4} gezeigt, {s3} falsch; {s4} "
     "gefunden. Simulierte Störungen, keine echte Fabrik."),
    (r"Same station and the same first signal to leave its healthy band \(3 reports in a row\) in the (?P<n1>\d+) h "
     r"before the fault; the most recent such case",
     "Dieselbe Station und dasselbe erste Signal, das sein Normalband verlässt (3 Meldungen in Folge), in den {n1} h "
     "vor der Störung; der jüngste solche Fall"),
    (r"TSPulse fingerprint · register-token embedding, (?P<raw_metric>\w+) distance · (?P<raw_scorer>.+)",
     "TSPulse-Fingerabdruck · Register-Token-Einbettung, Abstand {raw_metric} · {raw_scorer}"),
]


# Agent runs (`agent`): each run's step log, its constraints and why it failed. The model's own report stays as
# written; the frozen context stays as frozen.
SHOWN.update({
    "Read frozen scoped source": "Eingefrorene Quelle im Umfang gelesen",
    "Physical cause remains unresolved": "Physische Ursache bleibt ungeklärt",
    "Model text is an unverified interpretation; citations verify scope, not causation":
        "Modelltext ist eine ungeprüfte Deutung; Belege prüfen den Umfang, nicht die Ursächlichkeit",
    "Collection gaps remain unknown; recovery does not fill missing evidence":
        "Erfassungslücken bleiben unbekannt; eine Wiederherstellung füllt fehlende Evidenz nicht",
    "Valid fault reports stand independently of Running quality":
        "Gültige Störmeldungen gelten unabhängig von der Qualität von Running",
    "Hidden feedback causes are indistinguishable without independent physical evidence":
        "Verdeckte Rückmeldungsursachen sind ohne unabhängige physische Evidenz nicht unterscheidbar",
    "Suggested procedure steps await human review and action":
        "Vorgeschlagene Anweisungsschritte warten auf Prüfung und Handeln durch Menschen",
    # why a run failed (`agent.InvestigationFailure`, `local_model.LocalModelError`): fixed, application-owned texts
    "Application stopped; start a new run explicitly": "Anwendung gestoppt; starten Sie ausdrücklich einen neuen Lauf",
    "Investigation failed safely; no report accepted": "Untersuchung sicher fehlgeschlagen; kein Bericht angenommen",
    "Investigation deadline exceeded": "Zeitlimit der Untersuchung überschritten",
    "Investigation deadline exceeded while queued": "Zeitlimit der Untersuchung in der Warteschlange überschritten",
    "Investigation deadline exceeded before the explanation was worded":
        "Zeitlimit der Untersuchung überschritten, bevor die Erklärung formuliert war",
    "Investigation model-round limit exceeded": "Rundenlimit des Modells für die Untersuchung überschritten",
    "Investigation tool-call limit exceeded": "Limit der Werkzeugaufrufe für die Untersuchung überschritten",
    "Local model requested a tool in its final report": "Das lokale Modell verlangte in seinem Abschlussbericht ein Werkzeug",
    "Local model response incomplete (output limit reached)":
        "Antwort des lokalen Modells unvollständig (Ausgabelimit erreicht)",
    "Invalid or duplicate local model call identifier": "Ungültige oder doppelte Aufrufkennung des lokalen Modells",
    "Invalid tool arguments": "Ungültige Werkzeugargumente",
    "Missing or oversized structured final output": "Strukturierte Abschlussausgabe fehlt oder ist zu groß",
    "Malformed structured final output": "Fehlerhafte strukturierte Abschlussausgabe",
    "Invalid structured output or tool arguments": "Ungültige strukturierte Ausgabe oder Werkzeugargumente",
    "Structured array limit exceeded": "Limit der strukturierten Liste überschritten",
    "Invalid structured text": "Ungültiger strukturierter Text", "Invalid evidence identifier": "Ungültige Evidenz-ID",
    "Physical cause must remain unresolved": "Die physische Ursache muss ungeklärt bleiben",
    "Forbidden tool requested": "Verbotenes Werkzeug angefordert",
    "Tool incident is outside the frozen scope": "Die Störung des Werkzeugs liegt außerhalb des eingefrorenen Umfangs",
    "Tool evidence is outside the frozen incident scope":
        "Die Evidenz des Werkzeugs liegt außerhalb des eingefrorenen Störungsumfangs",
    "Tool procedure is outside the approved incident scope":
        "Die Anweisung des Werkzeugs liegt außerhalb des freigegebenen Störungsumfangs",
    "Invalid or cross-incident evidence citation": "Ungültiger oder störungsfremder Evidenzbeleg",
    "Evidence changed or unavailable since the frozen run; no report accepted":
        "Evidenz seit dem eingefrorenen Lauf geändert oder nicht verfügbar; kein Bericht angenommen",
    "Unresolved physical cause must stay explicit": "Die ungeklärte physische Ursache muss ausdrücklich bleiben",
    "Final report limit exceeded": "Limit des Abschlussberichts überschritten",
    "Invalid approved procedure step citation": "Ungültiger Beleg eines freigegebenen Anweisungsschritts",
    "Final report limit exceeded after source instruction expansion":
        "Limit des Abschlussberichts nach Einfügen der Quellanweisungen überschritten",
    "No evidence pack for this incident episode": "Kein Evidenzpaket für diese Störungsepisode",
    "Forbidden local model output or tool": "Verbotene Ausgabe oder verbotenes Werkzeug des lokalen Modells",
    "Malformed local model response": "Fehlerhafte Antwort des lokalen Modells",
    "Local model request limit exceeded": "Anfragelimit des lokalen Modells überschritten",
    "Local model request timed out": "Zeitüberschreitung bei der Anfrage an das lokale Modell",
    "Local model HTTP request failed": "HTTP-Anfrage an das lokale Modell fehlgeschlagen",
    "Local model response limit exceeded": "Antwortlimit des lokalen Modells überschritten",
    "Local model connection failed": "Verbindung zum lokalen Modell fehlgeschlagen",
})
PATTERNS += [
    (r"Read evidence pack (?P<raw_id>\S+) to word it \((?P<raw_language>\w+)\)",
     "Evidenzpaket {raw_id} gelesen, um es zu formulieren ({raw_language})"),
    (r"Local model runtime not reachable at (?P<raw_url>\S+); start it, or run: (?P<raw_command>.+)",
     "Lokale Modell-Laufzeit nicht erreichbar unter {raw_url}; starten Sie sie oder führen Sie aus: {raw_command}"),
    (r"Local model runtime does not serve (?P<raw_name>\S+); run: (?P<raw_command>.+)",
     "Lokale Modell-Laufzeit stellt {raw_name} nicht bereit; ausführen: {raw_command}"),
]


def agent_run(item, say):
    """One agent run (`agent.Investigations.public`), worded in place: its step log, constraints and error."""
    for step in item.get("activity") or []:
        say.at(step, "outcome")
    result = item.get("result")
    if isinstance(result, dict) and isinstance(result.get("path"), dict) and result.get("writer"):
        from .writer import path
        result["path"] = path(result, say.language)
    if item.get("constraints"):
        item["constraints"] = [say(text) for text in item["constraints"]]
    return say.at(item, "error")


def agents(view, language):
    """The agent runs (`/api/agents`): each run worded (`agent_run`), the setup hint and the model workers' layers."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(view))
    shown = copy.deepcopy(view)
    say.at(shown, "setup")
    for item in shown.get("runs") or []:
        agent_run(item, say)
    if shown.get("watch"):  # the watch's last sync error and each automatic attempt's error
        shown["watch"]["error"] = as_said(shown["watch"].get("error"), language)
        for attempt in shown["watch"].get("attempts") or []:
            attempt["error"] = as_said(attempt.get("error"), language)
    for worker in shown.get("model_workers") or []:
        say.at(worker, "worker")
    return say.done(shown)


def investigation_run(item, language):
    """One agent run's detail (`/api/investigations/<id>`), worded (`agent_run`)."""
    say = Sayer(language)
    if language == "en":
        return say.done(dict(item))
    return say.done(agent_run(copy.deepcopy(item), say))


def case_memory(view, say):
    """A case-memory view (`case_memory.case_memory_view`), worded in place. A case's fix and an episode's
    resolution note are people's words: kept as written."""
    say.at(view, "fallback_reason", "label", "below_level", "below_level_short", "measured", "warning_note")
    for key in ("backend", "model"):
        say.at(view.get(key) or {}, "title")
    for case in [*(view.get("cases") or []), (view.get("baseline") or {}).get("case") or {}]:
        say.at(case, "title")
        if case.get("causes"):
            case["causes"] = [say(c) for c in case["causes"]]
    for count in view.get("counts") or []:
        say.at(count, "name")
    for episode in view.get("similar_episodes") or []:
        say.at(episode, "title")
    say.at(view.get("recurrence") or {}, "text")
    say.at(view.get("baseline") or {}, "rule")
    return view


# ---- Refused actions and errors the server says (review of spec #83) ---------------------------------------------
# An action's refusal (`workflow`, `agent`, `watch`, `procedures`: a `WorkflowError`) and the local model runtime's
# own errors (`local_model`), English -> German. A raw model or exception text stays as written.
REFUSALS = {
    # team record and warning episodes (`workflow`)
    "Incident not found": "Störungsepisode nicht gefunden", "Warning episode not found": "Warnepisode nicht gefunden",
    "Evidence reference not found": "Evidenzreferenz nicht gefunden",
    "Original dataset unavailable; reference has not been redirected":
        "Ursprünglicher Datensatz nicht verfügbar; die Referenz wurde nicht umgeleitet",
    "Original report changed or unavailable; reference has not been redirected":
        "Ursprüngliche Meldung geändert oder nicht verfügbar; die Referenz wurde nicht umgeleitet",
    "limit must be 1..2000 and new_dataset must be boolean":
        "limit muss 1..2000 sein und new_dataset ein Wahrheitswert",
    "Evidence database not found; collection must create it":
        "Evidenzdatenbank nicht gefunden; die Erfassung muss sie anlegen",
    "Dataset replaced. Attach it explicitly as a new recorded dataset":
        "Datensatz ersetzt. Hängen Sie ihn ausdrücklich als neuen aufgezeichneten Datensatz an",
    "Retained source changed. Attach explicitly as a new recorded dataset":
        "Aufbewahrte Quelle geändert. Ausdrücklich als neuen aufgezeichneten Datensatz anhängen",
    "Evidence dataset changed during sync; retry with the correct dataset":
        "Evidenzdatensatz hat sich während der Synchronisierung geändert; mit dem richtigen Datensatz erneut versuchen",
    "Retained rule evidence changed. Attach as a new recorded dataset":
        "Aufbewahrte Regel-Evidenz geändert. Als neuen aufgezeichneten Datensatz anhängen",
    "status must be open, acknowledged or resolved": "Der Status muss offen, quittiert oder erledigt sein",
    "Resolution requires an outcome note; notes must be at most 2000 characters":
        "Erledigen braucht eine Ergebnisnotiz; Notizen haben höchstens 2000 Zeichen",
    "A confirmed cause is recorded when resolving": "Eine bestätigte Ursache wird beim Erledigen erfasst",
    "Incident changed. Refresh and review before applying your action":
        "Störungsepisode geändert. Aktualisieren und prüfen, bevor Sie Ihre Aktion ausführen",
    "A confirmed cause is already recorded. Correct it instead":
        "Eine bestätigte Ursache wurde bereits erfasst. Korrigieren Sie sie stattdessen",
    "Incident changed. Refresh and review": "Störungsepisode geändert. Aktualisieren und prüfen",
    "A note must be text of at most 2000 characters": "Eine Notiz ist Text mit höchstens 2000 Zeichen",
    "A fixed warning needs its confirmed cause: what was found and the fix":
        "Eine behobene Warnung braucht ihre bestätigte Ursache: was gefunden wurde und die Behebung",
    "A confirmed cause is recorded only when the warning was fixed":
        "Eine bestätigte Ursache wird nur erfasst, wenn die Warnung behoben wurde",
    "Other needs a note saying what happened": "Sonstiges braucht eine Notiz, die sagt, was geschah",
    "Warning episode changed. Refresh and review before closing it":
        "Warnepisode geändert. Aktualisieren und prüfen, bevor Sie sie schließen",
    "Warning episode already closed": "Warnepisode bereits geschlossen",
    "corrects must name the current confirmed cause record":
        "corrects muss den aktuellen Eintrag der bestätigten Ursache nennen",
    "A correction needs a reason of 1..500 characters": "Eine Korrektur braucht eine Begründung mit 1..500 Zeichen",
    "Incident changed. Refresh and review before correcting":
        "Störungsepisode geändert. Aktualisieren und prüfen, bevor Sie korrigieren",
    "No confirmed cause to correct. Record one when resolving":
        "Keine bestätigte Ursache zum Korrigieren. Erfassen Sie eine beim Erledigen",
    "Confirmed cause changed. Refresh and correct the current record":
        "Bestätigte Ursache geändert. Aktualisieren und den aktuellen Eintrag korrigieren",
    "Known fields and a positive integer version are required":
        "Bekannte Felder und eine positive ganze Versionsnummer sind nötig",
    "An actor label of 1..100 characters is required": "Ein Name der handelnden Person mit 1..100 Zeichen ist nötig",
    "Notification not found": "Benachrichtigung nicht gefunden",
    "Notification changed. Refresh before applying your action":
        "Benachrichtigung geändert. Aktualisieren, bevor Sie Ihre Aktion ausführen",
    "Checklist not found": "Checkliste nicht gefunden",
    "Procedure identity, version and source signature are required":
        "Kennung, Version und Quellsignatur der Anweisung sind nötig",
    "Incident changed. Refresh and review before creating a checklist":
        "Störungsepisode geändert. Aktualisieren und prüfen, bevor Sie eine Checkliste erstellen",
    "Procedure needed: the requested approved version is missing or unsuitable":
        "Anweisung nötig: die angefragte freigegebene Version fehlt oder passt nicht",
    "Procedure source changed. Refresh and review before creating a checklist":
        "Quelle der Anweisung geändert. Aktualisieren und prüfen, bevor Sie eine Checkliste erstellen",
    "A checklist already exists. Refresh to review its saved source and progress":
        "Eine Checkliste gibt es schon. Aktualisieren, um ihre gespeicherte Quelle und ihren Fortschritt zu prüfen",
    "Step state must be pending, in-progress or complete":
        "Der Schrittstatus muss ausstehend, in Arbeit oder erledigt sein",
    "Checklist changed. Refresh and review before applying your action":
        "Checkliste geändert. Aktualisieren und prüfen, bevor Sie Ihre Aktion ausführen",
    "Original procedure step not found": "Ursprünglicher Anweisungsschritt nicht gefunden",
    "Step already has that state. Refresh and review": "Der Schritt hat diesen Status schon. Aktualisieren und prüfen",
    "Procedure catalog unavailable or invalid. Review the configured source; no instructions were invented":
        "Anweisungskatalog nicht verfügbar oder ungültig. Prüfen Sie die eingerichtete Quelle; es wurden keine "
        "Anweisungen erfunden",
    # agent runs and follow-up questions (`agent`)
    "Investigation not found": "Untersuchung nicht gefunden",
    "Incident evidence exceeds the 64-reference investigation limit":
        "Die Evidenz der Störungsepisode überschreitet das Untersuchungslimit von 64 Referenzen",
    "Evidence is outside this incident source and dataset":
        "Die Evidenz liegt außerhalb der Quelle und des Datensatzes dieser Störungsepisode",
    "Incident context exceeds the 128 KiB investigation limit":
        "Der Kontext der Störungsepisode überschreitet das Untersuchungslimit von 128 KiB",
    "Investigation requires the reviewed incident version": "Die Untersuchung braucht die geprüfte Version",
    "Incident changed. Refresh and review before starting":
        "Störungsepisode geändert. Aktualisieren und prüfen, bevor Sie starten",
    "No evidence pack for this incident episode yet; an explanation run starts once it is built":
        "Noch kein Evidenzpaket für diese Episode; ein Erklärungslauf startet, sobald es gebaut ist",
    "Investigator is stopping": "Der Analyse-Agent wird beendet",
    "An investigation is already queued or running for this incident":
        "Für diese Episode ist schon eine Untersuchung in der Warteschlange oder läuft",
    "Investigation queue is full; try after active work finishes":
        "Die Warteschlange der Untersuchungen ist voll; versuchen Sie es, wenn laufende Arbeit fertig ist",
    "A follow-up question needs only its question text and, optionally, its language":
        "Eine Rückfrage braucht nur ihren Text und, optional, ihre Sprache",
    "No evidence pack for this incident episode yet; follow-up questions need one":
        "Noch kein Evidenzpaket für diese Episode; Rückfragen brauchen eines",
    "Changed source": "Geänderte Quelle",
    # the watch and its automatic attempts (`watch`)
    "Watch requires enabled/automatic booleans and a total attempt limit of 1..100":
        "Die Überwachung braucht enabled/automatic als Wahrheitswerte und ein Gesamtlimit von 1..100 Versuchen",
    "Automatic investigation requires enabled detection and a configured local model":
        "Automatische Untersuchung braucht eine aktivierte Erkennung und ein eingerichtetes lokales Modell",
    "Workflow or evidence unavailable": "Workflow oder Evidenz nicht verfügbar",
    "Workflow or evidence database unavailable": "Workflow- oder Evidenzdatenbank nicht verfügbar",
}
SHOWN.update(REFUSALS)
SHOWN.update({
    # the scorecard's writer section (`scorecard`)
    "not run: the template wrote every explanation": "nicht gelaufen: die Vorlage schrieb jede Erklärung",
})
PATTERNS += [
    (r"outcome must be one of: (?P<raw_codes>.+)", "Das Ergebnis muss eines dieser sein: {raw_codes}"),
    # a confirmed cause's activity note (`confirmed_causes.record`)
    (r"(?P<n1>\d+) causes?, the fix and (?P<n2>\d+) min taken",
     lambda p, say: f"{p['n1']} Ursache{'n' if p['n1'] != '1' else ''}, die Behebung und {p['n2']} min Dauer"),
    (r"Unknown explanation language; choose one of: (?P<raw_codes>.+)",
     "Unbekannte Erklärungssprache; wählen Sie eine von: {raw_codes}"),
    (r"Unknown question language; choose one of: (?P<raw_codes>.+)",
     "Unbekannte Sprache der Frage; wählen Sie eine von: {raw_codes}"),
    (r"Investigator is off for this server\. (?P<setup>.+)", "Der Analyse-Agent ist auf diesem Server aus. {setup}"),
]


def refusal(message, language):
    """A refused action's message (a `WorkflowError`) in `language`, or as written when no German is known for it."""
    return as_said(message, language)


def as_said(text, language):
    """A text the server says (a refusal, or the local model runtime's own error) in `language` when it is known in
    full, else exactly as written: a raw model or exception text stays as is."""
    if language == "en" or not text:
        return text
    worded, done = phrase(text, language)
    return worded if done else text
