# Agentic Fraud Investigation — Solace Agent Mesh Demo

> Live demo for the talk **“Your AI Agent Demo Works. Production Won't.”**
> (StackFlow Meetup, Bengaluru, 04 Jul 2026).
>
> Thesis: orchestrator-led multi-agent systems break in production; event-driven
> choreography on a broker is the substrate that survives. This demo proves it
> live with a fraud-investigation flow on **Solace Agent Mesh**.

A flagged-transaction event enters the mesh, and a **FraudInvestigator** — the
"rehabilitated conductor" (talk slides 25 & 34) — drives four specialist agents
to investigate it, delegating to each over A2A **asynchronously over the broker**
(hub-and-spoke, not a synchronous in-memory hub). A fifth agent (Sanctions) joins
live by *subscription*. The same `correlationId` travels every hop, which is what
makes replay and idempotency demonstrable.

The Orchestrator has its own durable A2A queue, so it can be **killed mid-flight
and resume** (its queue holds the task) — the same "crash ≠ loss" guarantee as any
specialist. That's the point: choreography ≠ *no* orchestrator; it means the
orchestrator **stops being the synchronous hub of waiting**.

```
 acme/ops/fraud/flagged/v1/{txnId}        <- hand-published trigger (inject.py)
            │
            ▼
   Fraud Ingress Gateway (durable queue, poison -> fraud DMQ)
            │  A2A task -> FraudInvestigator
            ▼
        FraudInvestigator  ── the conductor (async A2A over the broker) ──┐
            │   delegates in sequence, collects each result               │
            ├─A2A→ Intake       (normalize · v1/v2 parser)  ─┐            │
            ├─A2A→ Fraud-Scoring (LLM score)                 │ each returns
            ├─A2A→ Enrichment    (customer history)          │ TO the       ┘
            └─A2A→ Decision      (verdict, idempotent)      ─┘ Orchestrator
                     │  specialists publish business events on
                     ▼  acme/agent/<cap>/<event>/v1/{txnId}
        ┌────────────┴─────────────┐
        ▼                          ▼
 Sanctions (Beat 3)        Mesh Console (SPA, MQTT/WS, pure observer on
 subscribes acme/agent/*/scored/>   acme/agent/# ; animated A2A-flow graph)
 publishes  acme/agent/sanctions/screened/...
```

> **Beat 1 vs Beats 2–4 — same conductor, different substrate.** Beat 1 runs the
> *synchronous, in-memory* orchestrator (`src/orchestrator/sync_orchestrator.py`)
> that hangs when an agent is killed. Beats 2–4 run the **same conductor as an
> async A2A participant** on the mesh — it survives kills, resumes from its queue,
> and never loses work.

---

## What's real vs. needs a model

The **entire Event Mesh layer works with NO model configured** — this is the
point of the talk and it is all verified against the local broker:

| Capability | State |
|---|---|
| Agent discovery / AgentCard registration | **Real, no model** |
| Ingress gateway (event → A2A task, durable queue) | **Real, no model** |
| Kill & resume (durable-queue parking) — Beat 2 | **Real, no model** |
| Poison → fraud DMQ `acme/q/dmq/fraud` — Beat 2 | **Real** (`broker-setup.sh`) |
| Message Replay — Beat 4 | **Real, native** (Solace Python `with_message_replay` on the ingress consumer) |
| Add an agent live (Sanctions by subscription) — Beat 3 | **Real** |
| Idempotency (dedup on `correlationId`) | **Real** (sqlite) |
| Dashboard observer + SEMP vitals | **Real** |
| Sync orchestrator (Beat 1) | **Real, optional** (pure Python) |
| **A2A investigating chain firing the tools** | **Needs a function-calling model** (see below) |

**The agent chain needs a model to fire its tools.** A SAM agent is LLM-driven:
the model decides which tool to call and when to delegate. Discovery, ingress,
durability, DMQ, replay and the observer do **not** need a model — but for Intake
→ Fraud → Enrich → Decision to actually run, configure a model (see
**Model configuration** below). `STUB_MODE` is orthogonal to the key: when `true`
it makes the **fraud score** deterministic (free, zero variance) so the on-stage
run is repeatable. The bug that drives Beat 4 lives in the deterministic parser,
not the model, so the replay outcome is reproducible regardless of `STUB_MODE`.

---

## Model configuration (canonical SAM)

The agents use the **stock `sam init` model wiring** — nothing bespoke:

- `configs/shared_config.yaml` defines named **LiteLLM model anchors**
  (`planning: &planning_model`, `general: &general_model`) fed from `.env`.
- Every agent references the shared anchor with **`model: *planning_model`** — so
  all five agents share one key, one endpoint, one model name.
- The keys come from these `.env` variables (the exact names SAM ships with):

  ```bash
  LLM_SERVICE_ENDPOINT="https://api.anthropic.com"
  LLM_SERVICE_API_KEY="sk-..."                       # required to run the chain
  LLM_SERVICE_PLANNING_MODEL_NAME="anthropic/claude-haiku-4-5"
  LLM_SERVICE_GENERAL_MODEL_NAME="anthropic/claude-haiku-4-5"
  ```

