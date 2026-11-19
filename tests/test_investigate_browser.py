"""Served-browser check of Investigate opened from the Live board, via scripts/investigate-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from test_dashboard import dashboard
from test_evidence_browser import playwright, run_check
from test_live_board import Clock
from test_live_browser import AREAS, outage_then_fault_and_robot_death


def test_a_strip_mark_or_tile_opens_investigate_with_the_cursor_and_back_keeps_the_filter(tmp_path, monkeypatch):
    playwright()
    path = tmp_path / "strips"
    outage_then_fault_and_robot_death(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path, live_areas=AREAS) as url:
        run_check("investigate-check.cjs", url)
