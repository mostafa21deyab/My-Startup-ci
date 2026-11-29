"""How a person closes a warning episode (spec #83): fixed (with a confirmed cause), false warning, sensor issue,
change of operation, or other (with a note). The record keeps the code; every view words it from the code, in the
viewer's language, as a label ("False warning") or inside a sentence ("closed as false warning"). No imports: the
team store and the wording module both read it."""

# code -> {language: (label, inside a sentence)}
WORDS = {
    "fixed": {"en": ("Fixed", "fixed"), "de": ("Behoben", "behoben")},
    "false_warning": {"en": ("False warning", "false warning"), "de": ("Fehlwarnung", "Fehlwarnung")},
    "sensor_issue": {"en": ("Sensor issue", "sensor issue"), "de": ("Sensorproblem", "Sensorproblem")},
    "change_of_operation": {"en": ("Change of operation", "change of operation"),
                            "de": ("Betriebsänderung", "Betriebsänderung")},
    "other": {"en": ("Other", "other"), "de": ("Sonstiges", "Sonstiges")},
}
CODES = tuple(WORDS)


def label(code, language="en"):
    """An outcome as a label: "False warning", "Fehlwarnung"."""
    return WORDS[code][language][0]


def in_sentence(code, language="en"):
    """An outcome inside a sentence: "closed as false warning", "als Fehlwarnung geschlossen"."""
    return WORDS[code][language][1]


def close_text(code, note, language="en"):
    """The close as the record's resolution note and its activity: the outcome, then the person's note as written."""
    return f"{label(code, language)}: {note}" if note else label(code, language)
