# DEMO_RUN — step-by-step runbook

> Demo for **"Your AI Agent Demo Works. Production Won't."**
> Pattern for every step: **action → check → verify**.
> Every scenario has a recorded backup. *("Demo gods, this is not a challenge.")*

This runbook has two parts:

1. **[Setup & configuration](#part-1--setup--configuration-do-this-first)** — everything that must be in place *before* the demo.
2. **[Scenario walkthroughs](#part-2--scenario-walkthroughs)** — each scenario, step by step.

---

# Part 1 — Setup & configuration (do this first)

Do these once, in order. Steps 1–4 are one-time; step 5 brings the demo up.

### 1. Broker running

A local **`solace/solace-pubsub-standard`** container must be up. On this image:

| Service | Port |
|---|---|
| SMF (messaging) | **55554** (not the usual 55555) |
| MQTT / WebSocket | 8000 |
| SEMP (admin API) | 8080 — **admin / admin** |

Quick check:

```bash
nc -z localhost 55554 && echo "SMF up"
curl -s -o /dev/null -w '%{http_code}\n' -u admin:admin http://localhost:8080/SEMP/v2/config/about   # expect 200
```

### 2. Python & dependencies

Python **3.12** with Solace Agent Mesh installed (the `solace-agent-mesh` CLI must
be on `PATH`, or set `SAM_CLI` to its full path).

```bash
cp .env.example .env
pip install -r requirements.txt
pip install -r dashboard/backend/requirements.txt
```

If the interpreter that has `solace`/`fastapi` isn't your default `python3`, point
the scripts at it:

```bash
export DASHBOARD_PYTHON=$(pyenv which python)   # for the dashboard (uvicorn)
export INJECT_PYTHON=$(pyenv which python)       # for inject.py / poison
export SAM_CLI=$(pyenv which solace-agent-mesh)  # if not on PATH
```

### 3. Configure the model key (`.env`)

The agent chain is LLM-driven and needs a **function-calling model**. Model wiring
is the stock SAM form (`model: *planning_model` anchor in
`configs/shared_config.yaml`, fed by `LLM_SERVICE_*`). Edit `.env`:

```bash
LLM_SERVICE_ENDPOINT="https://api.anthropic.com"
LLM_SERVICE_API_KEY="sk-ant-..."                       # <-- required for the live chain
LLM_SERVICE_PLANNING_MODEL_NAME="anthropic/claude-haiku-4-5"
LLM_SERVICE_GENERAL_MODEL_NAME="anthropic/claude-haiku-4-5"

STUB_MODE="false"        # false = the model writes the fraud score.
                         # true  = score is deterministic (free, repeatable) — tools still fire.
PARSER_VERSION="v1"      # start BUGGY so Beat 4 (replay fix) has something to fix.
```

> Other providers: swap all three values, e.g. `openai/gpt-4o-mini` (+ that
> endpoint/key) or `gemini/gemini-2.5-flash`.
>
> **No model?** Discovery, ingress, durability, DMQ, replay and the observer all
> work with **no key** — only the Intake→Fraud→Enrich→Decision reasoning needs one.

### 4. One-time broker provisioning (REAL — run BEFORE any events flow)

```bash
scripts/broker-setup.sh
```

This enables **Message Replay** on the VPN (and adds `acme/ops/fraud/>` to the
replay log's topic filter), and provisions the **fraud-scoped Dead Message Queue
`acme/q/dmq/fraud`**, pointing the durable ingress queue (`acme/q/ingress/fraud`)
at it. You cannot replay events that flowed while replay was off, so this must run
**before** any inject. It is **idempotent** — safe to re-run.

### 5. Bring the demo up

```bash
scripts/run-all.sh            # FraudInvestigator + 4 specialists (Intake, Fraud, Enrich, Decision) + ingress gateway + dashboard
open http://localhost:8002    # the Solace-branded Mesh Console
```

Sanctions is intentionally **not** started here — it joins live in the
`watchlist-hit` scenario (Beat 3).

**What to watch on the console:**

- **Pipeline tiles:** Ingress · Intake · Fraud-Scoring (+ Sanctions sharing its width,
  dimmed until Beat 3) · Enrichment · Decision — each shows a **running** dot; the `?`
  on each explains that agent.
- **A2A-flow graph (right of the Observer):** the hub-and-spoke topology with balls
  travelling each edge as the Orchestrator drives the pipeline. Scroll = zoom, drag =
  pan, `⤢`/double-click = reset. A killed agent shows as a flow that stalls at its node.
- **Observer feed (left):** every business event + its topic string ("topics fly");
  each row has a **details** button for the full payload.
- **Verdict chip** (top bar): APPROVE / REVIEW / DECLINE + `parserVersion`.
- **Theme:** ☾/☀ toggles dark/light.

### Pre-flight sanity — agents are real SAM agents (no model needed)

- **Action:** after `run-all.sh`, refresh discovery in the console.
- **Check:** FraudInvestigator + Intake / Fraud-Scoring / Enrichment / Decision cards
  appear; their `fraudmesh/q/a2a/*` queues show a running dot.
- **Verify:** `scripts/demo-op.sh kill Decision` → its card drops / dot red;
  `scripts/demo-op.sh restart Decision` → it reappears. *Discovery is dynamic — no
  peer reconfiguration.*

---

# Part 2 — Scenario walkthroughs

Four scenarios, each self-contained. Reset state between runs (see
[Stop / reset](#stop--reset)) if you want a clean slate.

**Two ways to drive every step — pick either:**
- **CLI** — `scripts/inject.py` / `scripts/demo-op.sh …` (good for scripted/rehearsed runs).
- **UI** — the **Demo Driver** panel on the right of the console (`http://localhost:8002`),
  organized by beat. Each step below gives both, marked **CLI:** and **UI:**.

| Scenario | CLI | UI (Demo Driver) | Outcome | Beat |
|---|---|---|---|---|
| `domestic-low`  | `inject.py --scenario domestic-low`  | pick `domestic-low` → **Inject** | clean **APPROVE** | happy path |
| `apac-high`     | `inject.py --scenario apac-high`     | pick `apac-high` → **Inject** | v1 **APPROVE** (wrong) → v2 **DECLINE** | 1, 2, 4 |
| `watchlist-hit` | `inject.py --scenario watchlist-hit` | pick `watchlist-hit` → **Inject** _or_ **⚠ Sanctioned** | **SANCTIONS HIT** | 3 |
| poison          | `inject.py --poison`                 | **Inject poison** | parks in **DMQ** | 2 |

**Beat-1 console buttons** (next to the scenario dropdown):
- **Inject** — the selected scenario.
- **🎲 Random** — a fresh transaction across risk tiers → **varied verdicts**. The mix
  (APPROVE / REVIEW / DECLINE) only appears on the **v2** parser; on **v1** they *all*
  approve — which is the bug itself (v1 is blind to cross-border risk, capping every
  score at 30). Great for showing "v1 waves everything through, v2 catches the risky ones."
- **⚠ Sanctioned** — forces a transaction from a watchlisted party (`Dmitri Volkov` /
  `C-3003`). **DECLINEs when Sanctions is up** (Beat 3), slips through when it's down.

> Each **Beat** header in the Demo Driver has a **`?`** — click it for a full,
> presenter-ready explanation of what that beat demonstrates and what to point at.
> Each **pipeline tile** also has a `?` explaining that agent.

> Every UI **Inject / Random / Sanctioned** now mints a **unique `txnId`** per click, so
> each is a brand-new transaction and no agent session is ever reused. (The
> idempotency/replay story is driven by **broker replay** of the original events, not by
> re-clicking Inject.) **↻ Reset demo** (top-right) is a **full reset**: it clears the feed
> + counters, resets server state (idempotency + record store, ≈ removing `db/*.db`),
> **and** purges the broker DMQs + resets the replay log (via `scripts/reset-broker.sh`).
> Live agents and their a2a/ingress queues are left running. Because it resets the replay
> log, **only events injected after a reset can be replayed** — so if you're about to demo
> Beat 4, Reset first, then inject the event you'll replay. It does **not** clear agent
> session history (that's `db/*.db` sessions; the unique-txnId inject already avoids reuse).

---

## Coverage at a glance — every control, what it simulates, expected outcome

Each Demo-Driver button simulates a specific situation. This is the full map (each row
also has an in-console **`?`** hint). "Mechanism" = what actually happens on the mesh.

| Control (Beat) | Simulates | Mechanism (what really happens) | Expected outcome |
|---|---|---|---|
| **Inject · `domestic-low`** (1) | An ordinary, low-risk payment | Full A2A chain: Orchestrator → Intake → Fraud → Enrich → Decision | **APPROVE**, score ~5, one correlationId end-to-end |
| **Inject · `apac-high`** on **v1** (1) | A risky txn the buggy parser misreads | v1 parser tags it `DOMESTIC/low` → risk suppressed | **APPROVE (wrong)**, score 30 — the bug that sets up Beat 4 |
| **Inject · `apac-high`** on **v2** (1/4) | The same txn, parser fixed | v2 tags it `APAC/high` → `foreign_region`+`priority_high` fire | **DECLINE**, score 75 |
| **🎲 Random** (1) | Real-world traffic mix | Random risk-tier txn (countries/amount/MCC/card/age) | Spread of **APPROVE / REVIEW / DECLINE** on v2; **all APPROVE** on v1 (the bug, visualised) |
| **⚠ Sanctioned** (1/3) | A watchlisted counterparty | Forces party `Dmitri Volkov` / `C-3003` | **DECLINE** ("sanctions hit") if Sanctions **up**; **APPROVE** (score 23) if **down** |
| **Inject burst** (1→2) | A load spike | Publishes N distinct txns at once | Queue depth builds — sets up the kill/resume beat |
| **Inject poison** (2) | A malformed/bad event | Parse fails → nack → 5× redelivery → dead-letter | Parks in **DMQ `acme/q/dmq/fraud`**; no agent sees it, nothing crashes |
| **Kill Fraud-Scoring** (2) | An agent crashing mid-request | Process stops; its durable A2A queue keeps the work | Graph flow **stalls at Fraud**; queue depth climbs — *nothing lost* |
| **Restart Fraud-Scoring** (2) | Recovery after a crash | Process rebinds its queue, drains the backlog | Pipeline **catches up**; queue drains to 0 — no retry code |
| **Sanctions up** (3) | Adding an agent to a live system | New agent subscribes to the existing `.../scored/>` stream | Sanctions tile un-dims; it screens the **next** txn — zero changes elsewhere |
| **Sanctions down** (3) | Removing that agent | Stops it + deletes its subscriber queue | Tile dims; a later "up" only sees new events |
| **Parser v1 (buggy)** (4) | Shipping a bug | Restarts **Intake** on the v1 derivation | Cross-border risk suppressed → wrong APPROVEs |
| **v2 (fixed)** (4) | Deploying the fix | Restarts **Intake** on the v2 derivation | Cross-border risk surfaces → correct DECLINEs |
| **Clear dedup ↺** (4) | "Let the corrected pipeline re-judge" | Clears **only** the idempotency table | Next replay **re-decides** → verdict can **flip** (does NOT touch the replay log) |
| **Trigger replay** (4) | Recovering past events after a fix | Ingress consumer rebinds with native `with_message_replay` | Broker replays originals → v2 agents reprocess → verdict **corrects**; a **2nd** replay (no clear) → `decision/skipped` (idempotent) |
| **↻ Reset demo** (housekeeping) | Fresh rehearsal | Clears state DBs + purges DMQs + resets replay log | Clean slate; agents keep running. *Replay only works for events injected AFTER a reset.* |

### Production failure modes → where each is shown (the talk's thesis)

| Failure mode (why the laptop demo dies in prod) | Demonstrated by |
|---|---|
| **Cascading failure / bottleneck** — one agent down stalls everyone | Beat 1 sync-orchestrator (`--fail-at fraud`) hangs the whole chain |
| **Lost work on crash** — in-flight requests vanish | **Beat 2** — Kill Fraud-Scoring: work parks on the durable queue, drains on restart |
| **One bad message takes the system down** | **Poison** — nack → redelivery → DMQ quarantine, pipeline keeps flowing |
| **Flying blind** — no record of agent-to-agent traffic | The **Observer** ("topics fly") + the A2A-flow graph — every hop is a real topic |
| **Smeared coordination** — adding an agent means editing everyone | **Beat 3** — Sanctions joins by subscription, zero changes to any other agent |
| **No recovery from a bad decision** — you can't un-ship a verdict | **Beat 4** — fix the parser + replay from the broker log; idempotency keeps it safe |

---

## Scenario A — `domestic-low`  (the happy path)

A clean, domestic, card-present transaction. Establishes the baseline.

- **Action** — **CLI:** `python scripts/inject.py --scenario domestic-low`
  · **UI:** in **Demo Driver → Beat 1**, select `domestic-low` in the dropdown → click **Inject**.
- **Check:** the lane lights Ingress → Intake → Fraud → Enrich → Decision; the
  Observer shows `intake/normalized`, `fraud/scored`, `enrich/enriched`,
  `decision/decided`.
- **Verify:** every row carries the **same `correlationId`**; low score; verdict
  chip ends in **APPROVE**. *One event in, full investigation out, decoupled hops.*

---

## Scenario B — `apac-high`  (watch it break, then survive)

A cross-border (US card / SG transaction), high-value, card-not-present txn. The
**v1 parser mis-derives `region=DOMESTIC, priority=low`**, so Decision wrongly
**APPROVEs**. This is the headline scenario and drives Beats 1, 2 and 4.

### B1 — Watch it break (optional: Beat 1, synchronous orchestrator)

Shows why orchestrator-led pipelines die in production.

- **Action** (**terminal only** — this is the slide-7 code run *outside* the mesh, so
  there's no UI button): `python -m src.orchestrator.sync_orchestrator --scenario apac-high --fail-at fraud`
- **Verify:** the chain **hangs at the fraud step** and the request dies — work and
  any spent tokens are lost, nothing recoverable. No broker, no queue, no retry.
- Run without `--fail-at` to see the same pipeline complete end-to-end (pure Python,
  no broker).

### B2 — Orchestrated over the broker, and surviving (Beat 2)

The same conductor as Beat 1 — but now an **async A2A participant** on the mesh, so
it survives what killed Beat 1.

- **Topics fly** — **CLI:** `python scripts/inject.py --scenario apac-high` · **UI:**
  pick `apac-high` → **Inject**. → the Orchestrator dispatches to each specialist and
  collects the result; every hop appears as a distinct topic in the Observer and a
  ball travelling the A2A-flow graph.
- **Kill & resume a specialist** (its work parks on the broker, nothing lost):
  - **CLI:**
    ```bash
    python scripts/inject.py --scenario apac-high --burst 10   # 10 distinct txns
    scripts/demo-op.sh kill FraudScoring
    scripts/demo-op.sh restart FraudScoring
    ```
  - **UI:** set the burst count (default 10) → **Inject burst**; then **Beat 2 → Kill
    Fraud-Scoring**, and **Restart Fraud-Scoring** to resume.
  → on the graph the Orchestrator's packet fires to **Fraud but no response returns**
  (the flow visibly stalls there); on restart it completes. *No retry code — the
  broker held everything.*
- **Kill & resume the CONDUCTOR** (the slide-25 money-moment — "its queue waits for it").
  ⚠️ **CLI only — there is no UI button for this yet** (the UI's kill/restart targets
  Fraud-Scoring):
  ```bash
  scripts/demo-op.sh kill orchestrator                          # the hub itself goes down
  python scripts/inject.py --scenario apac-high --txn TXN-XYZ   # inject while it's down
  scripts/demo-op.sh restart orchestrator                       # it drains its queue + resumes
  ```
  → while down, the task **parks on `fraudmesh/q/a2a/FraudInvestigator`** (depth > 0,
  no consumer) — *the conductor is just a participant with a mailbox* — and on restart
  it rebinds, drains, and drives the pipeline to a verdict. (Verified live: parks at
  depth > 0 while down, drains to 0 on restart.)

### B3 — The wrong verdict (sets up Beat 4)

- **Action:** ensure the parser is **v1** (**CLI:** `scripts/demo-op.sh parser v1` ·
  **UI:** **Beat 4 → Parser v1 (buggy)**), then inject `apac-high` (**CLI:**
  `python scripts/inject.py --scenario apac-high` · **UI:** pick `apac-high` → **Inject**).
- **Verify:** `decision/decided = APPROVE` (**wrong**), `parserVersion=v1` in the
  verdict meta. Leave this — Scenario B is "fixed" by replay in
  [Scenario D](#scenario-d--apac-high-replay--recover-by-native-message-replay).

---

## Scenario C — `watchlist-hit`  (add an agent live — Beat 3)

A party on the sanctions watchlist (`Dmitri Volkov` / `C-3003`). Demonstrates
adding a brand-new agent to a running system with **zero changes** to anyone else.

- **Action — bring Sanctions online** (while the rest is still running):
  **CLI:** `scripts/demo-op.sh sanctions up` · **UI:** **Beat 3 → Sanctions up**.
  → starts the Sanctions agent **and** its subscriber gateway. It simply subscribes
  to `acme/agent/*/scored/>`.
- **Check:** the Sanctions tile/card un-dims and shows **running**.
- **Action — inject a sanctioned party:** **CLI:** `python scripts/inject.py --scenario
  watchlist-hit` · **UI:** click **⚠ Sanctioned** (or pick `watchlist-hit` → **Inject**).
- **Verify:** the Observer shows `sanctions/screened`; the party shows ⚠ **SANCTIONS
  HIT**; the verdict is **DECLINE** — *"sanctions watchlist hit"* — **even though the
  fraud score is only 23** (a low-value domestic txn the score alone would APPROVE).
  That score-vs-verdict gap **is** the impact: the new agent blocks what the pipeline
  missed. **No restart, no redeploy, no producer change** — a late subscriber just
  started consuming the existing event stream (note it hangs off *Fraud's* scored
  events in the graph, not the Orchestrator — pub/sub, not orchestrated).
- **The "before/after" version** (stronger — shows the compliance *gap*): inject
  **⚠ Sanctioned** *while Sanctions is DOWN* → **APPROVE** (score 23, the sanctioned
  party slips through). Then **Sanctions up**, inject **⚠ Sanctioned** again → **DECLINE**.
  Same input, new outcome, purely because you added one subscriber. *(Verified live.)*
  ⚠️ Sanctions screens **in parallel** off the `scored` event and writes `sanctionsHit`
  to the shared record; Decision must read it before deciding. Bring Sanctions **up
  first, then inject** for a crisp result (inject in the gap and the party can slip
  through before screening lands — the eventual-consistency trade-off of choreography).
- **Teardown (optional):** **CLI:** `scripts/demo-op.sh sanctions down` · **UI:**
  **Beat 3 → down** (removes its subscriber queue so a later "up" only sees events
  from *that* join).

---

## Scenario D — `apac-high` replay  (recover by native Message Replay — Beat 4)

Fixes the wrong verdict from [Scenario B3](#b3--the-wrong-verdict-sets-up-beat-4)
by **replaying the original events** through corrected agents — no producer, no
re-publish.

- **Precondition:** you ran Scenario B3 (an `apac-high` APPROVE on `v1` exists).
- **Fix the parser and replay (verdict FLIP):**
  - **CLI:**
    ```bash
    scripts/demo-op.sh parser v2         # switch Intake to the corrected parser + restart it
    scripts/reset-broker.sh              # (optional) not needed here — DON'T if you want to keep the log
    # clear ONLY the dedup so Decision re-decides (do NOT rm the replay log):
    python -c "import sqlite3;c=sqlite3.connect('db/idempotency.db');c.execute('DELETE FROM processed');c.commit()"
    scripts/demo-op.sh replay all        # restart the ingress gateway in NATIVE replay mode
    ```
  - **UI:** **Beat 4 → v2 (fixed)** → **Beat 4 → Clear dedup ↺** → **Beat 4 → Trigger replay**.
  → The ingress consumer rebinds with the Solace Python API's
  `with_message_replay(ReplayStrategy.all_messages())`; the broker replays the
  original `acme/ops/fraud/flagged/...` events straight to it, and the **live v2
  agents reprocess** → verdict flips **APPROVE → DECLINE** (score 30→75, DOMESTIC→APAC),
  `parserVersion=v2`. *No re-publish, no separate replay queue.* **Verified live.**
  > ⚠️ **Use "Clear dedup", NOT "Reset demo", here.** Decision is idempotent on
  > `correlationId`: without clearing the dedup, the replay is **skipped** and the
  > verdict never changes (that's the trap in the screenshot). And `↻ Reset demo`
  > would clear the dedup *but also wipe the replay log* — leaving nothing to replay.
  > `Clear dedup ↺` clears only the dedup table and preserves the log.
- **Idempotency proof (the safety half):** now click **Trigger replay** *again* **without**
  clearing dedup → the replayed events carry the **same `correlationId`**, so Decision
  publishes `decision/skipped` — proof there is no double decision.
- **Stage fallback** (if replay misbehaves): `python scripts/inject.py --scenario
  apac-high` — same `correlationId`, identical observable outcome.

---

## Poison scenario — bad payload → fraud DMQ (Beat 2)

A schema-invalid payload that no agent should ever see.

- **Action:** **CLI:** `scripts/demo-op.sh poison` · **UI:** **Beat 1 → Inject poison**
  — publishes one malformed event to the ingress feed.
- **Verify:** the gateway nacks at ingress; the broker redelivers up to
  `max_redelivery` (5), then the message **parks in the fraud-scoped DMQ
  `acme/q/dmq/fraud`** — inspect it in the Solace broker UI / SEMP queue browser
  (the console's own Broker-vitals panel was removed). The system keeps flowing —
  no agent sees it, nothing crashes.

---

## Stop / reset

- **Reset state between runs (keep everything running)** — **UI:** click **↻ Reset demo**
  (top-right) — a **full reset**: clears feed + counters + server state (idempotency +
  record store) **and** purges the broker DMQs + resets the replay log, leaving the live
  agents/queues running. **CLI equivalent:** `rm -f db/idempotency.db db/record_store.db`
  (dedup/records) **+** `scripts/reset-broker.sh` (purge DMQs + reset replay log). Deleting
  the DBs under a running agent breaks its handle — stop first or restart after.
- **Full teardown** — **CLI only:**
  ```bash
  scripts/stop-all.sh                                  # stop all agents + gateway + dashboard
  rm -f db/idempotency.db db/record_store.db       # reset dedup + canonical records
  ```
  To also retire Sanctions and its queue: `scripts/demo-op.sh sanctions down` (**UI:**
  **Beat 3 → down**).

---

## Offline verification (no broker, no model)

Confirm the deterministic core anytime:

```bash
python -m pytest tests/ -q                                         # parser bug, score flip, idempotency
python -m src.orchestrator.sync_orchestrator --scenario apac-high  # full pipeline, pure Python
```

---

## Acceptance criteria (spec IDs) — where to see each

| ID | What | Where |
|---|---|---|
| G0 | Discovery without a model | run-all → console pipeline tiles show **running** |
| G1 | Happy path, one correlationId end to end | Scenario A / B Observer feed |
| G2 | Topics fly (distinct topic per hop) | Observer feed topic strings + graph balls |
| G3 | Kill & resume parks then drains | Scenario B2 — graph flow stalls at killed agent; broker UI/SEMP shows `fraudmesh/q/a2a/*` depth climb→drain |
| G4 | Zero-touch observability (late subscriber) | open a 2nd console tab mid-run |
| G5 | Add an agent live | Scenario C — **Beat 3 → Sanctions up** (or `demo-op.sh sanctions up`) |
| G6 | Poison → fraud DMQ `acme/q/dmq/fraud` | Poison scenario — inspect DMQ in the Solace broker UI / SEMP |
| G7 | Idempotency `decision/skipped` | Scenario D — replay without resetting idempotency.db |
| G8 | Real broker replay flips the verdict | Scenario D — **Beat 4 → v2 (fixed) + Trigger replay** (or `parser v2` + `replay all`) |
| G9 | Decoupled dashboard | close the console — pipeline keeps running |
| G10 | Beat 1 sync orchestrator hangs on failure | Scenario B1 — `--fail-at fraud` |
