"""German everywhere, the remainder (#104): the server texts #96 left in English follow `lang` too. Case memory,
rule-incident titles and details, Investigate's raw-report labels, the scorecard's long section notes and the
agent runs' step logs are German with `lang=de`, and each German answer's `untranslated` list is empty for the
scenarios played here. People's words (fixes, notes) stay as written; ids, codes and numbers' values stay.

Tested at the public dashboard HTTP boundary, as test_german_everywhere does.
"""

import re
from urllib.parse import quote

from test_case_memory import Recording, below_level, memory, served, valve_sticking  # noqa: F401 (memory: a fixture)
from test_german_everywhere import english_words
from test_incidents import get
from test_likely_causes import wait_for


# Keys whose values are codes the pages key off (states, kinds, ids, signal ids, models' identities), never shown
# as words (an activity's `action` is shown as its `action_label`).
CODES = {"id", "kind", "state", "reported_state", "last_reported_state", "direction", "writer", "role", "node_id",
         "signal", "running_state", "action", "status", "code", "phase", "answerer", "model", "models", "methods",
         "key", "inspect"}
# Parts kept as they are by design: the evidence pack (built once, in English, #55), each run's per-language
# results (each in its own language), a follow-up answer's lines (in the language it was asked in), a person's fix,
# an SOP step and its section (the SOP's approved wording), a model's own name, the frozen context an agent run
# read (no page shows it). What machines and collectors reported stays as sent (#96): the collectors' recorded
# diagnostics and the robot's reports (their metrics' quality as decoded), each with its recorded facts.
KEPT_PARTS = {"evidence_pack", "languages", "lines", "fix", "instruction", "section", "model_title", "context",
              "facts", "diagnostics", "robot_reports"}
# Single places kept as written: the played fault scenario's own title (its file's words, on the scorecard) and the
# reason the publish gate recorded for each outgoing publication (its refusal reason is worded).
KEPT_PATHS = re.compile(r"\.run\.title|\.outgoing_publications\[\d+\]\.reason")
# Reported values as sent ("Running = true", 'Mode = "stopped", FaultCode = 0'), a recorded JSON detail.
RAW = re.compile(r"\w+ = (?:\"[^\"]*\"|\S+?)(?:, \w+ = (?:\"[^\"]*\"|\S+?))*|\{.*\}")


def silent_english(en, de, where=""):
    """Texts a German answer shows exactly as the English one does and that read as English (`english_words`):
    gaps no pattern was even asked to word, so `untranslated` never listed them. [(path, text)]."""
    if isinstance(de, dict) and isinstance(en, dict):
        return [found for key in de if key in en and key not in CODES | KEPT_PARTS
                and not KEPT_PATHS.fullmatch(f"{where}.{key}")
                for found in silent_english(en[key], de[key], f"{where}.{key}")]
    if isinstance(de, list) and isinstance(en, list) and len(de) == len(en):
        return [found for n, (a, b) in enumerate(zip(en, de)) for found in silent_english(a, b, f"{where}[{n}]")]
    shown = isinstance(de, str) and de == en and not RAW.fullmatch(de)
    return [(where, de)] if shown and english_words(de) else []


def read_routes(url, scorecard=False):
    """Every read route of a running dashboard that words texts: the lists, Live and its Signals feeds, /evidence,
    the timeline, the workspace and its overview, Investigate on each machine's newest change, the agent runs and
    each run, each incident and warning episode, and the scorecard once the run ended."""
    listed, board = get(url, "/api/incidents"), get(url, "/api/live")
    changes = [(m["id"], s["changed_at"]) for m in board["machines"] for s in m.get("strip", [])[-1:]
               if s.get("changed_at")]
    return ["/api/incidents", "/api/live", "/api/evidence", "/api/timeline", "/api/agents", "/api/overview",
            "/api/workspace", *(["/api/scorecard"] if scorecard else []),
            *(f"/api/live/signals?machine={m['id']}" for m in board["machines"]),
            *(f"/api/investigate?machine={machine}&at={quote(at)}" for machine, at in changes),
            *(f"/api/investigations/{run['id']}" for run in get(url, "/api/agents")["runs"]),
            *(f"/api/incidents/{i['id']}" for i in listed["incidents"]),
            *(f"/api/warnings/{w['id']}" for w in listed["warnings"])]


