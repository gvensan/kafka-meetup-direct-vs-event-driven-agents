"""Mesh Console backend (thin, outside the message critical path) — spec §12.

Three jobs only:
  * /api/config  — hand the SPA its broker WebSocket URL + topics
  * /api/vitals  — proxy SEMP v2 monitor for queue / DMQ depths (CURRENT depth,
                   computed from the spooled-message collection, NOT cumulative
                   spooledMsgCount — see _semp_queue_depth)
  * /api/op      — run demo-driver ops (kill/restart/parser/sanctions/poison/replay)

The SPA does its own pub/sub straight to the broker over MQTT/WebSocket, so the
backend is never in the path the agents use. Closing it does not affect the
pipeline (spec G9). Everything is env-configurable.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import requests
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# --- config (env-driven) ---------------------------------------------------
BROKER_WS_URL = os.environ.get("DASHBOARD_BROKER_WS_URL", "ws://localhost:8000")
BROKER_WS_USER = os.environ.get("DASHBOARD_BROKER_WS_USER", "default")
BROKER_WS_PASS = os.environ.get("DASHBOARD_BROKER_WS_PASS", "default")

SEMP_URL = os.environ.get("SEMP_URL", "http://localhost:8080")
SEMP_USER = os.environ.get("SEMP_USER", "admin")
SEMP_PASS = os.environ.get("SEMP_PASS", "admin")
MSG_VPN = os.environ.get("SOLACE_BROKER_VPN", "default")

# Queues surfaced in the vitals panel: the A2A agent queues + ingress + sanctions
# subscriber + DMQ. A2A queue names derive from NAMESPACE (e.g. sam/q/a2a/Intake).
NAMESPACE = os.environ.get("NAMESPACE", "sam/").strip("/")
_DEFAULT_QUEUES = (
    f"{NAMESPACE}/q/a2a/Intake,{NAMESPACE}/q/a2a/FraudScoring,"
    f"{NAMESPACE}/q/a2a/Enrichment,{NAMESPACE}/q/a2a/Decision,"
    f"{NAMESPACE}/q/a2a/Sanctions,"
    "acme/q/ingress/fraud,acme/q/sanctions/scored,acme/q/dmq/fraud"
)
WATCH_QUEUES = [q for q in os.environ.get("DASHBOARD_WATCH_QUEUES", _DEFAULT_QUEUES).split(",") if q]

OP_SCRIPT = os.environ.get("DASHBOARD_OP_SCRIPT", str(PROJECT_ROOT / "scripts" / "demo-op.sh"))
RESET_BROKER_SCRIPT = os.environ.get("DASHBOARD_RESET_BROKER_SCRIPT", str(PROJECT_ROOT / "scripts" / "reset-broker.sh"))

app = FastAPI(title="Agentic Fraud Investigation — Mesh Console")


@app.get("/api/config")
def config() -> Dict[str, Any]:
    return {
        "ws_url": BROKER_WS_URL,
        "username": BROKER_WS_USER,
        "password": BROKER_WS_PASS,
        "agents_topic": "acme/agent/#",
        "ingress_topic": "acme/ops/fraud/#",
        # SAM A2A control-plane traffic (delegation requests/responses/discovery),
        # scoped by NAMESPACE — drives the animated A2A-flow graph. Solace is
        # protocol-agnostic on topics, so this MQTT subscription sees the SMF A2A
        # messages the agents publish.
        "a2a_topic": f"{NAMESPACE}/a2a/v1/#",
        "namespace": NAMESPACE,
        # Where the sibling DIRECT-CALL console lives (the mode button links there).
        "direct_console": os.environ.get("DIRECT_CONSOLE_URL", "http://localhost:8003"),
        # The parser the RUNNING Intake uses. demo-op edits .env on every switch,
        # so read the FILE live (this process's own env is frozen at startup).
        "parser": _live_parser(),
    }


def _live_parser() -> str:
    try:
        for line in (PROJECT_ROOT / ".env").read_text().splitlines():
            if line.startswith("PARSER_VERSION="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or "v2"
    except Exception:
        pass
    return os.environ.get("PARSER_VERSION", "v2")


_DEPTH_CAP = 255


def _semp_queue_depth(queue: str) -> Dict[str, Any]:
    """Return the CURRENT message count for a queue (accurately, spec §16).

    We count the ``msgs`` collection. We do NOT use ``spooledMsgCount`` (cumulative)
    nor the highestMsgId-lowestMsgId RANGE (overcounts — spool ids are assigned
    globally so other queues' traffic leaves gaps). The msgs collection is the
    truth: depth climbs when an agent is killed, drains to 0 on restart.
    """
    qenc = requests.utils.quote(queue, safe="")
    url = f"{SEMP_URL}/SEMP/v2/monitor/msgVpns/{MSG_VPN}/queues/{qenc}/msgs?count={_DEPTH_CAP}"
    r = requests.get(url, auth=(SEMP_USER, SEMP_PASS), timeout=4)
    if r.status_code in (400, 404):  # queue not present yet
        return {"name": queue, "depth": 0, "present": False, "consumers": _consumer_count(qenc)}
    r.raise_for_status()
    msgs = r.json().get("data", [])
    depth = len(msgs)
    return {
        "name": queue,
        "depth": depth,
        "capped": depth >= _DEPTH_CAP,
        "present": True,
        "consumers": _consumer_count(qenc),
    }


def _consumer_count(qenc: str):
    """Active consumer (tx) flows on a queue — the live running signal."""
    try:
        url = f"{SEMP_URL}/SEMP/v2/monitor/msgVpns/{MSG_VPN}/queues/{qenc}/txFlows?count=20"
        r = requests.get(url, auth=(SEMP_USER, SEMP_PASS), timeout=3)
        if r.status_code != 200:
            return None
        return len(r.json().get("data", []))
    except Exception:
        return None


@app.get("/api/vitals")
def vitals() -> JSONResponse:
    queues: List[Dict[str, Any]] = []
    try:
        for q in WATCH_QUEUES:
            try:
                queues.append(_semp_queue_depth(q))
            except Exception as exc:
                queues.append({"name": q, "depth": "?", "error": str(exc)[:60]})
        return JSONResponse({"queues": queues})
    except Exception as exc:
        return JSONResponse({"queues": [], "detail": f"SEMP unreachable: {exc}"})


class Op(BaseModel):
    action: str
    target: str = ""
    extra: str = ""


def _clear_table(db_path: str, table: str) -> str:
    if not os.path.exists(db_path):
        return "absent"
    try:
        c = sqlite3.connect(db_path, timeout=5)
        c.execute("PRAGMA busy_timeout=5000;")
        n = c.execute(f"DELETE FROM {table}").rowcount
        c.commit(); c.close()
        return f"cleared {n}"
    except Exception as exc:
        return f"error: {exc}"


def _reset_broker() -> str:
    """Purge the DMQs + reset the replay log (scripts/reset-broker.sh). Best-effort —
    leaves the live a2a/ingress queues and running agents untouched."""
    if not Path(RESET_BROKER_SCRIPT).exists():
        return "skipped (reset-broker.sh not found)"
    try:
        proc = subprocess.run(["bash", RESET_BROKER_SCRIPT], capture_output=True,
                              text=True, timeout=60, cwd=str(PROJECT_ROOT))
        return "ok (DMQs purged, replay log reset)" if proc.returncode == 0 \
            else f"error: {(proc.stderr or proc.stdout or '')[:150]}"
    except Exception as exc:
        return f"error: {str(exc)[:150]}"


def _reset_state() -> Dict[str, Any]:
    idem = os.environ.get("IDEMPOTENCY_DB_PATH", str(PROJECT_ROOT / "db" / "idempotency.db"))
    rec = os.environ.get("RECORD_STORE_DB_PATH", str(PROJECT_ROOT / "db" / "record_store.db"))
    sql = f"idempotency={_clear_table(idem, 'processed')}, record_store={_clear_table(rec, 'records')}"
    broker = _reset_broker()
    return {
        "status": "ok",
        "detail": f"state: {sql}  ·  broker: {broker}",
    }


@app.post("/api/op")
def op(req: Op) -> Dict[str, Any]:
    """Run a demo-driver op. ``reset`` clears server-side state in-process;
    everything else delegates to scripts/demo-op.sh."""
    if req.action == "reset":
        return _reset_state()
    if req.action == "cleardedup":
        # Clear ONLY the idempotency table (leave record_store + the replay log intact)
        # so a subsequent replay makes Decision RE-decide → the verdict can flip
        # v1 APPROVE → v2 DECLINE. This is the Beat-4 "verdict flips on replay" enabler.
        idem = os.environ.get("IDEMPOTENCY_DB_PATH", str(PROJECT_ROOT / "db" / "idempotency.db"))
        return {"status": "ok",
                "detail": f"dedup {_clear_table(idem, 'processed')} — the next replay will RE-decide (verdict can flip)."}
    if not Path(OP_SCRIPT).exists():
        return {"status": "no-op", "detail": f"op hook not found: {OP_SCRIPT}. Run it from a terminal."}
    try:
        argv = [OP_SCRIPT, req.action, req.target]
        if req.extra:
            argv.append(req.extra)
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60, cwd=str(PROJECT_ROOT))
        out = (proc.stdout or proc.stderr or "").strip()
        return {"status": "ok" if proc.returncode == 0 else "error", "detail": out[:400]}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)[:200]}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")
