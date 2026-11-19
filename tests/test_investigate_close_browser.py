"""Served-browser check of Investigate's close-in-time panel and ±5 s zoom, via scripts/investigate-close-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

import os
from pathlib import Path
import subprocess

from test_dashboard import dashboard
from test_evidence_browser import playwright
from test_investigate import robot_fault_then_conveyor_fault
from test_live_board import Clock
from test_live_browser import AREAS

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "investigate-close-check.cjs"


def test_close_in_time_lists_signed_offsets_by_arrival_with_the_caveat_and_a_zoom_strip(tmp_path, monkeypatch):
    node, module = playwright()
    path = tmp_path / "close"
    robot_fault_then_conveyor_fault(path, Clock(monkeypatch, "2026-11-05T10:00:00+00:00"))
    with dashboard(path, live_areas=AREAS) as url:
        result = subprocess.run([node, str(CHECK), url], capture_output=True, text=True, timeout=120,
                                env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
    assert result.returncode == 0, result.stdout + result.stderr