def untranslated_de(url, scorecard=False):
    """Every read route of a running dashboard in German: {route: what it left in English}, for the routes that left
    any: its `untranslated` texts, and the texts it shows exactly as in English that read as English (the silent
    gaps, "path: text"). The demo tests play whole fault stories with every layer on and call this, as the German
    guard does on the fake seams (an empty answer is the pass). The routes are read side by side (a demo holds its
    server only a few seconds after its run ends)."""
    from concurrent.futures import ThreadPoolExecutor

    def left(route):
        joined = "&" if "?" in route else "?"
        en, de = get(url, route + joined + "lang=en"), get(url, route + joined + "lang=de")
        return route, de["untranslated"] + [f"{where}: {text}" for where, text in silent_english(en, de)]
    with ThreadPoolExecutor(8) as pool:
        found = {route: texts for route, texts in pool.map(left, read_routes(url, scorecard)) if texts}
    return found


def case_memory_of(url, incident, language):
    return get(url, f"/api/incidents/{incident['id']}?lang={language}")


# ---- Case memory -------------------------------------------------------------------------------------------------

def test_case_memory_texts_are_german_with_lang_de(tmp_path, memory):
    matched = Recording(tmp_path / "matched", valve_sticking(4, 22))
    [first] = matched.until(12)
    matched.resolve(first, fix="Ventil gereinigt und geschmiert")
    second = matched.until()[1]
    similar = Recording(tmp_path / "similar", valve_sticking(4, 22))
    [earlier] = similar.until(12)
    similar.resolve(earlier, cause=None, note="Neu gestartet, keine Ursache gefunden")
    later = similar.until()[1]
    with served(matched, memory) as one, served(similar, below_level(memory)) as other:
        wait_for(lambda: get(one, f"/api/incidents/{second['id']}")["case_memory"])
        wait_for(lambda: get(other, f"/api/incidents/{later['id']}")["case_memory"])
        en, de = case_memory_of(one, second, "en"), case_memory_of(one, second, "de")
        weak_en, weak_de = case_memory_of(other, later, "en"), case_memory_of(other, later, "de")

    view, english = de["case_memory"], en["case_memory"]
    [case] = view["cases"]
    assert case["causes"] == ["Kartonverschließer S1 · klemmendes Ventil"]
    assert case["fix"] == "Ventil gereinigt und geschmiert"  # a person's words, as written
    assert case["title"] == "Fehlercode " + english["cases"][0]["title"].split()[2] + " gemeldet"
    assert view["counts"] == [{"name": "Kartonverschließer S1 · klemmendes Ventil", "count": 1}]
    hours = english["recurrence"]["text"].split()[3]
    assert view["recurrence"]["text"] == (f"Dasselbe Muster kam {hours.replace('.', ',')} Maschinenstunden nach der "
                                          f"Behebung von Fall #{case['case']} zurück: die Behebung hat womöglich nicht "
                                          "gehalten.")
    assert view["label"].startswith("Schwelle ") and "Wiederkehr" in view["label"]
    assert view["measured"].startswith("Gemessen an ") and "keine echte Fabrik" in view["measured"]
    assert view["backend"]["title"].startswith("Evidenzmerkmale · ")
    assert view["backend"]["id"] == english["backend"]["id"] and view["threshold"] == english["threshold"]
    assert view["baseline"]["rule"].startswith("Dieselbe Station und dasselbe erste Signal")
    for key in ("label", "measured", "fallback_reason"):
        assert not english_words(view[key] or ""), (key, view[key])
    assert not english_words(view["backend"]["title"]) and not english_words(view["baseline"]["rule"])
    assert de["untranslated"] == []

    weak = weak_de["case_memory"]
    assert weak["below_level"].startswith("Das Fallgedächtnis erreichte das 10-%-Niveau nicht: 31,1 % falsch")
    assert weak["below_level_short"] == "erreichte das 10-%-Niveau nicht: 31,1 % falsch"
    [episode] = weak["similar_episodes"]
    assert episode["resolution_note"] == "Neu gestartet, keine Ursache gefunden"
    assert episode["title"].startswith("Fehlercode ")
    assert weak_en["case_memory"]["below_level"].startswith("Case memory did not reach the 10% level")
    assert not english_words(weak["label"]), weak["label"]
    assert weak_de["untranslated"] == []


