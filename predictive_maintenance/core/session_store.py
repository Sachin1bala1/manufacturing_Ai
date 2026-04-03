"""
core/session_store.py — Persistent SQLite-backed session metadata store.

Replaces the pure in-memory session metadata approach so that session
marks, column info, and storage type survive server restarts.

The uploaded CSV files themselves are written to runtime_uploads/ on disk,
so they already persist across restarts. This module makes the *metadata*
(marked rows, storage type, highsize flag) persistent using SQLite.

Usage:
    from predictive_maintenance.core.session_store import session_store

    session_store.write_meta(session_id, {"marked_rows": [1, 3], "highsize": False})
    meta = session_store.read_meta(session_id)
    session_store.delete(session_id)
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_DB_DIR = Path(__file__).resolve().parents[1] / "runtime_uploads"
_DB_PATH = _DB_DIR / "sessions.db"

_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    _DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _bootstrap() -> None:
    """Create the sessions table if it doesn't exist."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                meta_json  TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        conn.commit()


# Bootstrap on module import
_bootstrap()


class SessionStore:
    """Thread-safe, SQLite-backed session metadata store."""

    def write_meta(self, session_id: str, meta: Dict[str, Any]) -> None:
        payload = json.dumps(meta, default=str)
        with _lock, _connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, meta_json, updated_at)
                VALUES (?, ?, datetime('now'))
                ON CONFLICT(session_id) DO UPDATE
                    SET meta_json  = excluded.meta_json,
                        updated_at = excluded.updated_at
                """,
                (session_id, payload),
            )
            conn.commit()
        logger.debug("session_store.write_meta: session=%s", session_id)

    def read_meta(self, session_id: str) -> Dict[str, Any]:
        with _lock, _connect() as conn:
            row = conn.execute(
                "SELECT meta_json FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return {}
        try:
            return json.loads(row["meta_json"])
        except (json.JSONDecodeError, KeyError):
            return {}

    def merge_meta(self, session_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Read existing meta, merge updates, write back, return merged."""
        existing = self.read_meta(session_id)
        existing.update(updates)
        self.write_meta(session_id, existing)
        return existing

    def delete(self, session_id: str) -> None:
        with _lock, _connect() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE session_id = ?", (session_id,)
            )
            conn.commit()

    def list_sessions(self) -> list[str]:
        with _lock, _connect() as conn:
            rows = conn.execute(
                "SELECT session_id FROM sessions ORDER BY updated_at DESC"
            ).fetchall()
        return [r["session_id"] for r in rows]


# Module-level singleton — import this from route files
session_store = SessionStore()
