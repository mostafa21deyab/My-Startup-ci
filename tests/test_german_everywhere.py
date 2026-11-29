"""German everywhere (#96): with `lang=de` every text the server writes is German; with `lang=en` (or none, on an
English site) it is English. Machine-reported values (fault codes, a robot's own word) and signal ids stay as sent;
safety steps stay in the SOP's approved wording. Numbers use the German decimal comma.

Tested at the public dashboard HTTP boundary, with the fake forecaster and the fake local model at their seams, as
the warning-episode tests do.
"""

import json
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from embodiq import explanation, follow_up, language, writer
from embodiq.packaging_demo import areas
from test_healthy_baseline import wait_for
from test_incidents import get, post
from test_stop_takeover import answers, incident, incidents, stop
from test_warning_episodes import model_dir  # noqa: F401 (the trained likely-causes model, a fixture)
from test_warning_episodes import PUSHER, Writer, detail, opened, rising, served


def machine(board, source=PUSHER):
    return next(m for m in board["machines"] if m["id"] == source)


ENGLISH = re.compile(r"\b(the|of|on|since|healthy|above|below|timeouts?|trend|forecast|reports?|running|stopped|"
                     r"faulted|not|warning|likely|cause|named|model|chance|within|ahead)\b", re.I)


def english_words(text):
    """English words left in a German text (signal ids, model names and commands are not words to translate)."""
    return ENGLISH.findall(re.sub(r"StrokeTime|InletPressure|LineSpeed|Chronos[\w-]*|fake forecaster|Theil-Sen|"
                                  r"TSPulse|OPC UA|Sparkplug B|MQTT|MAD|python -m embodiq [\w-]+", "", text))


# ---- The live board ----------------------------------------------------------------------------------------------

def test_the_live_board_is_german_with_lang_de_and_english_with_lang_en(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, live_areas=areas()) as url:
        opened(url)
        wait_for(lambda: machine(get(url, "/api/live")).get("early_warning"), 30)
        en, de = get(url, "/api/live?lang=en"), get(url, "/api/live?lang=de")
        default = get(url, "/api/live")
        stop(evidence)
        stopped = wait_for(lambda: (b := get(url, "/api/live?lang=de")) and machine(b)["fault_code"] and b, 30)
        with pytest.raises(HTTPError) as refused:
            get(url, "/api/live?lang=fr")

    assert refused.value.code == 400
    assert default["language"] == "en" and machine(default)["name"] == "Pusher P1"  # the site's default language
    assert (en["language"], de["language"]) == ("en", "de")
    tile_en, tile_de = machine(en), machine(de)
    # Display names in German; ids and state codes unchanged, so the page keys off the same values.
    assert (tile_en["name"], tile_de["name"]) == ("Pusher P1", "Schieber P1")
    assert tile_de["id"] == PUSHER and tile_de["reported_state"] == "Running"
    assert tile_de["reporting_status"] == tile_en["reporting_status"]
    assert (tile_de["label"], tile_de["reporting_label"]) == ("Läuft", "Meldet")
    assert tile_de["source_label"] == "Pneumatikstation · OPC UA · simuliert, Physik vereinfacht"
    assert (tile_de["area"], tile_de["line"], tile_de["place"]) == ("Verpackung", "Zelle 1", "Verpackung · Zelle 1")
    assert de["areas"][0]["name"] == "Verpackung" and de["areas"][0]["summary"].startswith("Verpackung ")
    # The words for each state and status, for the counts bar.
    assert de["words"]["reported_state"] == {"Faulted": "Störung", "Stopped": "Gestoppt", "Running": "Läuft",
                                             "Unknown": "Unbekannt"}
    assert de["words"]["reporting_status"] == {"Reporting": "Meldet", "Quiet": "Ruhig", "Silent": "Stumm",
                                               "Not listening": "Hört nicht zu"}
    assert en["words"]["reported_state"]["Faulted"] == "Faulted"
    # Deviation and early-warning labels in German, numbers with the decimal comma, signal ids as sent.
    [deviation] = tile_de["deviations"]
    assert deviation["label"].startswith("Abweichung · StrokeTime ") and "über dem Normalband" in deviation["label"]
    assert "Packungen/min" in deviation["label"] and not english_words(deviation["label"]), deviation["label"]
    assert re.search(r"\d,\d", deviation["label"]) and not re.search(r"\d\.\d", deviation["label"])
    assert deviation["inference"] == "Normalband · Median ± 3·MAD-Bänder"
    assert deviation["signal"] == "StrokeTime" and deviation["value"] == machine(en)["deviations"][0]["value"]
    warning = tile_de["early_warning"]
    assert warning["label"].startswith("Frühwarnung · ")
    for key in ("label", "detail", "cause", "inference"):
        assert not english_words(warning[key]), (key, warning[key])
    assert tile_en["early_warning"]["label"].startswith("Early warning · ")
    assert de["untranslated"] == [] and "untranslated" not in en
    # After the stop: the machine's fault code as sent, the words around it in German.
    after = machine(stopped)
    assert after["reported_state"] == "Faulted" and after["fault_code"] == 104
    assert after["label"] == "Störung 104 · meldet gestoppt"
    assert {s["short_label"] for s in after["strip"]} <= {"Störung 104", "Läuft", "Gestoppt", "Unbekannt"}
    assert stopped["untranslated"] == []


