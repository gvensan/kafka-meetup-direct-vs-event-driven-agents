"""SQLite-backed idempotency store that survives restart (spec §8.4, G7).

The Decision agent claims a (correlationId, stage) key BEFORE emitting a verdict.
On message replay (Beat 4) the same correlationIds re-flow through the pipeline;
the claim fails the second time so Decision publishes ``decision/skipped`` instead
of a duplicate ``decided`` — no double decision.

The store is process-safe (a module-level connection guarded by a lock) and
file-backed so a restarted agent host still remembers what it already decided.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import Optional

_DEFAULT_PATH = os.path.join(os.getcwd(), "db", "idempotency.db")

_lock = threading.Lock()
_conn: Optional[sqlite3.Connection] = None


def _connect() -> sqlite3.Connection:
    global _conn
    if _conn is not None:
        return _conn
    path = os.environ.get("IDEMPOTENCY_DB_PATH", _DEFAULT_PATH)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS processed (
            correlation_id TEXT NOT NULL,
            stage          TEXT NOT NULL,
            first_seen_ts  REAL NOT NULL,
            detail         TEXT,
            PRIMARY KEY (correlation_id, stage)
        )
        """
    )
    conn.commit()
    _conn = conn
    return conn


def claim(correlation_id: str, stage: str, detail: str = "") -> bool:
    """Atomically claim (correlation_id, stage).

    Returns ``True`` if this is the first time we've seen the pair (caller should
    proceed and emit the decision) and ``False`` if it was already claimed (caller
    must emit ``skipped`` — this is the replay / redelivery case).
    """
    if not correlation_id:
        # No correlation id => cannot dedupe; fail open so work still happens.
        return True
    with _lock:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO processed (correlation_id, stage, first_seen_ts, detail) "
                "VALUES (?, ?, ?, ?)",
                (correlation_id, stage, time.time(), detail),
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            # The failed INSERT already opened a write transaction on this
            # long-lived connection. Without a rollback it stays open forever,
            # holding the SQLite write lock - which makes every later
            # "Clear dedup" fail with "database is locked" (the Beat-4 flip
            # then silently keeps skipping). Roll it back before returning.
            conn.rollback()
            return False


def already_seen(correlation_id: str, stage: str) -> bool:
    """Read-only check: has (correlation_id, stage) been claimed already?"""
    if not correlation_id:
        return False
    with _lock:
        conn = _connect()
        row = conn.execute(
            "SELECT 1 FROM processed WHERE correlation_id = ? AND stage = ? LIMIT 1",
            (correlation_id, stage),
        ).fetchone()
        return row is not None


def reset() -> None:
    """Clear the store (test / demo-reset helper). Drops all claimed keys."""
    with _lock:
        conn = _connect()
        conn.execute("DELETE FROM processed")
        conn.commit()
