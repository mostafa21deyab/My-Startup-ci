"""The check shared by incident explanations (`embodiq.writer`, #54) and follow-up answers (`embodiq.follow_up`,
#56): the hard rules any local-model text must pass against its evidence pack before anyone sees it. Each caller
adds its own rules (sections and SOP steps; percentages and step ids) and words its failures from `MESSAGES`.

- evidence ids: every line cites evidence, all of it in the pack (`evidence_problem`).
- numbers and units: every number, unit and ID is in the pack, and every number-with-unit is one the pack shows
  (`number_problems`).
- components: only the pack's components (`wrong_components`).
- known causes: no known cause outside the likely causes (`other_causes`).
- causal wording: none (`causal_word`).

Also the schema pieces both answers share (`object_schema`, `line_schema`) and `Rejected`, an answer refused
before the check."""

import re

from .explanation import CAUSAL, pack_texts, strip_literals, unsupported
from .known_causes import KNOWN_CAUSES
from .language import DEFAULT_LANGUAGE, localize, name
from .machine_map import COMPONENTS

MEASURES = {"en": re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(packs/min|ms|bar|%)(?![A-Za-z])"),
            "de": re.compile(r"(?<![\d.,])(\d+(?:,\d+)?)\s*(Packungen/min|packs/min|ms|bar|%)(?![^\W\d_])")}

# The shared rules' failures and the refusals before the check, per language. Callers add their own keys.
MESSAGES = {
    "en": {"uncited": "{n} line(s) cite no evidence", "unknown_ids": "evidence IDs not in the pack: {ids}",
           "not_in_pack": "not in the pack: {items}", "wrong_components": "components not in the pack: {ids}",
           "other_cause": "names a cause the likely causes do not list: {names}", "causal": "causal wording: {word}",
           "malformed": "the answer is not JSON", "tool": "the answer asked for a tool",
           "cut": "the answer was cut at the output limit"},
    "de": {"uncited": "{n} Zeile(n) ohne Beleg", "unknown_ids": "Beleg-IDs nicht im Evidenzpaket: {ids}",
           "not_in_pack": "nicht im Evidenzpaket: {items}",
           "wrong_components": "Bauteile nicht im Evidenzpaket: {ids}",
           "other_cause": "nennt eine Ursache, die nicht unter den wahrscheinlichen Ursachen steht: {names}",
           "causal": "kausale Wortwahl: {word}", "malformed": "die Antwort ist kein JSON",
           "tool": "die Antwort fordert ein Werkzeug an", "cut": "die Antwort wurde an der Ausgabegrenze abgeschnitten"},
}


class Rejected(ValueError):
    """An answer refused before the check. `failed` is the check it counts against; `key` a message key in the
    caller's messages, worded with `parts` by `reason(messages)`."""

    def __init__(self, failed, key, /, **parts):  # positional: a part may itself be named "key"
        super().__init__(key)
        self.failed, self.key, self.parts = failed, key, parts

    def reason(self, messages):
        return messages[self.key].format(**self.parts)


# ---- Schema pieces ------------------------------------------------------------------------------------------------

def object_schema(properties):
    """A JSON-schema object with exactly these properties, all required."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def line_schema(pack):
    """One cited line: text plus one or more of this pack's evidence IDs."""
    ids = [e["id"] for e in pack["evidence"]]
    return object_schema({"text": {"type": "string"},
                          "evidence": {"type": "array", "minItems": 1, "items": {"type": "integer", "enum": ids}}})


# ---- The shared rules ---------------------------------------------------------------------------------------------

def measure_pairs(text, language=DEFAULT_LANGUAGE):
    """Every number-with-unit `text` states, as "504.5 ms" (percentages as "90%")."""
    return {f"{number} {unit}".replace(" %", "%") for number, unit in MEASURES[language].findall(text)}


def pack_pairs(pack, language=DEFAULT_LANGUAGE):
    """Every number-with-unit the pack shows in `language`."""
    return {pair for text in pack_texts(localize(pack, language)) for pair in measure_pairs(text, language)}


def failure_names(language=DEFAULT_LANGUAGE):
    """Known causes' failure names in `language`, lower case: letter -> name."""
    return {letter: name(cause.failure, language).lower() for letter, cause in KNOWN_CAUSES.items()}


def evidence_problem(lines, pack, messages):
    """Lines citing nothing and evidence IDs not in the pack, worded; "" when every line cites pack evidence."""
    ids = {e["id"] for e in pack["evidence"]}
    uncited = sum(not line["evidence"] for line in lines)
    unknown = sorted({i for line in lines for i in line["evidence"] if i not in ids})
    return "; ".join(filter(None, [uncited and messages["uncited"].format(n=uncited),
                                   unknown and messages["unknown_ids"].format(ids=", ".join(map(str, unknown)))]))


def number_problems(text, pack, language, known):
    """(numbers, units and IDs the pack does not hold, numbers-with-units the pack does not show) in `text`. A
    number-with-unit is listed only when its number is one the pack holds (then the unit is wrong); `known` is
    `explanation.allowed(pack, language)`."""
    found = unsupported(text, pack, language, known)
    pairs = sorted(pair for pair in measure_pairs(strip_literals(text, known["literals"]), language)
                   - pack_pairs(pack, language) if re.match(r"[\d.,]+", pair)[0] not in found)
    return found, pairs


def wrong_components(rest, known, language=DEFAULT_LANGUAGE):
    """Components of the cell `rest` (lower case, pack literals taken out) names that the pack does not hold."""
    return sorted({cid for cid, cname, _ in COMPONENTS.values() if cid not in known["components"]
                   and (cid.lower() in rest or name(cname, language).lower() in rest)})


def other_causes(rest, likely, language=DEFAULT_LANGUAGE, asked=""):
    """Known causes `rest` (lower case, pack literals taken out) names that the likely causes (`likely`, in
    `language`, or None) do not list, other than one `asked` (lower case) names."""
    listed = {c["failure"].lower() for c in (likely or {}).get("causes", [])}
    return sorted({f for f in failure_names(language).values() if f not in listed and f not in asked and f in rest})


def causal_word(text):
    """The first causal word or arrow in `text`, or None."""
    found = CAUSAL.search(text)
    return found and found.group(0)
