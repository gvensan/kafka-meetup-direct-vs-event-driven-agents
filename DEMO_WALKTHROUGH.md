# Demo Walkthrough - "Your AI Agent Demo Works. Production Won't."

A follow-along script for the full two-stream demo. Each beat has four parts:
**SAY** (your line), **DO** (exact clicks), **SEE** (what must appear on
screen), **LAND** (the closing line). Total stage time: ~25 minutes.
Every LLM chain takes ~25-35 seconds; the SAY lines are written to fill that
time.

---

## 0. Pre-flight (10 minutes before you go on)

1. Broker container running (`docker ps` shows `pubSubStandardSingleNode`).
2. From the repo root: `scripts/start-all.sh` (both streams). Wait ~15 s.
3. Open THREE browser tabs:
   - Tab A: `http://localhost:8003` (Direct-Call Console)
   - Tab B: `http://localhost:8002` (Mesh Console)
   - Tab C (optional but recommended): Solace Broker Manager
     `http://localhost:8080` (admin/admin) → Queues view. Used twice in Act 2.
4. Hard-refresh (Cmd+Shift+R) tabs A and B once.
5. Check starting state:
   - Tab A: all five tiles "running", Sanctions dim "not wired", parser badge
     will read v2 after the first inject.
   - Tab B: all tiles "running", Sanctions "not joined".
6. Click **↻ Reset demo** on BOTH consoles (clean counters, clean state,
   fresh replay log on the mesh).
7. One warm-up inject on each console (any scenario), wait for the verdict,
   then **↻ Reset demo** again on both. This warms the LLM path so your first
   on-stage inject is not the slowest one.
8. Leave Tab A (Direct Calls) on screen. You open here.

**Contingency card (keep in reach):**
- A chain looks stuck for >2 min → just inject again; the stuck one times out
  harmlessly. Do NOT kill anything mid-recovery.
- A tile flickers oddly → hard-refresh the tab; counters restart from zero
  (history stays in the feed).
- Mesh Beat 3 only: bring Sanctions up BEFORE injecting the sanctioned txn
  (screening runs in parallel with the chain; give it a head start).

---

## 1. Opening (60 seconds, Tab A on screen)

**SAY:** "Everyone in this room has seen an AI agent demo that works. Five
agents, an orchestrator, a happy path, applause. I built that demo. Twice.
Same five agents, same tools, same LLM, and both fully compliant with the A2A
standard. The ONLY thing that differs between the two is the wire between the
agents. Tonight I'm going to break the first one, four different ways - and
then run the exact same four failures on the second one. The wire decides
which system survives."

Point at the header: "Two consoles, one switch. We start on Direct Calls -
point-to-point A2A over HTTP. Every tile is an agent with a hardcoded port.
Those chain links between the tiles? They're load-bearing."

---

# ACT 1 - Direct Calls (Tab A, ~11 minutes)

## Beat D1 - The demo that works (2.5 min)

**SAY:** "Beat one: the demo that works. A flagged transaction: cross-border,
$4,200, card not present, new account. Watch the Producer tile."

**DO:**
1. Scenario dropdown = `apac-high`.
2. Click **Inject**.

**SEE (during the ~30 s run - narrate it):**
- Producer tile: "⏳ BLOCKED waiting". Orchestrator sub-line: "⏳ 1 in flight".
- Sequence diagram: gold bar growing on the Orchestrator lifeline; one
  call ▸ / return ◂ row per hop with timings (~3-6 s each).
- Tiles tick 1 by 1: Intake (v2), Fraud (score 75), Enrichment, Decision.
- Verdict chip: **DECLINE** · score 75 · APAC/high · parser v2.

**SAY (while it runs):** "That gold bar is a caller's thread, blocked. The
producer sent ONE HTTP call and it will not return until four LLM round-trips
finish. This sequence diagram is the honest picture of RPC: private calls, in
strict order, visible only to the two parties on each arrow."

**DO:** 3. Click **Inject poison**.

**SEE:** the chain starts, then the producer's call comes back with
`PIPELINE BROKEN at Intake` - no verdict, but LLM calls were made.