# ---- Investigate: raw-report labels, late reports and Load more ----------------------------------------------------

def test_investigate_raw_report_labels_are_german_with_lang_de(tmp_path, monkeypatch):
    from test_dashboard import dashboard
    from test_investigate import investigate
    from test_investigate_reports import busy_conveyor, held_reports_after_our_outage
    from test_live_board import Clock
    held, busy = tmp_path / "held.sqlite", tmp_path / "busy.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    held_reports_after_our_outage(held, clock)
    with dashboard(held) as url:
        robot_en = investigate(url, "robot-sim", "2026-11-05T10:00:03+00:00", lang="en")
        robot = investigate(url, "robot-sim", "2026-11-05T10:00:03+00:00", lang="de")
        conveyor = investigate(url, "sim", "2026-11-05T10:00:01+00:00", lang="de")
    clock.at("2026-11-05T10:00:00+00:00")
    busy_conveyor(busy, clock)
    with dashboard(busy) as url:
        first = investigate(url, "sim", "2026-11-05T10:00:01+00:00", lang="de")["reports"]
        older = get(url, first["more"])

    assert [r["label"] for r in robot["lanes"]["late_reports"]] == ["Zeit nicht geprüft, angekommen 10:00:10"] * 2
    notes = [(row["late"], row["claimed_time_note"]) for row in robot["reports"]["reports"]]
    assert notes[:2] == [(False, "ungeprüft, vom Sender behauptet"), (True, "Zeit nicht geprüft")]
    assert {row["claimed_time_basis"] for row in robot["reports"]["reports"]} == {"ungeprüft, vom Sender behauptet"}
    # What the robot reported stays as sent.
    assert [r["summary"] for r in robot["reports"]["reports"]] == [r["summary"] for r in robot_en["reports"]["reports"]]
    assert {row["claimed_time_note"] for row in conveyor["reports"]["reports"]} == {"Quelle"}
    assert {row["claimed_time_basis"] for row in conveyor["reports"]["reports"]} == {"OPC-UA-Quellzeitstempel"}
    assert robot["untranslated"] == conveyor["untranslated"] == []
    # Load more: the next page in the same language.
    assert "lang=de" in first["more"] and older["language"] == "de" and older["untranslated"] == []
    assert {row["claimed_time_basis"] for row in older["reports"]} == {"OPC-UA-Quellzeitstempel"}


def test_too_many_late_reports_say_so_in_german(tmp_path, monkeypatch):
    from embodiq.robot_store import RobotStore
    from test_combined_timeline import robot_report
    from test_dashboard import dashboard
    from test_investigate import investigate
    from test_live_board import RUNNING_BOTH, Clock, record
    path = tmp_path / "evidence.sqlite"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, **RUNNING_BOTH)
    robots = RobotStore(path)
    for n in range(501):
        robot_report(robots, "2026-11-05T10:00:10+00:00", "picking", 0,
                     asserted=f"2026-11-05T10:00:{2 + n // 100:02d}.{n % 100:02d}0+00:00", historical=True)
    robots.close()
    clock.at("2026-11-05T10:00:12+00:00")
    with dashboard(path) as url:
        view = investigate(url, "robot-sim", "2026-11-05T10:00:01+00:00", lang="de")
    assert view["late_reports"]["notice"] == ("Die neuesten 500 verspäteten Meldungen. Ältere verspätete Meldungen "
                                              "nicht angezeigt.")
    assert view["untranslated"] == []


# ---- The scorecard's long section notes and its worded values ----------------------------------------------------

