"""Minimal A2A-protocol HTTP client for the direct-call demo.

Speaks the standard A2A wire protocol, nothing more:

* ``GET  {base}/.well-known/agent-card.json``  - discover the AgentCard
* ``POST {card.url}``  - JSON-RPC 2.0 ``message/send`` with a text Message

This is a deliberate, visible contrast with the event mesh: the caller must
know each agent's URL up front (point-to-point coupling), the call BLOCKS the
caller until the callee finishes (hub of waiting), and if the callee's process
is down the call fails immediately with a connection error - there is no queue
to park the work on.

``AgentUnreachable`` / ``AgentCallError`` are raised so the orchestrator layer
can trap them, report the broken hop, and stop the chain (Beat 1/2: one dead
agent breaks the flow and the in-flight work is lost).
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

log = logging.getLogger("fraud.a2a_http")

_CARD_PATH = "/.well-known/agent-card.json"
_card_cache: Dict[str, Dict[str, Any]] = {}


class AgentUnreachable(Exception):
    """The agent's HTTP endpoint could not be reached (process down)."""


class AgentCallError(Exception):
    """The agent was reachable but the A2A call failed."""


def _http_json(url: str, body: Optional[Dict[str, Any]] = None, timeout: float = 300.0,
               caller: str = "") -> Dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"}
    if caller:
        headers["X-A2A-Caller"] = caller
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise AgentCallError(f"HTTP {exc.code} from {url}: {exc.read()[:200]!r}") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise AgentUnreachable(f"cannot reach {url}: {exc}") from exc


def fetch_agent_card(base_url: str, timeout: float = 5.0) -> Dict[str, Any]:
    """Fetch (and cache) the standard A2A AgentCard for an agent server."""
    base = base_url.rstrip("/")
    if base not in _card_cache:
        _card_cache[base] = _http_json(base + _CARD_PATH, timeout=timeout)
    return _card_cache[base]


def _collect_text(node: Any, out: List[str]) -> None:
    """Recursively harvest every text part from a Task / Message result."""
    if isinstance(node, dict):
        if node.get("kind") == "text" and isinstance(node.get("text"), str):
            out.append(node["text"])
        for key in ("artifacts", "parts", "status", "message", "history", "result"):
            if key in node:
                _collect_text(node[key], out)
    elif isinstance(node, list):
        for item in node:
            _collect_text(item, out)


def send_text(base_url: str, text: str, context_id: Optional[str] = None,
              timeout: float = 300.0, caller: str = "") -> Dict[str, Any]:
    """Send one text message to an A2A agent and block until it answers.

    Returns ``{"text": <agent reply>, "task_state": ..., "raw": <result>}``.
    Raises AgentUnreachable / AgentCallError on failure.
    """
    card = fetch_agent_card(base_url)
    rpc_url = (card.get("url") or base_url).rstrip("/")
    payload = {
        "jsonrpc": "2.0",
        "id": uuid.uuid4().hex,
        "method": "message/send",
        "params": {
            "message": {
                "kind": "message",
                "role": "user",
                "messageId": uuid.uuid4().hex,
                "contextId": context_id,
                "parts": [{"kind": "text", "text": text}],
            },
            "configuration": {"blocking": True, "acceptedOutputModes": ["text"]},
        },
    }
    reply = _http_json(rpc_url, payload, timeout=timeout, caller=caller)
    if "error" in reply:
        raise AgentCallError(f"A2A error from {rpc_url}: {reply['error']}")
    result = reply.get("result", {})
    state = ""
    if isinstance(result, dict):
        state = (result.get("status") or {}).get("state", "") or result.get("kind", "")
    if state == "failed":
        raise AgentCallError(f"A2A task FAILED at {rpc_url}: "
                             f"{json.dumps((result.get('status') or {}).get('message', {}))[:300]}")
    texts: List[str] = []
    _collect_text(result, texts)
    return {"text": "\n".join(t for t in texts if t).strip(), "task_state": state, "raw": result}
