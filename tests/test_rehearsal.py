"""`embodiq rehearse` (#60): the full-story offline rehearsal. Fast seams only: the network block and its proof, the
fresh-machine readiness messages, the narration-evidence check and the pass/fail checklist. The rehearsal itself
runs real local models for minutes and is run by hand (docs/REHEARSAL.md), not in this suite."""
import json
import os
import socket
import subprocess
import sys

import pytest

from embodiq import offline, rehearsal

needs_sandbox = pytest.mark.skipif(not offline.sandbox_available(), reason="sandbox-exec (macOS) not available")


@pytest.fixture
def listener():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        yield f"127.0.0.1:{server.getsockname()[1]}"


def probe(command, environment=None):
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, env=environment)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@needs_sandbox
def test_the_os_sandbox_refuses_an_external_host_and_keeps_loopback_open(listener):
    found = probe(offline.sandboxed([sys.executable, "-m", "embodiq.offline", listener, "192.0.2.1:9"]))
    [external] = found["external"]
    assert (external["target"], external["reached"], external["blocked"]) == ("192.0.2.1:9", False, True)
    assert "Operation not permitted" in external["error"]  # refused by policy, not just unreachable
    assert (found["loopback"]["target"], found["loopback"]["reached"]) == (listener, True)


def test_outside_any_block_the_probe_does_not_claim_a_block(listener):
    found = probe([sys.executable, "-m", "embodiq.offline", listener, "192.0.2.1:9"])
    assert found["external"][0]["blocked"] is False  # unreachable TEST-NET, or a timeout: no proof of a block
    assert found["loopback"]["reached"] is True


def test_the_weaker_in_process_guard_refuses_python_connections(tmp_path, listener):
    environment = offline.guarded(os.environ, tmp_path)
    found = probe([sys.executable, "-m", "embodiq.offline", listener, "192.0.2.1:9", "huggingface.co:443"],
                  environment)
    assert [(e["target"], e["blocked"]) for e in found["external"]] == [("192.0.2.1:9", True),
                                                                        ("huggingface.co:443", True)]
    assert all("outbound network blocked" in e["error"] for e in found["external"])
    assert found["loopback"]["reached"] is True


