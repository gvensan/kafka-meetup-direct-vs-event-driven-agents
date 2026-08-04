# Agentic Fraud Investigation — Solace Agent Mesh Demo
## Requirements & Approach (build spec for Claude Code)

> **What this is.** A complete, buildable specification for the live demo in the talk
> *"Your AI Agent Demo Works. Production Won't."* (StackFlow Meetup, Bengaluru, 04 Jul 2026).
> Feed this whole file to Claude Code and it should be able to scaffold and build the
> demo end to end.
>
> **Structural reference (emulate, don't copy the scenario):**
> `https://github.com/gvensan/agentcon-bengaluru-demo` — a flight-disruption rebooking
> demo on the same stack. We reuse that repo's **architecture, conventions, scripts,
> dashboard pattern, and engineering decisions**. The **scenario is different**: this is
> a fraud-investigation flow, defined entirely below from the current slides.

---

## 1. Purpose & talk alignment

The talk's thesis: orchestrator-led multi-agent systems break in production; event-driven
choreography on a broker is the substrate that survives. The demo proves it live, in three
beats, using a fraud-investigation scenario.

| Slide | Demo beat | What the audience must SEE |
|-------|-----------|-----------------------------|
| 35 | Setup | One hand-published JSON event triggers four specialist agents choreographing over the mesh. |
| 36 | **Beat 1 — Watch it break** | The synchronous, orchestrated version (the slide-7 code) running live; kill the fraud-scoring agent mid-request; the chain hangs, the request dies, nothing recoverable. |
| 37 | **Beat 2 — Choreographed, surviving** | Same flow on the mesh: topics fly live on the monitor; kill fraud-scoring, its work parks on a durable queue, restart drains it; a poison message lands in the DMQ and the system keeps flowing. |
| 38 | **Beat 3 — Add an agent live** | A brand-new Sanctions-screening agent starts, subscribes to `acme/agent/*/scored/>`, and begins screening the next transaction — no redeploy, no producer changes. |
| 38a | **Beat 4 — Recover by replay** | A deterministic bug is fixed (parser v1→v2); a genuine broker **message replay** re-delivers the original flagged-transaction events through the corrected agents; the same `correlationId` makes idempotency hold (no double decision). |

The mechanics slides this demo must make concrete: hierarchical dynamic topics (23),
wildcard subscriptions (24), topic-to-queue mapping (25), DMQ + redelivery (26),
request-reply over events (27), event contracts + versioning (28), backpressure /
independent elasticity (29), registration & discovery (32), replay-as-recovery (39).

**Demo scope discipline:** everything live runs on **Solace Agent Mesh mechanics**. No live
Kafka, no external infra. The trigger is a single JSON event published by hand. A recorded
backup must exist for every beat ("Demo gods, this is not a challenge").

---

## 2. The scenario

A payments platform flags a suspicious transaction. A flagged-transaction event enters the
mesh and four specialist agents investigate it, each reacting to events rather than being
called:

1. **Intake** — validates and normalizes the flagged-transaction event into a canonical
   record. Deterministic. Holds the **v1/v2 parser** that powers the replay demo.
2. **Fraud-scoring (LLM)** — the one real LLM agent. Reasons over the normalized record and
   produces a fraud risk score + rationale. Deterministic pre-checks live in tools; the LLM
   decides the narrative score.
3. **Enrichment** — attaches customer history and contextual signals (deterministic lookups
   against fixtures).
4. **Decision** — applies policy to score + enrichment and emits a verdict
   (`APPROVE | REVIEW | DECLINE`). Idempotent on `correlationId`.

**Joins live in Beat 3:**

5. **Sanctions-screening** — a pure event subscriber. Subscribes to every scoring result
   (`acme/agent/*/scored/>`) and screens the party against a watchlist, publishing its own
   finding. It is **not** in the delegation chain and **no existing agent changes** when it
   appears.

The same `correlationId` travels through every hop end to end, which is what makes replay and
idempotency demonstrable.

### 2.1 Participants: agents vs. custom PubSub+ apps (read this)

Two kinds of participants share the one Event Mesh. Keep them strictly separate:

- **Agents — the demo's working components, in Agent Mesh.** Intake, Fraud-scoring, Enrichment,
  Decision, Sanctions. They are SAM agents (one YAML each, separate processes), they register via
  AgentCard, they coordinate via **A2A delegation**, and they emit **business events** through the
  shared publisher. Agents are the stars of every beat — the reasoning, the work, the recovery all
  happen *in the agents*. **Agents never do raw broker pub/sub for coordination.**
- **Custom PubSub+ apps — the plumbing only.** Plain `solace-pubsubplus` Python clients, not
  agents: the **ingress gateway adapter** (raw subscribe → A2A task), the **observer / mesh
  console** (raw subscribe on `acme/agent/#`), the **injector** (`inject.py`, raw publish of the
  trigger), and the **replay app** (`replay.py`, a persistent receiver with a `ReplayStrategy`).
  These do the raw event pub/sub that the talk says "anything can join the mesh by publishing or
  subscribing" — but they are deliberately *not* agents.

This is the architecture the talk argues for and the split the APIs expect: Agent Mesh for the
agents' A2A + discovery, Event Mesh (PubSub+) for durable queues, DMQ, and replay — the latter
driven by purpose-built custom apps so the agent code stays clean.

---

## 3. What to emulate from the reference repo (explicit)

Carry these forward unchanged in spirit:

- **Stack:** Solace Agent Mesh **1.25.1** (the `solace-agent-mesh` Python CLI), Python **3.12**,
  local **`solace/solace-pubsub-standard`** broker. No Node build step (SPA uses CDN).
- **Broker endpoints (verify the SMF port):** SMF `tcp://localhost:55554` *(this image maps it
  to 55554, not the usual 55555)*, SEMP `http://localhost:8080` (admin/admin), MQTT/WS
  `ws://localhost:8000`, VPN `default`.
- **Two independent topic spaces:** the **SAM control-plane namespace** (`NAMESPACE` in `.env`,
  e.g. `sam/`) scopes A2A + agent discovery; the **business/observability topics** are
  hard-coded `acme/agent/...` and `acme/ops/...`, independent of `NAMESPACE`. The dashboard
  observer always watches `acme/agent/#`.
- **Determinism lives in Python tools**, never in LLM output. `correlationId` is a field inside
  the canonical record, carried end to end.
- **Agents are separate processes** (so a single agent can be killed for Beat 2).
- **A2A delegation chain** between the four core agents; **business events** published in
  parallel for the observer; **Sanctions is a pure subscriber** (event-driven, not delegated).
- **Dashboard is never in the critical path** — close it and the pipeline still runs.
- **Pluggable LLM + STUB_MODE default** (see §10). Agent discovery, ingress, durability, and
  observability must work **with no model configured**.
- **Scripts:** `run-all.sh`, `stop-all.sh`, `demo-op.sh`, plus an `inject.py` trigger and a
  `replay.py` custom replay app.
- **Replay + DMQ are REAL here** (this is the one deliberate upgrade over the reference repo).
  `broker-setup.sh` is no longer a stub: it enables Message Replay on the VPN, sizes the replay
  log, and provisions `#DEAD_MSG_QUEUE`. Kill/resume durability and poison→DMQ are fully real; a
  genuine broker replay (custom PubSub+ app, `ReplayStrategy`) drives Beat 4. Re-injecting the
  identical event is kept only as the **recorded-backup fallback**.
- **Carry the known gotchas** (see §16) into README so they don't bite on stage.

What's **different** from the reference: the scenario (fraud, not flight rebooking), the agent
set (four + Sanctions, not three), the topic capability names, the deterministic replay bug,
an **optional synchronous orchestrator** for Beat 1, and **real broker replay + DMQ** (the
reference left both as stubs).

---

## 4. Scope: real vs stub

| Capability | State | Notes |
|------------|-------|-------|
| Agent discovery / AgentCard registration | **Real** | No model needed. Beat 3 + slide 32. |
| Ingress gateway (event → A2A task) | **Real** | Durable queue, poison nack at ingress. |
| A2A delegation chain (Intake→Fraud→Enrich→Decision) | **Real** | Needs a model to fire tools; STUB_MODE makes it run without one. |
| Business-event publish + observer | **Real** | `acme/agent/<cap>/<event>/...`, observer on `acme/agent/#`. |
| **Kill & resume** (durable-queue parking) | **Real** | Beat 2 core. No retry code in agents. |
| **Add an agent live** (Sanctions by subscription) | **Real** | Beat 3 core. |
| Idempotency (dedup on `correlationId`) | **Real** | sqlite guard; Decision emits `decided` once. |
| Poison handling (nack at ingress, max-redelivery) | **Real** | |
| **DMQ provisioning** (`#DEAD_MSG_QUEUE`) | **Real** | `scripts/broker-setup.sh` provisions it; poison parks in the DMQ. Beat 2. |
| **Message Replay** (broker replay-log) | **Real** | VPN replay enabled + log provisioned by `broker-setup.sh`; a custom PubSub+ replay app drives `ReplayStrategy`. Beat 4. Re-inject kept as fallback. |
| **Synchronous orchestrator** (Beat 1) | **Real, optional** | Standalone script; killing fraud-scoring hangs it. Build it; mark optional. |
| Horizontal scaling (non-exclusive A2A queues) | **Out of scope** | SAM 1.25.1 doesn't expose `queue_non_exclusive` via agent YAML. |

---

## 5. Architecture

```
                         acme/ops/fraud/flagged/v1/{txnId}      <- hand-published trigger
                                      │
                                      ▼
            Ingress Gateway (GenericGateway + custom adapter, durable consumer)
                                      │  A2A task -> Intake
                                      ▼
   Intake ──A2A──► Fraud-scoring ──A2A──► Enrichment ──A2A──► Decision
   (normalize,     (LLM score)            (customer history)  (policy -> verdict,
    v1/v2 parser)        │                                     idempotent on corrId)
        │                │ business event                          │
        │                ▼                                         │
        │     acme/agent/fraud/scored/v1/{txnId}                   │
        │                │                                         │
        └── business events on acme/agent/<cap>/<event>/v1/{txnId} ┘
                                      │
              ┌───────────────────────┴───────────────────────┐
              ▼                                                ▼
   Sanctions agent (Beat 3)                       Mesh Console (SPA, MQTT/WS, pure observer)
   subscribes acme/agent/*/scored/>               + thin FastAPI backend (SEMP vitals, ops)
   publishes acme/agent/sanctions/screened/...
```

Components:

- **Ingress gateway** — subscribes `acme/ops/fraud/>` on a durable queue; converts each
  flagged-transaction event into an A2A task addressed to **Intake**; acks on success, nacks
  poison.
- **Four core agents** — each a SAM agent (one YAML config, separate process). Tools are
  deterministic Python functions; the LLM only fires them. Each agent publishes a business
  event after acting.
- **Sanctions agent** — pure subscriber; added live in Beat 3.
- **Mesh Console** — observer SPA over MQTT/WebSocket on `acme/agent/#` + FastAPI backend for
  SEMP vitals (queue depth) and demo-driver ops. Never in the critical path.

---

## 6. Topic taxonomy & namespaces

### 6.1 Business / observability topics (hard-coded, independent of `NAMESPACE`)

Canonical event topic shape, faithful to slides 23–24:

```
acme/agent/{capability}/{event}/v{ver}/{txnId}
```

| Producer | Topic | Matches slide wildcard |
|----------|-------|------------------------|
| Ingress (trigger) | `acme/ops/fraud/flagged/v1/{txnId}` | — |
| Intake | `acme/agent/intake/received/v1/{txnId}` | `acme/agent/intake/>` |
| Intake | `acme/agent/intake/normalized/v1/{txnId}` | |
| Fraud-scoring | `acme/agent/fraud/scored/v1/{txnId}` | `acme/agent/*/scored/>`, `acme/agent/fraud/>` |
| Enrichment | `acme/agent/enrich/enriched/v1/{txnId}` | |
| Decision | `acme/agent/decision/decided/v1/{txnId}` | |
| Sanctions | `acme/agent/sanctions/screened/v1/{txnId}` | |
| any (failure) | `acme/agent/{capability}/error/v1/{txnId}` | `acme/agent/*/error/>` |

Subscriptions demonstrated on stage (slide 24):

- `acme/agent/*/scored/>` — every scoring result, any capability (this is what **Sanctions**
  subscribes to in Beat 3).
- `acme/agent/fraud/>` — everything the fraud capability emits.
- `acme/agent/*/error/>` — every failure anywhere in the mesh.

Observer subscription: `acme/agent/#` (MQTT) / `acme/agent/>` (SMF).

> **Slide-to-spec topic note.** Slide 23 shows the metadata-rich illustrative string
> `acme/agent/fraud/txn/apac/high` (tenant·domain·capability·subject·region·priority) and
> slide 38 shows `acme/agent/fraud/*/scored/>`. Those are *display* forms emphasizing the
> "topic is metadata" idea. The **canonical, buildable** taxonomy is the table above. If you
> want region/priority context routing on stage, append it as trailing levels —
> `acme/agent/fraud/scored/v1/{txnId}/{region}/{priority}` — which still matches
> `acme/agent/*/scored/>`. Keep the canonical form for the code; use the rich form only in the
> "topics fly" narration if desired.

### 6.2 SAM control-plane namespace

`NAMESPACE` in `.env` (default `sam/`) scopes A2A topics and agent discovery — it decides which
SAM console sees the agents. A2A queues are `sam/q/a2a/<AgentName>`. Independent of the
business topics above.

---

## 7. Event contract (the API between agents)

Every business event uses this envelope (slide 28), published on the canonical topic:

```json
{
  "type": "fraud.scored",
  "version": 1,
  "correlationId": "8f3a-...",
  "producedBy": "fraud-scorer-07",
  "occurredAt": "2026-07-04T09:14:02Z",
  "data": { }
}
```

Rules:
- `correlationId` is the **idempotency key**; every consumer dedupes on it. It originates at
  ingress (derived from `txnId`) and is copied unchanged through every hop. Replay re-delivers
  identical source events, so the same `correlationId` reaches Decision and the idempotency
  guard fires.
- **Version lives in the topic** (`/v1/`, `/v2/`), so versions coexist and consumers migrate on
  their own clock.
- `data` payloads per event type are defined in `src/shared/events.py` (typed dataclasses /
  pydantic). Canonical record fields below.

Canonical flagged-transaction record (carried in `data`, evolves as it flows):

```
txnId, correlationId, occurredAt,
amount, currency, mcc,                 # merchant category code
cardPresent, channel,                  # e.g. ecommerce | pos | atm
originCountry, txnCountry, region,     # region derived by the parser (v1 bug lives here)
priority,                              # low | high (drives the metadata-rich topic levels)
party: { customerId, name, accountAgeDays },
# appended as it flows:
fraudScore, scoreRationale, parserVersion,     # by Fraud-scoring
customerHistory: { priorDisputes, avgTicket }, # by Enrichment
verdict, verdictReason,                        # by Decision
sanctionsHit                                   # by Sanctions (Beat 3)
```

---

## 8. Agent specifications

Each agent = one YAML in `configs/agents/`, referencing `model_provider: [planning]` from
`configs/shared_config.yaml`. Each tool is a deterministic Python function in `src/tools/`. After
acting, each agent publishes its business event via the shared publisher in `src/shared/`.

### 8.1 Intake agent
- **Subscribes (A2A):** receives task from ingress.
- **Tool:** `normalize_transaction(raw)` → canonical record. **Holds the v1/v2 parser**
  (`src/shared/parser.py`) selected by `PARSER_VERSION` env.
- **Publishes:** `acme/agent/intake/received` then `acme/agent/intake/normalized`.
- **Delegates (A2A):** → Fraud-scoring.

### 8.2 Fraud-scoring agent (LLM)
- **Tool(s):** `precheck_rules(record)` (deterministic red-flags), `score_fraud(record)` —
  the LLM reasons and returns `{fraudScore: 0–100, rationale}`. In **STUB_MODE**, a deterministic
  stub returns a fixed score keyed off the record so the chain runs with no model.
- **Publishes:** `acme/agent/fraud/scored`.
- **Delegates (A2A):** → Enrichment.

### 8.3 Enrichment agent
- **Tool:** `enrich_customer(record)` → deterministic lookup against
  `src/shared/fixtures.py` (customer history, avg ticket, prior disputes).
- **Publishes:** `acme/agent/enrich/enriched`.
- **Delegates (A2A):** → Decision.

### 8.4 Decision agent
- **Tool:** `decide(record)` → policy over `fraudScore` + enrichment + (if present)
  `sanctionsHit` → `verdict ∈ {APPROVE, REVIEW, DECLINE}`. **Idempotent**: dedupes on
  `correlationId` via `src/shared/idempotency.py` (sqlite). Re-seen corrId → publishes
  `acme/agent/decision/skipped`, not `decided`.
- **Publishes:** `acme/agent/decision/decided` (or `…/skipped`).

### 8.5 Sanctions agent (added live, Beat 3)
- **Subscribes:** `acme/agent/*/scored/>` (pure event subscriber, **no A2A delegation**).
- **Tool:** `screen_party(record)` → deterministic watchlist check against fixtures.
- **Publishes:** `acme/agent/sanctions/screened`.
- **Key property:** starting it requires **zero changes** to any running agent or producer — it
  just subscribes. This is the slide-38 payoff.

---

## 9. Ingress gateway

- Config: `configs/gateways/fraud_ingress.yaml` (GenericGateway + custom adapter).
- Adapter: `src/fraud_ingress/adapter.py` — subscribes `acme/ops/fraud/>` on a **durable queue**
  with `max_redelivery: 5` and a `#DEAD_MSG_QUEUE` reference (DMQ provisioning is a stub; see §4).
- Behavior: validate envelope → derive `correlationId` from `txnId` → create A2A task to Intake
  → ack. **Poison** (unparseable / schema-invalid) → **nack**; redelivered up to max then removed
  (or dead-lettered once DMQ is provisioned). Backlog parks on the durable queue when the gateway
  or Intake is down, and drains on restart.

---

## 10. Model configuration (pluggable + STUB_MODE default)

Mirror the reference repo's "left open" model block, but ship a working default:

- `configs/shared_config.yaml` defines a `models`/`model_provider` block; agents reference
  `model_provider: [planning]`.
- **STUB_MODE (default `true`)**: Fraud-scoring's `score_fraud` returns a deterministic stub and
  the A2A chain runs with **no API key**. Discovery, ingress, durability, observability, kill/
  resume, and Beat 3 all work in STUB_MODE. This is the safe on-stage default.
- **Live LLM (set `STUB_MODE=false` + a key)**: pluggable across Claude Haiku / gpt-4o-mini /
  Gemini Flash — a cheap, **function-calling-capable** model (a literal "mock" model won't fire
  tools). Key in `.env` (`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GOOGLE_API_KEY`); provider
  selected by `LLM_PROVIDER`.

> Recommendation for stage: rehearse and present in **STUB_MODE** for determinism and zero cost;
> keep a live-LLM run cued as the optional "it really reasons" moment if time allows.

---

## 11. The synchronous orchestrator (Beat 1, optional)

A standalone script `src/orchestrator/sync_orchestrator.py` that implements the slide-7 code:
direct, blocking, in-process calls `intake → fraud → enrich → decision`, no broker. It exists
**only** to be killed on stage.

- Run: `python -m src.orchestrator.sync_orchestrator --txn TXN-8F3A`.
- **Failure injection:** a flag (or killing the fraud-scoring step / a `--fail-at fraud` switch)
  makes the chain **hang and die** mid-request with the work and spent tokens lost — no recovery.
- Marked **optional** in README; the mesh demo (Beats 2–4) is the real build. If short on time,
  Beat 1 can be narrated from the slides instead of run.

### 11.1 Message replay app (Beat 4)

A **custom PubSub+ app** (`src/replay_app/replay.py`), *not* an agent. It triggers a genuine broker
replay so the **corrected agents reprocess** the original flagged-transaction events.

- Build a `PersistentMessageReceiver` on a **durable queue** (replay is not supported on temporary
  endpoints) with `with_message_replay(replay_strategy)`, then `start()`.
- Strategies: `ReplayStrategy.all_messages()` (replay the whole log) or
  `ReplayStrategy.replication_group_message_id_based(ReplicationGroupMessageId.of(rgmid))` to replay
  from a specific message id (the id comes from the message header, surfaced in the Observer feed).
- The app re-delivers the original `acme/ops/fraud/flagged/v1/{txnId}` events; the ingress + agents
  reprocess them through the **corrected v2 parser**. Because the events are identical, the
  `correlationId` is identical, so Decision's idempotency guard fires (publishes
  `decision/skipped` unless `data/idempotency.db` is reset).
