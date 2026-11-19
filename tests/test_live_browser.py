"""Served-browser check of the Live board (Chromium, desktop and 390 px), via scripts/live-*-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from contextlib import ExitStack

from embodiq.robot_store import ROBOT_DEATH
from embodiq.store import Store
from test_dashboard import dashboard
from test_evidence_browser import playwright, run_check
from test_combined_timeline import observe
from test_live_board import CONVEYOR_ENDPOINT, RUNNING_BOTH, Clock, diagnose, our_outage, record

AREAS = [{"name": "Inbound", "lines": [{"name": "Line A", "machines": ["robot-sim", "sim"]}]}]


def outage_then_fault_and_robot_death(path, clock):
    """Our outage 10:00:03–10:00:09; the conveyor then faulted 31 for 1 s (10:00:10–10:00:11) and stopped at
    10:00:11.5, and the robot died at 10:00:12 (Silent). Now is 10:00:13."""
    our_outage(path, clock)
    store = Store(path)
    for received_at, signal, value in (("2026-11-05T10:00:10+00:00", "FaultCode", 31),
                                       ("2026-11-05T10:00:11+00:00", "FaultCode", 0),
                                       ("2026-11-05T10:00:11.500000+00:00", "Running", False)):
        observe(store, signal, value, received_at)
    store.close()
    diagnose(path, clock, "2026-11-05T10:00:12+00:00", conveyor=["collector_heartbeat"], robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:13+00:00")


def test_live_board_tiles_and_status_messages_in_a_served_browser(tmp_path, monkeypatch):
    playwright()
    board, starting, no_data, unavailable = (tmp_path / name for name in ("board", "starting", "no-data", "broken"))
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(board, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:05+00:00", "FaultCode", 31)],
           robot=[("2026-11-05T10:00:02+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0)])
    store = Store(no_data)
    store.diagnostic("sim", CONVEYOR_ENDPOINT, "connection_started", "fixture", "opc-session")
    store.close()
    unavailable.write_bytes(b"not a database, " * 64)
    clock.at("2026-11-05T10:00:06+00:00")
    with ExitStack() as stack:
        urls = [stack.enter_context(dashboard(path, live_areas=AREAS))
                for path in (board, starting, no_data, unavailable)]
        run_check("live-board-check.cjs", *urls)


def test_silent_tile_last_heard_table_and_one_not_listening_band_in_a_served_browser(tmp_path, monkeypatch):
    playwright()
    path = tmp_path / "outage-then-silent"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    our_outage(path, clock)
    diagnose(path, clock, "2026-11-05T10:00:12+00:00", conveyor=["collector_heartbeat"], robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:13+00:00")
    with dashboard(path, live_areas=AREAS) as url:
        run_check("live-silent-check.cjs", url)


def test_state_strips_show_a_one_second_fault_and_keep_our_outage_unlike_silent_in_a_served_browser(
        tmp_path, monkeypatch):
    playwright()
    path, running = tmp_path / "strips", tmp_path / "running"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    outage_then_fault_and_robot_death(path, clock)
    record(running, clock.at("2026-11-05T10:00:00+00:00"), **RUNNING_BOTH)
    diagnose(running, clock, "2026-11-05T10:00:12+00:00", conveyor=["collector_heartbeat"])
    clock.at("2026-11-05T10:00:13+00:00")
    with dashboard(path, live_areas=AREAS) as url, dashboard(running, live_areas=AREAS) as running_url:
        run_check("live-strip-check.cjs", url, running_url)


def test_not_listening_card_counts_every_machine_during_our_outage_in_a_served_browser(tmp_path, monkeypatch):
    playwright()
    path = tmp_path / "open-outage"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    our_outage(path, clock, back=False)
    clock.at("2026-11-05T10:00:06+00:00")
    with dashboard(path, live_areas=AREAS) as url:
        run_check("live-outage-check.cjs", url)
