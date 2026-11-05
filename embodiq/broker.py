"""Run the checked-in demo Mosquitto configuration on a loopback port."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "mosquitto"
FALLBACKS = ("/opt/homebrew/sbin/mosquitto", "/usr/local/sbin/mosquitto", "/usr/sbin/mosquitto")
INSTALL_HINT = ("Mosquitto 2.x is required for the simulated robot. Install it "
                "(macOS: brew install mosquitto; Ubuntu: apt install mosquitto), "
                "or set MOSQUITTO to the broker binary.")


class MosquittoMissing(OSError):
    pass


def free_port():
    """A currently unused loopback TCP port."""
    with socket.socket() as candidate:
        candidate.bind(("127.0.0.1", 0))
        return candidate.getsockname()[1]


def accepting(port):
    """Whether something accepts TCP connections on this loopback port."""
    try:
        socket.create_connection(("127.0.0.1", port), 0.2).close()
        return True
    except OSError:
        return False


def find_mosquitto():
    """MOSQUITTO env var, then PATH, then the usual Homebrew/apt locations."""
    configured = os.environ.get("MOSQUITTO")
    if configured:
        if os.path.isfile(configured) and os.access(configured, os.X_OK):
            return configured
        raise MosquittoMissing(f"MOSQUITTO={configured} is not an executable file. {INSTALL_HINT}")
    found = shutil.which("mosquitto")
    if found:
        return found
    for candidate in FALLBACKS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise MosquittoMissing(f"mosquitto was not found on PATH or in {', '.join(FALLBACKS)}. {INSTALL_HINT}")


def write_config(directory, port):
    """Copy the example config with absolute paths, owner-only files and the chosen port."""
    directory = Path(directory)
    for name in ("passwd", "acl"):
        target = directory / name
        shutil.copyfile(EXAMPLE / name, target)
        target.chmod(0o600)
    lines = []
    for line in (EXAMPLE / "mosquitto.conf").read_text().splitlines():
        if line.startswith("listener "):
            line = f"listener {int(port)} 127.0.0.1"
        elif line.startswith(("password_file ", "acl_file ")):
            key, name = line.split()
            line = f"{key} {directory / name}"
        lines.append(line)
    config = directory / "mosquitto.conf"
    config.write_text("\n".join(lines) + "\n")
    config.chmod(0o600)
    return config


@contextmanager
def mosquitto(port, **popen):
    binary = find_mosquitto()
    with tempfile.TemporaryDirectory(prefix="embodiq-mosquitto-") as directory:
        process = subprocess.Popen([binary, "-c", str(write_config(directory, port))], **popen)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def run(port):
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with mosquitto(port) as process:
        print(f"Demo Mosquitto broker on mqtt://127.0.0.1:{port} (loopback, demo credentials)", flush=True)
        return process.wait()
