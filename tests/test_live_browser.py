"""Served-browser check of the Live board (Chromium, desktop and 390 px), via scripts/live-board-check.cjs.

Skipped locally without Playwright; CI sets EMBODIQ_REQUIRE_BROWSER=1 so a missing browser fails there.
"""

from contextlib import ExitStack
import os
from pathlib import Path
import subprocess

from embodiq.store import Store
from test_dashboard import dashboard
from test_evidence_browser import playwright
from test_live_board import CONVEYOR_ENDPOINT, Clock, record

AREAS = [{"name": "Inbound", "lines": [{"name": "Line A", "machines": ["robot-sim", "sim"]}]}]
CHECK = Path(__file__).resolve().parents[1] / "scripts" / "live-board-check.cjs"


def test_live_board_tiles_and_status_messages_in_a_served_browser(tmp_path, monkeypatch):
    node, module = playwright()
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
        result = subprocess.run([node, str(CHECK), *urls], capture_output=True, text=True, timeout=120,
                                env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
    assert result.returncode == 0, result.stdout + result.stderr
