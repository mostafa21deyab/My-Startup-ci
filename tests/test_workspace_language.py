"""The Workspace in the viewer's language (#100, from #96): with `lang=de` its own read routes, `/api/workspace` (the
recorded source events) and `/api/overview` (the configured assets), word every text the server writes in German and
leave none in English (`untranslated` empty); with `lang=en` they stay English. What machines and collectors reported
(states, ids, evidence ids, fault codes, signal ids) stays as sent.

Tested at the public dashboard HTTP boundary, with the fake forecaster at its seam, as the German-everywhere tests do.
"""

from urllib.error import HTTPError

import pytest
from asyncua import ua

import embodiq.store as storage
from embodiq.packaging_demo import areas
from embodiq.simulator import NAMESPACE
from embodiq.store import Store
from test_dashboard import dashboard
from test_german_everywhere import english_words
from test_healthy_baseline import wait_for
from test_incidents import get
from test_stop_takeover import incidents, stop
from test_warning_episodes import opened, rising, served


def recorded(path, monkeypatch):
    """One source event of each kind: a declared rule, a coverage gap, a report that needs quality review, a fault."""
    now = ["2026-11-02T10:00:00+00:00"]
    monkeypatch.setattr(storage, "utc_now", lambda: now[0])
    store = Store(path)
    for signal, value in (("Running", False), ("DownstreamAvailable", False), ("FaultCode", 0)):
        store.observe("sim", "local", NAMESPACE, signal, signal, ua.DataValue(ua.Variant(value)), session_id="one")
    now[0] = "2026-11-02T10:00:01+00:00"
    store.diagnostic("other", "other-endpoint", "coverage_interrupted", "Connection lost")
    now[0] = "2026-11-02T10:00:02+00:00"
    store.diagnostic("other", "other-endpoint", "subscribed", "Restored")
    store.observe("other", "other-endpoint", NAMESPACE, "Running", "Running",
                  ua.DataValue(ua.Variant(None), StatusCode=ua.StatusCode(ua.StatusCodes.BadSensorFailure)))
    store.observe("line-a", "opc.tcp://line-a", NAMESPACE, "FaultCode", "FaultCode", ua.DataValue(ua.Variant(7)))
    store.close()


def test_the_recorded_source_events_are_german_with_lang_de(tmp_path, monkeypatch):
    path = tmp_path / "evidence.sqlite"
    recorded(path, monkeypatch)
    with dashboard(path) as url:
        en, de, default = get(url, "/api/workspace?lang=en"), get(url, "/api/workspace?lang=de"), get(url, "/api/workspace")
        with pytest.raises(HTTPError) as refused:
            get(url, "/api/workspace?lang=fr")

    assert refused.value.code == 400
    assert (en["language"], de["language"], default["language"]) == ("en", "de", "en")
    assert {e["kind"] for e in de["events"]} == {"rule", "coverage", "quality", "fault"}
    shown = {e["kind"]: e for e in de["events"]}
    assert shown["fault"]["title"] == "Fehlercode 7 gemeldet"
    assert shown["coverage"]["title"] == "Erfassung unterbrochen"
    assert shown["quality"]["title"] == "Running-Meldung muss auf Qualität geprüft werden"  # the signal id as sent
    assert shown["rule"]["title"] == "Nachfolger blockiert (Simulatorregel)"
    for event in de["events"]:
        for key in ("title", "summary", "explanation", "missing"):
            assert not english_words(event[key].replace("Running-Meldung", "Meldung")), (key, event[key])
    # The same events, in the same order, with the same ids, sources and evidence: only the words changed.
    keep = ("id", "kind", "source", "endpoint", "recorded_at", "evidence_ids")
    assert [[e[k] for k in keep] for e in de["events"]] == [[e[k] for k in keep] for e in en["events"]]
    assert en["events"] == default["events"]
    assert {e["title"] for e in en["events"]} >= {"Fault code 7 reported", "Collection coverage interrupted"}
    # The current assessment beside them: collection and machine labels in German, states as codes.
    assert [s["machine"]["state"] for s in de["live"]["sources"]] == [s["machine"]["state"] for s in en["live"]["sources"]]
    assert {s["collection"]["label"] for s in de["live"]["sources"]} <= {
        "Erfassungsstatus nicht verfügbar", "Erfassungsstatus veraltet", "Verbunden (überwacht)",
        "Warte auf Subscription-Überwachung", "Verbindung verloren (gemeldet)", "Collector gestoppt (gemeldet)"}
    # The recorded reports themselves stay exactly as recorded.
    assert de["sources"] == en["sources"]
    assert de["untranslated"] == []


def test_the_overview_assets_are_german_with_lang_de(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, live_areas=areas()) as url:
        opened(url)
        warned = wait_for(lambda: (o := get(url, "/api/overview?lang=de")) and any(
            a.get("early_warning") for a in o["assets"]) and o, 30)
        stop(evidence)
        wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
        en, de = get(url, "/api/overview?lang=en"), get(url, "/api/overview?lang=de")
        with pytest.raises(HTTPError) as refused:
            get(url, "/api/overview?lang=fr")

    assert refused.value.code == 400
    assert (en["language"], de["language"]) == ("en", "de")
    names = {a["source"]: a for a in de["assets"]}
    assert names["pusher-sim"]["name"] == "Schieber P1" and names["infeed-sim"]["name"] == "Zuführband C1"
    assert names["pusher-sim"]["location"] == "Verpackungszelle 1 (fiktiv)"
    assert names["infeed-sim"]["collection"]["label"] == "Keine überwachten Erfassungsmeldungen"
    assert names["infeed-sim"]["machine"]["label"] == "Unbekannt"
    assert names["pusher-sim"]["machine"]["label"] == "Störung gemeldet"
    assert names["pusher-sim"]["collection"]["label"] == "Verbunden (überwacht)"
    # States, ids and counts stay as codes.
    assert [(a["source"], a["machine"]["state"]) for a in de["assets"]] == [
        (a["source"], a["machine"]["state"]) for a in en["assets"]]
    assert de["counts"] == en["counts"]
    # The early warning held on the asset card while it ran, and the forecast metric, in German.
    held = next(a for a in warned["assets"] if a.get("early_warning"))["early_warning"]
    assert held["label"].startswith("Frühwarnung · ") and not english_words(held["label"]), held["label"]
    assert warned["metrics"]["forecast"]["label"] == "1 Frühwarnung · Geradentrend und Chronos"
    assert warned["untranslated"] == []
    for asset in de["assets"]:
        for text in (asset["machine"]["label"], asset["machine"].get("detail") or "", asset["collection"]["label"]):
            assert not english_words(text), text
    assert de["untranslated"] == []
