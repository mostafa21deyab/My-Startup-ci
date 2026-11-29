"""What the Live board's Brain and Agent panels show for the selected machine (#89, spec #83), in the viewer's
language. Pure: both read what other layers already stored and add no inference of their own.

`agent(detail, language)`: the real steps of an episode's investigation, from its detail (`dashboard.episode_detail`):
what the evidence pack gathered (procedure, deviations, signals, past cases: the order the explainer reads them), the
local model's run on it, and then "checked against the evidence" or "template shown: <reason>" (no causal word: the
Live page's wording guard). A step is "done" only when the stored record says so; nothing is animated or guessed, and
steps that are not built (spare parts, work orders) are never listed. The four gathering steps are stored together,
as one evidence pack, so they tick together, and `investigate_note` says so.

`models(layers, language)`: each Brain model layer's state on this server: on, off (not loaded), or failed (its
server thread stopped on an error), so the panel can say which path ran.

The words are written here in both languages (not matched afterwards like `language.py`'s), as `writer.py` writes
its path names. Signal ids, SOP ids and versions and a runtime's own error text stay as they are.
"""

WORDS = {
    "en": {
        "signals": "Signals gathered", "deviations": "Deviations checked", "past_cases": "Past cases compared",
        "procedure": "Procedure chosen", "no_pack": "Evidence pack not built yet",
        "deviation": lambda n: f"{n} deviation" + ("" if n == 1 else "s"),
        "deviation_of": lambda signal, side: f"{signal} {side} its healthy band",
        "above": "above", "below": "below", "no_deviation": "no deviation in the pack",
        "cases": lambda matches, similar: (f"{matches} case match" + ("" if matches == 1 else "es")
                                           + f" · {similar} similar episode" + ("" if similar == 1 else "s")),
        "sop": lambda sop: f"SOP {sop['id']} {sop['version']}", "no_sop": "No approved SOP applies",
        "model_off": "Local model off", "model_waiting": "Local model not asked yet",
        "model_queued": "Local model queued", "model_running": "Local model writing",
        "model_done": "Local model wrote a text", "model_failed": "Local model run failed",
        "model_other_pack": "Local model not asked for this evidence pack",
        "model_other_language": "Local model not asked in this language",
        "checked": "Checked against the evidence", "text_waiting": "Text not written yet",
        "template": lambda why: f"Template shown: {why}",
        "why_off": "the local model is off", "why_waiting": "the local model was not asked yet",
        "why_running": "the local model is still writing", "why_failed": "the local model run failed",
        "why_other_pack": "the local model was not asked for this evidence pack",
        "why_other_language": "the local model was not asked in this language",
        "working": "investigating…", "done": "done",
        "on": "on", "off": "off", "error": "failed",
        "together": "In the order they were read; all four finished together, when the evidence pack was stored",
    },
    "de": {
        "signals": "Signale gesammelt", "deviations": "Abweichungen geprüft", "past_cases": "Frühere Fälle verglichen",
        "procedure": "Anweisung gewählt", "no_pack": "Evidenzpaket noch nicht gebaut",
        "deviation": lambda n: f"{n} Abweichung" + ("" if n == 1 else "en"),
        "deviation_of": lambda signal, side: f"{signal} {side} seinem Normalband",
        "above": "über", "below": "unter", "no_deviation": "keine Abweichung im Evidenzpaket",
        "cases": lambda matches, similar: (f"{matches} Falltreffer · {similar} ähnliche Episode"
                                           + ("" if similar == 1 else "n")),
        "sop": lambda sop: f"SOP {sop['id']} {sop['version']}", "no_sop": "Keine freigegebene SOP zutreffend",
        "model_off": "Lokales Modell aus", "model_waiting": "Lokales Modell noch nicht gefragt",
        "model_queued": "Lokales Modell in der Warteschlange", "model_running": "Lokales Modell schreibt",
        "model_done": "Lokales Modell hat einen Text geschrieben", "model_failed": "Lauf des lokalen Modells fehlgeschlagen",
        "model_other_pack": "Lokales Modell zu diesem Evidenzpaket nicht gefragt",
        "model_other_language": "Lokales Modell in dieser Sprache nicht gefragt",
        "checked": "Gegen die Belege geprüft", "text_waiting": "Text noch nicht geschrieben",
        "template": lambda why: f"Vorlage angezeigt: {why}",
        "why_off": "das lokale Modell ist aus", "why_waiting": "das lokale Modell wurde noch nicht gefragt",
        "why_running": "das lokale Modell schreibt noch", "why_failed": "der Lauf des lokalen Modells schlug fehl",
        "why_other_pack": "das lokale Modell wurde zu diesem Evidenzpaket nicht gefragt",
        "why_other_language": "das lokale Modell wurde in dieser Sprache nicht gefragt",
        "working": "untersucht…", "done": "fertig",
        "on": "an", "off": "aus", "error": "fehlgeschlagen",
        "together": "In der Reihenfolge, in der sie gelesen wurden; alle vier waren zugleich fertig, als das "
                    "Evidenzpaket gespeichert wurde",
    },
}