- **Prereqs (one-time, via `broker-setup.sh`):** Message Replay enabled on the VPN and the replay log
  sized **before any events flow**. Handle `MessageReplayError` (replay-not-enabled,
  out-of-replay-resources, replay-log-modified) with a clear message.
- **Fallback:** if replay misbehaves on stage, re-inject the identical event with `inject.py`
  (same `correlationId`) — same observable outcome, kept as the recorded-backup path.

---

## 12. Mesh Console (dashboard)

Reuse the reference SPA + FastAPI pattern exactly:

- `dashboard/frontend/index.html` — single-page app, **mqtt.js over WebSocket** (CDN), pure
  observer on `acme/agent/#`. Lanes: **pipeline** (Ingress → Intake → Fraud → Enrich → Decision,
  with Sanctions appearing when it joins), **Observer feed** (every event + topic string, so
  "topics fly"), **broker vitals** (queue depth), **demo-driver buttons**.
- `dashboard/backend/app.py` — FastAPI: `/api/config`, `/api/vitals` (SEMP queue depth —
  **compute current depth from the spooled message-id range, not `spooledMsgCount`**, which is
  cumulative), `/api/op` (kill/restart/inject/parser-switch driver).
- Never in the agents' critical path.

---

## 13. Scripts & tooling

- `scripts/run-all.sh` — sources `.env`; starts the 4 agents (separate processes), the ingress
  gateway, and the dashboard. `DASHBOARD_PYTHON` env selects the interpreter with dashboard deps.