The LiteLLM model id carries the provider prefix, so switching providers is just
these values — e.g. `openai/gpt-4o-mini` (+ that endpoint/key) or
`gemini/gemini-2.5-flash`. Use a **function-calling-capable** model; a literal
"mock" will not fire the tools.

> **Gotcha — `cache_strategy` + Bedrock via a proxy.** The `planning`/`general`
> anchors deliberately **omit** `cache_strategy` (Anthropic prompt caching) and
> `parallel_tool_calls`. A Bedrock-Claude model routed through a LiteLLM/`openai`
> proxy **errors on those params** — every tool-calling request fails (the LiteLLM
> error is swallowed, so agents just look "stuck" and the task cancels after a
> timeout). A direct Anthropic/Vertex endpoint tolerates them. If your endpoint
> supports prompt caching, add `cache_strategy: "5m"` back for the latency win;
> otherwise leave it off. Symptom to recognise: a raw `curl` to the endpoint with
> `tools` works, but the agents never delegate.

> **Note (vs. the reference repo).** Some SAM templates use
> `model_provider: [planning]` instead of `model:`. That is the **enterprise
> dynamic model provider** — it only validates when the `model_config_ui` feature
> flag is on (`SAM_FEATURE_MODEL_CONFIG_UI=true`) *and* the Platform service is
> running to serve model configs; otherwise SAM rejects the agent with
> *"Missing required field: 'model'."* This demo uses the self-contained `model:`
> anchor form so it runs standalone with no Platform service.

---

## Prerequisites

- A local **`solace/solace-pubsub-standard`** broker running. **SMF is on port
  `55554`** on this image (not the usual 55555); MQTT/WS `8000`; SEMP `8080`
  (admin/admin).
- **Solace Agent Mesh 1.25.1** CLI (`solace-agent-mesh`) and Python **3.12** with
  `solace-agent-mesh` installed.
- Dashboard / inject / replay deps in the interpreter you point `DASHBOARD_PYTHON`
  / `INJECT_PYTHON` at: `pip install -r dashboard/backend/requirements.txt` and
  the `solace-pubsubplus` SDK (bundled with SAM).

## Install & configure

```bash
cp .env.example .env          # safe local defaults
# Then edit .env and set the model key (see "Model configuration" above):
#   LLM_SERVICE_API_KEY="sk-..."     # required for the live agent chain
# Optional: set the interpreter that has solace + fastapi installed, e.g.
#   export DASHBOARD_PYTHON=$(pyenv which python)
#   export INJECT_PYTHON=$(pyenv which python)
pip install -r requirements.txt
pip install -r dashboard/backend/requirements.txt
```

## One-time broker setup (REAL — run BEFORE any events flow)

```bash
scripts/broker-setup.sh
```

