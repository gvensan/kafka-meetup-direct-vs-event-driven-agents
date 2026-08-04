"""Direct-Call Console backend.

Unlike the event-driven Mesh Console (a pure late subscriber on the broker,
never in the message path), this backend is LOAD-BEARING for observability:
the agents' bolt-on telemetry POSTs land here and are relayed to the browser
over a WebSocket. Close it and the pipeline still runs, but every hop becomes
invisible and the events are lost forever - there is no broker retaining them.
That asymmetry is part of the demo.

Jobs:
  * /api/config     - hand the SPA its wiring (agents, ports, mode links)
  * /api/telemetry  - ingest hop / business / agent-status events from agents
  * /ws             - relay telemetry to the browser (with recent backlog)
  * /api/inject     - act as the Producer: one BLOCKING A2A HTTP call to the
                      orchestrator per transaction (the hub of waiting)
  * /api/status     - probe each agent's card endpoint: who is up
  * /api/op         - demo-driver ops (kill/restart/parser/sanctions/reset)
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sqlite3
import subprocess
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional

import urllib.request
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
PROJECT_ROOT = Path(__file__).resolve().parents[2]

HOST = os.environ.get("DIRECT_HOST", "127.0.0.1")
AGENT_PORTS: Dict[str, int] = {
    "OrchestratorAgent": int(os.environ.get("DIRECT_ORCH_PORT", "9101")),
    "Intake": int(os.environ.get("DIRECT_INTAKE_PORT", "9102")),
    "FraudScoring": int(os.environ.get("DIRECT_FRAUD_PORT", "9103")),
    "Enrichment": int(os.environ.get("DIRECT_ENRICH_PORT", "9104")),
    "Decision": int(os.environ.get("DIRECT_DECISION_PORT", "9105")),
    "Sanctions": int(os.environ.get("DIRECT_SANCTIONS_PORT", "9106")),
}
ORCH_URL = f"http://{HOST}:{AGENT_PORTS['OrchestratorAgent']}"
A2A_TIMEOUT = float(os.environ.get("DIRECT_A2A_TIMEOUT", "300"))
EVENT_DRIVEN_URL = os.environ.get("EVENT_DRIVEN_CONSOLE_URL", "http://localhost:8002")
OP_SCRIPT = os.environ.get("DASHBOARD_OP_SCRIPT", str(PROJECT_ROOT / "scripts" / "demo-op.sh"))

app = FastAPI(title="Agentic Fraud Investigation - Direct-Call Console")

# --- telemetry fan-out --------------------------------------------------------
_backlog: deque = deque(maxlen=400)
_clients: List[WebSocket] = []
_loop: Optional[asyncio.AbstractEventLoop] = None


@app.on_event("startup")
async def _grab_loop() -> None:
    global _loop
    _loop = asyncio.get_running_loop()


async def _broadcast(evt: Dict[str, Any]) -> None:
    dead = []
    for ws in list(_clients):
        try:
            await ws.send_text(json.dumps(evt))
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in _clients:
            _clients.remove(ws)


def _emit(evt: Dict[str, Any]) -> None:
    """Queue an event for every connected console (thread-safe)."""
    evt.setdefault("ts", time.time())
    _backlog.append(evt)
    if _loop is not None:
        asyncio.run_coroutine_threadsafe(_broadcast(evt), _loop)


@app.post("/api/telemetry")
async def telemetry(evt: Dict[str, Any]) -> Dict[str, str]:
    _backlog.append(evt)
    await _broadcast(evt)
    return {"status": "ok"}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket) -> None:
    await ws.accept()
    _clients.append(ws)
    try:
        for evt in list(_backlog)[-60:]:
            await ws.send_text(json.dumps(evt))
        while True:
            await ws.receive_text()  # keepalive pings from the SPA
    except WebSocketDisconnect:
        pass
    finally:
        if ws in _clients:
            _clients.remove(ws)


# --- config / status ----------------------------------------------------------
def _live_parser() -> str:
    """The parser version the RUNNING Intake actually uses: demo-op persists it
    to run/parser.state on every switch; .env is only the cold-start default."""
    try:
        return (PROJECT_ROOT / "run" / "parser.state").read_text().strip() or "v2"
    except Exception:
        return os.environ.get("PARSER_VERSION", "v2")


def _live_sanctions() -> str:
    try:
        return (PROJECT_ROOT / "run" / "sanctions.state").read_text().strip() or "false"
    except Exception:
        return os.environ.get("SANCTIONS_WIRED", "false")


@app.get("/api/config")
def config() -> Dict[str, Any]:
    return {
        "mode": "direct",
        "agents": AGENT_PORTS,
        "orchestrator_url": ORCH_URL,
        "event_driven_console": EVENT_DRIVEN_URL,
        "sanctions_wired": _live_sanctions(),
        "parser": _live_parser(),
    }


def _probe(name: str, port: int) -> Dict[str, Any]:
    # Generous deadline: a hub mid-chain (LLM + tool threads) can be slow to
    # answer its card endpoint. Busy must not read as dead - a killed process
    # refuses the connection instantly, so a long timeout costs nothing there.
    try:
        req = urllib.request.Request(f"http://{HOST}:{port}/.well-known/agent-card.json")
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            resp.read(64)
        return {"name": name, "up": True, "port": port}
    except Exception:
        return {"name": name, "up": False, "port": port}


@app.get("/api/status")
def status() -> Dict[str, Any]:
    return {"agents": [_probe(n, p) for n, p in AGENT_PORTS.items()]}


# --- inject (the Producer is a synchronous caller here) -------------------------
def _scenario_event(scenario: str) -> Dict[str, Any]:
    import sys
    sys.path.insert(0, str(PROJECT_ROOT))
    from src.shared.fixtures import get_scenario, SCENARIOS
    if scenario == "poison":
        return {"garbage": "not-a-transaction", "amount": "NaN"}
    if scenario == "sanctioned":
        # The watchlist-hit fixture: fraud score alone (23) would APPROVE, so the
        # verdict hinges purely on whether Sanctions is wired into the orchestrator.
        return dict(get_scenario("watchlist-hit"))
    if scenario == "random":
        name = random.choice(list(SCENARIOS))
        ev = dict(get_scenario(name))
        ev["amount"] = round(random.uniform(20, 9000), 2)
        return ev
    return dict(get_scenario(scenario))


class Inject(BaseModel):
    scenario: str = "apac-high"


# The last real transaction the producer sent - the ONLY thing that makes any
# recovery possible in this wiring. If the producer no longer had it, the
# Beat-4 story would end at "the wrong verdict stands, full stop".
LAST_EVENT: Optional[Dict[str, Any]] = None


def _run_inject(scenario: str, txn_id: str, ev: Dict[str, Any]) -> None:
    """One producer call. BLOCKING by design: this thread waits for the whole
    chain (or its failure). Runs off the event loop so the console stays live."""
    import sys
    sys.path.insert(0, str(PROJECT_ROOT))
    from src.a2a_http import send_text, AgentUnreachable, AgentCallError

    payload = json.dumps(ev)
    note = ("producer RE-SENDS the ORIGINAL transaction (same txnId, same correlationId) - "
            "the only recovery path this wiring has") if scenario == "resend" \
        else f"inject {scenario} ({txn_id}) - producer now BLOCKED waiting"
    _emit({"kind": "hop", "phase": "request", "from": "Producer", "to": "OrchestratorAgent",
           "correlationId": "", "detail": note})
    t0 = time.time()
    try:
        res = send_text(ORCH_URL, payload, caller="Producer", timeout=A2A_TIMEOUT)
        ms = (time.time() - t0) * 1000.0
        first = (res["text"] or "").splitlines()[0] if res["text"] else res["task_state"]
        _emit({"kind": "hop", "phase": "response", "from": "OrchestratorAgent", "to": "Producer",
               "detail": first[:200], "ms": ms})
        _emit({"kind": "verdict", "txnId": txn_id, "scenario": scenario,
               "text": first[:300], "ms": ms,
               "broken": "PIPELINE BROKEN" in (res["text"] or "")})
    except (AgentUnreachable, AgentCallError, Exception) as exc:  # noqa: BLE001
        ms = (time.time() - t0) * 1000.0
        _emit({"kind": "hop", "phase": "error", "from": "Producer", "to": "OrchestratorAgent",
               "error": str(exc)[:220], "ms": ms})
        _emit({"kind": "verdict", "txnId": txn_id, "scenario": scenario, "broken": True,
               "text": f"LOST: producer call failed ({str(exc)[:160]})", "ms": ms})


@app.post("/api/inject")
def inject(req: Inject) -> Dict[str, Any]:
    global LAST_EVENT
    if req.scenario == "resend":
        if not LAST_EVENT:
            return {"status": "error",
                    "detail": "nothing to re-send - the producer has no prior transaction in hand. Inject one first."}
        ev = dict(LAST_EVENT)
        txn_id = str(ev.get("txnId", "TXN-?"))
        detail = (f"producer re-sending {txn_id} with its ORIGINAL txnId/correlationId - "
                  "expect Decision to SKIP (idempotency) unless dedup was cleared")
    else:
        ev = _scenario_event(req.scenario)
        txn_id = f"TXN-{uuid.uuid4().hex[:6].upper()}"
        if isinstance(ev, dict) and "txnId" in ev:
            ev["txnId"] = txn_id
            LAST_EVENT = dict(ev)  # poison is never remembered (no txnId)
        detail = f"producer call started for {req.scenario} - it BLOCKS until the chain finishes or breaks"
    threading.Thread(target=_run_inject, args=(req.scenario, txn_id, ev), daemon=True).start()
    return {"status": "ok", "txnId": txn_id, "detail": detail}


# --- ops ------------------------------------------------------------------------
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


@app.post("/api/op")
def op(req: Op) -> Dict[str, Any]:
    if req.action == "reset":
        global LAST_EVENT
        idem = os.environ.get("IDEMPOTENCY_DB_PATH", str(PROJECT_ROOT / "db" / "idempotency.db"))
        rec = os.environ.get("RECORD_STORE_DB_PATH", str(PROJECT_ROOT / "db" / "record_store.db"))
        _backlog.clear()
        LAST_EVENT = None  # the producer forgets its last txn - re-send needs a fresh inject
        return {"status": "ok",
                "detail": f"state: idempotency={_clear_table(idem, 'processed')}, "
                          f"record_store={_clear_table(rec, 'records')}, telemetry backlog "
                          "cleared, producer's remembered txn dropped. NOTE: there is no "
                          "broker state to reset - and no event log either."}
    if req.action == "cleardedup":
        idem = os.environ.get("IDEMPOTENCY_DB_PATH", str(PROJECT_ROOT / "db" / "idempotency.db"))
        return {"status": "ok", "detail": f"dedup {_clear_table(idem, 'processed')}"}
    if req.action == "replay":
        return {"status": "error",
                "detail": "REPLAY IS IMPOSSIBLE here: direct HTTP calls leave no event log. "
                          "The wrong verdict stands unless the producer re-sends the original "
                          "transaction itself (if it even still has it). On the event mesh, the "
                          "broker's replay log rewinds the ORIGINAL events through fixed logic."}
    if not Path(OP_SCRIPT).exists():
        return {"status": "no-op", "detail": f"op hook not found: {OP_SCRIPT}"}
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