**LAND:** "The garbage got BILLED before it failed. There is no gatekeeper in
point-to-point wiring - every caller fends for itself. This is the demo that
works on your laptop. Production starts now."

## Beat D2 - Kill an agent: the chain breaks (2.5 min)

**SAY:** "Beat two. In production, processes die. Let's kill exactly one."

**DO:**
1. Click **Kill Fraud-Scoring**. (Fraud tile → stopped.)
2. Click **Inject**.

**SEE (within ~10 s):** sequence diagram draws a red arrow that dies
mid-flight with a ✖; feed prints
`PIPELINE BROKEN at FraudScoring: connection refused`; verdict chip = **LOST**;
Orchestrator sub-line "✖ 1 lost".

**SAY:** "One dead process, and the whole investigation died with a connection
error. Now watch what a restart does NOT do."

**DO:**
3. Click **Restart Fraud-Scoring**. (Tile → running.)
4. Click **Inject** again → this one completes normally.

**SAY:** "Restart heals the ENDPOINT, not the WORK. The lost investigation is
still lost - no queue anywhere was holding it. And it gets worse:"

**DO:**
5. Click **Kill the HUB ☠**, then **Inject**.

**SEE:** the producer's OWN call fails at hop one -
`LOST: producer call failed ... connection refused`.

**DO:** 6. Click **restart hub**.

**LAND:** "The hub of waiting is also the single point of failure. And notice:
nothing here retried or failed over - because all of that would be code YOU
write, in every caller, and keep correct forever."

## Beat D3 - Adding an agent = redeploying the caller (2.5 min)

**SAY:** "Beat three: compliance calls. We need sanctions screening. First,
watch what happens WITHOUT it."

**DO:** 1. Click **⚠ Sanctioned**.

**SEE (~30 s):** full chain runs; verdict = **APPROVE** for Dmitri Volkov
(C-3003), fraud score 23.

**SAY:** "A sanctioned party just sailed through - not because screening
failed, but because screening was never in the call path. In RPC, nothing can
just LISTEN. A screener only exists if some caller is edited to call it. So
let's pay that price, live:"

**DO:** 2. Click **Wire Sanctions in**. Point at the Orchestrator tile.

**SEE:** Sanctions server starts AND the Orchestrator tile bounces
stopped → running - a REDEPLOY of the live hub. Sanctions tile un-dims.

**DO:** 3. Click **⚠ Sanctioned** again.

**SEE (~35 s):** chain now includes a Sanctions hop; verdict =
**DECLINE: sanctions watchlist hit**.

**LAND:** "Same input, new outcome - and it cost a restart of the hub. Every
future capability - audit, analytics, a second screener - is another edit to
the orchestrator. Change one thing, touch everything. And the compliance gap
stayed open until our deploy window."

## Beat D4 - Fix the bug… and discover there is no replay (3.5 min)

**SAY:** "Beat four, the one that ends careers. We're going to ship a bug."

**DO:**
1. Click **Parser v1 (buggy)**. (Intake restarts; badge shows v1.)
2. Scenario = `apac-high`, click **Inject**.

**SEE (~30 s; add ~5 s per chain in this beat since Sanctions is still wired
in from D3 and screens each run - all clear, no hits):** verdict =
**APPROVE** · score 30 · DOMESTIC · parser v1.

**SAY:** "The v1 parser is blind to cross-border risk, so a genuinely
dangerous transaction just got APPROVED and tagged DOMESTIC. In the real world
this is the moment the postmortem starts. So we fix the code:"

**DO:**
3. Click **v2 (fixed)**.
4. Click **Trigger replay?** and READ THE MODAL out loud.

**SEE:** "REPLAY IS IMPOSSIBLE: direct HTTP calls leave no event log…"

**SAY:** "Replay isn't missing from the product - it's missing from the
ARCHITECTURE. The original event lived inside one HTTP request and evaporated
when it completed. Our only hope is that the producer still HAS that
transaction and can re-send it. That's luck, not architecture. Let's get
lucky:"

**DO:** 5. Click **Producer re-send ↩**.

**SEE (~30 s):** the WHOLE chain re-runs (real LLM spend), and Decision
answers **skipped** - the wrong APPROVE still stands.

