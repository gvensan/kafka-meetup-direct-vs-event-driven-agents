"""Bolt-on observability for the DIRECT-CALL demo.

This module is the honest cost of point-to-point A2A: there is NO broker, so
nothing can "just subscribe" to watch the pipeline. Every agent and every hop
must be instrumented by hand, and the telemetry itself is one more HTTP call
that can fail. (Contrast: the event-driven console is a pure late subscriber
on acme/agent/# and needs none of this.)

Everything here is fire-and-forget with a short timeout and never raises: the
console being down must not break the pipeline.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from typing import Any, Dict, Optional

log = logging.getLogger("fraud.telemetry")

TELEMETRY_URL = os.environ.get("TELEMETRY_URL", "http://127.0.0.1:8003")


def _post(path: str, body: Dict[str, Any]) -> None:
    def _send() -> None:
        try:
            req = urllib.request.Request(
                f"{TELEMETRY_URL}{path}",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=2).read()
        except Exception as exc:  # observability must never break the pipeline
            log.debug("telemetry drop (%s): %s", path, exc)

    threading.Thread(target=_send, daemon=True).start()


def hop(
    phase: str,
    frm: str,
    to: str,
    correlation_id: str = "",
    detail: str = "",
    ms: Optional[float] = None,
    error: str = "",
) -> None:
    """Report one leg of a direct HTTP call: request | response | error."""
    _post(
        "/api/telemetry",
        {
            "kind": "hop",
            "phase": phase,
            "from": frm,
            "to": to,
            "correlationId": correlation_id,
            "detail": detail,
            "ms": ms,
            "error": error,
            "ts": time.time(),
        },
    )


def business(topic: str, envelope: Dict[str, Any]) -> None:
    """Report a business outcome event (same envelope the mesh demo publishes,
    but pushed over HTTP because there is no broker to publish to)."""
    _post(
        "/api/telemetry",
        {"kind": "business", "topic": topic, "envelope": envelope, "ts": time.time()},
    )


def agent_status(agent: str, status: str, port: int = 0) -> None:
    """Report an agent server lifecycle change (up / down)."""
    _post(
        "/api/telemetry",
        {"kind": "agent", "agent": agent, "status": status, "port": port, "ts": time.time()},
    )