# ---- Episode detail: a warning episode, then the incident episode it became ---------------------------------------

def shown_texts(detail):
    """The detail's texts the server worded, without the evidence packs (kept as built, in English), the
    explanations (worded per language, #55) and the follow-up answers' own lines (worded when asked)."""
    rest = {key: value for key, value in detail.items() if key not in ("evidence_pack", "explanation", "before_stop",
                                                                      "follow_up")}
    return json.dumps(rest, ensure_ascii=False)


def test_an_episode_detail_is_german_with_lang_de_and_names_match_the_live_board(tmp_path, model_dir):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, live_areas=areas(), likely_causes={"model": model_dir},
                provider=Writer(follow_up=answers)) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        warning_en, warning_de = detail(url, episode, "en"), detail(url, episode, "de")
        listed = get(url, "/api/incidents?lang=de")
        stop(evidence)
        wait_for(lambda: [i for i in incidents(url) if i["id"] == episode["id"]], 30)
        wait_for(lambda: (v := incident(url, episode["id"]))["evidence_pack"] and v["likely_causes"], 60)
        fault_en = get(url, f"/api/incidents/{episode['id']}?lang=en")
        fault_de = get(url, f"/api/incidents/{episode['id']}?lang=de")
        tile = machine(get(url, "/api/live?lang=de"))

    # The warning episode.
    assert (warning_en["title"], warning_de["title"]) == ("Early warning · may stop", "Frühwarnung · Stillstand möglich")
    assert (warning_de["asset_name"], warning_de["location"]) == ("Schieber P1", "Verpackungszelle 1 (fiktiv)")
    assert warning_de["summary"].startswith("Die Frühwarnung sagt Zeitüberschreitungen")
    assert warning_de["warning"]["state_label"] == "Prognose hält · die Maschine kann stehen bleiben"
    assert warning_de["warning"]["opened"]["label"].startswith("Frühwarnung · ")
    assert [o["label"] for o in warning_de["outcomes"]] == ["Behoben", "Fehlwarnung", "Sensorproblem",
                                                          "Betriebsänderung", "Sonstiges"]
    assert [o["code"] for o in warning_de["outcomes"]] == [o["code"] for o in warning_en["outcomes"]]
    assert {c["name"] for c in warning_de["known_causes"]} >= {"Schieber P1 · Undichtigkeit an der Verschraubung",
                                                               "Druckluftleitung · Druckabfall am Kompressor"}
    assert warning_de["deviations"][0]["label"].startswith("Abweichung · StrokeTime ")
    assert warning_de["investigation"]["setup"].startswith("Führen Sie uv run python -m embodiq setup-model aus")
    assert warning_de["follow_up"]["suggested"] == ["Wann könnte sie stehen bleiben?",
                                                    "Wie weit lag StrokeTime außerhalb des Normalbands?",
                                                    "Welche Sicherheitsschritte gibt es?"]
    assert warning_en["follow_up"]["suggested"][0] == "When could it stop?"
    [asked] = warning_de["follow_up"]["answers"]
    assert asked["path"]["label"] == "Modellantwort" and asked["language"] == "en"  # worded in English when asked
    assert asked["notice"].startswith("Vom lokalen Modell Fake local model (tests) aus dem Evidenzpaket beantwortet.")
    assert warning_de["untranslated"] == []
    # The workspace lists it in German too: the same record, its title, machine and forecast state.
    [row] = listed["warnings"]
    assert (row["id"], row["title"], row["asset_name"]) == (episode["id"], warning_de["title"], "Schieber P1")
    assert row["forecast"]["label"] == warning_de["warning"]["state_label"] and listed["untranslated"] == []
    assert listed["language"] == "de" and listed["write_token"] and listed["languages"]["site"] == "en"
    # The incident episode it became, with likely causes named at the fault report.
    assert (fault_en["title"], fault_de["title"]) == ("Fault code 104 reported", "Fehlercode 104 gemeldet")
    hours = fault_en["warned"]["label"].removeprefix("Warned ").removesuffix(" h ahead")
    assert fault_de["warned"]["label"] == f"{hours.replace('.', ',')} h vorher gewarnt"
    assert [a["label"] for a in fault_de["anchors"]] == [
        "Warnanker · Frühwarnung (Inferenz, kein gemeldeter Zustand)", "Stoppanker · Störmeldung (Beobachtung)"]
    assert fault_de["before_stop"]["label"] == "Vor dem Stillstand"
    assert fault_de["follow_up"]["answers"][0]["mark"] == "Vor dem Stillstand gefragt"
    assert fault_de["early_warning"]["label"].startswith("Frühwarnung vor dieser Störung · ")
    likely = fault_de["likely_causes"]
    assert likely["label"] == "Wahrscheinliche Ursachen · Konfidenzniveau 90 % (Einstellung)"
    assert likely["causes"] and all(" · " in c["name"] and "Pusher" not in c["name"] for c in likely["causes"])
    assert likely["measured"]["text"].startswith("Gemessen ")
    assert fault_de["untranslated"] == []
    # Names match between the card and the explanation: the German name everywhere, no English name left.
    assert tile["name"] == fault_de["asset_name"] == "Schieber P1"
    assert fault_de["explanation"]["sections"][0]["lines"][0]["text"] == "Schieber P1 meldete Fehlercode 104."
    for shown in (warning_de, fault_de):
        assert "Pusher" not in shown_texts(shown), shown_texts(shown)