This enables **Message Replay** on the VPN (and adds `acme/ops/fraud/>` to the
replay log's topic filter) and provisions a **fraud-scoped Dead Message Queue
`acme/q/dmq/fraud`**, pointing the durable ingress queue at it. Beat 4 replays
**onto that same ingress queue** (no separate replay queue), so the ingress
consumer reprocesses through the live agents. You cannot replay events that flowed
while replay was off, so this must run first. It is idempotent.

> **On the DMQ name & scope.** Solace's built-in dead-message routing normally
> targets the single reserved queue `#DEAD_MSG_QUEUE`, shared VPN-wide — it is
> **not** auto-created per agent. But each queue's `deadMsgQueue` attribute can
> point at *any* queue, so we route the ingress queue's poison to the
> fraud-scoped `acme/q/dmq/fraud` instead. In this demo only the **ingress queue**
> dead-letters (that's where poison is nacked); the SAM-provisioned A2A agent
> queues keep the broker-default `#DEAD_MSG_QUEUE` as a fallback. Override the
> name with `FRAUD_DMQ_NAME=...` before running `broker-setup.sh`.

## Run

```bash
scripts/run-all.sh            # Orchestrator + 4 specialist agents + ingress gateway + dashboard
open http://localhost:8002    # the Solace-branded Mesh Console
scripts/demo-op.sh sanctions up   # bring Sanctions online live (Beat 3)
scripts/stop-all.sh           # tear everything down
rm -f db/idempotency.db db/record_store.db   # reset dedup/state between runs
```

`scripts/inject.py --scenario apac-high` hand-publishes the trigger. See
**DEMO_RUN.md** for the beat-by-beat runbook.

---

## Scenarios & the deterministic replay bug

Scenarios live in `src/shared/fixtures.py`:

- **`apac-high`** — cross-border (US card, SG transaction), high-value,
  card-not-present. **v1 parser mis-derives `region=DOMESTIC, priority=low`** so
  Decision wrongly **APPROVES**; **v2 fixes it to `region=APAC, priority=high`** so
  the score climbs and Decision **DECLINEs**. This flip drives Beat 4.
- **`domestic-low`** — ordinary domestic POS → low score → **APPROVE**.
- **`watchlist-hit`** — party on the sanctions watchlist → exercised in Beat 3.
- **`poison`** (`--poison`) — schema-invalid payload for the poison/DMQ beat.

The bug is in a **deterministic tool** (`src/shared/parser.py`), not the LLM, so it
is repeatable on stage. Confirm the whole thing without a broker:

```bash
python -m pytest tests/ -q                                  # parser bug, score flip, idempotency
python -m src.orchestrator.sync_orchestrator --scenario apac-high   # full pipeline, pure Python
```

---

## Topics & namespaces

- **Business / observability topics** are hard-coded under the singular
  `acme/agent/{capability}/{event}/v{ver}/{txnId}` (independent of `NAMESPACE`).
  The observer watches `acme/agent/#`. Sanctions subscribes `acme/agent/*/scored/>`.
- The **SAM control-plane `NAMESPACE`** (default `fraudmesh/`) scopes A2A +
  discovery; A2A queues are `fraudmesh/q/a2a/<Agent>`. It is deliberately distinct
  from the reference repo's `sam/` so the two demos never collide on one broker.

## Known constraints & gotchas (carry to stage)

- **SMF port is `55554`** on this broker image, not 55555.
- **SEMP `spooledMsgCount` is cumulative.** The dashboard computes *current* queue
  depth from the spooled-message collection, so the kill/resume "depth climbs then
  drains" story is accurate.
- **A2A queues are exclusive in SAM 1.25.1** (`queue_non_exclusive` not exposed via
  agent YAML). Kill/restart works (Beat 2); running multiple identical instances
  for load-balancing does not — narrate elasticity from slide 29.
- **DMQ is per-queue, not per-agent.** Dead-message routing defaults to the shared
  reserved `#DEAD_MSG_QUEUE`; we override the ingress queue's `deadMsgQueue` to the
  fraud-scoped `acme/q/dmq/fraud`. The gateway adapter cannot set the DMQ name
  itself, so `broker-setup.sh` pre-provisions the ingress queue with it (the
  adapter binds to that queue and preserves the setting).
- **Replay is native** — the ingress consumer binds with the Solace Python API's
  `with_message_replay(ReplayStrategy.all_messages())` (or a
  replication-group-message-id) and the broker replays the original flagged events
  straight to it; the live agents reprocess. No re-publish, no separate replay
  queue. `demo-op.sh replay all` just restarts the gateway with `INGRESS_REPLAY` set.
- **Replay + DMQ need the one-time `broker-setup.sh`** before any events flow. This
  broker allows **one replay log per VPN** (`defaultLog`); the script reuses it and
  adds the `acme/ops/fraud/>` topic filter. **Replay binds only to durable queues.**
  Re-injecting the identical event (`inject.py --scenario apac-high`) is kept as the
  recorded-backup fallback.
- Agents register and are discoverable **without a model**; only the full
  investigating pipeline needs a model key (`LLM_SERVICE_API_KEY`). `STUB_MODE`
  is orthogonal — it only makes the fraud *score* deterministic.
- **Model wiring is the stock `sam init` form** (`model: *planning_model` +
  `LLM_SERVICE_*`), not the enterprise `model_provider:` dynamic provider — so no
  Platform service or feature flag is required. See **Model configuration**.

## Layout

```
configs/  shared_config.yaml, logging_config.yaml,
          agents/{orchestrator,intake,fraud_scoring,enrichment,decision,sanctions}_agent.yaml,
          gateways/{fraud_ingress,sanctions_ingress}.yaml
          # orchestrator_agent.yaml drives the specialists (hub-and-spoke A2A);
          # the specialists are leaf workers — they do one job and return.
src/shared/   topics, events (envelope+record), publisher, parser (v1/v2),
              scoring, idempotency, record_store, fixtures
src/tools/    normalize_transaction, precheck_rules, score_fraud, enrich_customer,
              decide, screen_party
src/fraud_ingress/adapter.py       native Solace consumer -> A2A task (FraudInvestigator); Beat-4 replay via with_message_replay
src/sanctions_ingress/adapter.py   subscribes acme/agent/*/scored/> -> A2A task (Sanctions)
src/orchestrator/sync_orchestrator.py   Beat 1 — the SYNCHRONOUS, in-memory orchestrator (breaks on kill)
dashboard/    frontend/index.html (SPA, mqtt.js/WS + animated A2A-flow graph), backend/app.py (FastAPI)
scripts/      run-all, restart-all, stop-all, demo-op, broker-setup / broker-cleanup / reset-broker (REAL), inject.py
tests/        parser / scoring-flip / idempotency unit tests
db/           all SQLite files (gitignored): agent sessions (intake/fraud_scoring/…/orchestrator.db)
              + state stores (idempotency.db, record_store.db). Auto-created by run-all.
```