MODELS = ("healthy-bands", "tspulse", "early-warning", "chronos", "likely-causes", "case-memory", "local-model")
STATES = {"running": "on", "error": "error", "stopped": "error"}


def models(layers, language):
    """Each Brain model layer's state (`layers`: id -> its server thread, True when it has none of its own, or None
    when it is not loaded): on, off, or error with the thread's own error text."""
    say, shown = WORDS[language], {}
    for identifier in MODELS:
        layer = layers.get(identifier)
        status = layer.status() if hasattr(layer, "status") else {"state": "running" if layer else None}
        state = STATES.get(status["state"], "off")
        shown[identifier] = {"state": state, "label": say[state]}
        if state == "error":
            shown[identifier]["error"] = status.get("error") or status["state"]
    return shown


def _step(identifier, phase, status, label, detail=None):
    return {"id": identifier, "phase": phase, "status": status, "label": label, "detail": detail}


def _gathered(pack, say):
    """The Investigate phase: what the evidence pack holds, each named, in the order the explainer reads them (the
    procedure catalog, then the deviations, the signals around them and the past cases); all done once it is stored,
    together: the server knows no earlier moment for any one of them."""
    if not pack:
        return [_step("evidence", "investigate", "waiting", say["no_pack"])]
    signals = list(dict.fromkeys(e["signal"] for e in pack["evidence"] if e.get("signal")))
    deviations = pack.get("deviations") or []
    named = list(dict.fromkeys(say["deviation_of"](d["signal"], say[d["direction"]]) for d in deviations))
    sop = pack.get("procedure")
    return [
        _step("procedure", "investigate", "done", say["procedure"], say["sop"](sop) if sop else say["no_sop"]),
        _step("deviations", "investigate", "done", say["deviations"],
              " · ".join([say["deviation"](len(deviations)), *named]) if deviations else say["no_deviation"]),
        _step("signals", "investigate", "done", say["signals"], ", ".join(signals)),
        _step("past_cases", "investigate", "done", say["past_cases"],
              say["cases"](len(pack.get("case_matches") or []), len(pack.get("similar_episodes") or [])))]


def _run(investigation, explanation, language):
    """The model step's state: the newest run on this record, and whether it words the shown evidence pack in the
    viewer's `language` (a run words one language, #59)."""
    runs = (investigation or {}).get("runs") or []
    if not runs:
        return "off" if (investigation or {}).get("availability") != "configured" else "waiting"
    run = runs[0]
    status = run["status"]
    if status in ("queued", "running"):
        return status
    if status == "completed":
        result = run.get("result") or {}
        if explanation and result.get("pack_id") and result["pack_id"] != explanation.get("pack_id"):
            return "other_pack"  # a run on the warning's pack; the stop's pack was not worded (ADR 0008)
        if language not in (result.get("languages") or {language: None}):
            return "other_language"
        return "done"
    return "failed"


MODEL_STEP = {"off": ("skipped", "model_off"), "waiting": ("waiting", "model_waiting"),
              "queued": ("waiting", "model_queued"), "running": ("running", "model_running"),
              "done": ("done", "model_done"), "failed": ("failed", "model_failed"),
              "other_pack": ("waiting", "model_other_pack"),
              "other_language": ("waiting", "model_other_language")}
WHY = {"off": "why_off", "waiting": "why_waiting", "queued": "why_running", "running": "why_running",
       "failed": "why_failed", "other_pack": "why_other_pack", "other_language": "why_other_language",
       "done": "why_running"}


def agent(detail, language):
    """The Agent panel of one episode (`detail`: its API view, already in `language`)."""
    say = WORDS[language]
    investigation, explanation = detail.get("investigation"), detail.get("explanation")
    steps = _gathered(detail.get("evidence_pack"), say)
    run = _run(investigation, explanation, language)
    status, key = MODEL_STEP[run]
    steps.append(_step("model", "explain", status, say[key],
                       (investigation or {}).get("model_title") if run in ("queued", "running", "done") else
                       (investigation or {}).get("setup") if run == "off" else None))
    if not explanation:
        steps.append(_step("explanation", "explain", "waiting", say["text_waiting"]))
    elif explanation["writer"] == "model":
        steps.append(_step("checked", "explain", "done", say["checked"], explanation["path"]["label"]))
    else:
        fallback = explanation.get("fallback")
        why = fallback["reason"][0].lower() + fallback["reason"][1:] if fallback else say[WHY[run]]
        steps.append(_step("template", "explain", "done", say["template"](why), explanation["path"]["label"]))
    working = run in ("queued", "running") or not explanation or not detail.get("evidence_pack")
    state = "working" if working else "done"
    return {"state": state, "state_label": say[state], "path": explanation and explanation["path"],
            "investigate_note": say["together"] if detail.get("evidence_pack") else None, "steps": steps}
