"""Incident explanation: an evidence pack built by code alone for each fault incident episode, and a fixed template
that words it.

The evidence pack (`build_pack`) is the single source an incident explanation may draw on. It holds:
- `evidence`: key observations, each with an evidence ID (a workflow evidence reference, `/api/references/{id}`,
  signature-checked against the original report): the fault report, each tracked signal's first and last report
  since the station last started, and where each deviation began.
- `what_happened`: those observations as facts with numbers. `deviations`: deviations from the healthy baseline.
- `likely_causes`: the named likely causes and their confidence level (an inference, never a confirmed cause).
- `where_to_fix`: each likely cause's component and its location, from the machine map (`embodiq.machine_map`).
- `procedure`: the approved SOP found by tag lookup (known cause + component; never a withdrawn one), else the
  generic first-checks SOP, its steps verbatim with safety steps marked.
- `unfamiliar_pattern` (#52): the unfamiliar-pattern check's label and text when it flagged the episode, else None.
  An unfamiliar episode names no likely cause, so its `procedure` is the generic first-checks SOP: the same one the
  likely-causes view shows (`unfamiliar.first_checks`, tag `{"first_checks": true}`).
- `forecast` (#57): what the early warning said before the fault (`early_warning.for_incident`), when it runs.
- `case_matches`, `similar_episodes` (#58): what case memory showed when the episode was compared
  (`case_memory.for_incident`): close earlier cases with the confirmed cause, fix and time taken on record before the
  episode opened, and close earlier episodes resolved with no cause found. A case match is an inference.

Every number in the pack is stored with the text it is shown as (a `text` or `*_text` field). `allowed(pack)` lists
what an explanation may say: those numbers, the units, component, SOP, step and evidence IDs and the safety steps.
`unsupported(text, pack)` finds numbers and IDs in a text that the pack does not hold. `template(pack)` is the
deterministic wording: the same pack always gives the same explanation, and it passes `unsupported` by construction.

`Explainer` builds one pack per fault incident episode, once its likely causes are named and the healthy baseline
has judged its fault report, and stores it in the inference store (`embodiq.inferences`, never the team workflow
store: owner decision J9). The evidence references it cites are kept in the workflow store (ADR 0002).

A warning episode (#75) gets a pack of the same shape, built the same way from the data up to the warning's open
time only: the report the warning opened on (role "warning") in place of the fault report, which it has none of;
`forecast` holds the warning itself as it was when it opened (`early_warning.episode_forecast`) with its horizon;
the SOP is the one the tag lookup finds for the fault 104 it warns of. It names no likely cause (spec #83): the
likely-causes model is measured at the fault report, not at the warning time, so `likely_causes` is None and the
template says why (`NO_LIKELY_WARNING`). The episode shows the warning-time likely cause beside it (#85). The template words it "may stop within <horizon>".
"""

from contextlib import closing
from datetime import timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from . import workers
from .baseline import DECIMALS, deviations_at
from .inferences import InferenceStore, consumer_state, evaluated_up_to, evidence_pack_kinds, read_model
from .language import DEFAULT_LANGUAGE, localize, unit
from .likely_causes import MODEL_ID as LIKELY_CAUSES, SOURCES, for_incident
from .machine_map import component
from .packaging import PNEUMATIC, STATIONS
from .procedures import find_procedure, read_catalog, tagged
from .store import connect_readonly, instant, utc_now
from .unfamiliar import wilson
from .workflow import WorkflowError, encode

PACK_VERSION = 1
BASELINE = "healthy-bands"
AIR_LINE = STATIONS["air-line"]["source"]
STATION_OF = {spec["source"]: name for name, spec in STATIONS.items()}
MACHINES = {spec["source"]: spec["name"] for spec in STATIONS.values()}
UNITS = ("packs/min", "ms", "bar")
SECTIONS = ("what-happened", "likely-causes", "where-to-fix", "checklist")
ARRIVAL = timedelta(seconds=1)  # the fault instant's other reports arrive within this of the fault report


def tracked(source):
    """The (source, signal, unit) a fault episode on `source` is explained with: its measured signals, and the air
    line's header pressure for a pneumatic station."""
    station = STATION_OF.get(source)
    if station is None:
        return []
    signals = [(source, signal, unit) for signal, (_, unit) in STATIONS[station]["signals"].items()
               if unit in ("ms", "bar")]
    if station in PNEUMATIC:
        signals.append((AIR_LINE, "HeaderPressure", STATIONS["air-line"]["signals"]["HeaderPressure"][1]))
    return signals


def number(value, unit=""):
    return f"{round(value, DECIMALS.get(unit, 2)):g}"


def measured(value, unit):
    return f"{number(value, unit)} {unit}".strip()


def percent(level):
    return f"{level:.0%}"


# ---- Building the pack --------------------------------------------------------------------------------------------

def _moment(row):
    return instant(row["source_timestamp"] or row["received_at"])


def _good(row):
    return row["status_code"] is not None and row["status_code"] >> 30 == 0


ANCHORS = ("fault", "warning")  # the decision-time report: an incident's fault report, a warning's open report


def anchor_role(incident):
    return "warning" if incident["kind"] == "warning" else "fault"