- `scripts/stop-all.sh` — tears everything down.
- `scripts/demo-op.sh` — `kill <Agent>`, `restart <Agent>`, `parser <v1|v2>` (switch parser +
  restart Intake), `sanctions up` (Beat 3), `poison` (inject poison), **`replay [all|from <rgmid>]`**
  (Beat 4 — invokes the replay app).
- `scripts/inject.py` — **custom PubSub+ publisher** (not an agent). Publishes a flagged-transaction
  trigger: `--txn`, `--scenario <name>`, `--count N`, `--burst N`, `--poison`. Re-injecting the same
  scenario produces the **same `correlationId`** (used only as the replay fallback).
- `src/replay_app/replay.py` — **custom PubSub+ replay app** (not an agent). A `PersistentMessageReceiver`
  bound to a durable queue with `with_message_replay(...)`; supports `ReplayStrategy.all_messages()`
  and `replication_group_message_id_based(ReplicationGroupMessageId.of(rgmid))` (replay from a specific
  message id, read from the message header). It re-publishes the original `acme/ops/fraud/flagged/...`
  events so the **corrected agents reprocess them** — the agents do the work, the app only triggers the
  replay. See §11.1.
- `scripts/broker-setup.sh` — **REAL** (one-time): enables Message Replay on the VPN, sizes the replay
  log, and provisions `#DEAD_MSG_QUEUE` (+ binds it to the ingress/agent queues with `max_redelivery`).
  Must run **before any events flow** — you cannot replay events that flowed while replay was off.

