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
"""

import copy
import re

LANGUAGES = ("en", "de")
DEFAULT_LANGUAGE = "en"
NAMES = {"en": "English", "de": "Deutsch"}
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
}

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


def phrase(text, language):
    """A text another module wrote, in `language`: (text, translated?)."""
    if language == "en" or text is None:
        return text, True
    if text in GERMAN:
        return GERMAN[text], True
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
            elif key.startswith("n"):
                parts[key] = decimal(value, language)
            else:
                parts[key], done = phrase(value, language)
                if not done:
                    return text, False  # a part matches no pattern: the whole text stays as written
        return german.format(**parts), True
    if re.fullmatch(r"(?:[~>] ?)?[\d.]+ h|", text):
        return decimal(text, language), True
    return text, False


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
    if language == "en":
        return pack
    if language not in LANGUAGES:
        raise ValueError(f"Unknown language {language!r}")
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
