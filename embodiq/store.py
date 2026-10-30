"""Append source evidence; never replace it with a diagnosis."""

import json
import math
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from asyncua.ua.ua_binary import struct_to_binary


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def timestamp(value):
    return value.isoformat() if value is not None else None


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS observations (
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, endpoint TEXT NOT NULL,
                namespace_uri TEXT NOT NULL, node_id TEXT NOT NULL, signal TEXT NOT NULL,
                value_json TEXT NOT NULL, value_type TEXT NOT NULL, status_code INTEGER,
                source_timestamp TEXT, server_timestamp TEXT, received_at TEXT NOT NULL,
                raw_datavalue BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS collection_diagnostics (
                id INTEGER PRIMARY KEY, source TEXT NOT NULL, endpoint TEXT NOT NULL,
                kind TEXT NOT NULL, recorded_at TEXT NOT NULL, detail TEXT NOT NULL
            );
        """)

    def close(self):
        self.db.close()

    def observe(self, source, endpoint, namespace, node_id, signal, value, received_at=None):
        variant = value.Value
        displayed = variant.Value if variant else None
        if isinstance(displayed, float) and not math.isfinite(displayed):
            displayed = "NaN" if math.isnan(displayed) else ("+Infinity" if displayed > 0 else "-Infinity")
        with self.db:
            self.db.execute("""INSERT INTO observations
                (source, endpoint, namespace_uri, node_id, signal, value_json, value_type,
                 status_code, source_timestamp, server_timestamp, received_at, raw_datavalue)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                source, endpoint, namespace, node_id, signal,
                json.dumps(displayed, allow_nan=False),
                variant.VariantType.name if variant else "Null",
                value.StatusCode.value if value.StatusCode is not None else None,
                timestamp(value.SourceTimestamp), timestamp(value.ServerTimestamp),
                received_at or utc_now(), struct_to_binary(value)))

    def diagnostic(self, source, endpoint, kind, detail):
        with self.db:
            self.db.execute("""INSERT INTO collection_diagnostics
                (source, endpoint, kind, recorded_at, detail) VALUES (?, ?, ?, ?, ?)""",
                (source, endpoint, kind, utc_now(), detail))


def read_rows(path, table, limit=20, latest=False):
    if table not in ("observations", "collection_diagnostics"):
        raise ValueError("Unknown evidence table")
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        columns = "*" if table == "collection_diagnostics" else (
            "id, source, endpoint, namespace_uri, node_id, signal, value_json, value_type, "
            "status_code, source_timestamp, server_timestamp, received_at")
        where = ""
        if latest and table == "observations":
            where = ("WHERE id IN (SELECT MAX(id) FROM observations "
                     "GROUP BY source, endpoint, namespace_uri, signal)")
        return [dict(row) for row in db.execute(
            f"SELECT {columns} FROM {table} {where} ORDER BY id DESC LIMIT ?", (limit,))]
