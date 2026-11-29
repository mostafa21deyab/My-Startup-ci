"""The German guard (code review of spec #83, owner 2026-11-29: contain language.py). With `lang=de` no read route
shows English the server wrote: not in its `untranslated` list, and not silently (a text shown exactly as in
English that reads as English, which no pattern was even asked to word). Played here on the fake seams, every route:
a warning episode worded by the fake local model, asked a follow-up, closed as false warning, then a stop that
refers back to it; and a stop that takes its open warning episode over (ADR 0008). The demo tests run the same
guard (`untranslated_de`) on whole fault stories with every layer on.

Tested at the public dashboard HTTP boundary, with the fake forecaster and the fake local model at their seams.
"""

import json
from urllib.error import HTTPError
from urllib.request import urlopen

from test_german_remainder import read_routes, untranslated_de
from test_healthy_baseline import wait_for
from test_incidents import get, post
from test_stop_takeover import incidents, stop
from test_warning_episodes import Writer, close, detail, opened, refused, rising, served


def test_no_read_route_leaves_english_under_lang_de_for_a_closed_warning_and_the_stop_after_it(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer()) as url:
        [episode] = opened(url)
        ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/investigations", {"version": ready["version"]})
        wait_for(lambda: detail(url, episode)["explanation"]["writer"] == "model", 30)
        post(url, f"/api/warnings/{episode['id']}/questions", {"question": "When could it stop?"})
        close(url, episode, outcome="false_warning")
        stop(evidence)
        [fault] = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
        wait_for(lambda: get(url, f"/api/incidents/{fault['id']}")["evidence_pack"], 30)
        left = untranslated_de(url)
    assert left == {}, left


def test_every_route_refuses_an_unknown_language_the_same_way(tmp_path):
    # One typed error, one handler (review of spec #83): each route that words texts answers 400 with one message.
    from test_scorecard_warning_outcomes import truth_store
    evidence, truth_path = tmp_path / "evidence.sqlite", tmp_path / "truth.sqlite"
    truth, run = truth_store(truth_path)
    with truth:
        rising(evidence)
        with served(tmp_path, evidence, provider=Writer(), truth_path=truth_path) as url:
            [episode] = opened(url)
            ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
            post(url, f"/api/warnings/{episode['id']}/investigations", {"version": ready["version"]})
            stop(evidence)
            wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
            truth.end_run(run)
            refused = {}
            for route in [*read_routes(url, scorecard=True), "/scorecard"]:
                try:
                    urlopen(url + route + ("&" if "?" in route else "?") + "lang=fr")
                except HTTPError as error:
                    refused[route] = (error.code, json.load(error))
                else:
                    refused[route] = None
    wanted = (400, {"error": "Unknown language 'fr'; choose one of: en, de"})
    assert len(refused) > 12 and {route: answer for route, answer in refused.items() if answer != wanted} == {}


def test_no_read_route_leaves_english_under_lang_de_after_a_stop_takes_its_warning_over(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer()) as url:
        [episode] = opened(url)
        wait_for(lambda: detail(url, episode)["evidence_pack"], 30)
        stop(evidence)
        wait_for(lambda: [i for i in incidents(url) if i["id"] == episode["id"]], 30)
        wait_for(lambda: ((get(url, f"/api/incidents/{episode['id']}")["evidence_pack"] or {}).get("incident") or {})
                 .get("kind") == "fault", 30)
        left = untranslated_de(url)
    assert left == {}, left


# ---- Refused actions and the model's own errors, in the viewer's language (review of spec #83) ---------------------

RUNTIME_DOWN = "Local model runtime not reachable at http://127.0.0.1:9/v1; start it, or run: uv run python -m embodiq " \
               "setup-model"


def test_refused_actions_and_watch_errors_follow_the_viewer_s_language(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence) as url:  # the local model is off
        [episode] = opened(url)
        current = detail(url, episode)
        close = f"/api/warnings/{episode['id']}/close"
        body = {"version": current["version"], "actor": "Technikerin Bo"}
        german = {
            "other": refused(lambda: post(url, close + "?lang=de", body | {"outcome": "other"})),
            "fixed": refused(lambda: post(url, close + "?lang=de", body | {"outcome": "fixed"})),
            "unknown": refused(lambda: post(url, close + "?lang=de", body | {"outcome": "later"})),
            "stale": refused(lambda: post(url, close + "?lang=de", body | {"version": current["version"] + 1,
                                                                          "outcome": "false_warning"})),
            "watch": refused(lambda: post(url, "/api/watch?lang=de", {"enabled": True, "automatic": True,
                                                                      "limit": 3})),
        }
        english = refused(lambda: post(url, close, body | {"outcome": "other"}))
    assert english == (400, "Other needs a note saying what happened")  # the site's language without ?lang
    assert german == {
        "other": (400, "Sonstiges braucht eine Notiz, die sagt, was geschah"),
        "fixed": (400, "Eine behobene Warnung braucht ihre bestätigte Ursache: was gefunden wurde und die Behebung"),
        "unknown": (400, "Das Ergebnis muss eines dieser sein: fixed, false_warning, sensor_issue, change_of_operation, "
                         "other"),
        "stale": (409, "Warnepisode geändert. Aktualisieren und prüfen, bevor Sie sie schließen"),
        "watch": (409, "Automatische Untersuchung braucht eine aktivierte Erkennung und ein eingerichtetes lokales "
                       "Modell")}


def test_a_german_fallback_reason_words_the_runtime_s_own_error_in_german_too(tmp_path):
    # The frame was German already; the runtime's own error inside it was English. A raw model text stays as is.
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer(error=RUNTIME_DOWN)) as url:
        [episode] = opened(url)
        ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/investigations", {"version": ready["version"], "language": "de"})
        explained = wait_for(lambda: ((v := detail(url, episode, "de"))["explanation"].get("fallback") or {}).get(
            "kind") == "no_answer" and v, 30)
        asked = post(url, f"/api/warnings/{episode['id']}/questions", {"question": "Wann könnte sie stehen bleiben?",
                                                                       "language": "de"})
        shown_de = detail(url, episode, "de")
    german = "Lokale Modell-Laufzeit nicht erreichbar unter http://127.0.0.1:9/v1"
    reason = explained["explanation"]["fallback"]["reason"]
    assert reason.startswith("Das lokale Modell hat nicht geantwortet") and german in reason, reason
    assert german in explained["explanation"]["path"]["label"]
    [answer] = [a for a in shown_de["follow_up"]["answers"] if a["question"].startswith("Wann")]
    assert asked["answer"]["answerer"] != "model"
    assert answer["notice"].startswith("Die Antwort des lokalen Modells wird nicht gezeigt: das lokale Modell hat "
                                       "nicht geantwortet: " + german), answer["notice"]
    assert german in answer["path"]["label"] and "not reachable" not in answer["notice"]
