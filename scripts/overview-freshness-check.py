"""Served-browser regression with temporary retained-source fixtures, no provider calls."""
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
import time

from asyncua import ua
from embodiq.dashboard import make_server
from embodiq.store import Store


def main():
    with tempfile.TemporaryDirectory(prefix="embodiq-overview-check-") as directory:
        root = Path(directory)
        store = Store(root / "source.sqlite")

        def report(signal, value):
            store.observe("review-line", "local", "urn:review", signal, signal,
                          ua.DataValue(ua.Variant(value)), session_id="one")

        def diagnostic(kind):
            store.diagnostic("review-line", "local", kind, "Retained-source browser fixture", session_id="one")

        report("Running", True)
        report("FaultCode", 0)
        diagnostic("subscribed")
        diagnostic("collector_heartbeat")
        server = make_server(root / "source.sqlite", 0, workflow_path=root / "workflow.sqlite",
                             workspace_config={"assets": [{"source": "review-line", "endpoint": "local", "name": "Review line"}]},
                             investigation_config={})
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        process = subprocess.Popen(["node", str(Path(__file__).with_suffix(".cjs")),
                                    f"http://127.0.0.1:{server.server_port}", directory], env=os.environ.copy())
        seen, heartbeat = set(), True
        try:
            deadline = time.monotonic() + 90
            while process.poll() is None:
                if time.monotonic() > deadline:
                    raise TimeoutError("Overview browser regression exceeded 90 seconds")
                for command in ("fault", "loss", "restore", "expire", "inspect-restore", "inspect-loss"):
                    if command in seen or not (root / command).exists():
                        continue
                    seen.add(command)
                    if command == "fault":
                        report("FaultCode", 42)
                    elif command in ("loss", "inspect-loss"):
                        heartbeat = False
                        diagnostic("coverage_interrupted")
                    elif command in ("restore", "inspect-restore"):
                        report("FaultCode", 0)
                        diagnostic("subscribed")
                        heartbeat = True
                    else:
                        heartbeat = False
                if heartbeat:
                    diagnostic("collector_heartbeat")
                time.sleep(.1)
            if process.returncode:
                raise SystemExit(process.returncode)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            store.close()
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    main()