# ---- Follow-up answers asked in German -----------------------------------------------------------------------------

def answered_in_german(question, view):
    """The fake local model's follow-up answers from the German view of a warning pack: grounded German text with the
    pack's German numbers; with the decimal point instead of the comma when the question says "Punkt"."""
    pack = view["evidence_pack"]
    cited = [e["id"] for e in pack["evidence"] if e["role"] == "warning"]
    if "stehen" in question or "Punkt" in question:
        forecast = pack["forecast"]
        line = f"Sie kann innerhalb von {forecast['horizon_text']} stehen bleiben: {forecast['label_text']}."
        if "Punkt" in question:
            line = re.sub(r"(\d),(\d)", r"\1.\2", line)
        return {"status": "answered", "steps": [], "lines": [{"text": line, "evidence": cited}]}
    return {"status": "not_in_evidence", "lines": [], "steps": []}


def test_a_follow_up_asked_in_german_is_answered_and_checked_in_german(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    model = Writer(follow_up=answered_in_german)
    with served(tmp_path, evidence, provider=model) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        route = f"/api/warnings/{episode['id']}/questions"
        good = post(url, route, {"question": "Wann könnte sie stehen bleiben?", "language": "de"})
        point = post(url, route, {"question": "Wann genau (Punkt)?", "language": "de"})
        refused = post(url, route, {"question": "Wer hatte Schicht?", "language": "de"})
        english = post(url, route, {"question": "Who was on shift?"})  # the site's language: English
        with pytest.raises(HTTPError) as unknown:
            post(url, route, {"question": "Qui?", "language": "fr"})
        read_en = detail(url, episode, "en")

    assert unknown.value.code == 400
    # The model was asked in German, with the German pack: German texts, decimal comma.
    system, user = model.requests[0]["messages"]
    assert "German sentences" in system["content"] and "decimal comma" in system["content"]
    view = json.loads(user["content"])["evidence_pack"]
    assert view["forecast"]["label_text"].startswith("Frühwarnung · ") and view["machine"] == "Schieber P1"
    # A German answer with German numbers passes the check and is shown as the model's.
    answer = good["answer"]
    assert (answer["answerer"], answer["language"], answer["path"]["label"]) == ("model", "de", "Modellantwort")
    worded = answer["lines"][0]["text"]
    assert worded.startswith("Sie kann innerhalb von ") and re.search(r"\d,\d", worded), worded
    assert answer["notice"].startswith("Vom lokalen Modell Fake local model (tests) aus dem Evidenzpaket beantwortet.")
    # The same answer with decimal points fails the German check: the German evidence lines, the reason in German.
    shown = point["answer"]
    assert shown["answerer"] == "retrieval" and shown["language"] == "de"
    assert shown["path"]["code"] in ("evidence_lines_rejected", "not_in_evidence")
    assert "Modellantwort abgelehnt: Zahlen, Einheiten und IDs: nicht im Evidenzpaket: " in shown["path"]["label"]
    assert shown["fallback"]["reason"].startswith("Die Antwort des lokalen Modells wurde von der Prüfung abgelehnt (")
    assert all(not english_words(line["text"]) for line in shown["lines"]), shown["lines"]
    # Off the pack: not in the evidence, said in German.
    assert refused["answer"]["refusal"] == ("Nicht in der Evidenz: das lässt sich aus dem Evidenzpaket dieser "
                                            "Warnepisode nicht beantworten.")
    assert refused["answer"]["path"]["label"] == "Nicht in der Evidenz"
    assert english["answer"]["language"] == "en" and english["answer"]["path"]["label"] == "Not in the evidence"
    # Read in English: the code's words in English, each answer's own lines as asked, with their language.
    by_question = {a["question"]: a for a in read_en["follow_up"]["answers"]}
    first = by_question["Wann könnte sie stehen bleiben?"]
    assert (first["path"]["label"], first["language"]) == ("Model answer", "de")
    assert first["lines"] == answer["lines"]
    assert first["notice"].startswith("Answered by the local model Fake local model (tests) from the evidence pack.")


# ---- The scorecard -------------------------------------------------------------------------------------------------

def test_the_scorecard_labels_are_german_with_lang_de(tmp_path):
    from test_scorecard_warning_outcomes import sealer_rising, truth_store
    from test_warning_episodes import close
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        sealer_rising(evidence)
        with served(tmp_path, evidence, truth_path=truth_path) as url:
            episodes = {e["source"]: e for e in opened(url, 2)}
            close(url, episodes[PUSHER], outcome="false_warning")
            truth.end_run(run)
            en, de = get(url, "/api/scorecard?lang=en"), get(url, "/api/scorecard?lang=de")
            default = get(url, "/api/scorecard")
            with pytest.raises(HTTPError) as unknown:
                get(url, "/api/scorecard?lang=fr")
            with urlopen(url + "/scorecard?lang=de") as response:  # the page the server renders, same labels
                page = response.read().decode()
            with pytest.raises(HTTPError) as unknown_page:
                urlopen(url + "/scorecard?lang=fr")

    assert unknown.value.code == unknown_page.value.code == 400
    assert "Warnepisoden: Abschlussergebnisse neben der simulierten Fehlwarnrate" in page
    assert "Geschlossen · Fehlwarnung" in page and "Closed · False warning" not in page
    assert default["language"] == "en" and default["sections"] == en["sections"]  # the site's language
    sections = {s["id"]: s for s in de["sections"]}
    assert sections["warning-outcomes"]["title"] == ("Warnepisoden: Abschlussergebnisse neben der simulierten "
                                                     "Fehlwarnrate")
    outcomes = {m["label"]: m["value"] for m in sections["warning-outcomes"]["measures"]}
    assert outcomes["Geschlossen · Fehlwarnung"] == 1 and outcomes["Noch offen"] == 1
    assert outcomes["Warnepisoden"] == 2
    # Same values, same order, only the words differ (a worded value too, #104); ids stay.
    english = []
    for mine, theirs in zip(de["sections"], en["sections"], strict=True):
        assert mine["id"] == theirs["id"]
        number = lambda m: None if isinstance(m["value"], str) else m["value"]  # noqa: E731
        assert [number(m) for m in mine["measures"]] == [number(m) for m in theirs["measures"]]
        assert [c["key"] for c in mine["columns"]] == [c["key"] for c in theirs["columns"]]
        english += [label for item in [mine, *mine["measures"], *mine["columns"]]
                    if english_words(label := item.get("title") or item["label"])]
    assert english == []
    # A section's note is long prose: what is left in English is named, nothing else.
    notes = [s["note"] for s in en["sections"] if s.get("note")]
    assert [left for left in de["untranslated"] if not any(left in note for note in notes)] == []


# ---- The glossary and wording guards cover the German strings -----------------------------------------------------

GLOSSARY = Path(__file__).resolve().parent.parent / "docs" / "GLOSSARY.md"


def glossary_german():
    """Each glossary term with its German name (its `_German_:` line)."""
    found = {}
    for block in GLOSSARY.read_text().split("\n\n"):
        term, german = re.match(r"\*\*(.+?)\*\*:", block), re.search(r"^_German_: (.+)$", block, re.M)
        if term and german:
            found[term.group(1)] = german.group(1)
    return found


def german_texts():
    """Every German text the server writes with the language module: names, fixed texts and pattern forms."""
    class Parts(dict):  # a function form's fixed words, with every part it takes empty (#104)
        def __missing__(self, key):
            return ""
    forms = [form if isinstance(form, str) else form(Parts(), lambda piece: piece) for _, form in language.PATTERNS]
    return [*language.GERMAN.values(), *language.SHOWN.values(), *forms]


def test_the_server_says_each_glossary_term_by_its_german_name():
    german = glossary_german()
    assert {"Reported state", "Reporting status", "Deviation", "Early warning", "Warning episode"} <= set(german)
    words = language.words("de")
    pairs = lambda text: dict(pair.split(": ") for pair in text.split(" · "))  # noqa: E731
    assert pairs(german.pop("Reported state")) == {k: v for k, v in words["reported_state"].items() if k != "Unknown"}
    assert pairs(german.pop("Reporting status")) == words["reporting_status"]
    sources = " ".join(Path(module.__file__).read_text() for module in (language, follow_up, explanation, writer))
    assert [term for term, name in german.items() if name not in sources] == []


def test_no_german_server_text_has_causal_wording():
    from embodiq.explanation import CAUSAL
    found = [text for text in german_texts() if CAUSAL.search(text.replace("{", "").replace("}", ""))]
    assert found == []


# ---- /evidence: the recorded evidence's server-written labels ------------------------------------------------------

def test_the_evidence_labels_are_german_with_lang_de(tmp_path, monkeypatch):
    from test_combined_timeline import record
    from test_dashboard import dashboard
    from test_evidence_browser import held_data
    path = tmp_path / "evidence.sqlite"
    record(path)
    held_data(path, monkeypatch)
    with dashboard(path) as url:
        en, de = get(url, "/api/evidence?lang=en"), get(url, "/api/evidence?lang=de")
        timeline_en, timeline_de = get(url, "/api/timeline?lang=en"), get(url, "/api/timeline?lang=de")
        with pytest.raises(HTTPError) as unknown:
            get(url, "/api/evidence?lang=fr")

    assert unknown.value.code == 400 and (en["language"], de["language"]) == ("en", "de")
    assert de["investigation"]["limitations"][0].startswith("Aufgezeichnete Evidenz belegt nicht")
    assert de["live"]["sources"][0]["collection"]["label"] == "Erfassungsstatus nicht verfügbar"
    [gap] = de["robot_coverage"]["gaps"]
    assert gap["label"].startswith("Erfassungslücke: Embodiq hat nicht zugehört") and gap["cause"] == "collector_stopped"
    assert [p["refusal_reason"] for p in de["outgoing_publications"]] == [
        "Gerätebefehl (DCMD) könnte Maschinen steuern"]
    assert {(r["label"], r["time_label"]) for r in de["late_reports"]} == {("kam verspätet", "Zeit nicht geprüft")}
    # What the machines and collectors reported stays as sent: the same rows, values and diagnostics.
    for key in ("latest", "recent", "diagnostics", "robot_reports"):
        assert de[key] == en[key]
    assert de["robot_coverage"]["diagnostics"] == en["robot_coverage"]["diagnostics"]
    assert de["untranslated"] == []
    assert timeline_de["order"].startswith("Geordnet nach der Empfangszeit des Embodiq-Collectors")
    assert {e["source_label"] for e in timeline_de["entries"]} == {"Förderband · OPC UA", "Roboter · Sparkplug B über MQTT"}
    assert [e["summary"] for e in timeline_de["entries"]] == [e["summary"] for e in timeline_en["entries"]]
    assert timeline_de["untranslated"] == []


# ---- Investigate: one change, its lanes and what else changed close in time ---------------------------------------

def test_an_investigated_change_is_german_with_lang_de(tmp_path, monkeypatch):
    from test_dashboard import dashboard
    from test_investigate import fault_then_robot_death, investigate, robot_fault_then_conveyor_fault
    from test_live_board import Clock
    near, death = tmp_path / "near.sqlite", tmp_path / "death.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    robot_fault_then_conveyor_fault(near, clock)
    with dashboard(near) as url:
        en = investigate(url, "robot-sim", "2026-11-05T10:00:30+00:00", lang="en")
        de = investigate(url, "robot-sim", "2026-11-05T10:00:30+00:00", lang="de")
        with pytest.raises(HTTPError) as unknown:
            investigate(url, "robot-sim", "2026-11-05T10:00:30+00:00", lang="fr")
    fault_then_robot_death(death, clock.at("2026-11-05T10:00:00+00:00"))
    with dashboard(death) as url:
        silent = investigate(url, "robot-sim", "2026-11-05T10:00:07+00:00", lang="de")

    assert unknown.value.code == 400 and de["language"] == "de" and en["language"] == "en"
    assert de["selected"]["state"] == en["selected"]["state"] == "Faulted"  # the code the page keys off
    assert de["selected"]["label"] == "Störung 17"
    close = de["close_in_time"]
    assert (close["caveat"], close["order"]) == ("Zeitlich nah; Ursache nicht belegt.",
                                                 "nach Ankunft (Empfangszeit von Embodiq)")
    assert [(n["label"], n["offset"], n["time_note"]) for n in close["neighbours"]] == [
        ("Störung 31 · meldet noch Lauf", "+1,0 s nach Ankunft", "Roboterzeit nicht geprüft"),
        ("Läuft", "+4,5 s nach Ankunft", "Roboterzeit nicht geprüft")]
    assert [n["offset_seconds"] for n in close["neighbours"]] == [n["offset_seconds"] for n in en["close_in_time"]
                                                                   ["neighbours"]]
    assert de["untranslated"] == []
    assert silent["lanes"]["gaps"][0]["label"] == "Stumm · Robot Death gemeldet 10:00:07–jetzt"
    assert silent["untranslated"] == []