def test_on_a_fresh_machine_the_rehearsal_says_what_is_missing_and_how_to_set_it_up(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    result = subprocess.run([sys.executable, "-m", "embodiq", "rehearse", "--check-only",
                             "--tspulse-dir", str(empty), "--chronos-dir", str(empty),
                             "--likely-causes-model", str(empty)],
                            capture_output=True, text=True, timeout=120,
                            env=os.environ | {"EMBODIQ_MODEL_URL": "http://127.0.0.1:9/v1"})
    assert result.returncode == 2, result.stdout + result.stderr
    out = result.stdout
    assert "Rehearsal cannot start" in out
    for command in ("setup-model", "setup-tspulse", "setup-chronos", "train-likely-causes"):
        assert f"python -m embodiq {command}" in out, command
    assert "5.2 GB" in out and "4 MB" in out and "35 MB" in out  # one-time sizes, so the presenter can plan


def fake_api(routes):
    return lambda route: routes[route]


def test_a_narrated_step_counts_only_when_the_dashboard_already_shows_its_evidence():
    line = "Step 4: fault 104 opened an incident episode in the workspace: http://127.0.0.1:1/?view=incidents"
    none = fake_api({"/api/incidents": {"incidents": []}})
    one = fake_api({"/api/incidents": {"incidents": [{"id": "i1", "kind": "fault", "source": "pusher-sim"}]}})
    narration = rehearsal.Narration()
    assert narration.check(line, none)["shown"] is False
    assert narration.check(line, one)["shown"] is True
    assert rehearsal.Narration().check("Loading local model gemma ...", one) is None  # not a story step


def test_the_nth_episode_line_needs_n_episodes_on_the_dashboard():
    episodes = [{"id": f"i{n}", "kind": "fault", "source": "sealer-sim"} for n in range(2)]
    api = fake_api({"/api/incidents": {"incidents": episodes}})
    narration = rehearsal.Narration()
    line = "Step 9: Case sealer S1 reported fault 104 (transfer timeout). Its own incident episode opened (3 of 6)."
    assert narration.check(line, api)["shown"] is False


def test_an_announced_early_warning_needs_the_warning_on_that_tile():
    line = ("Step 3: Pusher P1 is still Running, and the early warning forecasts timeouts: Early warning · timeouts "
            "in ~3 h on the straight-line trend. A forecast of its stroke times, not a reported state.")
    tile = {"name": "Pusher P1", "reported_state": "Running"}
    quiet = fake_api({"/api/live": {"machines": [tile]}})
    warned = fake_api({"/api/live": {"machines": [tile | {"early_warning": {"label": "Early warning · x"}}]}})
    assert rehearsal.Narration().check(line, quiet)["shown"] is False
    assert rehearsal.Narration().check(line, warned)["shown"] is True


def record(**changes):
    """A rehearsal record as the driver keeps it: everything present, the site language German."""
    episode = {"id": "i", "asset": "Pusher P1", "likely_causes": ["Pusher P1 · fitting leak"], "unfamiliar": False, "case_match": False,
               "explanation": {"de": {"writer": "model", "fallback": None}, "en": {"writer": "model", "fallback": None}}}
    base = {
        "language": "de",
        "network": {"method": "sandbox-exec", "external": [{"target": "1.1.1.1:443", "reached": False,
                                                            "blocked": True, "error": "Operation not permitted"}],
                    "loopback": {"target": "127.0.0.1:11434", "reached": True, "error": None}},
        "paths": {"tspulse": "TSPulse health score on: x", "chronos": "Chronos early warning on: x",
                  "likely_causes": "Likely causes on", "model": "Local model loaded in 3.0 s."},
        "story": {"completed": True, "episodes": 6, "expected": 6},
        "process": {"returncode": 0, "traceback": False},
        "layers": {name: {"t": 1.0, "where": "/live", "what": "x"} for name in rehearsal.LAYERS},
        "episodes": [dict(episode, id=f"i{n}", unfamiliar=n == 2, case_match=n == 5) for n in range(6)],
        "follow_ups": [{"answerer": "model", "status": "answered", "phase": "after the run"}],
        "scorecard": {"live": [404, 404], "after": 200, "sections": ["incident-episodes"]},
        "leaks": {"snapshots": [{"t": 3.0, "found": {}, "live": True}], "live_log": [], "stored": {"x": []}},
        "narration": [{"t": n, "line": "Step", "claim": "c", "evidence": "e", "shown": True} for n in range(12)],
    }
    return base | changes


def test_the_checklist_passes_a_complete_rehearsal_and_lists_every_line():
    lines = rehearsal.checklist(record())
    assert all(line["ok"] for line in lines), [line for line in lines if not line["ok"]]
    assert len(lines) >= 14
    text = rehearsal.render(record(), lines)
    assert text.count("✅ PASS") == len(lines)


def test_a_queue_full_episode_is_a_labelled_fallback_reported_as_a_gap_not_hidden():
    episodes = record()["episodes"]
    episodes[4] = dict(episodes[4], explanation={
        "de": {"writer": "template", "fallback": "Das lokale Modell wurde nicht gefragt: Investigation queue is full"},
        "en": {"writer": "model", "fallback": None}})
    lines = {line["item"]: line for line in rehearsal.checklist(record(episodes=episodes))}
    site = lines["Explanation in the site language (Deutsch)"]
    assert site["ok"] and "5 of 6 model-written" in site["detail"] and "queue is full" in site["detail"]
    assert any("queue is full" in gap for gap in rehearsal.gaps(record(episodes=episodes)))


def test_the_rehearsal_report_names_each_path_exactly_never_a_bare_fallback():
    """Owner decision J8: the checklist, its gaps and its tables name the path that showed each explanation and
    answer by the same exact name the workspace shows."""
    named = "Vorlage (Modell nicht gefragt: Investigation queue is full)"
    episodes = record()["episodes"]
    episodes[4] = dict(episodes[4], explanation={
        "de": {"writer": "template", "fallback": "Das lokale Modell wurde nicht gefragt: Investigation queue is full",
               "path": named},
        "en": {"writer": "model", "fallback": None, "path": "Model text"}})
    asked = [{"answerer": "retrieval", "status": "answered", "phase": "while the run is live",
              "fallback": "The local model did not answer: busy",
              "path": "Evidence lines (model did not answer: busy)"}]
    changed = record(episodes=episodes, follow_ups=asked)
    text = rehearsal.render(changed, rehearsal.checklist(changed)) + "\n".join(rehearsal.gaps(changed))
    assert named in text and "Evidence lines (model did not answer: busy)" in text
    assert "fallback:" not in text.lower() and "template fallback" not in text.lower()


def test_an_unlabelled_template_or_a_leak_or_a_step_announced_early_fails_its_line():
    episodes = record()["episodes"]
    episodes[0] = dict(episodes[0], explanation={"de": {"writer": "template", "fallback": None},
                                                 "en": {"writer": "model", "fallback": None}})
    leaks = {"snapshots": [{"t": 3.0, "found": {"/api/live": ["A1"]}, "live": True}], "live_log": [],
             "stored": {}}
    narration = record()["narration"] + [{"t": 20, "line": "Step 7: ...", "claim": "c", "evidence": "e", "shown": False}]
    lines = {line["item"]: line["ok"] for line in rehearsal.checklist(
        record(episodes=episodes, leaks=leaks, narration=narration))}
    assert lines["Explanation in the site language (Deutsch)"] is False
    assert lines["The injected fault never shows live"] is False
    assert lines["Narration waits for evidence on screen"] is False


def test_the_weaker_guard_is_said_so_and_never_passes_as_an_os_level_block():
    network = record()["network"] | {"method": "in-process guard"}
    lines = {line["item"]: line for line in rehearsal.checklist(record(network=network))}
    line = lines["Outbound network blocked at OS level"]
    assert line["ok"] is False and "weaker" in line["detail"]
