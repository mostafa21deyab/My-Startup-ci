"""Served-browser check of late reports, raw reports and the truncation notice, via
scripts/investigate-reports-check.cjs. Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1.
"""

from test_dashboard import dashboard
from test_evidence_browser import playwright, run_check
from test_investigate_reports import busy_conveyor, held_reports_after_our_outage
from test_live_board import Clock


def test_late_marks_raw_reports_in_one_click_and_load_more_after_the_truncation_notice(tmp_path, monkeypatch):
    playwright()
    held, busy = tmp_path / "held", tmp_path / "busy"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    busy_conveyor(busy, clock, readings=503)
    held_reports_after_our_outage(held, clock.at("2026-11-05T10:00:00+00:00"))
    # One pinned clock serves both boards, so each is checked at its own now in turn.
    for kind, path, now in (("held", held, "2026-11-05T10:00:12+00:00"), ("busy", busy, "2026-11-05T10:01:00+00:00")):
        clock.at(now)
        with dashboard(path) as url:
            run_check("investigate-reports-check.cjs", kind, url)
