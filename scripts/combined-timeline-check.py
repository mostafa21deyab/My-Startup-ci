"""Served-browser regression for the combined conveyor/robot timeline (#24).

Writes labelled retained fixtures through Store and RobotStore (no broker, no
OPC UA server), serves the dashboard on a free port and drives the evidence
page in headless Chromium at desktop and 390 px widths.

PYTHONPATH=. EMBODIQ_PLAYWRIGHT_MODULE=/path/to/node_modules/playwright \
PLAYWRIGHT_BROWSERS_PATH=/path/to/playwright-browsers [EMBODIQ_QA_OUTPUT=dir] \
uv run python scripts/combined-timeline-check.py
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from embodiq.dashboard import make_server  # noqa: E402
from test_combined_timeline import record  # noqa: E402


class Clock:
    """Minimal monkeypatch stand-in so the test fixture writer can pin receive times."""

    def setattr(self, target, name, value):
        setattr(target, name, value)


def main():
    with tempfile.TemporaryDirectory(prefix="embodiq-timeline-check-") as directory:
        root = Path(directory)
        record(root / "evidence.sqlite", Clock())
        server = make_server(root / "evidence.sqlite", 0, workflow_path=root / "workflow.sqlite")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = subprocess.run(["node", str(Path(__file__).with_suffix(".cjs")),
                                     f"http://127.0.0.1:{server.server_port}"], env=os.environ.copy(), timeout=90)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
