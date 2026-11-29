"""Served-browser check of Investigate opened from the Live board, via scripts/investigate-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from test_dashboard import dashboard
from test_evidence_browser import playwright, run_check
from test_investigate import robot_fault_then_conveyor_fault
from test_live_board import Clock
from test_live_browser import AREAS, outage_then_fault_and_robot_death


def test_a_strip_mark_or_tile_opens_investigate_with_the_cursor_and_back_keeps_the_filter(tmp_path, monkeypatch):
    playwright()
    path = tmp_path / "strips"
    outage_then_fault_and_robot_death(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path, live_areas=AREAS) as url:
        run_check("investigate-check.cjs", url)


def test_investigate_switches_every_ui_string_between_english_and_german_in_a_served_browser(tmp_path, monkeypatch):
    """#99: Investigate takes the EN/DE switch: a new viewer gets the site's default language, the switch changes
    every UI string at once, German numbers included, and the choice is kept on this device and shared with Live."""
    playwright()
    path = tmp_path / "close"
    robot_fault_then_conveyor_fault(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path, live_areas=AREAS, language="de") as url:
        run_check("investigate-language-check.cjs", url)