def key_observations(db, incident, deviations):
    """The evidence rows an explanation rests on, as [(role, row)]: the fault report (for a warning episode, the
    report its warning opened on), then per tracked signal its first and last good report since the station last
    started, then where each deviation began.

    Only what was known at decision time: a row counts only if its machine time is not after the fault report's and
    it was received within `ARRIVAL` of the fault report (the other reports of the same machine instant arrive just
    after it). Nothing after the fault (or the warning's open time), and nothing from the truth store or the fault
    scenario, can reach the pack."""
    reference = next((r for r in incident["references"] if r["kind"] == "observation"), None)
    fault = reference and db.execute("SELECT * FROM observations WHERE id=?", (reference["row_id"],)).fetchone()
    if fault is None:
        return []
    end, known = _moment(fault), instant(fault["received_at"]) + ARRIVAL

    def available(row):
        return _moment(row) is not None and _moment(row) <= end and instant(row["received_at"]) <= known
    starts = [_moment(row) for row in db.execute(
        "SELECT * FROM observations WHERE source=? AND signal='Running' ORDER BY id", (incident["source"],))
        if _good(row) and json.loads(row["value_json"]) is True and available(row) and _moment(row) < end]
    since = starts[-1] if starts else None
    chosen = [(anchor_role(incident), fault)]
    for source, signal, _ in tracked(incident["source"]):
        rows = [row for row in db.execute("SELECT * FROM observations WHERE source=? AND signal=? ORDER BY id",
                                          (source, signal))
                if _good(row) and available(row) and (since is None or _moment(row) >= since)]
        rows.sort(key=lambda row: (_moment(row), row["id"]))
        if len(rows) > 1:
            chosen.append(("first", rows[0]))
        if rows:
            chosen.append(("last", rows[-1]))
    for deviation in deviations:
        row = db.execute("SELECT * FROM observations WHERE id=?",
                         (deviation["evidence"]["first_observation_id"],)).fetchone()
        if row is not None and available(row):
            chosen.append(("deviation", row))
    return chosen


def evidence_item(role, row, reference):
    value = json.loads(row["value_json"])
    station = STATION_OF.get(row["source"])
    unit = STATIONS[station]["signals"].get(row["signal"], (None, ""))[1] if station else ""
    item = {"id": reference["id"], "url": reference["url"], "role": role, "source": row["source"],
            "machine": MACHINES.get(row["source"], row["source"]), "signal": row["signal"], "value": value,
            "unit": unit, "source_timestamp": row["source_timestamp"], "received_at": row["received_at"]}
    if type(value) in (int, float):
        item["text"] = measured(value, unit)
    return item


def _facts(evidence, fault_time):
    facts = []
    for item in evidence:
        if item["role"] == "fault":
            facts.append({"kind": "fault", "machine": item["machine"], "signal": item["signal"],
                          "value": item["value"], "value_text": number(item["value"]), "evidence": [item["id"]]})
        elif item["role"] == "warning":  # the report the early warning opened on: no fault was reported
            facts.append({"kind": "warning", "machine": item["machine"], "signal": item["signal"],
                          "evidence": [item["id"]]})
    for item in evidence:
        if item["role"] != "last":
            continue
        first = next((e for e in evidence if e["role"] == "first" and (e["source"], e["signal"]) == (
            item["source"], item["signal"])), None)
        fact = {"kind": "signal", "machine": item["machine"], "signal": item["signal"], "unit": item["unit"],
                "from": first and {"value": first["value"], "text": first["text"]},
                "to": {"value": item["value"], "text": item["text"]},
                "evidence": [e["id"] for e in (first, item) if e]}
        start = first and instant(first["source_timestamp"])
        if start and fault_time and fault_time > start:
            fact["machine_hours"] = round((fault_time - start).total_seconds() / 3600, 1)
            fact["machine_hours_text"] = number(fact["machine_hours"], "h")
        facts.append(fact)
    return facts


def _deviation(deviation, evidence, machine, source):
    """A deviation as of the fault report. A stored deviation keeps updating while it holds, so its latest value may
    come from after the fault: the value here is the signal's last reading in the pack (at or before the fault),
    judged against the deviation's healthy band. None if that reading is back inside the band, or missing."""
    unit, band = deviation["unit"], deviation["band"]
    if band is None:
        return None  # a TSPulse health score (#50), not a band deviation: not in the pack yet
    last = next((e for e in evidence if e["role"] == "last" and (e["source"], e["signal"]) == (
        source, deviation["signal"])), None)
    if last is None or band["low"] <= last["value"] <= band["high"]:
        return None
    above = last["value"] > band["high"]
    cited = [e["id"] for e in evidence if e["role"] == "deviation" and e["source"] == source
             and e["signal"] == deviation["signal"]]
    return {"inference_id": deviation["id"], "machine": machine, "signal": deviation["signal"], "unit": unit,
            "direction": "above" if above else "below", "value_text": last["text"],
            "excess_text": measured(last["value"] - band["high"] if above else band["low"] - last["value"], unit),
            "band_text": f"{number(deviation['band']['low'], unit)}–{number(deviation['band']['high'], unit)} {unit}",
            "line_speed_text": (f"{deviation['line_speed']:g} packs/min" if deviation["line_speed"] is not None
                                else None),
            "since": deviation["since"], "model": deviation["model"], "evidence": cited[:1] + [last["id"]]}


def _measured(measures):
    """The model's measured confidence level (held out, from its model card, on generated simulated incidents), or
    None."""
    if not measures or not measures.get("incidents"):
        return None
    n, level = measures["incidents"], measures["confidence_level"]
    low, high = measures.get("listed_ci") or wilson(round(measures["listed"] / 100 * n), n)
    return {"confidence_level": level, "incidents": n, "listed": measures["listed"],
            "ci_low": low, "ci_high": high,
            "text": (f"measured on {n} held-out simulated incidents at {percent(level)}: "
                     f"{measures['listed']:g}% listed the true known cause (95% CI {low:g}–{high:g}%)")}