---

## 14. Repository layout

```
configs/
  shared_config.yaml                      models / model_provider [planning], STUB_MODE wiring
  agents/{intake,fraud_scoring,enrichment,decision,sanctions}_agent.yaml
  gateways/fraud_ingress.yaml
src/
  shared/    parser.py (v1/v2), idempotency.py (sqlite), fixtures.py, topics.py, events.py, publisher.py
  tools/     normalize_transaction.py, precheck_rules.py, score_fraud.py, enrich_customer.py,
             decide.py, screen_party.py          (ADK tools; deterministic except score_fraud-LLM)
  fraud_ingress/adapter.py                custom PubSub+ subscriber adapter (raw sub -> A2A task)
  replay_app/replay.py                    custom PubSub+ replay app (Beat 4; ReplayStrategy)
  orchestrator/sync_orchestrator.py       Beat 1, optional
dashboard/
  frontend/index.html                     SPA (mqtt.js over WebSocket)
  backend/app.py                          FastAPI: /api/config, /api/vitals, /api/op
  backend/requirements.txt
scripts/{run-all,stop-all,demo-op}.sh  inject.py  broker-setup.sh
data/idempotency.db                       (gitignored; reset between runs)
.env.example   .gitignore   requirements.txt   README.md   DEMO_RUN.md
```