def test_the_scorecard_notes_and_values_are_german_with_lang_de(tmp_path):
    from test_german_everywhere import PUSHER, opened, rising, served as warning_served
    from test_scorecard_warning_outcomes import sealer_rising, truth_store
    from test_warning_episodes import close
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        sealer_rising(evidence)
        with warning_served(tmp_path, evidence, truth_path=truth_path) as url:
            episodes = {e["source"]: e for e in opened(url, 2)}
            close(url, episodes[PUSHER], outcome="false_warning")
            truth.end_run(run)
            en, de = get(url, "/api/scorecard?lang=en"), get(url, "/api/scorecard?lang=de")

    assert de["untranslated"] == []
    notes = {s["id"]: s["note"] for s in de["sections"] if s.get("note")}
    assert set(notes) == {s["id"] for s in en["sections"] if s.get("note")}
    assert notes["incident-episodes"] == ("Maschinenstunden bei einer Störungsepisode werden aus ihrer Empfangszeit mit "
                                          "der Zeitraffung des Laufs umgerechnet.")
    for section, note in notes.items():
        assert not english_words(note), (section, note)
    values = {m["label"]: m["value"] for s in de["sections"] for m in s["measures"] if isinstance(m["value"], str)}
    assert values["Warnzeit-Modell gezeigt"] == "Aus"
    assert values["Wahrscheinliche Ursache zur Warnzeit genannt von"] == "Keine Ursache zur Warnzeit (kein Modell)"
    assert values["Allmähliche Fehler, vor ihrer Störungsepisode gewarnt · Geradentrend"] == "0 von 0"
    workers = {row["worker"] for s in de["sections"] if s["id"] == "model-workers" for row in s["rows"]}
    assert workers == {"Normalbänder", "Frühwarnung", "Störungserklärung"}


# ---- Agent runs: step logs, constraints and run errors ------------------------------------------------------------

def test_agent_run_step_logs_are_german_with_lang_de(tmp_path):
    import socket
    from test_agent_runs import calls, captured, final_report, manifest, message, provider, wait_run
    from test_incidents import application, post
    source, workflow = captured(tmp_path)

    def respond(body, number):
        context = manifest(body)
        if number == 1:
            return 200, calls(("report", "read_evidence", {"reference_id": context["references"][0]["id"]}))
        return 200, message(final_report(context))
    with provider(respond) as (config, _):
        with application(source, workflow, investigation_config=config) as url:
            incident = post(url, "/api/incidents/sync", {})["incidents"][0]
            started = post(url, f"/api/incidents/{incident['id']}/investigations", {"version": incident["version"]})
            assert wait_run(url, started["id"])["status"] == "completed"
            run_en = get(url, f"/api/investigations/{started['id']}?lang=en")
            run_de = get(url, f"/api/investigations/{started['id']}?lang=de")
            agents = get(url, "/api/agents?lang=de")
            detail = get(url, f"/api/incidents/{incident['id']}?lang=de")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed = probe.getsockname()[1]
    with application(source, tmp_path / "other.sqlite",
                     investigation_config={"model": "qwen3-4b-instruct-2507",
                                           "base_url": f"http://127.0.0.1:{closed}/v1"}) as url:
        other = post(url, "/api/incidents/sync", {})["incidents"][0]
        failed = post(url, f"/api/incidents/{other['id']}/investigations", {"version": other["version"]})
        wait_run(url, failed["id"])
        failed_de = get(url, f"/api/investigations/{failed['id']}?lang=de")
        unconfigured = get(url, "/api/agents?lang=de")

    assert run_en["activity"][0]["outcome"] == "Read frozen scoped source"
    assert [a["outcome"] for a in run_de["activity"]] == ["Eingefrorene Quelle im Umfang gelesen"]
    assert run_de["constraints"][0] == "Physische Ursache bleibt ungeklärt"
    assert len(run_de["constraints"]) == len(run_en["constraints"])
    for text in run_de["constraints"]:
        assert not english_words(text.replace("Running", "")), text  # a signal id
    assert run_de["result"] == run_en["result"]  # the model's report, as the model wrote it
    assert (run_de["language"], run_de["untranslated"]) == ("de", [])
    [listed] = agents["runs"]
    assert listed["activity"] == run_de["activity"] and listed["constraints"] == run_de["constraints"]
    assert agents["untranslated"] == []
    [shown] = detail["investigation"]["runs"]
    assert shown["activity"] == run_de["activity"] and detail["untranslated"] == []
    assert failed_de["status"] == "failed"
    assert failed_de["error"].startswith(f"Lokale Modell-Laufzeit nicht erreichbar unter http://127.0.0.1:{closed}/v1")
    assert failed_de["error"].endswith("; starten Sie sie oder führen Sie aus: uv run python -m embodiq setup-model")
    assert failed_de["untranslated"] == [] and unconfigured["untranslated"] == []