def _likely_causes(named, measures=None):
    if named is None:
        return None
    level = named["confidence_level"]
    return {"inference_id": named["id"], "confidence_level": level, "confidence_text": percent(level),
            "configured_text": f"configured: {percent(level)}", "measured": _measured(measures),
            "model": named["model"],
            "causes": [{key: cause[key] for key in ("cause", "name", "failure", "station", "shared", "stations")}
                       for cause in named["causes"]],
            "missing_sensors": named["missing_sensors"], "shared_with": named["shared_with"]}


def _unfamiliar(named):
    check = (named or {}).get("unfamiliar")
    if not check or not check.get("flag"):
        return None
    return {"label": check["label"], "text": check["text"]}


def _forecast(view):
    """The early warning before the fault, as shown: its state, label and detail, and each method's lead."""
    if view is None:
        return None
    shown = {"state": view["state"], "label_text": view["label"], "detail_text": view["detail"],
             "warnings": [{"method": w["method"], "lead_hours": w["lead_hours"], "label_text": w["label"]}
                          for w in view["warnings"]]}
    if view.get("horizon_hours") is not None:  # a warning episode's own warning (#75): "may stop within 8 h"
        shown |= {"horizon_hours": view["horizon_hours"], "horizon_text": f"{number(view['horizon_hours'])} h"}
    return shown


def _case_memory(view, incident):
    """Case memory's close earlier cases and similar episodes, as shown. Decision time only: a case confirmed, or an
    episode opened, at or after this episode opened is left out."""
    if view is None:
        return [], []
    opened = instant(incident["recorded_at"])
    recurrence = view.get("recurrence")
    cases = [{"incident_id": c["incident_id"], "case": c["case"], "causes": list(c["causes"]), "fix": c["fix"],
              "time_taken_minutes": c["time_taken_minutes"],
              "text": (f"Close to case #{c['case']} on this station (confirmed cause on record: "
                       f"{' + '.join(c['causes'])}; fix: {c['fix']}; {c['time_taken_minutes']} min)."),
              "recurrence_text": recurrence["text"] if recurrence and recurrence["case"] == c["case"] else None}
             for c in view["cases"] if instant(c["confirmed_at"]) < opened and instant(c["opened_at"]) < opened]
    similar = [{"incident_id": e["incident_id"],
                "text": ("Similar to an earlier episode resolved with no cause found"
                         + (f" ({e['resolution_note']})." if e.get("resolution_note") else "."))}
               for e in view["similar_episodes"] if instant(e["opened_at"]) < opened]
    return cases, similar


def _procedure(catalog, incident, where):
    top = where[0] if where else None
    found = find_procedure(catalog, incident, top and top["cause"], top and top["id"])
    if found is None:
        return None
    tag = {"known_cause": top["cause"], "component": top["id"]} if top else None
    match = "tag" if tag and tag in found.get("tags", []) else "first_checks"
    return {"id": found["id"], "version": found["version"], "title": found["title"],
            "language": found.get("language"), "source": found["source"],
            "source_signature": found["source_signature"], "match": match, "tag": tag if match == "tag" else None,
            "steps": [{"id": s["id"], "section": s["section"], "instruction": s["instruction"],
                       "safety": s.get("safety", False)} for s in found["steps"]]}


def build_pack(incident, evidence, deviations, named, catalog, catalog_error=None, measures=None, forecast=None,
               cases=None):
    """The evidence pack of one incident episode (see the module docstring). Pure: the same inputs give the same
    pack, and its `id` is a hash of its content. `forecast`: the early warning's view of the episode, if it runs.
    `cases`: case memory's view of the episode (`case_memory.for_incident`), if it runs."""
    case_matches, similar = _case_memory(cases, incident)
    machine = MACHINES.get(incident["source"], incident.get("asset_name") or incident["source"])
    fault = next((e for e in evidence if e["role"] in ANCHORS), None)
    warning = incident["kind"] == "warning"
    # A warning episode names no likely cause (spec #83): the likely-causes model is measured at the fault report.
    likely = None if warning else _likely_causes(named, measures)
    where = []
    for cause in (likely or {}).get("causes", []):
        place = component(cause["station"], cause["cause"])
        if place and place["id"] not in {w["id"] for w in where}:
            where.append({"cause": cause["cause"], **place})
    pack = {"version": PACK_VERSION,
            "incident": {key: incident.get(key) for key in ("id", "dataset_id", "kind", "title", "source",
                                                             "endpoint", "asset_name", "location", "recorded_at")},
            "machine": machine, "evidence": evidence,
            "what_happened": _facts(evidence, fault and instant(fault["source_timestamp"])),
            "deviations": [d for d in (_deviation(d, evidence, machine, incident["source"]) for d in deviations)
                           if d],
            "likely_causes": likely, "where_to_fix": where,
            # A warning plans the SOP of the fault 104 it warns of: the same tag lookup.
            "procedure": _procedure(catalog, incident | {"kind": "fault"} if warning else incident, where),
            "catalog_error": catalog_error,
            "unfamiliar_pattern": _unfamiliar(named), "forecast": _forecast(forecast), "case_matches": case_matches,
            "similar_episodes": similar}
    pack["id"] = sha256(encode(pack).encode()).hexdigest()[:16]
    return pack


# ---- What an explanation may say ----------------------------------------------------------------------------------

