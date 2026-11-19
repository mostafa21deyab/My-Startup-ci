"""Served-browser check of Investigate opened from the Live board, via scripts/investigate-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

import os
from pathlib import Path
import subprocess

from embodiq.robot_store import HOST_CONNECTED, HOST_STOPPED, ROBOT_DEATH
from embodiq.store import Store
from test_combined_timeline import observe
from test_dashboard import dashboard
from test_evidence_browser import playwright
from test_live_board import RUNNING_BOTH, Clock, diagnose, record
from test_live_browser import AREAS

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "investigate-check.cjs"


def test_a_strip_mark_or_tile_opens_investigate_with_the_cursor_and_back_keeps_the_filter(tmp_path, monkeypatch):
    node, module = playwright()
    path = tmp_path / "strips"
    clock = Clock(monkeypatch, "2026-11-05T10:00:00+00:00")
    record(path, clock, **RUNNING_BOTH)
    diagnose(path, clock, "2026-11-05T10:00:03+00:00", conveyor=["collector_stopped"], robot=[HOST_STOPPED])
    diagnose(path, clock, "2026-11-05T10:00:08+00:00", conveyor=["collector_started", "connection_started"])
    diagnose(path, clock, "2026-11-05T10:00:09+00:00", conveyor=["subscribed", "collector_heartbeat"],
             robot=[HOST_CONNECTED])
    store = Store(path)
    for received_at, signal, value in (("2026-11-05T10:00:10+00:00", "FaultCode", 31),
                                       ("2026-11-05T10:00:11+00:00", "FaultCode", 0),
                                       ("2026-11-05T10:00:11.500000+00:00", "Running", False)):
        observe(store, signal, value, received_at)
    store.close()
    diagnose(path, clock, "2026-11-05T10:00:12+00:00", conveyor=["collector_heartbeat"], robot=[ROBOT_DEATH])
    clock.at("2026-11-05T10:00:13+00:00")
    with dashboard(path, live_areas=AREAS) as url:
        result = subprocess.run([node, str(CHECK), url], capture_output=True, text=True, timeout=120,
                                env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
    assert result.returncode == 0, result.stdout + result.stderr