**SAY:** "Beautiful. Our own idempotency guard - the thing protecting us from
double decisions - is now fighting our recovery. So we do surgery:"

**DO:**
6. Click **Clear dedup ↺**.
7. Click **Producer re-send ↩** again.

**SEE (~30 s):** verdict finally flips to **DECLINE** · score 75 · APAC.

**LAND:** "Count the bill: the producer happened to still have the event, we
burned TWO full re-processing runs, and we hand-edited the dedup table.
Idempotency without an event log is a seatbelt without a car. Remember this
transaction - you're going to see it again."

**Transition - DO:** click **⚡ Event-Driven** in the header.

**SAY:** "Same five agents. Same tools. Same LLM. One change: the wire is now
a Solace event mesh. Every agent has a durable queue - a mailbox - and every
hop is a topic."

---

# ACT 2 - Event-Driven (Tab B, ~11 minutes)

## Beat E1 - Same demo, decoupled substrate (2 min)

**DO:**
1. Scenario = `apac-high`, click **Inject**.

**SEE:** Producer publishes and is instantly free; "topics fly" in the
Observer (a named topic per hop: `acme/agent/intake/normalized/...`,
`.../fraud/scored/...`); packets animate FraudInvestigator ⇄ each specialist;
verdict = **DECLINE** · 75 · APAC · v2. Same answer as Stream 1.

**SAY (while it runs):** "The producer published one event and walked away -
nobody in this system waits on anybody. Every hop you see is a real,
subscribable topic, not a private call. And note the conductor is still here -
the FraudInvestigator drives the same four specialists. Choreography doesn't
mean no orchestrator; it means the orchestrator stopped being the synchronous
hub of waiting."

**LAND:** "Same input, same verdict as before. Correctness didn't change.
Survivability is about to."

## Beat E2 - Crash ≠ loss (3 min)

**SAY:** "Same kill as before. Watch what does NOT happen."

**DO:**
1. Burst count = 10, click **Inject burst**.
2. Immediately click **Kill Fraud-Scoring**.
3. (Tab C moment, optional) Broker Manager → Queues →
   `fraudmesh/q/a2a/FraudScoring` - depth climbing.

**SEE:** flow visibly stalls at the Fraud node; Fraud tile → stopped; nothing
errors, nothing is lost - the work is parked.

**SAY:** "Ten transactions in flight, the scorer is dead, and the verdict
count is paused - not broken. The work is sitting on that agent's durable
queue. There is ZERO retry code in these agents. The queue IS the retry
logic."

**DO:** 4. Click **Restart Fraud-Scoring**.

**SEE:** it rebinds, the backlog drains, verdicts land for ALL ten
transactions.

**DO:** 5. Click **Inject poison**.

**SEE:** ONE ingress row in the Observer, then silence. (Tab C: queue
`acme/q/dmq/fraud` depth = 1.)

**LAND:** "The poison never met an agent. Nacked at the gateway, redelivered
five times, quarantined in the dead-message queue - and the pipeline kept
flowing. Crashes became pauses; bad messages became quarantine. In Stream 1
this exact kill said LOST."

## Beat E3 - Add an agent to a LIVE system (2.5 min)

**SAY:** "Compliance again. Last time this cost us a redeploy of the hub.
Watch the same requirement land here."

**DO:**
1. Click **⚠ Sanctioned** (Sanctions still down).

**SEE (~30 s):** **APPROVE** - same gap as Stream 1, score 23 clears him.

**DO:**
2. Click **Sanctions up**. Point out: NOTHING else restarts - no producer
   change, no FraudInvestigator edit, no deploy. It simply subscribes to the
   scored-event stream that already exists.
3. Wait ~5 s, then click **⚠ Sanctioned** again.

**SEE (~35 s):** Sanctions tile joins and screens; verdict =
**DECLINE: sanctions hit**.

**LAND:** "Same input, opposite outcome, purely because one subscriber
appeared. New agents SUBSCRIBE - they don't integrate. That's the difference
between adding a capability and scheduling a deploy window."