# Per language (#55): how a number is written (German: decimal comma) and what counts as a token to check. A German
# text that writes 504.5 states no number the German pack shows: the decimal point is the wrong format there.
NUMBERS = {"en": re.compile(r"\d+(?:\.\d+)?"), "de": re.compile(r"\d+(?:[.,]\d+)*")}
NUMBER = NUMBERS["en"]
WORDS = {"held-out", "first-checks", "end-of-stroke", "straight-line", "p-wert"}  # hyphenated plain words, not IDs
TOKENS = {"en": re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+|\d+(?:\.\d+)?|packs/min|\bms\b|\bbar\b"),
          "de": re.compile(r"[^\W\d_]\w*(?:-[^\W_]+)+|\d+(?:[.,]\d+)*|Packungen/min|packs/min|\bms\b|\bbar\b")}
TOKEN = TOKENS["en"]
ALL_UNITS = {*UNITS, "Packungen/min"}
CONFIGURED = {"en": "configured", "de": "eingestellt"}


def pack_texts(value, key=""):
    """Every shown text in `value` (a pack or part of one): each "text" or "*_text" string, in order."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from pack_texts(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from pack_texts(v, key)
    elif isinstance(value, str) and (key == "text" or key.endswith("_text")):
        yield value


def allowed(pack, language=DEFAULT_LANGUAGE):
    """What an incident explanation in `language` may state, all from the pack: numbers (as shown in that
    language), units, component IDs, SOP IDs, step IDs, evidence IDs, the safety steps (verbatim, in SOP order),
    and the literal names and texts it may quote (machines, components, locations, causes, the SOP's title and
    steps), each in that language."""
    pack = localize(pack, language)
    procedure = pack["procedure"] or {}
    steps = procedure.get("steps", [])
    likely = pack["likely_causes"] or {}
    units = {e["unit"] for e in pack["evidence"] if e["unit"]} | {d["unit"] for d in pack["deviations"]}
    units |= {"packs/min" for d in pack["deviations"] if d["line_speed_text"]}
    literals = {pack["machine"], *(e["machine"] for e in pack["evidence"]), *(e["signal"] for e in pack["evidence"]),
                *(pack["incident"].get(key) for key in ("title", "asset_name", "location") if pack["incident"].get(key)),
                *(c["name"] for c in likely.get("causes", [])),
                *(s for c in likely.get("causes", []) for s in c["stations"]),
                *(w[key] for w in pack["where_to_fix"] for key in ("id", "name", "location", "machine")),
                *(procedure.get(key) for key in ("id", "version", "title", "language") if procedure.get(key)),
                *(s["id"] for s in steps), *(s["instruction"] for s in steps),
                *(t for t in pack_texts(pack.get("forecast") or {}) if t),
                *(t for t in pack_texts([pack.get("case_matches"), pack.get("similar_episodes")]) if t),
                *((pack.get("unfamiliar_pattern") or {}).get(key) for key in ("label", "text") if pack.get(
                    "unfamiliar_pattern"))}
    return {"numbers": {n for text in pack_texts(pack) for n in NUMBERS[language].findall(text)},
            "units": {unit(u, language) for u in units},
            "components": {w["id"] for w in pack["where_to_fix"]},
            "procedures": {procedure["id"]} if procedure else set(), "steps": {s["id"] for s in steps},
            "evidence": {str(e["id"]) for e in pack["evidence"]},
            "safety": [s["instruction"] for s in steps if s["safety"]], "literals": literals}


def strip_literals(text, literals):
    """`text` with each pack literal it quotes taken out, longest first. Only whole quotes count: a literal inside a
    longer word or number ("de" in "Guide", "1.1" in "11.15") stays."""
    for literal in sorted(literals, key=len, reverse=True):
        text = re.sub(rf"(?<![^\W_.])(?<!\d,){re.escape(literal)}(?![^\W_]|[.,]\d)", " ", text)
    return text


def unsupported(text, pack, language=DEFAULT_LANGUAGE, known=None):
    """The numbers, units and IDs in `text` (written in `language`) that the pack does not hold, in order. Quoted
    pack literals (names, locations, SOP steps) are taken out first, so their own digits count as quoted, not
    stated."""
    known = known or allowed(pack, language)
    rest = strip_literals(text, known["literals"])
    found = []
    for token in TOKENS[language].findall(rest):
        if token[0].isdigit():
            ok = token in known["numbers"]
        elif token in ALL_UNITS:
            ok = token in known["units"]
        else:
            ok = token.lower() in WORDS or token in known["components"] | known["procedures"] | known["steps"]
        if not ok:
            found.append(token)
    return found


CAUSAL = re.compile(r"\b(because|caused|causes? the|root cause|diagnos[ei]s|due to"
                    r"|weil|verursach\w*|aufgrund|wegen|grundursache|ursache ist|diagnose\w*|führt\w* zu)\b"
                    r"|→|->|⇒", re.I)


def steps_as_approved(steps, procedure, language=DEFAULT_LANGUAGE):
    """Whether an explanation's checklist steps are the SOP's: its steps in order with their safety marks, each
    word for word. When the viewer's language differs from the SOP's (#55), a non-safety step may be phrased in the
    viewer's language; a safety step is always the approved wording, word for word (spec story 33)."""
    sop = procedure.get("steps", [])
    if [(s.get("id"), bool(s.get("safety"))) for s in steps] != [(s["id"], s["safety"]) for s in sop]:
        return False
    across = bool(procedure.get("language")) and procedure["language"] != language
    for mine, approved in zip(steps, sop):
        if mine.get("instruction") == approved["instruction"]:
            continue
        if not across or approved["safety"]:
            return False
    return True


def score(explanation, pack, language=DEFAULT_LANGUAGE):
    """Score an incident explanation in `language` against its evidence pack, whoever wrote it (the template, or
    #54's local model, which must use the same shape: {sections: [{id, heading, lines: [{text, evidence}],
    steps?}]}).

    Returns {checks: {name: bool}, passed, total, passes, unsupported, uncited}. The template passes every check
    by construction; it is the baseline a model-written explanation is scored against."""
    shown = localize(pack, language)
    sections = {s.get("id"): s for s in explanation.get("sections", [])}
    every = [line for s in explanation.get("sections", []) for line in s.get("lines", [])]
    text = " ".join(line.get("text", "") for line in every)
    known = {e["id"] for e in pack["evidence"]}
    uncited = [line.get("text", "") for line in every if not line.get("evidence")
               or not set(line["evidence"]) <= known]
    found = unsupported(text, pack, language)
    procedure = pack["procedure"] or {}
    section_text = {key: " ".join(line.get("text", "") for line in s.get("lines", [])) for key, s in sections.items()}
    likely = shown["likely_causes"]
    checks = {
        "sections": [s.get("id") for s in explanation.get("sections", [])] == list(SECTIONS),
        "pack": explanation.get("pack_id") == pack["id"],
        "every_line_cited": not uncited,
        "nothing_unsupported": not found,
        "no_causal_wording": not CAUSAL.search(text),
        "likely_causes_named": all(c["name"] in section_text.get("likely-causes", "")
                                   for c in (likely or {}).get("causes", [])),
        "confidence_labelled": likely is None or CONFIGURED[language] in section_text.get("likely-causes", ""),
        "where_to_fix_named": all(w["id"] in section_text.get("where-to-fix", "")
                                  and w["location"] in section_text.get("where-to-fix", "")
                                  for w in shown["where_to_fix"]),
        "sop_cited": not procedure or procedure["id"] in section_text.get("checklist", ""),
        "steps_verbatim": steps_as_approved(sections.get("checklist", {}).get("steps", []), procedure, language),
    }
    passed = sum(checks.values())
    return {"checks": checks, "passed": passed, "total": len(checks), "passes": passed == len(checks),
            "unsupported": found, "uncited": uncited}


# ---- The template -------------------------------------------------------------------------------------------------

# The template's fixed words, per language (#55). The facts come from the pack, localized (`language.localize`).
# Why a warning episode's explanation names no likely cause (spec #83): the likely-causes model is measured at the
# fault report, not at the warning time. At the warning time the warning-time model (gate on) or its nearest-match
# rule names one beside the explanation, an inference with its own numbers (owner, 2026-11-28); the pack holds none.
# No hyphenated words: the shared checker reads those as IDs.
NO_LIKELY_WARNING = ("This explanation names no likely cause. At the warning time a likely cause is shown only beside "
                     "it, as an inference by the nearest match rule or the warning time model, with its measured "
                     "numbers.")

PHRASES = {
    "en": {
        "fault": "{machine} reported fault code {value}.",
        "span_hours": " in the {hours} machine hours before the fault", "span": " before the fault",
        "went": "{machine} {signal} went from {start} to {end}{span}.", "read": "{machine} {signal} read {end}{span}.",
        "above": "above", "below": "below", "at": " at {speed}",
        "deviation": "{machine} {signal} left its healthy baseline: {value}, {excess} {direction} the healthy band "
                     "of {band}{speed}. A deviation is an inference from the healthy bands.",
        "forecast": "An early warning is a forecast from the stroke times reported before the fault.",
        "likely": "Likely causes", "likely_level": "Likely causes · confidence level {level} (setting)",
        "no_likely": "No likely causes were named for this incident episode.",
        "not_measured": "not measured (no held-out measures)",
        "confidence": "Confidence level {configured}; {measured}.",
        "shared": ", one shared cause for {stations}", "and": " and ",
        "no_known": "No known cause reaches the {level} confidence level.",
        "missing": "No {sensor} reports were available for this.",
        "inference": "An inference from the evidence, not a confirmed cause.",
        "case": "Case memory: {text}", "disagree": "The close cases disagree.",
        "case_note": "A case match points to an earlier case's confirmed cause; it does not confirm this episode's "
                     "cause.",
        "where": "{name}: {location} ({machine}).", "no_component": "No component is named. Start at {machine}.",
        "no_sop": "Procedure needed: no approved SOP applies. No steps have been generated.",
        "sop": "From approved SOP {id} version {version}: {title}.",
        "tag": "Found by tag: known cause {cause}, component {component}.",
        "first_checks": "No SOP is tagged for a likely cause: these are the generic first checks.",
        "sop_language": "Steps in the manufacturer's language ({language}), copied verbatim. Safety steps are marked.",
        "what-happened": "What happened", "where-to-fix": "Where to fix", "checklist": "Incident checklist",
        "title": "Incident explanation",
        "notice": "Written by a fixed template from the evidence pack. It adds no facts.",
        # A warning episode's pack (#75): the machine may stop; it has not.
        "warning": "{machine} may stop within {horizon}: the early warning forecasts timeouts. It has not stopped "
                   "and reports no fault.",
        "span_hours_warning": " in the {hours} machine hours before the warning", "span_warning": " before the warning",
        "forecast_warning": "An early warning is a forecast from the stroke times reported so far, not a reported "
                            "state.",
        "no_likely_warning": NO_LIKELY_WARNING,
        "title_warning": "Warning explanation",
    },
    "de": {
        "fault": "{machine} meldete Fehlercode {value}.",
        "span_hours": " in den {hours} Maschinenstunden vor der Störung", "span": " vor der Störung",
        "went": "{machine}, {signal}: von {start} auf {end}{span}.", "read": "{machine}, {signal}: {end}{span}.",
        "above": "über", "below": "unter", "at": " bei {speed}",
        "deviation": "{machine}, {signal} hat den Normalbereich verlassen: {value}, {excess} {direction} dem "
                     "Normalbereich von {band}{speed}. Eine Abweichung ist eine Schlussfolgerung aus den "
                     "Normalbereichen.",
        "forecast": "Eine Frühwarnung ist eine Prognose aus den Hubzeiten, die vor der Störung gemeldet wurden.",
        "likely": "Wahrscheinliche Ursachen",
        "likely_level": "Wahrscheinliche Ursachen · Konfidenzniveau {level} (Einstellung)",
        "no_likely": "Für diese Störungsepisode wurden keine wahrscheinlichen Ursachen genannt.",
        "not_measured": "nicht gemessen (keine Messwerte auf zurückgehaltenen Störungen)",
        "confidence": "Konfidenzniveau {configured}; {measured}.",
        "shared": ", eine gemeinsame Ursache für {stations}", "and": " und ",
        "no_known": "Keine bekannte Ursache erreicht das Konfidenzniveau von {level}.",
        "missing": "Dafür lagen keine Meldungen von {sensor} vor.",
        "inference": "Eine Schlussfolgerung aus der Evidenz, keine bestätigte Ursache.",
        "case": "Fallgedächtnis: {text}", "disagree": "Die ähnlichen Fälle widersprechen sich.",
        "case_note": "Ein Fallabgleich verweist auf die bestätigte Ursache eines früheren Falls; er bestätigt nicht "
                     "die Ursache dieser Episode.",
        "where": "{name}: {location} ({machine}).",
        "no_component": "Kein Bauteil genannt. Beginnen Sie bei {machine}.",
        "no_sop": "Verfahren benötigt: keine freigegebene SOP trifft zu. Es wurden keine Schritte erzeugt.",
        "sop": "Aus der freigegebenen SOP {id} Version {version}: {title}.",
        "tag": "Per Tag gefunden: bekannte Ursache {cause}, Bauteil {component}.",
        "first_checks": "Keine SOP ist für eine wahrscheinliche Ursache getaggt: dies sind die allgemeinen "
                        "Erstprüfungen.",
        "sop_language": "Schritte in der Sprache der SOP ({language}), wörtlich übernommen. Sicherheitsschritte "
                        "sind markiert.",
        "what-happened": "Was geschah", "where-to-fix": "Wo beheben", "checklist": "Checkliste zur Störung",
        "title": "Erklärung zur Störung",
        "notice": "Von einer festen Vorlage aus dem Evidenzpaket geschrieben. Sie fügt keine Fakten hinzu.",
        "warning": "{machine} kann innerhalb von {horizon} stoppen: die Frühwarnung prognostiziert "
                   "Zeitüberschreitungen. Die Maschine hat nicht gestoppt und meldet keinen Fehler.",
        "span_hours_warning": " in den {hours} Maschinenstunden vor der Frühwarnung",
        "span_warning": " vor der Frühwarnung",
        "forecast_warning": "Eine Frühwarnung ist eine Prognose aus den bisher gemeldeten Hubzeiten, kein gemeldeter "
                            "Zustand.",
        "no_likely_warning": "Diese Erklärung nennt keine wahrscheinliche Ursache. Zum Zeitpunkt der Frühwarnung "
                             "steht eine wahrscheinliche Ursache nur daneben, als Schluss der einfachen Regel des "
                             "nächsten Treffers oder des Modells für den Zeitpunkt der Frühwarnung, mit ihren "
                             "gemessenen Zahlen.",
        "title_warning": "Erklärung zur Frühwarnung",
    },
}


def _line(text, evidence):
    return {"text": text, "evidence": list(evidence)}


def is_warning(pack):
    """Whether the pack is a warning episode's (#75): the machine may stop; it has not."""
    return pack["incident"].get("kind") == "warning"


def _what_happened(pack, say):
    lines, warning = [], is_warning(pack)
    for fact in pack["what_happened"]:
        if fact["kind"] == "fault":
            lines.append(_line(say("fault", machine=fact["machine"], value=fact["value_text"]), fact["evidence"]))
            continue
        if fact["kind"] == "warning":
            lines.append(_line(say("warning", machine=fact["machine"], horizon=pack["forecast"]["horizon_text"]),
                               fact["evidence"]))
            continue
        spans = ("span_hours_warning", "span_warning") if warning else ("span_hours", "span")
        span = say(spans[0], hours=fact["machine_hours_text"]) if fact.get("machine_hours_text") else say(spans[1])
        if fact["from"] and fact["from"]["text"] != fact["to"]["text"]:
            text = say("went", machine=fact["machine"], signal=fact["signal"], start=fact["from"]["text"],
                       end=fact["to"]["text"], span=span)
        else:
            text = say("read", machine=fact["machine"], signal=fact["signal"], end=fact["to"]["text"], span=span)
        lines.append(_line(text, fact["evidence"]))
    for d in pack["deviations"]:
        speed = say("at", speed=d["line_speed_text"]) if d["line_speed_text"] else ""
        lines.append(_line(say("deviation", machine=d["machine"], signal=d["signal"], value=d["value_text"],
                               excess=d["excess_text"], direction=say(d["direction"]), band=d["band_text"],
                               speed=speed), d["evidence"] or _fault(pack)))
    forecast = pack.get("forecast")
    if forecast:
        lines.append(_line(f"{forecast['label_text']}.", _fault(pack)))
        if forecast["detail_text"]:
            lines.append(_line(forecast["detail_text"], _fault(pack)))
        lines.append(_line(say("forecast_warning" if warning else "forecast"), _fault(pack)))
    return lines


def _fault(pack):
    """The decision-time report every line without its own evidence cites: the fault report, or for a warning
    episode the report its warning opened on."""
    return [e["id"] for e in pack["evidence"] if e["role"] in ANCHORS][:1]


def _likely(pack, say):
    likely, cited, warning = pack["likely_causes"], _fault(pack), is_warning(pack)
    if likely is None:
        return say("likely"), [_line(say("no_likely_warning" if warning else "no_likely"), cited),
                               *_cases(pack, say)]
    level = likely["confidence_text"]
    measured = likely["measured"]["text"] if likely["measured"] else say("not_measured")
    lines = [_line(say("confidence", configured=likely["configured_text"], measured=measured), cited)]
    for cause in likely["causes"]:
        shared = say("shared", stations=say("and").join(cause["stations"])) if cause["shared"] else ""
        lines.append(_line(f"{cause['name']}{shared}.", cited))
    check = pack.get("unfamiliar_pattern")
    if check:
        lines.append(_line(f"{check['label']}: {check['text']}", cited))
    elif not likely["causes"]:
        lines.append(_line(say("no_known", level=level), cited))
    for sensor in likely["missing_sensors"]:
        lines.append(_line(say("missing", sensor=sensor), cited))
    lines += _cases(pack, say)
    lines.append(_line(say("inference"), cited))
    return say("likely_level", level=level), lines


def _cases(pack, say):
    """Case memory's lines: each close earlier case and similar episode, as the pack holds them."""
    cases, similar, cited = pack.get("case_matches") or [], pack.get("similar_episodes") or [], _fault(pack)
    if not cases and not similar:
        return []
    lines = [_line(say("case", text=c["text"]), cited) for c in cases]
    lines += [_line(c["recurrence_text"], cited) for c in cases if c["recurrence_text"]]
    if len({name for c in cases for name in c["causes"]}) > 1:
        lines.append(_line(say("disagree"), cited))
    lines += [_line(say("case", text=e["text"]), cited) for e in similar]
    lines.append(_line(say("case_note"), cited))
    return lines


def _where(pack, say):
    cited = _fault(pack)
    lines = [_line(say("where", name=w["name"], location=w["location"], machine=w["machine"]), cited)
             for w in pack["where_to_fix"]]
    if not lines:
        lines.append(_line(say("no_component", machine=pack["machine"]), cited))
    return lines


def _checklist(pack, say):
    procedure, cited = pack["procedure"], _fault(pack)
    if procedure is None:
        return [_line(say("no_sop"), cited)], []
    lines = [_line(say("sop", id=procedure["id"], version=procedure["version"], title=procedure["title"]), cited)]
    if procedure["match"] == "tag":
        lines.append(_line(say("tag", cause=procedure["tag"]["known_cause"],
                               component=procedure["tag"]["component"]), cited))
    else:
        lines.append(_line(say("first_checks"), cited))
    if procedure["language"]:
        lines.append(_line(say("sop_language", language=procedure["language"]), cited))
    return lines, [dict(step) for step in procedure["steps"]]


def phrases(language):
    """`say(key, **parts)`: the template's fixed words in `language`."""
    words = PHRASES[language]
    return lambda key, **parts: words[key].format(**parts)


def template(pack, language=DEFAULT_LANGUAGE):
    """The incident explanation a fixed template writes from the evidence pack alone, in `language` ("en", "de").
    Deterministic. Both languages state the same facts, line for line, with the same citations; SOP steps are
    copied verbatim in the SOP's own language whatever the viewer's language."""
    say, shown = phrases(language), localize(pack, language)
    heading, likely = _likely(shown, say)
    checklist, steps = _checklist(shown, say)
    sections = [{"id": "what-happened", "heading": say("what-happened"), "lines": _what_happened(shown, say)},
                {"id": "likely-causes", "heading": heading, "lines": likely},
                {"id": "where-to-fix", "heading": say("where-to-fix"), "lines": _where(shown, say)},
                {"id": "checklist", "heading": say("checklist"), "lines": checklist, "steps": steps}]
    return {"writer": "template", "pack_id": pack["id"], "language": language,
            "title": say("title_warning" if is_warning(pack) else "title"),
            "notice": say("notice"), "fallback": None, "sections": sections}


# ---- Runtime: one pack per fault incident episode -----------------------------------------------------------------

class Explainer:
    """Builds the evidence pack of each new fault incident episode once its inputs have settled: its likely causes
    named (with `likely_causes`) and its fault report judged by the healthy baseline (with `baseline`), or after
    `patience` seconds, whichever comes first."""

    def __init__(self, workflow, evidence_path, inference_path, *, likely_causes=False, baseline=False,
                 early_warning=False, case_memory=False, settle=1.0, patience=20.0):
        self.workflow, self.evidence_path, self.inference_path = workflow, evidence_path, inference_path
        if Path(workflow.inference_path).resolve() != Path(inference_path).resolve():
            raise ValueError("The explainer and the workflow must share one inference store")
        self.likely_causes, self.baseline, self.settle, self.patience = likely_causes, baseline, settle, patience
        self.early_warning, self.case_memory = early_warning, case_memory

    def _ready(self, incident, now):
        age = (now - instant(incident["recorded_at"])).total_seconds()
        if age < self.settle:
            return False
        if age >= self.patience:
            return True
        if self.likely_causes and incident["kind"] == "fault" and incident["id"] not in consumer_state(
                self.inference_path, LIKELY_CAUSES)[1].get("incidents", []):
            return False
        if self.case_memory and incident["source"] in SOURCES:
            from .case_memory import MODEL_ID as CASE_MEMORY
            compared = consumer_state(self.inference_path, CASE_MEMORY)[1]
            if incident["id"] not in compared.get("incidents", []) or (
                    incident["kind"] == "fault" and incident["id"] in compared.get("warnings", [])):
                return False  # case memory has not compared it yet (a taken-over record: not at its stop yet)
        fault = next((r for r in incident["references"] if r["kind"] == "observation"), None)
        if self.early_warning and fault and incident["source"] in SOURCES and incident["kind"] == "fault":
            from .early_warning import CONSUMER
            if evaluated_up_to(self.inference_path, CONSUMER) < fault["row_id"]:
                return False  # the early warning has not yet closed on this fault report
        return not (self.baseline and fault and evaluated_up_to(self.inference_path, BASELINE) < fault["row_id"])

    def step(self, now=None):
        """Build every settled fault episode's and warning episode's pack not built yet. Returns how many were
        built. A warning episode that became the incident episode when its station stopped (ADR 0008) gets a new
        pack for the stop; its warning pack is kept."""
        now = instant(now or utc_now())
        if not self.workflow.path.exists():
            return 0
        done = evidence_pack_kinds(self.inference_path)
        listed = self.workflow.view()
        pending = [i for i in [*reversed(listed["incidents"]), *reversed(listed["warnings"])]
                   if i["kind"] in ("fault", "warning") and i["kind"] not in done.get(i["id"], ())
                   and self._ready(i, now)]
        if not pending:
            return 0
        try:
            catalog, error = read_catalog(self.workflow.procedure_catalog), None
        except WorkflowError as problem:
            catalog, error = [], str(problem)
        chosen = {}
        with closing(connect_readonly(self.evidence_path)) as db:
            for incident in pending:
                deviations = deviations_at(self.inference_path, incident["source"], incident["recorded_at"])
                # A warning episode names no likely cause (spec #83).
                named = None if incident["kind"] == "warning" else for_incident(self.inference_path, incident["id"])
                card = named and read_model(self.inference_path, named["model"]["id"], named["model"]["version"])
                forecast = None
                if incident["kind"] == "warning":  # the warning itself, as it was when it opened (#75)
                    from . import early_warning
                    forecast = early_warning.episode_forecast(self.inference_path, incident["warnings"],
                                                              incident["references"][0]["row_id"])
                    if forecast is None:
                        continue  # its warning is not readable: no pack can say what it warned of
                elif self.early_warning and incident["source"] in SOURCES:
                    from . import early_warning
                    stop = incident.get("warned_by") and db.execute(  # a taken-over warning: up to its stop (#97)
                        "SELECT source_timestamp, received_at FROM observations WHERE id=?",
                        (incident["references"][0]["row_id"],)).fetchone()
                    forecast = early_warning.for_incident(self.inference_path, incident, named,
                                                          stop and (stop["source_timestamp"] or stop["received_at"]))
                cases = None
                if self.case_memory and incident["source"] in SOURCES:
                    from . import case_memory
                    cases = case_memory.for_incident(self.inference_path, incident["id"])
                chosen[incident["id"]] = (deviations, key_observations(db, incident, deviations), named,
                                          ((card or {}).get("params") or {}).get("measures"), forecast, cases)
        packs = {}
        pending = [incident for incident in pending if incident["id"] in chosen]
        with self.workflow.connection(True) as db:  # the evidence references: provenance, kept with the team record
            for incident in pending:
                deviations, rows, named, measures, forecast, cases = chosen[incident["id"]]
                evidence = []
                for role, row in rows:
                    reference = self.workflow.reference(db, incident["dataset_id"], "observation", row)
                    evidence.append(evidence_item(role, row, reference))
                packs[incident["id"]] = build_pack(incident, evidence, deviations, named, catalog, error, measures,
                                                   forecast, cases)
        with InferenceStore(self.inference_path) as store:  # the packs: made by code from evidence
            for identifier, pack in packs.items():
                store.record_pack(identifier, pack)
        return len(pending)


def planned_sop(catalog_path):
    """The early warning's `sop` seam (#57): `sop(cause letter, station) -> {id, version, title} | None`, the latest
    approved SOP tagged with that known cause and the machine map's component for it (the same tag lookup as the
    evidence pack's checklist, without the generic first-checks fallback). The catalog is re-read when it changes."""
    cache = {}

    def sop(cause, station):
        place = component(station, cause)
        if place is None or catalog_path is None:
            return None
        try:
            stamp = os.stat(catalog_path).st_mtime_ns
            if cache.get("stamp") != stamp:
                cache.update(stamp=stamp, items=read_catalog(catalog_path))
        except (OSError, WorkflowError):
            return None
        found = tagged(cache["items"], {"known_cause": cause, "component": place["id"]})
        return found and {"id": found["id"], "version": found["version"], "title": found["title"]}
    return sop


class Worker(workers.Worker):
    """Runs an Explainer on a server thread (`embodiq.workers.Worker`)."""

    def __init__(self, explainer, interval=0.25):
        self.explainer = explainer
        super().__init__("Incident explanation", "embodiq-explanations", explainer, interval)
