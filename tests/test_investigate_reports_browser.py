"""Served-browser check of late reports, raw reports and the truncation notice, via
scripts/investigate-reports-check.cjs. Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1.
"""

import os
from pathlib import Path
import subprocess

from test_dashboard import dashboard
from test_evidence_browser import playwright
from test_investigate_reports import busy_conveyor, held_reports_after_our_outage
from test_live_board import Clock

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "investigate-reports-check.cjs"


def test_late_marks_raw_reports_in_one_click_and_load_more_after_the_truncation_notice(tmp_path, monkeypatch):
    node, module = playwright()
    held, busy = tmp_path / "held", tmp_path / "busy"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    busy_conveyor(busy, clock, readings=503)
    held_reports_after_our_outage(held, clock.at("2026-11-05T10:00:00+00:00"))
    # One pinned clock serves both boards, so each is checked at its own now in turn.
    for kind, path, now in (("held", held, "2026-11-05T10:00:12+00:00"), ("busy", busy, "2026-11-05T10:01:00+00:00")):
        clock.at(now)
        with dashboard(path) as url:
            result = subprocess.run([node, str(CHECK), kind, url], capture_output=True, text=True, timeout=120,
                                    env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
        assert result.returncode == 0, result.stdout + result.stderr
