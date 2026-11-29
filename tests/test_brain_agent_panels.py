"""The selected machine's Brain and Agent panels on the Live board (#89, spec #83).

The Agent panel lists the real steps of the selected episode's investigation, each ticking only when the API says it
finished: evidence gathered (naming signals, deviations, past cases, procedure), the local model writing, then
"checked against the evidence" or "template shown: …", with the path name that shows the explanation. The
Brain panel shows each model's output from the live board and the episode, every one labelled an inference, and a
model that is off or failed says so (`models` on the live board).

Tested at the public dashboard HTTP boundary and in the served Live page (headless Chromium), with the fake
forecaster and the fake local model at their seams, as the warning-episode tests do. Skipped locally without
Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from contextlib import contextmanager
from threading import Event, Thread

from embodiq import tspulse
from embodiq.baseline import healthy_bands
from embodiq.packaging_demo import areas
from test_early_warning import TEST_LEVELS
from test_evidence_browser import playwright, run_check
from test_german_everywhere import english_words, machine
from test_healthy_baseline import wait_for
from test_incidents import application, get, post
from test_likely_causes import SwappedLikelyCauses
from test_long_texts import collecting_on_request
from test_narrate_timing import STORY, TakeoverBoard, narrated
from test_tspulse import BANDS, HEALTH, FakeScorer
from test_warning_episodes import Writer, detail, opened, rising, served, worded


def steps(view):
    """The Agent panel's steps of an episode: {step id: status}."""
    return {step["id"]: step["status"] for step in view["agent"]["steps"]}


def step(view, identifier):
    return next(s for s in view["agent"]["steps"] if s["id"] == identifier)


class HeldWriter(Writer):
    """The fake local model, holding each explanation request until `release` is set: the run stays "running"."""

    def __init__(self, **options):
        super().__init__(**options)
        self.asked, self.release = Event(), Event()

    def chat(self, messages, *, timeout, tools=None, schema=None, max_tokens=2400):
        if schema and schema["name"] != "follow_up_answer":
            self.asked.set()
            self.release.wait(30)
        return super().chat(messages, timeout=timeout, tools=tools, schema=schema, max_tokens=max_tokens)


def test_the_agent_steps_tick_only_as_the_api_reports_each_one_done(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    model = HeldWriter()
    with served(tmp_path, evidence, provider=model) as url:
        [episode] = opened(url)
        first = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/investigations", {"version": first["version"]})
        assert model.asked.wait(30)
        writing = detail(url, episode)
        model.release.set()
        written = wait_for(lambda: (v := detail(url, episode))["explanation"]["writer"] == "model" and v, 30)

    pack = first["evidence_pack"]
    # Investigate: what the evidence pack gathered, named, in the order the server reads them; the server knows only
    # that they finish together (the pack is stored at once), and says so: no step ticks on a made-up timing.
    assert [s["phase"] for s in first["agent"]["steps"]][:4] == ["investigate"] * 4
    assert [s["id"] for s in first["agent"]["steps"]][:4] == ["procedure", "deviations", "signals", "past_cases"]
    assert first["agent"]["investigate_note"] == ("In the order they were read; all four finished together, when the "
                                                  "evidence pack was stored")
    signals = step(first, "signals")
    assert signals["status"] == "done" and "StrokeTime" in signals["detail"] and "InletPressure" in signals["detail"]
    assert step(first, "deviations")["status"] == "done"
    assert step(first, "deviations")["detail"] == "1 deviation · StrokeTime above its healthy band"
    assert step(first, "past_cases")["detail"] == "0 case matches · 0 similar episodes"
    procedure = pack["procedure"]
    assert step(first, "procedure")["detail"] == f"SOP {procedure['id']} {procedure['version']}"
    # Explain, before any run: the model was not asked; the template is shown and says why.
    assert steps(first)["model"] == "waiting" and step(first, "model")["label"] == "Local model not asked yet"
    assert step(first, "template")["status"] == "done"
    assert step(first, "template")["label"] == "Template shown: the local model was not asked yet"
    assert "checked" not in steps(first)
    assert first["agent"]["path"] == {"code": "template", "label": "Template"}
    assert first["agent"]["state"] == "done"
    # While the model writes: that step runs, nothing after it is ticked.
    assert steps(writing)["model"] == "running" and step(writing, "model")["label"] == "Local model writing"
    assert step(writing, "model")["detail"] == "Fake local model (tests)"
    assert step(writing, "template")["label"] == "Template shown: the local model is still writing"
    assert writing["agent"]["state"] == "working"
    # Written and checked: the model step is done and the check ticks, with the path name.
    assert steps(written)["model"] == "done" and step(written, "model")["label"] == "Local model wrote a text"
    assert steps(written)["checked"] == "done" and "template" not in steps(written)
    assert step(written, "checked")["label"] == "Checked against the evidence"
    assert written["agent"]["path"] == {"code": "model_text", "label": "Model text"}
    assert written["agent"]["state"] == "done"


def test_a_rejected_model_text_shows_the_template_step_with_the_reason(tmp_path):
    def invented(view):
        answer = worded(view)
        answer["what_happened"][0]["text"] = "The Pusher P1 stroke reached 2345 ms."
        return answer
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, provider=Writer(invented)) as url:
        [episode] = opened(url)
        ready = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        post(url, f"/api/warnings/{episode['id']}/investigations", {"version": ready["version"]})
        shown = wait_for(lambda: (v := detail(url, episode))["explanation"]["fallback"] and v, 30)
        german = detail(url, episode, "de")
    reason = shown["explanation"]["fallback"]["reason"]
    assert steps(shown)["model"] == "done"
    assert step(shown, "template")["label"] == "Template shown: " + reason[0].lower() + reason[1:]
    assert shown["agent"]["path"] == shown["explanation"]["path"]
    assert shown["agent"]["path"]["code"] == "template_rejected"
    # The run worded the site's language only: a German viewer sees the template, and the agent says why.
    assert steps(german)["model"] == "waiting"
    assert step(german, "model")["label"] == "Lokales Modell in dieser Sprache nicht gefragt"
    assert step(german, "template")["label"] == "Vorlage angezeigt: das lokale Modell wurde in dieser Sprache " \
                                                "nicht gefragt"
    assert german["agent"]["path"] == {"code": "template", "label": "Vorlage"}