---

## 15. Environment & config

`.env.example` ships safe local-broker defaults; only secrets are blank.

```
NAMESPACE=sam/
SOLACE_SMF_URL=tcp://localhost:55554
SOLACE_VPN=default
SOLACE_USERNAME=admin
SOLACE_PASSWORD=admin
SEMP_URL=http://localhost:8080
MQTT_WS_URL=ws://localhost:8000
STUB_MODE=true
LLM_PROVIDER=anthropic            # anthropic | openai | google (used only when STUB_MODE=false)
PARSER_VERSION=v1                 # v1 = buggy (for replay demo), v2 = fixed
SESSION_SECRET_KEY=               # python -c "import secrets; print(secrets.token_urlsafe(32))"
ANTHROPIC_API_KEY=                # only if STUB_MODE=false
OPENAI_API_KEY=
GOOGLE_API_KEY=
```

`.env` is git-ignored — never commit it.

---

## 16. Known constraints & gotchas (carry into README)

- **SMF port is 55554** on this broker image, not 55555.
- **SEMP `spooledMsgCount` is cumulative**, not current depth. Compute current queue depth from
  the spooled message-id range, or the kill/resume "depth climbs then drains" story will be wrong
  on the vitals panel.
- **A2A queues are exclusive in SAM 1.25.1** (`queue_non_exclusive` not exposed via agent YAML).
  Kill/restart works (Beat 2); running multiple identical instances for load-balancing does not —
  keep horizontal scaling out of the live demo and narrate elasticity from slide 29.
