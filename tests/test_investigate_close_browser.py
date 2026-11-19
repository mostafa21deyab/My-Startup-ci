"""Served-browser check of Investigate's close-in-time panel and ±5 s zoom, via scripts/investigate-close-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

import os
from pathlib import Path
import subprocess

from test_dashboard import dashboard
from test_evidence_browser import playwright
from test_investigate import robot_fault_then_conveyor_fault
from test_live_board import RUNNING_BOTH, Clock, diagnose, record
from test_live_browser import AREAS

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "investigate-close-check.cjs"


def test_close_in_time_lists_signed_offsets_by_arrival_with_the_caveat_and_a_zoom_strip(tmp_path, monkeypatch):
    node, module = playwright()
    path, near = tmp_path / "close", tmp_path / "near"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    robot_fault_then_conveyor_fault(path, clock)
    # Two conveyor changes 0.1 s and 0.3 s after the robot's fault: their offset labels sit beside the cursor.
    record(near, clock.at("2026-11-05T10:00:00+00:00"),
           conveyor=[*RUNNING_BOTH["conveyor"], ("2026-11-05T10:00:30.100000+00:00", "FaultCode", 31),
                     ("2026-11-05T10:00:30.300000+00:00", "FaultCode", 0)],
           robot=[*RUNNING_BOTH["robot"], ("2026-11-05T10:00:30+00:00", "faulted", 17)])
    diagnose(near, clock, "2026-11-05T10:00:38+00:00", conveyor=["collector_heartbeat"])
    clock.at("2026-11-05T10:00:40+00:00")
    with dashboard(path, live_areas=AREAS) as url, dashboard(near, live_areas=AREAS) as near_url:
        result = subprocess.run([node, str(CHECK), url, near_url], capture_output=True, text=True, timeout=120,
                                env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
    assert result.returncode == 0, result.stdout + result.stderr