class BrokenScorer(FakeScorer):
    """TSPulse at its seam, failing on every window once served: each step of its server thread fails."""
    served = False

    def errors(self, windows):
        if self.served:
            raise RuntimeError("scorer exploded")
        return super().errors(windows)


def test_the_board_says_which_brain_models_are_on_off_or_failed_in_english_and_german(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence, likely_causes=SwappedLikelyCauses(), provider=Writer()) as url:
        on = get(url, "/api/live")["models"]
        german = get(url, "/api/live?lang=de")["models"]
    scorer = BrokenScorer()
    health = tspulse.Health(scorer, BANDS)
    scorer.served = True
    with application(evidence, tmp_path / "broken.sqlite", inference_path=tmp_path / "broken-inferences.sqlite",
                     investigation_config={}, baseline=healthy_bands(), health=health,
                     early_warning={"forecaster": None, "levels": TEST_LEVELS}) as url:
        broken = wait_for(lambda: (m := get(url, "/api/live")["models"])["tspulse"]["state"] == "error" and m, 30)

    assert set(on) == {"healthy-bands", "tspulse", "early-warning", "chronos", "likely-causes", "case-memory",
                       "local-model"}
    assert {k: v["state"] for k, v in on.items()} == {
        "healthy-bands": "on", "tspulse": "off", "early-warning": "on", "chronos": "on", "likely-causes": "on",
        "case-memory": "off", "local-model": "on"}
    assert on["tspulse"]["label"] == "off" and on["healthy-bands"]["label"] == "on"
    assert german["tspulse"]["label"] == "aus" and german["healthy-bands"]["label"] == "an"
    # A model whose thread failed says so, with the runtime's own error; Chronos off: the straight line only.
    assert broken["tspulse"] == {"state": "error", "label": "failed", "error": "RuntimeError: scorer exploded"}
    assert broken["chronos"]["state"] == "off" and broken["early-warning"]["state"] == "on"
    assert broken["likely-causes"]["state"] == broken["local-model"]["state"] == "off"


def test_the_demo_prints_the_live_board_opened_on_the_warned_machine(monkeypatch, capsys):
    out = narrated(STORY, 13.25, monkeypatch, capsys, board=TakeoverBoard, explained_at=14.0)
    lines = out.splitlines()
    opened_at = next(n for n, line in enumerate(lines) if line.startswith("  Warning episode opened"))
    assert lines[opened_at + 1] == ("  On the Live board, Pusher P1 is selected, with its Signals, Brain, Agent and "
                                    "Chat panels: http://board/live#machine=pusher-sim")


def test_with_the_local_model_off_the_agent_says_so_and_speaks_german(tmp_path):
    evidence = tmp_path / "evidence.sqlite"
    rising(evidence)
    with served(tmp_path, evidence) as url:  # no provider: the local model is off
        [episode] = opened(url)
        shown = wait_for(lambda: (v := detail(url, episode))["evidence_pack"] and v, 30)
        german = detail(url, episode, "de")
    assert steps(shown)["model"] == "skipped" and step(shown, "model")["label"] == "Local model off"
    assert step(shown, "template")["label"] == "Template shown: the local model is off"
    assert [s["label"] for s in german["agent"]["steps"]] == [
        "Anweisung gewählt", "Abweichungen geprüft", "Signale gesammelt", "Frühere Fälle verglichen",
        "Lokales Modell aus", "Vorlage angezeigt: das lokale Modell ist aus"]
    assert german["agent"]["investigate_note"] == ("In der Reihenfolge, in der sie gelesen wurden; alle vier waren "
                                                   "zugleich fertig, als das Evidenzpaket gespeichert wurde")
    for item in german["agent"]["steps"]:
        assert not english_words(item["label"] + " " + (item["detail"] or "")), item
    assert german["agent"]["state_label"] == "fertig"


# ---- The served Live page ------------------------------------------------------------------------------------------

@contextmanager
def releasing(model, steps):
    """Release the held fake model when the browser check asks (a file "release" in `steps`)."""
    done = Event()

    def watch():
        while not done.wait(0.2):
            if (steps / "release").exists():
                model.release.set()
                return

    thread = Thread(target=watch, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        model.release.set()
        thread.join(5)


def test_the_live_page_shows_brain_and_agent_panels_for_the_selected_machine(tmp_path):
    playwright()
    evidence, steps_dir = tmp_path / "evidence.sqlite", tmp_path / "steps"
    steps_dir.mkdir()
    model = HeldWriter()
    with served(tmp_path, evidence, live_areas=areas(), health=HEALTH, provider=model) as url, \
            collecting_on_request(evidence, url, steps_dir), releasing(model, steps_dir):
        opened(url)
        wait_for(lambda: (m := machine(get(url, "/api/live"))).get("early_warning") and m.get("health_score"), 30)
        run_check("panels-check.cjs", url, steps_dir)
