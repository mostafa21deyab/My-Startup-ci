"""Long texts that fit (#98): the server's texts are 3–10× longer than a card has room for (a deviation label is
about 150 characters). Each deviation, health score, early warning, likely-causes and model-status item carries a
short label beside its full text, in English and German. The selected machine stays on its open episode.

Tested at the public dashboard HTTP boundary and in the served Live page (headless Chromium), with the fake
forecaster, the fake TSPulse scorer and the fake local model at their seams, as the warning-episode and German tests
do. Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
import re
from threading import Event, Thread

import pytest

from embodiq.packaging import STATIONS
from embodiq.packaging_demo import areas
from test_german_everywhere import english_words, machine
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_incidents import get, post
from test_likely_causes import SwappedLikelyCauses
from test_stop_takeover import incident, incidents, stop
from test_tspulse import HEALTH, Cell
from test_warning_causes import FixedWarningCauses
from test_warning_episodes import PUSHER, close, detail, opened, rising, served

SHORT = 40  # "about 40 characters"
SEALER = STATIONS["sealer"]["source"]


def short(item):
    """An item's short label, checked to fit: present, short and not the full text."""
    text = item["short_label"]
    assert text and len(text) <= SHORT and text != item["label"], (text, item["label"])
    return text


def test_live_board_items_carry_a_short_label_beside_the_full_text_in_english_and_german(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, live_areas=areas(), health=HEALTH) as url:
        opened(url)
        wait_for(lambda: (m := machine(get(url, "/api/live"))).get("early_warning") and m.get("health_score"), 30)
        en, de = machine(get(url, "/api/live?lang=en")), machine(get(url, "/api/live?lang=de"))
        board_de = get(url, "/api/live?lang=de")

    # The deviation: the full text stays as it was; the short one names the signal, how far and which side.
    [deviation] = [d for d in en["deviations"] if d["model"]["id"] == "healthy-bands"]
    assert len(deviation["label"]) > 100
    excess = re.search(r", ([\d.]+) ms above its healthy baseline", deviation["label"])[1]  # as the full text says
    assert short(deviation) == f"StrokeTime +{excess} ms above band"
    [abweichung] = [d for d in de["deviations"] if d["model"]["id"] == "healthy-bands"]
    assert short(abweichung) == f"StrokeTime +{excess.replace('.', ',')} ms über Normalband"
    # TSPulse's deviation: the most unusual signal, with its score (not the same line as the health score's).
    for scored in (d for d in en["deviations"] if d["model"]["id"] == "tspulse"):
        assert re.fullmatch(r"StrokeTime unusual \(TSPulse [\d.]+\)", short(scored)), scored["short_label"]
    for scored in (d for d in de["deviations"] if d["model"]["id"] == "tspulse"):
        assert re.fullmatch(r"StrokeTime auffällig \(TSPulse [\d,]+\)", short(scored)), scored["short_label"]
    assert any(d["model"]["id"] == "tspulse" for d in en["deviations"]), en["deviations"]
    # The health score: the score against its healthy limit.
    score = en["health_score"]
    assert re.fullmatch(r"TSPulse score [\d.]+ \(healthy ≤ 1\)", short(score)), score["short_label"]
    assert re.fullmatch(r"TSPulse-Wert [\d,]+ \(gesund ≤ 1\)", short(de["health_score"])), de["health_score"]
    # The early warning: when timeouts may come, by which method.
    warning = en["early_warning"]
    assert re.fullmatch(r"Timeouts in ~[\d.]+ h \(straight line\)", short(warning)), warning["short_label"]
    assert re.fullmatch(r"Zeitüberschreitung in ~[\d,]+ h \(linear\)", short(de["early_warning"]))
    # The full text is still there, in both languages.
    assert warning["label"].startswith("Early warning · ") and de["early_warning"]["label"].startswith("Frühwarnung")
    for item in (abweichung, de["health_score"], de["early_warning"]):
        assert not english_words(item["short_label"]), item["short_label"]
    assert board_de["untranslated"] == []


