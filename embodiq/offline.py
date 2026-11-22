"""Block outbound network for a run, and prove the block works (ADR 0005, #60).

Two ways, the first preferred:
- `sandboxed(argv)`: macOS `sandbox-exec` with a profile that denies every outbound connection except to localhost
  (and local Unix sockets). The OS enforces it for the process and every child (Mosquitto, model loaders), whatever
  language they are written in. Wi-Fi stays on.
- `guarded(environ, directory)`: the weaker in-process guard the tests use, a `sitecustomize` that refuses non-
  loopback connections in Python processes started with that environment only. Non-Python children are not covered.

`probe(loopback, external)` tries both kinds of target from inside and says what happened. A refusal by policy shows
as "Operation not permitted" (EPERM) or the guard's message; an unreachable host (Wi-Fi off) is not proof of a block.

Run `python -m embodiq.offline LOOPBACK [EXTERNAL ...]` (HOST:PORT each) to print a probe as JSON.
"""
import errno
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys

PROFILE = """(version 1)
(allow default)
(deny network-outbound)
(allow network-outbound (remote ip "localhost:*"))
(allow network-outbound (remote unix-socket))
"""
# A public resolver by address (no name lookup) and the host the one-time setup downloads from, by name.
EXTERNAL = ("1.1.1.1:443", "huggingface.co:443")
METHOD_SANDBOX, METHOD_GUARD = "sandbox-exec", "in-process guard"
WEAKER = ("weaker: only Python processes started with the guard are covered; Mosquitto and other non-Python "
          "children are not, and code that bypasses Python's socket module is not")

GUARD = '''
import os, socket
LOOPBACK = {'127.0.0.1', '::1', 'localhost'}
def refuse(target):
    log = os.environ.get('EMBODIQ_BLOCK_LOG')
    if log:
        with open(log, 'a') as file:
            file.write(repr(target) + '\\n')
    raise PermissionError('outbound network blocked by the in-process guard: %r' % (target,))
def checked(original):
    def call(self, address, *args):
        if self.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in LOOPBACK:
            refuse(address)
        return original(self, address, *args)
    return call
socket.socket.connect = checked(socket.socket.connect)
socket.socket.connect_ex = checked(socket.socket.connect_ex)
lookup = socket.getaddrinfo
def getaddrinfo(host, *args, **kwargs):
    if host not in LOOPBACK and host is not None:
        refuse(host)
    return lookup(host, *args, **kwargs)
socket.getaddrinfo = getaddrinfo
def sendto(self, data, *args):
    if args[-1][0] not in LOOPBACK:
        refuse(args[-1])
    return send(self, data, *args)
send = socket.socket.sendto
socket.socket.sendto = sendto
'''


def sandbox_available():
    """Whether `sandbox-exec` exists here and applies the profile (it cannot inside some other sandboxes)."""
    if sys.platform != "darwin" or not shutil.which("sandbox-exec"):
        return False
    try:
        return subprocess.run(sandboxed(["/usr/bin/true"]), capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def sandboxed(argv):
    """`argv` run under the OS network block."""
    return ["sandbox-exec", "-p", PROFILE, *argv]


def guarded(environ, directory):
    """A copy of `environ` whose Python processes load the in-process guard (written into `directory`)."""
    guard = Path(directory) / "embodiq-network-guard"
    guard.mkdir(parents=True, exist_ok=True)
    (guard / "sitecustomize.py").write_text(GUARD)
    path = os.pathsep.join(p for p in (str(guard), environ.get("PYTHONPATH")) if p)
    return dict(environ) | {"PYTHONPATH": path}


def _split(target):
    host, _, port = target.rpartition(":")
    return host, int(port)


def attempt(target, timeout=5):
    """{"target", "reached", "error", "blocked"}: `blocked` only when refused by policy (EPERM or the guard)."""
    try:
        with socket.create_connection(_split(target), timeout=timeout):
            return {"target": target, "reached": True, "error": None, "blocked": False}
    except OSError as error:
        refused = error.errno == errno.EPERM or "outbound network blocked" in str(error)
        return {"target": target, "reached": False, "error": f"{type(error).__name__}: {error}",
                "blocked": refused}


def probe(loopback, external=EXTERNAL):
    return {"external": [attempt(target) for target in external], "loopback": attempt(loopback)}


if __name__ == "__main__":
    print(json.dumps(probe(sys.argv[1], sys.argv[2:] or EXTERNAL)))
