# Agentic Fraud Investigation - Two Demos, One Story

> Live demo for the talk **"Your AI Agent Demo Works. Production Won't."**
>
> The same agentic fraud investigation is built TWICE - same five agents, same
> tools, same LLM, both fully A2A-standard-compliant. The only thing that
> changes is the wire between the agents. That one change decides whether the
> system survives production.

| | `direct-call/` | `event-driven/` |
|---|---|---|
| Wire | Blocking A2A JSON-RPC over point-to-point HTTP | Async A2A over a Solace broker (durable queues) |
| Orchestrator | Synchronous hub of waiting, single point of failure | A participant with a durable mailbox |
| Kill an agent | Chain snaps, in-flight work LOST | Work parks on its queue, resumes on restart |
| Poison input | Reaches the agents, burns tokens, no quarantine | Dead-lettered at ingress; no agent sees it |
| Add Sanctions | Edit the orchestrator + REDEPLOY the hub | New subscriber just joins, zero changes |
| Bad verdict shipped | No event log - replay impossible, verdict stands | Native broker replay through fixed logic flips it |
| Observability | Bolt-on telemetry hand-wired into every agent | Console is a pure late subscriber on `acme/agent/#` |

The flow in both: a flagged transaction reaches an **orchestrator agent**
(`OrchestratorAgent` in Direct Calls, `FraudInvestigator` on the mesh) that
drives Intake → Fraud-Scoring → Enrichment → Decision (hub-and-spoke); Sanctions
screens the party; one `correlationId` travels every hop. See `BEATS.md` for the
four production failure modes each demo acts out.

## Repo layout

```
stackflow-agents/
├── BEATS.md            <- the narrative: 4 beats, what each proves
├── DEMO_WALKTHROUGH.md <- stage script: SAY / DO / SEE / LAND per beat, timings, contingencies
├── docs/             <- original demo spec
├── event-driven/     <- SELF-CONTAINED: the Solace Agent Mesh demo
│   ├── README.md     <- full setup + architecture (start here for the mesh demo)
│   ├── DEMO_RUN.md   <- stage runbook
│   ├── configs/  src/  scripts/  dashboard/  tests/
└── direct-call/      <- SELF-CONTAINED: the point-to-point A2A-over-HTTP demo
    ├── src/agents/   <- same agents as ADK LlmAgents served via to_a2a()
    ├── src/tools/  src/shared/   <- copies of the identical business logic
    ├── scripts/  dashboard/
```

Each folder is deliberately self-contained (including its own copy of the shared
business logic and its own console) so either demo can be run or handed off alone.

## Run everything (consolidated root scripts)

One command starts, stops, or restarts BOTH demos (or just one) from the root:

```bash
scripts/start-all.sh              # both demos (broker-setup + mesh + direct)
scripts/stop-all.sh               # stop both
scripts/restart-all.sh            # stop -> start, both
scripts/start-all.sh direct       # target one demo: event | direct | both
SKIP_BROKER_SETUP=1 scripts/restart-all.sh   # skip broker re-provisioning
```

Prereqs: the local Solace broker container (event-driven only) and a
function-calling LLM key in each demo's `.env` (LiteLLM convention).

Each demo also remains fully self-contained - the same `run-all.sh` /
`stop-all.sh` / `restart-all.sh` / `demo-op.sh` scripts live inside
`event-driven/scripts/` and `direct-call/scripts/` and can be run alone.

## Driving the beats (what each console can demo)

| Beat | Direct-Call Console (:8003) | Mesh Console (:8002) |
|---|---|---|
| 1 Inject | Inject / 🎲 Random / ⚠ Sanctioned / burst / poison - the backend is the Producer, ONE blocking call each | Same buttons - inject publishes to `acme/ops/fraud/flagged` over MQTT |
| 2 Kill | Kill/Restart Fraud-Scoring → `PIPELINE BROKEN`, verdict LOST; plus **Kill the HUB ☠** (the producer's own call fails) | Kill/Restart Fraud-Scoring → work parks on its durable queue, drains on restart |
| 3 Add agent | **Wire Sanctions in** = start its server AND redeploy the Orchestrator (watch it bounce) | **Sanctions up** = a subscriber just joins, zero changes elsewhere |
| 4 Replay | **Trigger replay?** deliberately answers *REPLAY IS IMPOSSIBLE* (no event log). The only way out: **Producer re-send ↩** (same txnId) → Decision SKIPS (idempotency) → Clear dedup → re-send again → finally corrects. Costly and producer-dependent by design | Parser v1 → inject (wrong APPROVE) → v2 → Clear dedup → **Trigger replay** → verdict flips to DECLINE via native Solace Message Replay |

All beats above are verified live in both modes (Beat 4's mesh flip:
APPROVE·30·v1·DOMESTIC → DECLINE·75·v2·APAC on the same correlationId).

## The two consoles

Both consoles present the same beats side by side - hero pipeline tiles, a Demo
Driver, an Observer feed (with a 🗑 clear button), and an animated flow pane -
and both carry a **mode switch in the header** (`⛓ Direct Calls` |
`⚡ Event-Driven`) that jumps to the other console. But they deliberately look
and behave differently, because the substrates do:

* **Direct-Call Console (8003)**: tiles show each agent's hardcoded HTTP port
  joined by rigid `─⛓─` links; the flow pane is a live **sequence diagram**
  (call ▸ / return ◂ rows with timings, a gold bar showing the producer's call
  held open, red ✖ rows for failed hops). The console is *load-bearing*: the
  agents were hand-instrumented to POST every hop to it - close it and the
  pipeline still runs, but every event becomes invisible and is gone for good.
* **Mesh Console (8002)**: a topology graph animated by real broker traffic.
  The console is a *pure observer* - a late MQTT/WS subscriber on
  `acme/agent/#`. Close it, reopen it mid-run, nothing is affected.

Suggested stage flow: run Beat N on the direct-call console (watch it break),
flip to the event-driven console, run the same beat (watch it survive).

## Python runtime

Both demos run on the SAM venv at `~/samprojects/sam-go/.venv` (SAM 1.28.x,
google-adk with the A2A extra, fastapi/uvicorn, paho-mqtt, pytest). The
interpreter paths are set in each demo's `.env` (`SAM_CLI` / `DASHBOARD_PYTHON` /
`INJECT_PYTHON` for event-driven, `DIRECT_PYTHON` for direct-call).