def test_likely_causes_and_the_warning_time_model_status_carry_a_short_label_in_english_and_german(tmp_path):
    # Off, the nearest-match rule names guide friction at warning time; at the stop the likely-causes model names it.
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    rule = FixedWarningCauses(70, 76, model_only=4, rule_only=10, rule_listed=94)
    with served(tmp_path, evidence, live_areas=areas(), likely_causes=SwappedLikelyCauses(),
                warning_causes=rule) as url:
        [episode] = opened(url)
        tile_en = wait_for(lambda: machine(get(url, "/api/live")).get("early_warning"), 30)
        tile_de = machine(get(url, "/api/live?lang=de"))["early_warning"]
        warning_en, warning_de = detail(url, episode, "en"), detail(url, episode, "de")
        stop(evidence)
        wait_for(lambda: [i for i in incidents(url) if i["id"] == episode["id"]], 30)
        wait_for(lambda: incident(url, episode["id"])["likely_causes"], 60)
        fault_en = get(url, f"/api/incidents/{episode['id']}?lang=en")
        fault_de = get(url, f"/api/incidents/{episode['id']}?lang=de")

    # The causes named at warning time, on the tile and in the episode: the failure, short.
    assert tile_en["cause_short"] == "Likely: guide friction" and len(tile_en["cause"]) > 100
    assert tile_de["cause_short"] == "Vermutlich: Reibung an der Führung"
    assert short(warning_en["likely_causes"]) == "Likely: guide friction"
    assert short(warning_de["likely_causes"]) == "Vermutlich: Reibung an der Führung"
    # The warning-time model's status: off, and the rule names meanwhile.
    gate_en, gate_de = warning_en["likely_causes_gate"], warning_de["likely_causes_gate"]
    assert gate_en["short_label"] == "Rule names causes (model off)"
    assert gate_de["short_label"] == "Regel nennt Ursachen (Modell aus)"
    # The incident episode's likely causes.
    assert short(fault_en["likely_causes"]) == "Likely: guide friction"
    assert short(fault_de["likely_causes"]) == "Vermutlich: Reibung an der Führung"
    for shown in (warning_de, fault_de):  # only the test models' own titles stay as they are
        titles = {piece for title in (FixedWarningCauses.title, SwappedLikelyCauses.title)
                  for piece in (title, *title.split(" · "))}
        assert set(shown["untranslated"]) <= titles, shown["untranslated"]


class EveryCauseLikelyCauses(SwappedLikelyCauses):
    """A likely-causes model at its seam that lists every known cause, `top` first: the longest card line it can
    give ("+4" more), for each cause in turn."""

    def __init__(self, top):
        self.top = top

    def name(self, history, source):
        from embodiq.known_causes import KNOWN_CAUSES
        from embodiq.likely_causes import SOURCES, cause_view
        order = [self.top, *(letter for letter in KNOWN_CAUSES if letter != self.top)]
        return super().name(history, source) | {"causes": [cause_view(letter, SOURCES[source], 0.9 - n / 10)
                                                           for n, letter in enumerate(order)]}


@pytest.mark.parametrize("top", ["A", "B", "C", "D", "E"])
def test_every_known_cause_fits_the_card_line_in_english_and_german(tmp_path, top):
    # Review of spec #83: every cause's short line fits about 40 characters, with "+4" more listed, in both languages.
    evidence = tmp_path / "evidence.sqlite"
    pusher = Cell(evidence)
    for index in range(5):
        pusher.healthy(index)
    pusher.sample(Running=False, FaultCode=104, StrokeTime=1180.0)
    pusher.close()
    with served(tmp_path, evidence, likely_causes=EveryCauseLikelyCauses(top)) as url:
        [fault] = wait_for(lambda: [i for i in incidents(url) if i["kind"] == "fault"], 30)
        wait_for(lambda: incident(url, fault["id"])["likely_causes"], 30)
        en, de = (get(url, f"/api/incidents/{fault['id']}?lang={lang}") for lang in ("en", "de"))
    assert short(en["likely_causes"]).startswith("Likely: ") and short(en["likely_causes"]).endswith(" +4")
    assert short(de["likely_causes"]).startswith("Vermutlich: ") and short(de["likely_causes"]).endswith(" +4")
    assert not english_words(de["likely_causes"]["short_label"])
    title = EveryCauseLikelyCauses.title  # the test model's own title stays as it is
    assert set(de["untranslated"]) <= {title, *title.split(" · ")}, de["untranslated"]


def sealer_stops(path):
    """The case sealer reports running, then fault 104, now (a live incident episode on sync)."""
    sealer = Cell(path, "sealer", start=datetime.now(timezone.utc))
    sealer.healthy(0)
    sealer.sample(Running=False, FaultCode=104)
    sealer.close()


def test_the_board_names_each_machines_open_episode_and_the_newest_one_while_it_stays_open(tmp_path):
    # The selected machine stays on its open episode (#98): the board says which episode is open on each machine,
    # whether or not its warning still holds, and which one opened last (the default selection).
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, live_areas=areas()) as url:
        [warning] = opened(url)
        first = get(url, "/api/live")
        sealer_stops(evidence)
        [fault] = wait_for(lambda: [i for i in incidents(url) if i["source"] == SEALER], 30)
        both = get(url, "/api/live")
        close(url, warning, outcome="false_warning")
        closed = get(url, "/api/live")

    assert machine(first)["episode"] == {"id": warning["id"], "kind": "warning",
                                         "href": f"/?view=warnings&event={warning['id']}"}
    assert first["newest_episode"] == {"machine": PUSHER, "id": warning["id"]}
    assert all("episode" not in m for m in first["machines"] if m["id"] != PUSHER)
    # A newer episode elsewhere: the warning's stays the pusher's; the newest is the sealer's.
    assert machine(both)["episode"]["id"] == warning["id"]
    assert machine(both, SEALER)["episode"] == {"id": fault["id"], "kind": "incident",
                                                "href": f"/?view=incidents&event={fault['id']}"}
    assert both["newest_episode"] == {"machine": SEALER, "id": fault["id"]}
    # Closed by a person: no open episode on the pusher.
    assert "episode" not in machine(closed) and closed["newest_episode"]["machine"] == SEALER


