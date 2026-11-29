"""The Live board's Chat panel (#91, spec #83): the selected machine's open episode (warning or incident), its
explanation with the path name and evidence chips, the first section shown and the rest on demand (#98), the
suggested questions as buttons and a question box on the existing follow-up routes and fallbacks, EN/DE, safety
steps only in the SOP's approved wording, and after a takeover the earlier explanation and answers marked "before the
stop" / "asked before the stop". With no open episode it says what will appear and when.

Tested in the served Live page (headless Chromium), compared with the public API and the Workspace, with the fake
local model at its seam and real stored reports driving the stop, as the other Live checks do. Skipped locally
without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from contextlib import contextmanager
from threading import Event, Thread

from embodiq.packaging_demo import areas
from test_evidence_browser import playwright, run_check
from test_healthy_baseline import wait_for
from test_incidents import get, post
from test_stop_takeover import answers, stop
from test_tspulse import Cell
from test_warning_episodes import Writer, anchor, opened, rising, served


def chatting(question, view):
    """The fake local model's follow-up answers: grounded ones (`answers`), and for a question asking "exactly", a
    number the evidence pack does not hold, which the check rejects."""
    if "exactly" in question.lower():
        return {"status": "answered", "steps": [], "lines": [
            {"text": "It could stop in 2345 h.", "evidence": anchor(view["evidence_pack"])}]}
    return answers(question, view)


@contextmanager
def collecting(path, url, steps):
    """Pusher P1 warned and Case sealer S1 running, as a collector stores them, with a heartbeat and a workspace
    sync every second while the check runs. When the check asks (a file "stop" in `steps`), the pusher stops on
    fault 104 while its warning episode is open. Every write is on its own thread, as a collector's."""
    ready, done, failed = Event(), Event(), []

    def collect():
        try:
            sealer = Cell(path, "sealer")
            for index in range(20):
                sealer.healthy(index)
            rising(path)
            pusher = Cell(path)
            ready.set()
            stopped = False
            while not done.wait(1.0):
                for cell in (pusher, sealer):
                    cell.store.diagnostic(cell.source, cell.endpoint, "collector_heartbeat", "Monitoring",
                                          "opc-session")
                if not stopped and (steps / "stop").exists():
                    stopped = True
                    stop(path)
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
        done.set()
        thread.join(10)
    assert not failed, failed


def test_the_live_chat_panel_explains_the_open_episode_and_answers_questions_as_the_workspace_does(tmp_path):
    playwright()
    evidence, steps = tmp_path / "evidence.sqlite", tmp_path / "steps"
    steps.mkdir()
    with served(tmp_path, evidence, live_areas=areas(), provider=Writer(follow_up=chatting)) as url, \
            collecting(evidence, url, steps):
        opened(url)
        wait_for(lambda: next(m for m in get(url, "/api/live")["machines"] if m["id"] == "pusher-sim")["episode"], 30)
        run_check("chat-check.cjs", url, steps)
