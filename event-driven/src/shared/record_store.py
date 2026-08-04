"""Shared canonical-record store keyed by correlationId (spec §7).

The agents run as separate processes and hand work off via LLM-mediated A2A
delegation. LLMs reliably copy a short id string but frequently *reshape*
structured JSON (renaming/dropping fields) when asked to pass it along. So we do
NOT send the canonical record through the LLM: Intake writes it here keyed by
correlationId, and Fraud-scoring / Enrichment / Decision / Sanctions read (and
enrich) it by correlationId. The LLM only ever carries the correlationId.

SQLite file-backed so it is shared across the separate agent processes and
survives restart (consistent with the idempotency store).
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from typing import Any, Dict, Optional

_DEFAULT_PATH = os.path.join(os.getcwd(), "db", "record_store.db")

_lock = threading.Lock()
_conn: Optional[sqlite3.Connection] = None


def _connect() -> sqlite3.Connection:
    global _conn
    if _conn is not None:
        return _conn
    path = os.environ.get("RECORD_STORE_DB_PATH", _DEFAULT_PATH)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS records (
            correlation_id TEXT PRIMARY KEY,
            record_json    TEXT NOT NULL,
            updated_ts     REAL NOT NULL
        )
        """
    )
    conn.commit()
    _conn = conn
    return conn


def put(correlation_id: str, record: Dict[str, Any]) -> None:
    """Store/replace the canonical record for a correlationId."""
    if not correlation_id:
        return
    with _lock:
        conn = _connect()
        conn.execute(
            "INSERT OR REPLACE INTO records (correlation_id, record_json, updated_ts) VALUES (?, ?, ?)",
            (correlation_id, json.dumps(record), time.time()),
        )
        conn.commit()


def get(correlation_id: str) -> Optional[Dict[str, Any]]:
    """Load the canonical record for a correlationId, or None if absent."""
    if not correlation_id:
        return None
    with _lock:
        conn = _connect()
        row = conn.execute(
            "SELECT record_json FROM records WHERE correlation_id = ?",
            (correlation_id,),
        ).fetchone()
    return json.loads(row[0]) if row else None


def reset() -> None:
    """Clear the store (test / demo-reset helper)."""
    with _lock:
        conn = _connect()
        conn.execute("DELETE FROM records")
        conn.commit()