- **Replay + DMQ are REAL — but need one-time broker setup.** `broker-setup.sh` must run **before
  any events flow**: it enables Message Replay on the VPN, sizes the replay log, and provisions
  `#DEAD_MSG_QUEUE`. You cannot replay events that flowed while replay was off. **Replay binds only
  to durable queues** (not temporary/topic endpoints). Keep "re-inject identical event" cued as the
  recorded-backup fallback for the replay beat.
- Agents register and are discoverable **without a model**; only the full investigating pipeline
  needs STUB_MODE or a real model.

---

## 17. Fixtures & the deterministic replay bug

Fixtures (`src/shared/fixtures.py`): a small set of named transaction scenarios + a customer
table + a sanctions watchlist. Required scenarios:

- `apac-high` — cross-border, high-value, card-not-present APAC transaction → should score HIGH
  and resolve to `region=APAC, priority=high` (drives the metadata-rich topic levels).
- `domestic-low` — ordinary domestic POS transaction → low score → `APPROVE`.
- `watchlist-hit` — party matches the sanctions watchlist → exercised in Beat 3.
- `poison` — schema-invalid payload for the poison/DMQ beat.

**The deterministic bug (replay demo), in Intake's parser (mirrors the repo's delay-code 75 bug):**

- `PARSER_VERSION=v1` **mis-derives `region`** for a specific case — e.g. a transaction with a
  cross-border indicator is wrongly tagged `region=DOMESTIC, priority=low`, which makes Decision
  emit `APPROVE` on what is actually a high-risk APAC transaction.
