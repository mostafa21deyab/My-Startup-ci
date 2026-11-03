"""A read-only local view of stored evidence, independent of collection."""

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import read_rows, utc_now


def evidence(path):
    available = Path(path).exists()
    return {
        "available": available,
        "generated_at": utc_now(),
        "latest": read_rows(path, "observations", 1000, latest=True) if available else [],
        "recent": read_rows(path, "observations") if available else [],
        "diagnostics": read_rows(path, "collection_diagnostics") if available else [],
    }


def make_server(path, port=8080):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                self.respond(200, "text/html; charset=utf-8",
                             Path(__file__).with_name("dashboard.html").read_bytes())
            elif self.path == "/api/evidence":
                try:
                    payload = evidence(path)
                except sqlite3.Error:
                    self.respond(503, "application/json", b'{"error":"Evidence database unavailable"}')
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