# ---- The glossary's German names for case memory --------------------------------------------------------------

def test_case_memory_terms_have_german_names_the_server_says():
    from test_german_everywhere import glossary_german, german_texts
    german = glossary_german()
    names = {term: german.get(term) for term in ("Case memory", "Case match", "Similar episode", "Recurrence")}
    assert names == {"Case memory": "Fallgedächtnis", "Case match": "Falltreffer",
                     "Similar episode": "Ähnliche Episode", "Recurrence": "Wiederkehr"}
    said = " ".join(german_texts())
    assert [name for name in names.values() if name not in said] == []


# ---- Rule incidents: the declared simulator rules' titles and details --------------------------------------------

def test_rule_incident_titles_and_details_are_german_with_lang_de(tmp_path, monkeypatch):
    import embodiq.store as storage
    from embodiq.store import Store
    from test_incidents import application, post, report
    path, workflow = tmp_path / "evidence.sqlite", tmp_path / "workflow.sqlite"
    clock = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: clock[0])
    store = Store(path)
    store.diagnostic("line-a", "local", "subscribed", "Test subscription", session_id="one")
    for signal, value in (("Running", False), ("DownstreamAvailable", False), ("FaultCode", 0)):
        report(store, value, signal=signal)
    clock[0] = "2026-11-02T10:00:01+00:00"
    for signal, value in (("DownstreamAvailable", True), ("RunCommand", True), ("MotorFeedback", False)):
        report(store, value, signal=signal, at=clock[0])
    clock[0] = "2026-11-02T10:00:03+00:00"
    store.diagnostic("line-a", "local", "collector_heartbeat", "Monitoring", session_id="one")
    store.close()
    with application(path, workflow) as url:
        post(url, "/api/incidents/sync", {})
        listed_en, listed_de = get(url, "/api/incidents?lang=en"), get(url, "/api/incidents?lang=de")
        details = {i["title"]: get(url, f"/api/incidents/{i['id']}?lang=de") for i in listed_en["incidents"]}
        evidence_de = get(url, "/api/evidence?lang=de")

    titles = {i["title"] for i in listed_de["incidents"]}
    assert titles == {"Nachfolger blockiert (Simulatorregel)", "Befehl / Rückmeldung widersprüchlich (Simulatorregel)"}
    blocked = details["Downstream blocked (simulator rule)"]
    mismatch = details["Command / feedback mismatch (simulator rule)"]
    assert blocked["summary"].startswith("Gemeldete Nichtverfügbarkeit des Nachfolgers und gestoppter Zustand")
    assert mismatch["summary"].startswith("Ein Laufbefehl wird mit MotorFeedback=false und Running=false gemeldet")
    for shown in (blocked, mismatch):
        notes = [a["note"] for a in shown["activity"]]  # detection (the summary), recovery
        assert shown["summary"] in notes
        assert not [n for n in notes if english_words(n.replace("Running=false", ""))], notes  # a signal id
        assert shown["untranslated"] == []
    assert listed_de["untranslated"] == []
    # The same rules on /evidence: each explanation's label, detail and timing basis.
    [source] = evidence_de["investigation"]["sources"]
    explained = {item["kind"]: item for item in source["explanations"]}
    assert explained["downstream_interlock"]["detail"] == blocked["summary"]
    assert explained["command_feedback_mismatch"]["detail"] == mismatch["summary"]
    assert explained["command_feedback_mismatch"]["timing_basis"] == (
        "Monitoring-Eintrag des Collectors; keine zusätzliche Maschinenbeobachtung.")
    assert evidence_de["untranslated"] == []