- `PARSER_VERSION=v2` fixes the region derivation → same input now tags `region=APAC,
  priority=high` → Decision emits `REVIEW`/`DECLINE`.
- Because the input event is identical on replay, the `correlationId` is identical, so the
  idempotency guard is also exercised (Decision `skipped` on the already-seen corrId unless
  `data/idempotency.db` is reset).

The bug must live in a **deterministic tool**, not the LLM, so it is repeatable on stage.

---

## 18. Build sequence (suggested milestones for Claude Code)

1. **Scaffold + shared core.** Repo layout, `.env.example`, `requirements.txt`, `src/shared/*`
   (topics, events, parser v1/v2, idempotency, fixtures, publisher). Unit-test parser + idempotency.
2. **Ingress gateway.** `fraud_ingress` adapter + YAML; durable queue; poison nack. Verify backlog
   parks/drains with the gateway down/up (no agents/model needed).
3. **Four agents in STUB_MODE.** YAMLs + tools; A2A chain Intake→Fraud→Enrich→Decision; business
   events published; idempotent Decision. Verify discovery in the SAM console with no model.
4. **Dashboard.** SPA observer on `acme/agent/#` + FastAPI vitals (correct current-depth math) +
   `/api/op` driver.
5. **Scripts.** `run-all`, `stop-all`, `demo-op`, `inject.py`. End-to-end happy path in STUB_MODE.
6. **Beat 2 hardening.** Kill/resume drain demo; poison beat; "topics fly" feed.
7. **Beat 3.** Sanctions agent as a pure subscriber + `demo-op.sh sanctions up`.
8. **Beat 1 (optional).** `sync_orchestrator.py` with `--fail-at fraud`.
9. **Live LLM path.** Wire `STUB_MODE=false` + provider switch; smoke-test with one cheap model.
10. **Docs.** `README.md` (install/run/where-to-watch/gotchas) + `DEMO_RUN.md` (beat-by-beat
    runbook below). `broker-setup.sh` stub with a TODO for replay + DMQ.

---

## 19. Demo runbook (goes into DEMO_RUN.md) — action → check → verify

> Prereq for the full investigating pipeline: STUB_MODE=true (default) **or** a configured model.
> Discovery, ingress, durability, observability, and Beat 3 need **no** model.

**Demo 0 — Agents are real SAM agents (no model).** Start agents → SAM console → Refresh →
Intake / Fraud-scoring / Enrichment / Decision cards appear. Kill one, Refresh → drops; restart →
reappears. *Discovery is dynamic, no peer reconfiguration.*

**Happy path.** `inject.py --scenario apac-high` → pipeline lane lights Ingress→Intake→Fraud→
Enrich→Decision; Observer shows `intake/normalized`, `fraud/scored`, `enrich/enriched`,
`decision/decided`; all carry the **same `correlationId`**; run ends in a verdict.

**Beat 1 — Watch it break (optional).** `python -m src.orchestrator.sync_orchestrator --txn
TXN-8F3A --fail-at fraud` → chain hangs at the fraud step → request dies, work + tokens lost,
nothing recoverable.

**Beat 2 — Choreographed, surviving.**
- *Topics fly:* inject one txn → every hop appears as a topic string in the Observer.
- *Kill & resume:* `inject.py --scenario apac-high --burst 10`, then `demo-op.sh kill FraudScoring`
  → broker vitals: `sam/q/a2a/FraudScoring` **depth climbs** (parking, not lost) → `demo-op.sh
  restart FraudScoring` → depth **drains to 0**, Observer catches up. *No retry code in the agent.*