## Beat E4 - Un-ship a bad decision (3.5 min)

**SAY:** "And now the career-ender, on the mesh. Same bug, same wrong
verdict - but this time the broker KEPT the original events."

**DO:**
1. Click **Parser v1 (buggy)**.
2. Scenario = `apac-high`, click **Inject**.

**SEE (~30 s):** **APPROVE** · 30 · DOMESTIC · v1. (Same wrong verdict as D4.)

**DO:**
3. Click **v2 (fixed)**.
4. Click **Clear dedup ↺** (one click - allow the re-decision).
5. Click **Trigger replay**.

**SAY (while replay runs):** "This is native Solace Message Replay - no glue
code. The broker is rewinding the ORIGINAL flagged event - not a copy, not a
re-send - through the corrected logic. The producer is not involved. The
producer doesn't even know this is happening."

**SEE (~40 s):** the same correlationId re-processes; verdict FLIPS to
**DECLINE** · 75 · APAC · v2.

**DO:** 6. Click **Trigger replay** again (do NOT clear dedup).

**SEE:** `decision/skipped` in the feed - no double decision.

**LAND:** "In Stream 1 this scenario ended with 'the wrong verdict stands
unless the producer bails you out' - two re-runs and dedup surgery. Here it
was one button, and replaying is ALWAYS safe. Fix the code. Replay the
events."

---

## 3. Closing (60 seconds)

**SAY:** "Four beats, twice. Same agents, same LLM, same A2A standard - and
one of these systems lost work, blocked its callers, needed a redeploy to add
a screener, and couldn't take back a bad decision. The other one paused,
quarantined, subscribed, and replayed. Nothing I showed you was retry code,
orchestration glue, or observability instrumentation - on the mesh, the
substrate did all of it. Your agent demo already works. The wire decides
whether production does. One more thing -" (close the Mesh Console tab, then
reopen it) "- the pipeline didn't notice. This console is just a subscriber.
On Stream 1, closing the console makes the system permanently invisible.
Observability, like everything else tonight, is either code you write or a
property of the substrate. Choose the substrate."

---

## Appendix A - Timing budget

| Segment | Time |
|---|---|
| Opening | 1 min |
| D1 / D2 / D3 / D4 | 2.5 / 2.5 / 2.5 / 3.5 min |
| Switch + E1 | 2.5 min |
| E2 / E3 / E4 | 3 / 2.5 / 3.5 min |
| Closing | 1 min |
| **Total** | **~25 min** |

Trim targets if running long: drop the D2 hub-kill (steps 5-6), drop the E2
burst (kill with a single inject in flight), drop E4 step 6 (the second
replay).

## Appendix B - If something goes wrong

| Symptom | Do this |
|---|---|
| Chain stuck >2 min, no verdict | Inject again and keep talking; the stuck call times out on its own. Never kill/restart mid-recovery. |
| Tile status flickers stopped during a run | Ignore once (probe debounce recovers in ~6 s); it never flickers twice. |
| Mesh sanctioned inject APPROVEs with Sanctions up | Screening lost the race (rare). Say "eventual consistency - watch it catch the next one" and inject ⚠ Sanctioned again. |
| Console looks stale / weird counts | Hard-refresh (Cmd+Shift+R). Counters restart at zero; history remains in the feed. |
| Direct re-send button errors "nothing to re-send" | You Reset after injecting. Re-run D4 from step 1 (Parser v1 → Inject). |
| Clear dedup says "database is locked" | Root-caused and fixed (idempotency store now rolls back failed claims); if it ever reappears, click **Restart** on Decision (`demo-op.sh restart Decision`) and re-click Clear dedup. |
| Need a clean slate mid-demo | **↻ Reset demo** on that console. Mesh note: Reset also wipes the replay log, so only events injected AFTER it can be replayed - never Reset between E4 steps. |

## Appendix C - The one rule per stream

- Direct Calls: NEVER kill anything while a chain you care about is in
  flight, unless losing it IS the demo.
- Mesh: NEVER click Reset between injecting the wrong verdict and triggering
  replay (it wipes the replay log). Clear dedup is the safe button; Reset is
  the nuclear one.
