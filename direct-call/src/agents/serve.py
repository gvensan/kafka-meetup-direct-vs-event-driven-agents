"""Serve one ADK agent as a standard A2A HTTP endpoint.

    python -m src.agents.serve <AgentName>

Uses google.adk's ``to_a2a`` to wrap the agent in an A2A Starlette app: the
AgentCard is published at ``/.well-known/agent-card.json`` and JSON-RPC
``message/send`` is handled at the card's URL. Each agent is its own OS process
on its own port, so it can be killed individually (Beat 2).

A thin middleware reports request-in / response-out to the dashboard backend.
This is receiver-side, bolt-on instrumentation - the price of observability
without a broker.
"""

from __future__ import annotations

import argparse
import logging
import os
import time

import uvicorn
from starlette.middleware.base import BaseHTTPMiddleware

from .. import telemetry
from .definitions import AGENT_PORTS, HOST, build_agent

log = logging.getLogger("fraud.serve")


class HopTelemetry(BaseHTTPMiddleware):
    """Report every inbound A2A RPC and its outcome to the console backend."""

    def __init__(self, app, agent_name: str):
        super().__init__(app)
        self.agent_name = agent_name

    async def dispatch(self, request, call_next):
        if request.method != "POST":  # agent-card fetches etc. are noise
            return await call_next(request)
        caller = request.headers.get("x-a2a-caller", "caller")
        telemetry.hop("in", caller, self.agent_name, detail="A2A message/send received")
        t0 = time.time()
        try:
            response = await call_next(request)
        except Exception as exc:
            telemetry.hop("error", self.agent_name, caller,
                          error=f"handler crashed: {str(exc)[:160]}",
                          ms=(time.time() - t0) * 1000.0)
            raise
        telemetry.hop("out", self.agent_name, caller,
                      detail=f"HTTP {response.status_code}",
                      ms=(time.time() - t0) * 1000.0)
        return response


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve one direct-call demo agent over A2A HTTP")
    parser.add_argument("agent", choices=sorted(AGENT_PORTS))
    args = parser.parse_args()

    name = args.agent
    port = AGENT_PORTS[name]

    from google.adk.a2a.utils.agent_to_a2a import to_a2a

    app = to_a2a(build_agent(name), host=HOST, port=port)
    app.add_middleware(HopTelemetry, agent_name=name)
    app.add_event_handler("startup", lambda: telemetry.agent_status(name, "up", port))
    app.add_event_handler("shutdown", lambda: telemetry.agent_status(name, "down", port))

    extra = ""
    if name == "OrchestratorAgent":
        wired = os.environ.get("SANCTIONS_WIRED", "false")
        extra = f"  (SANCTIONS_WIRED={wired})"
    print(f"[direct-call] {name} listening on http://{HOST}:{port}{extra}", flush=True)
    uvicorn.run(app, host=HOST, port=port, log_level="warning")


if __name__ == "__main__":
    main()