- *Poison → DMQ:* `inject.py --poison` → gateway nacks at ingress, redelivered to `max_redelivery`,
  then **parks in `#DEAD_MSG_QUEUE`** (provisioned by `broker-setup.sh`); the system keeps flowing.

**Beat 3 — Add an agent live.** With Beat 2 still running, `demo-op.sh sanctions up` → Sanctions
agent starts, subscribes `acme/agent/*/scored/>`, and screens the **next** transaction; Observer
shows `sanctions/screened`. **No redeploy, no producer changes** to any running agent.

**Beat 4 — Recover by replay (real broker replay).** Show the bug: with `PARSER_VERSION=v1`, inject
`apac-high` → `decision/decided = APPROVE` (wrong), `parserVersion=v1`. Fix + replay:
`demo-op.sh parser v2` (corrected agents now running), then `demo-op.sh replay all` → the custom
replay app triggers a **broker replay** of the original `acme/ops/fraud/flagged/...` events; the
agents reprocess through v2 → verdict now `REVIEW`/`DECLINE`, `parserVersion=v2`. Because the
replayed events carry the **same `correlationId`**, Decision publishes `decision/skipped` for any
already-decided txn (reset `data/idempotency.db` first to force a fresh decide).
*Fallback if replay misbehaves on stage:* `inject.py --scenario apac-high` (same correlationId) —
identical observable outcome.

**Stop / reset.** `stop-all.sh`; `rm -f data/idempotency.db` to reset dedup.

---

## 20. Acceptance criteria (spec IDs)

The build is done when each of these is demonstrable:

- **G0 — Discovery:** four agents register via AgentCard and appear in the SAM console with no
  model; killing/restarting one updates discovery.
- **G1 — Happy path:** one injected flagged-transaction event yields `intake/normalized →
  fraud/scored → enrich/enriched → decision/decided`, all sharing one `correlationId`, ending in
  a verdict.
- **G2 — Topics fly:** every hop is visible as a distinct topic string in the Observer, minted at
  publish time.
- **G3 — Kill & resume:** killing Fraud-scoring under a burst parks the backlog on its durable A2A
  queue (depth climbs); restart drains to 0 with nothing lost and **no retry code** in the agent.
- **G4 — Zero-touch observability:** a late subscriber (second dashboard tab / standalone observer)
  sees all `acme/agent/>` traffic with no changes to running agents.
- **G5 — Add an agent live:** Sanctions starts and screens the next txn by subscribing to
  `acme/agent/*/scored/>`, with zero changes to existing agents/producers.
- **G6 — Poison → DMQ:** a poison event is nacked at ingress, redelivered to `max_redelivery`, then
  **parks in `#DEAD_MSG_QUEUE`** without reaching an agent and without crashing anything.
- **G7 — Idempotency:** a re-seen `correlationId` produces `decision/skipped`, not a duplicate
  `decided`.
- **G8 — Replay (real broker replay):** after `v1→v2`, the custom replay app triggers a broker
  replay (`ReplayStrategy.all_messages()` or from a message id); the agents reprocess and the verdict
  changes, exercising G7. Re-inject is the documented fallback only.
- **G9 — Decoupled dashboard:** closing the dashboard does not affect the pipeline.
- **G10 — Beat 1 (optional):** the synchronous orchestrator hangs and loses the request when the
  fraud step is killed.

---

## 21. Open build decisions (pre-answered — emulate the reference repo)

- **Beat 1 orchestrator:** build it as a real, optional standalone script (`--fail-at fraud`).
- **LLM provider:** pluggable; **STUB_MODE=true is the default** and the on-stage default.
- **Replay + DMQ:** **REAL** (upgraded from the reference repo's stubs). `broker-setup.sh`
  provisions VPN replay + the replay log + `#DEAD_MSG_QUEUE`; a custom PubSub+ replay app drives
  Beat 4 via `ReplayStrategy`. Re-inject is kept only as the recorded-backup fallback.
- **Dashboard:** reuse the SPA + FastAPI observer pattern.

---

### Questions back to Giri (only if you want to deviate)

1. **Topic convention:** the slides print `acme/agent/...` (singular); the reference repo used
   `acme/agents/...` (plural). This spec standardizes on the **slides' singular** form. Confirm,
   or say the word and I'll switch the canonical taxonomy to plural to match the old repo.
2. **Verdict policy thresholds** (score → APPROVE/REVIEW/DECLINE cutoffs) are left for the build;
   fine to let Claude pick sensible defaults?
3. **Repo name** for the new project (e.g. `stackflow-fraud-mesh-demo`)?