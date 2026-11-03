"""Reproduce the two-minute process-level experiment, with no external hardware."""

import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "experiments" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{os.getpid()}")
OUTPUT.mkdir(parents=True)
DB = OUTPUT / "observations.sqlite"


def query(sql):
    if not DB.exists():
        return []
    db = sqlite3.connect(DB)
    try:
        return db.execute(sql).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        db.close()


def count():
    result = query("SELECT COUNT(*) FROM observations")
    return result[0][0] if result else 0


def wait_for(check, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.1)
    raise RuntimeError("Experiment condition timed out; inspect logs in " + str(OUTPUT))


def stop(process):
    if process is not None and process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise RuntimeError("Process did not stop gracefully")


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    endpoint = f"opc.tcp://127.0.0.1:{port}/embodiq/"
    sim = collector = None
    with (OUTPUT / "simulator.log").open("w") as sim_log, (OUTPUT / "collector.log").open("w") as col_log:
        def start(command):
            extra = ["--db", str(DB)] if command == "collect" else []
            return subprocess.Popen([sys.executable, "-m", "embodiq", command,
                                     "--endpoint", endpoint, *extra], cwd=ROOT,
                                    stdout=col_log if command == "collect" else sim_log,
                                    stderr=subprocess.STDOUT)

        try:
            sim, collector = start("simulate"), start("collect")
            wait_for(lambda: count() >= 3)
            started = time.monotonic()

            def until(seconds):
                while time.monotonic() - started < seconds:
                    if collector.poll() is not None:
                        raise RuntimeError("Collector exited unexpectedly")
                    time.sleep(0.2)

            print("Collecting for two minutes; output: " + str(OUTPUT), flush=True)
            until(40)
            stop(sim)
            wait_for(lambda: bool(query("SELECT id FROM collection_diagnostics WHERE kind='coverage_interrupted'")))
            before = count()
            until(45)
            assert count() == before, "Observations were invented while simulator was stopped"
            sim = start("simulate")
            wait_for(lambda: count() >= before + 3)
            print("Simulator interruption and recovery verified", flush=True)
            until(85)
            stop(collector)
            before_restart = count()
            collector = start("collect")
            wait_for(lambda: count() >= before_restart + 3)
            print("Collector restart retained existing observations", flush=True)
            until(120)
        finally:
            stop(collector)
            stop(sim)
    summary = {
        "outcome": "passed", "duration_seconds": round(time.monotonic() - started, 1),
        "observations": count(),
        "scripted_fault_reports": query("SELECT COUNT(*) FROM observations WHERE signal='FaultCode' AND value_json='42'")[0][0],
        "diagnostics": query("SELECT kind, COUNT(*) FROM collection_diagnostics GROUP BY kind"),
        "database": str(DB.relative_to(ROOT)),
        "limits": "Decoded evidence only; no completeness, synchronized-clock, industrial realism, or customer-value claim.",
    }
    assert summary["scripted_fault_reports"] > 0
    assert dict(summary["diagnostics"])["subscribed"] >= 3
    (OUTPUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
