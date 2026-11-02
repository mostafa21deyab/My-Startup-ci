"""A read-only local view of stored evidence, independent of collection."""

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .investigation import live_assessment, recorded_investigation
from .store import read_observation, read_rows, utc_now
from .workspace import recorded_workspace


def evidence(path, start=None, end=None, limit=500):
    available = Path(path).exists()
    return {
        "available": available,
        "generated_at": utc_now(),
        "latest": read_rows(path, "observations", 1000, latest=True) if available else [],
        "recent": read_rows(path, "observations") if available else [],
        "diagnostics": read_rows(path, "collection_diagnostics") if available else [],
        "investigation": recorded_investigation(path, available, start, end, limit),
        "live": live_assessment(path, available),
    }


def make_server(path, port=8080):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path == "/":
                self.respond(200, "text/html; charset=utf-8",
                             Path(__file__).with_name("workspace.html").read_bytes())
            elif parsed.path == "/evidence":
                self.respond(200, "text/html; charset=utf-8",
                             Path(__file__).with_name("dashboard.html").read_bytes())
            elif parsed.path in ("/workspace.js", "/workspace.css"):
                kind = "text/javascript" if parsed.path.endswith(".js") else "text/css"
                self.respond(200, kind + "; charset=utf-8",
                             Path(__file__).with_name(parsed.path[1:]).read_bytes())
            elif parsed.path in ("/api/evidence", "/api/workspace"):
                try:
                    params = parse_qs(parsed.query)
                    payload = evidence(path, params.get("start", [None])[0], params.get("end", [None])[0],
                                       int(params.get("limit", [500])[0]))
                    if parsed.path == "/api/workspace":
                        payload = recorded_workspace(payload)
                except ValueError as error:
                    self.respond(400, "application/json", json.dumps({"error": str(error)}).encode())
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
                else:
                    self.respond(200, "application/json", json.dumps(payload).encode())
            elif parsed.path.startswith("/api/observations/"):
                identifier = parsed.path.removeprefix("/api/observations/")
                if not identifier.isdecimal() or len(identifier) > 19 or not 0 < int(identifier) < 2**63:
                    self.respond(404, "text/plain", b"Not found")
                    return
                try:
                    payload = read_observation(path, int(identifier)) if Path(path).exists() else None
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
                else:
                    if payload is None:
                        self.respond(404, "application/json", b'{"error":"Observation not found"}')
                    else:
                        self.respond(200, "application/json", json.dumps(payload).encode())
            else:
                self.respond(404, "text/plain", b"Not found")

        def respond(self, status, kind, body):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(path, port=8080):
    with make_server(path, port) as server:
        print(f"Evidence dashboard: http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