def test_when_the_team_store_cannot_be_read_the_board_says_its_episode_links_are_unavailable(tmp_path, caplog):
    # Review of spec #83: no silent empty links. The board still shows the machines, says the links are missing and
    # why, in the viewer's language, and the server logs it.
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, live_areas=areas()) as url:
        opened(url)
        assert machine(get(url, "/api/live"))["episode"] and get(url, "/api/live")["episode_links"] is None
        kept = {path: path.read_bytes() for path in tmp_path.glob("workflow.sqlite*")}
        for path in kept:
            path.write_bytes(b"not a database, " * 64)
        with caplog.at_level("ERROR", logger="embodiq.dashboard"):
            en, de = get(url, "/api/live?lang=en"), get(url, "/api/live?lang=de")
        for path, data in kept.items():  # readable again, so the server closes cleanly
            path.write_bytes(data)
    assert en["status"] == "ok" and machine(en)["reported_state"] == "Running"
    assert "episode" not in machine(en) and en["newest_episode"] is None
    assert en["episode_links"] == {"state": "unavailable",
                                   "label": "Episode links unavailable: the team store cannot be read"}
    assert de["episode_links"]["label"] == "Episode-Links nicht verfügbar: der Team-Speicher ist nicht lesbar"
    assert de["untranslated"] == []
    assert any("episode links" in record.getMessage() for record in caplog.records), caplog.records


def test_without_a_warning_time_model_the_status_and_the_tile_say_so_briefly(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, warning_causes={"model": tmp_path / "missing"}) as url:
        [episode] = opened(url)
        tile_en = wait_for(lambda: machine(get(url, "/api/live")).get("early_warning"), 30)
        board_de = get(url, "/api/live?lang=de")
        gate_en, gate_de = (detail(url, episode, lang)["likely_causes_gate"] for lang in ("en", "de"))
    assert tile_en["cause_short"] == gate_en["short_label"] == "No cause at warning time (no model)"
    assert machine(board_de)["early_warning"]["cause_short"] == gate_de["short_label"] == \
        "Keine Ursache zur Warnzeit (kein Modell)"
    assert board_de["untranslated"] == []


# ---- The served Live page ------------------------------------------------------------------------------------------

@contextmanager
def collecting_on_request(path, url, steps):
    """Pusher P1 warned and Case sealer S1 running, as a collector stores them, with a heartbeat and a workspace
    sync every second while the check runs. When the check asks (a file "fault" in `steps`), the sealer reports
    fault 104 as it happens. Every write is on its own thread, as a collector's."""
    ready, stop, failed = Event(), Event(), []

    def collect():
        try:
            sealer = Cell(path, "sealer")
            for index in range(20):
                sealer.healthy(index)
            rising(path)
            pusher = Cell(path)
            ready.set()
            done = False
            while not stop.wait(1.0):
                for cell in (pusher, sealer):
                    cell.store.diagnostic(cell.source, cell.endpoint, "collector_heartbeat", "Monitoring",
                                          "opc-session")
                if not done and (steps / "fault").exists():
                    done, sealer.at = True, datetime.now(timezone.utc)
                    sealer.sample(Running=False, FaultCode=104)
                post(url, "/api/incidents/sync", {"limit": 2000})
            pusher.close()
            sealer.close()
        except Exception as error:  # surfaced in the test, not lost on the thread
            failed.append(error)
            ready.set()

    thread = Thread(target=collect, daemon=True)
    thread.start()
    ready.wait(30)
    try:
        assert not failed, failed
        yield
    finally:
        stop.set()
        thread.join(10)
    assert not failed, failed


def test_cards_and_the_callout_show_short_forms_with_the_full_text_on_demand_and_the_selection_stays_put(tmp_path):
    playwright()
    evidence, steps = tmp_path / "evidence.sqlite", tmp_path / "steps"
    steps.mkdir()
    with served(tmp_path, evidence, live_areas=areas(), health=HEALTH) as url, \
            collecting_on_request(evidence, url, steps):
        opened(url)
        wait_for(lambda: (m := machine(get(url, "/api/live"))).get("early_warning") and m.get("health_score"), 30)
        run_check("long-texts-check.cjs", url, steps)
