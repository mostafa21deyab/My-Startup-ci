"""Served-browser check of the evidence page's robot panels (Chromium, desktop and 390 px).

Retained fixtures are written through Store and RobotStore (no broker, no OPC UA server), the dashboard is
served on a free port and scripts/combined-timeline-check.cjs drives the real page with Playwright. It
covers the combined timeline and its caveat, the "Arrived late" strip, robot Collection gaps and outgoing
publications. Locally it is skipped when Playwright is not installed; CI sets EMBODIQ_REQUIRE_BROWSER=1,
so there a missing browser fails instead of skipping. Playwright is found through EMBODIQ_PLAYWRIGHT_MODULE
(a path to node_modules/playwright) or Node's normal module resolution; PLAYWRIGHT_BROWSERS_PATH and
EMBODIQ_QA_OUTPUT (screenshot directory) are passed through.
"""

import os
from pathlib import Path
import shutil
import subprocess

import pytest

import embodiq.robot_store as robot_storage
from embodiq.robot_store import HOST_CONNECTED, HOST_STOPPED, RobotStore
from test_combined_timeline import record, robot_report
from test_dashboard import dashboard

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "combined-timeline-check.cjs"
ENDPOINT = "mqtt://127.0.0.1:1883"


def playwright():
    """The Playwright module path to hand to Node, or a skip (a failure when CI requires the browser)."""
    module = os.environ.get("EMBODIQ_PLAYWRIGHT_MODULE", "playwright")
    node = shutil.which("node")
    found = node and subprocess.run([node, "-e", f"require.resolve({module!r})"], capture_output=True).returncode == 0
    if found:
        return node, module
    if os.environ.get("EMBODIQ_REQUIRE_BROWSER"):
        pytest.fail("EMBODIQ_REQUIRE_BROWSER is set but Node/Playwright is not available")
    pytest.skip("Node and Playwright are not installed (set EMBODIQ_PLAYWRIGHT_MODULE)")


def run_check(script, *args):
    """Run scripts/<script> (a served-browser check on scripts/check-runner.cjs) with its arguments; fail on error."""
    node, module = playwright()
    check = Path(__file__).resolve().parents[1] / "scripts" / script
    result = subprocess.run([node, str(check), *map(str, args)], capture_output=True, text=True, timeout=120,
                            env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
    assert result.returncode == 0, result.stdout + result.stderr


def held_data(path, monkeypatch):
    """Embodiq stopped on purpose at :20 and started again at :30; a report held meanwhile arrived at :31.

    Diagnostics have no public time parameter, so the collector clock is pinned the way existing retained-fixture
    tests pin it (tests/test_live_recovery.py patches the store module's utc_now)."""
    now = [None]
    monkeypatch.setattr(robot_storage, "utc_now", lambda: now[0])
    store = RobotStore(path)
    for at, kind, session in (("05", HOST_CONNECTED, "a"), ("20", HOST_STOPPED, "a"), ("30", HOST_CONNECTED, "b")):
        now[0] = f"2026-11-05T10:00:{at}+00:00"
        store.diagnostic("robot-sim", ENDPOINT, kind, "fixture", session)
    robot_report(store, "2026-11-05T10:00:31+00:00", "picking", 0, asserted="2026-11-05T10:00:25.000+00:00",
                 historical=True)
    now[0] = "2026-11-05T10:00:32+00:00"
    store.outgoing({"source": "robot-sim", "broker_endpoint": ENDPOINT, "topic": "spBv1.0/g/DCMD/n/d",
                    "kind": "not_permitted", "reason": "fixture", "edge_node": "g/n", "payload": b"",
                    "decision": "refused", "refusal_reason": "Device command (DCMD) could control machinery",
                    "outcome": "not_sent", "session_id": "b"})
    store.close()


def test_evidence_page_robot_panels_in_a_served_browser_at_desktop_and_phone_width(tmp_path, monkeypatch):
    node, module = playwright()
    path = tmp_path / "evidence.sqlite"
    record(path)
    held_data(path, monkeypatch)
    with dashboard(path) as url:
        result = subprocess.run([node, str(CHECK), url], capture_output=True, text=True, timeout=120,
                                env=os.environ | {"EMBODIQ_PLAYWRIGHT_MODULE": module})
    assert result.returncode == 0, result.stdout + result.stderr
