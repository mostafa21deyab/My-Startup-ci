"""Served-browser check of the Live board (Chromium, desktop and 390 px), via scripts/live-*-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from contextlib import ExitStack, contextmanager
from threading import Event, Thread

from embodiq.robot_store import ROBOT_DEATH
from embodiq.store import Store
from test_dashboard import dashboard
from test_early_warning import TEST_LEVELS, FakeForecaster
from test_evidence_browser import playwright, run_check
from test_combined_timeline import observe
from test_live_board import CONVEYOR_ENDPOINT, RUNNING_BOTH, Clock, diagnose, our_outage, record
from test_tspulse import Cell

AREAS = [{"name": "Inbound", "lines": [{"name": "Line A", "machines": ["robot-sim", "sim"]}]}]
PACKAGING = [{"name": "Packaging", "lines": [{"name": "Line 1", "machines": ["pusher-sim", "sealer-sim"]}]}]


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


def test_concept_design_on_live_with_its_header_and_theme_in_a_served_browser(tmp_path, monkeypatch):
    """#95: the concept design on Live: one header, dark by default with a remembered light switch shared with
    Investigate; colour pills in both themes (running green, stopped grey stripes, faulted red with "!"); machine
    cards in one row under a slim count bar that filters."""
    playwright()
    board, running = tmp_path / "board", tmp_path / "running"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(board, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:05+00:00", "FaultCode", 31)],
           robot=[("2026-11-05T10:00:02+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0)])
    record(running, clock.at("2026-11-05T10:00:00+00:00"), **RUNNING_BOTH)
    clock.at("2026-11-05T10:00:06+00:00")
    with dashboard(board, live_areas=AREAS) as url, dashboard(running, live_areas=AREAS) as running_url:
        run_check("concept-check.cjs", url, running_url)


@contextmanager
def collecting_on_request(path, steps):
    """Pusher P1 and Case sealer S1 as a collector stores them: healthy reports first, then a heartbeat every second
    while the check runs. When the check asks (a file in `steps`), it stores the change as reports: "state", the
    sealer reports it stopped; "warning", the pusher's strokes slow, 30 ms more each sample, until the early warning
    opens. Every write is on its own thread, as a collector's."""
    ready, stop, failed = Event(), Event(), []

    def collect():
        try:
            pusher, sealer = Cell(path), Cell(path, station="sealer")
            for index in range(20):
                pusher.healthy(index)
                sealer.healthy(index)
            ready.set()
            done = set()
            while not stop.wait(1.0):
                for cell in (pusher, sealer):
                    cell.store.diagnostic(cell.source, cell.endpoint, "collector_heartbeat", "Monitoring",
                                          "opc-session")
                if "state" not in done and (steps / "state").exists():
                    done.add("state")
                    sealer.sample(Running=False, FaultCode=0)
                if "warning" not in done and (steps / "warning").exists():
                    done.add("warning")
                    for index in range(1, 16):
                        pusher.sample(Running=True, FaultCode=0, StrokeTime=450.0 + 30 * index, InletPressure=5.2,
                                      LineSpeed=20.0)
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


def test_one_pulse_on_a_real_change_driven_by_stored_reports_in_a_served_browser(tmp_path):
    """#86: a tile pulses once when a stored report changes its reported state or opens an early warning, never on
    a plain redraw, and not at all with reduced motion. The reports go into the evidence store as a collector
    writes them; nothing edits the board's answer."""
    playwright()
    for motion in ("no-preference", "reduce"):
        evidence, steps = tmp_path / f"{motion}.sqlite", tmp_path / f"{motion}-steps"
        steps.mkdir()
        with collecting_on_request(evidence, steps), dashboard(
                evidence, live_areas=PACKAGING, inference_path=tmp_path / f"{motion}-inferences.sqlite",
                early_warning={"forecaster": FakeForecaster(), "levels": TEST_LEVELS}) as url:
            run_check("live-pulse-check.cjs", url, steps, motion)


def test_live_switches_every_ui_string_between_english_and_german_in_a_served_browser(tmp_path, monkeypatch):
    """#95: a new viewer gets the site's default language; the EN/DE switch changes every UI string on Live at
    once, German numbers included, and the choice is kept on this device."""
    playwright()
    board = tmp_path / "board"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(board, clock,
           conveyor=[("2026-11-05T10:00:01+00:00", "Running", True), ("2026-11-05T10:00:01+00:00", "FaultCode", 0),
                     ("2026-11-05T10:00:05+00:00", "FaultCode", 31)],
           robot=[("2026-11-05T10:00:02+00:00", "picking", 0), ("2026-11-05T10:00:03+00:00", "idle", 0)])
    clock.at("2026-11-05T10:00:06+00:00")
    with dashboard(board, live_areas=AREAS, language="de") as url:
        run_check("live-language-check.cjs", url)
