# Direct-Call Demo - Point-to-Point A2A over HTTP

The same agentic fraud investigation as `../event-driven/`, wired the way most
teams build it first: agents calling each other DIRECTLY over HTTP. Every call
complies with the A2A standard (AgentCards at `/.well-known/agent-card.json`,
JSON-RPC `message/send`), the agents are the same google-adk `LlmAgent`s with
the same tools and the same LLM. What is missing is the broker - and the demo
exists to show everything that goes missing with it (see `../BEATS.md`).

## Architecture

```
 Producer (console backend, ONE blocking A2A HTTP call per transaction)
    │ POST message/send  :9101
    ▼
 OrchestratorAgent - the synchronous hub of waiting
    │ sequential BLOCKING A2A HTTP calls, URLs known up front
    ├──▸ Intake        :9102  (normalize · v1/v2 parser)
    ├──▸ FraudScoring  :9103  (score)
    ├──▸ [Sanctions    :9106] only if SANCTIONS_WIRED=true (a redeploy!)
    ├──▸ Enrichment    :9104  (customer history)
    └──▸ Decision      :9105  (verdict, idempotent)

 Console backend :8003  <- agents POST bolt-on telemetry here (hops + business
                           events); the SPA gets them over a WebSocket. There is
                           no broker, so this is the ONLY window into the system.
```

Each agent is served by `to_a2a()` in its own OS process (`src/agents/serve.py`)
so it can be killed individually. The orchestrator's peer tools
(`src/agents/definitions.py`) trap connection failures and stop the chain with
`PIPELINE BROKEN at <Agent>` - the Beat 2 money-moment.

`src/tools/` and `src/shared/` are copies of the event-driven demo's business
logic. The ONE swapped file is `src/shared/publisher.py`: same interface, but
business events go out as HTTP telemetry instead of broker topics.

## Run

```bash
cp env.example .env        # fill in LLM_SERVICE_* (LiteLLM convention)
scripts/run-all.sh         # console backend + 4 specialists + orchestrator
# open http://localhost:8003
```

Driver ops (also behind the console's buttons):

```bash
scripts/demo-op.sh kill FraudScoring     # next call to it snaps the chain
scripts/demo-op.sh restart FraudScoring  # back up - but nothing resumes
scripts/demo-op.sh sanctions up          # starts Sanctions AND redeploys the hub
scripts/demo-op.sh parser v1             # ship the parser bug (v2 = fix)
scripts/demo-op.sh status
scripts/stop-all.sh
```

Sanctions is intentionally NOT started by `run-all.sh`: wiring it in live is
Beat 3, and here it costs an orchestrator redeploy.
