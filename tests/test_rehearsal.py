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


def test_on_a_fresh_machine_the_physics_rehearsal_asks_for_the_physics_models(tmp_path):
    """The default physics demo needs its own likely-causes model and the calibrated case memory, not the legacy
    cell's (`--simulator legacy` keeps the legacy check)."""
    empty = tmp_path / "empty"
    empty.mkdir()
    environment = os.environ | {"EMBODIQ_MODEL_URL": "http://127.0.0.1:9/v1",
                                "EMBODIQ_LIKELY_CAUSES_PHYSICS_DIR": str(empty), "EMBODIQ_CASE_MEMORY_DIR": str(empty)}
    result = subprocess.run([sys.executable, "-m", "embodiq", "rehearse", "--check-only", "--tspulse-dir", str(empty),
                             "--chronos-dir", str(empty)], capture_output=True, text=True, timeout=120, env=environment)
    assert result.returncode == 2, result.stdout + result.stderr
    out = result.stdout
    assert "train-likely-causes --simulator physics" in out and "python -m embodiq calibrate-case-memory" in out
    assert "Case memory" in out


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
    quiet = fake_api({"/api/live?lang=en": {"machines": [tile]}})
    warned = fake_api({"/api/live?lang=en": {"machines": [tile | {"early_warning": {"label": "Early warning · x"}}]}})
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
                  "likely_causes": "Likely causes on", "model": "Local model loaded in 3.0 s.",
                  "case_memory": "Case memory on: x"},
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


# ---- The physics demo story (default simulator, review S3) beside the legacy full story -------------------------

def test_the_rehearsal_plays_the_default_physics_demo_and_keeps_the_legacy_full_story():
    physics, legacy = rehearsal.story("physics"), rehearsal.story("legacy")
    assert (physics["scenario"], physics["episodes"]) == ("physics-demo", 4)  # seed 47: E1, C1, U1, B1 stops
    assert (legacy["scenario"], legacy["episodes"]) == ("full-story", 6)
    assert legacy["confirmed"]["episode"] == 3 and legacy["confirmed"]["known_cause"] == "sealer:E"
    command = rehearsal.demo_command(physics, 60, "de", "/models/lc")
    assert command[command.index("--simulator") + 1] == "physics"
    assert command[command.index("--fault-scenario") + 1] == "physics-demo"
    assert "--live-investigation" in command
    command = rehearsal.demo_command(legacy, 60, "de", "/models/lc", seed=5)
    assert command[command.index("--simulator") + 1] == "legacy" and command[-2:] == ["--seed", "5"]


def test_the_driver_reads_which_incident_episode_opened_from_the_narration():
    first = "Step 4: fault 104 opened an incident episode in the workspace: http://127.0.0.1:1/?view=incidents"
    later = "Step 9: Case sealer S1 reported fault 104 (transfer timeout). Its own incident episode opened (3 of 4)."
    assert rehearsal.episode_opened(first) == {"number": 1, "of": None}
    assert rehearsal.episode_opened(later) == {"number": 3, "of": 4}
    assert rehearsal.episode_opened("  Case sealer S1 · Case memory: no earlier episode is close enough.") is None


def physics_record(**changes):
    """A physics-demo rehearsal as it really runs (seed 47): 4 episodes, the unfamiliar check runs on each but flags
    none (P77), case memory compares each but matches none."""
    episodes = [dict(e, unfamiliar=False, unfamiliar_checked=True, case_match=False, case_compared=True)
                for e in record()["episodes"][:4]]
    layers = {name: found for name, found in record()["layers"].items()
              if name not in ("unfamiliar_pattern", "case_match")}
    base = record(simulator="physics", scenario="physics-demo", episodes=episodes, layers=layers,
                  expectations={"unfamiliar": "ran", "case_match": "compared"},
                  story={"completed": True, "episodes": 4, "expected": 4})
    return base | changes


def test_on_the_physics_story_the_unfamiliar_check_and_case_memory_pass_when_they_ran_and_say_what_they_found():
    lines = {line["item"]: line for line in rehearsal.checklist(physics_record())}
    assert all(line["ok"] for line in lines.values()), [line for line in lines.values() if not line["ok"]]
    unfamiliar = lines["Unfamiliar check ran on every episode"]
    assert "0 of 4 flagged" in unfamiliar["detail"] and "P77" in unfamiliar["detail"]
    cases = lines["Case memory compared every episode"]
    assert "0 of 4 matched" in cases["detail"]
    assert "Unfamiliar pattern" not in lines and "Case match" not in lines


def test_on_the_physics_story_an_episode_the_unfamiliar_check_or_case_memory_skipped_fails_its_line():
    episodes = physics_record()["episodes"]
    episodes[2] = dict(episodes[2], unfamiliar_checked=False, case_compared=False)
    lines = {line["item"]: line["ok"] for line in rehearsal.checklist(physics_record(episodes=episodes))}
    assert lines["Unfamiliar check ran on every episode"] is False
    assert lines["Case memory compared every episode"] is False


def test_case_memory_off_fails_the_real_local_models_line():
    """A physics case-memory calibration made for other code is ignored at start ("Case memory off"): the rehearsal
    must not pass it as a working demo."""
    off = "Case memory off: not calibrated on the physics cell's generated incidents yet"
    paths = physics_record()["paths"] | {"case_memory": off}
    lines = {line["item"]: line for line in rehearsal.checklist(physics_record(paths=paths))}
    line = lines["Real local models ran (Gemma, TSPulse, Chronos, likely causes, case memory)"]
    assert line["ok"] is False and "Case memory off" in line["detail"]


def test_the_legacy_story_still_needs_a_flagged_unfamiliar_pattern_and_a_case_match():
    episodes = [dict(e, unfamiliar=False, case_match=False) for e in record()["episodes"]]
    lines = {line["item"]: line["ok"] for line in rehearsal.checklist(record(episodes=episodes))}
    assert lines["Unfamiliar pattern"] is False and lines["Case match"] is False
