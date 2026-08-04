# The Beats - What These Demos Prove

> **"Your AI Agent Demo Works. Production Won't."**
>
> One agentic fraud investigation, built TWICE with the same five agents, the
> same tools and the same LLM, both fully A2A-standard-compliant. The only
> difference is the wire between the agents - and that one difference decides
> whether the system survives production. Four beats, each a production failure
> mode: run each beat on the **Direct Calls** stream first and watch it break,
> then run the same beat on the **Event-Driven** stream and watch it survive.

**The flow (identical in both streams):** a flagged transaction reaches an
orchestrator agent (`OrchestratorAgent` in Direct Calls, `FraudInvestigator`
on the mesh), which drives four specialists in strict order - Intake
(normalize, versioned parser) → Fraud-Scoring (score) → Enrichment (customer
history) → Decision (APPROVE / REVIEW / DECLINE, idempotent). A Sanctions agent
screens the transacting party. One `correlationId` travels every hop.

**Getting started:** `scripts/start-all.sh` from the repo root brings up both
streams (or `event`/`direct` for one). Consoles: Direct-Call at
`http://localhost:8003`, Event-Driven (Mesh) at `http://localhost:8002`; each
console's header has a mode switch that jumps to the other. Every tile, beat
label and button carries a `?` explainer. The 🗑 button in the Observer panel
clears both the feed and the flow pane; **↻ Reset demo** clears the stream's
whole demo state (records, dedup, and in the mesh's case the broker DMQs and
replay log; in the direct case the telemetry backlog and the producer's
remembered last transaction).

---

# Stream 1 - Direct Calls (`direct-call/`, console :8003)

Point-to-point wiring: each agent is an A2A HTTP endpoint (AgentCard +
JSON-RPC `message/send`) on a fixed port the caller must know up front. The
Orchestrator makes sequential BLOCKING HTTP calls. There is no broker, no
queue, no event log. The flow pane is a live **sequence diagram**: one lifeline
per participant, one row per call leg, a gold activation bar showing how long
the producer's single blocking call is held open.

## Beat D1 - Inject: the demo that works (and what it already costs)

**What is being tested.** The happy path: a complete investigation over
standards-compliant direct A2A calls - and the price of synchronous wiring
even when nothing fails: the caller is held hostage for the whole chain.

**How to run it.** Pick a scenario (`apac-high` cross-border, the fixture
Beat 4 depends on / `domestic-low` the ordinary happy path) and click
**Inject** - the dropdown makes injects deterministic and reproducible. Also
try **🎲 Random** (varied risk tiers), **⚠ Sanctioned** (the watchlist-hit
fixture, used in Beat 3), **Inject burst** (N producer calls at once, each
blocking its own thread) and **Inject poison** (a malformed event).

**What to expect.** The Producer tile flips to "BLOCKED waiting" and the gold
bar grows on the Orchestrator's lifeline for the full run (roughly 25-35
seconds of LLM work); call ▸ and return ◂ rows draw per hop with timings; the
verdict chip lands when the producer's call finally returns. Poison is the
eye-opener: it REACHES the Orchestrator and Intake, burns real LLM calls, and
ends in `PIPELINE BROKEN at Intake` - there is no ingress quarantine, so every
caller must fend for itself.

**Takeaway.** It works - this is the demo everyone ships. But the producer is
synchronously coupled to five LLM round-trips, and bad input walks straight
into the agents. A2A compliance buys interoperability, not resilience.

**Talking points.**
- Same five agents, same tools, same LLM, same A2A standard - the ONLY thing I changed is the wire between them.
- One transaction = one HTTP call that holds the producer hostage for the whole investigation. Watch the gold bar: that is a caller's thread, blocked, for ~30 seconds of LLM work.
- The sequence diagram is the honest picture of RPC: private calls in strict order, invisible to everyone but the two parties on each arrow.
- Poison walked straight into the agents and billed us LLM tokens before failing - there is no gatekeeper. Every caller must fend for itself.
- This is the demo that works on your laptop. Production starts in Beat 2.

## Beat D2 - Kill an agent: the chain breaks, work is lost

**What is being tested.** Crash behavior. With no queue anywhere, what happens
to in-flight work when one process dies - and what does "recovery" mean?

**How to run it.** Click **Kill Fraud-Scoring**, then Inject. Then **Restart
Fraud-Scoring** and inject again. For the deeper cut, click **Kill the HUB ☠**
(the Orchestrator itself), inject, then **restart hub**.

**What to expect.** With Fraud-Scoring dead, the sequence diagram draws a red
arrow that dies mid-flight with a ✖; the feed prints
`PIPELINE BROKEN at FraudScoring: connection refused`; the verdict chip reads
**LOST**. After the restart, new injects work - but nothing that failed comes
back. With the HUB dead, the producer's own call fails at the very first hop.

**Takeaway.** A crash is a loss, not a pause: the in-flight investigation
lived only in a dead process's memory and open sockets. The synchronous hub of
waiting is also the single point of failure. Any retry, timeout or
circuit-breaker logic would be code YOU write into every caller.

**Talking points.**
- One dead process and every in-flight investigation that needs it dies with a connection error. The verdict chip literally says LOST.
- Restart heals the ENDPOINT, not the WORK. What was in flight stays lost - there was no queue anywhere holding it.
- Kill the hub and it gets worse: even the producer's own call fails at hop one. The hub of waiting is also the single point of failure.
- Nothing here retried, timed out gracefully, or failed over - because all of that would be code you have to write, in every caller, and keep correct forever.

## Beat D3 - Adding an agent means redeploying the caller

**What is being tested.** Extensibility. In point-to-point wiring nothing can
"just listen" - a new capability must be CALLED by someone, and that someone
must be edited and redeployed.

**How to run it.** With Sanctions unwired (the default), click **⚠ Sanctioned**
→ note the verdict. Then click **Wire Sanctions in** and watch the tiles.
Click **⚠ Sanctioned** again.

**What to expect.** Unwired: the sanctioned party (Dmitri Volkov, C-3003)
**APPROVEs** - the fraud score alone (23) clears him and no screener ever runs.
"Wire Sanctions in" starts the Sanctions server AND redeploys the Orchestrator
with a new tool and prompt step - its tile visibly bounces stopped → running.
Now the same inject → **DECLINE: sanctions watchlist hit**.

**Takeaway.** The new outcome cost a restart of the live hub. Every future
capability (audit, analytics, a second screener) costs another edit to the
Orchestrator. Compliance gaps stay open until the next deploy window.

**Talking points.**
- In RPC, nothing can just LISTEN. A new capability only exists if some caller is edited to call it.
- You just watched a sanctioned party get APPROVED - not because screening failed, but because screening was never in the call path.
- "Wire Sanctions in" is honest about the cost: new tool, new prompt step, and a RESTART of the live hub. Watch the Orchestrator tile bounce.
- Every future capability - audit, analytics, a second screener - is another edit to the hub. Change one thing, touch everything.
- And the compliance gap stays open until your next deploy window.

## Beat D4 - Fix the bug… and discover there is no replay

**What is being tested.** Recoverability. A bug shipped a wrong verdict; the
code is fixed; can the decision be corrected? Direct calls leave no event log,
so what does recovery actually take?

**How to run it.** 1) **Parser v1 (buggy)** → Inject `apac-high` → wrong
**APPROVE** (score 30, mis-tagged DOMESTIC). 2) **v2 (fixed)**. 3) **Trigger
replay?** - read the answer. 4) **Producer re-send ↩** - the chain re-runs and
Decision **SKIPs**. 5) **Clear dedup ↺**, then **Producer re-send ↩** again.

**What to expect.** Step 3 answers *REPLAY IS IMPOSSIBLE: direct HTTP calls
leave no event log* - the original event evaporated when its request completed.
Step 4 is the subtle one: the re-send (same txnId, same correlationId) re-runs
EVERY hop, burning LLM calls, and then Decision refuses to re-decide
(idempotency) - the wrong APPROVE still stands. Only after clearing dedup does
the re-send finally land **DECLINE** (score 75, APAC).

**Takeaway.** Count what recovery required: the producer STILL having the
original event (pure luck), two full re-processing runs, and manual dedup
surgery. Idempotency without an event log is a seatbelt without a car.

**Talking points.**
- We shipped a bug, and the bug shipped a wrong APPROVE. The fix deployed cleanly - and the wrong verdict is STILL standing.
- Replay is not missing here; it is IMPOSSIBLE. The original event lived inside one HTTP request and evaporated when it completed.
- The only way out is the producer re-sending - which assumes the producer still has the event. That is luck, not architecture.
- First re-send: every hop re-runs, real LLM money burns, and then idempotency correctly refuses the re-decision. Your own safety guard is now fighting your recovery.
- Clear dedup by hand, re-send AGAIN, and only then does it flip. Total bill: producer luck + two full re-runs + dedup surgery.
- Idempotency without an event log is a seatbelt without a car.

## Throughout - Observability is bolt-on (and load-bearing)

The Direct-Call Console only sees anything because every agent was
hand-instrumented to POST each hop and business event to it. Close the console
and the pipeline keeps running, but every event becomes invisible and is gone
for good - nothing retains it, and nothing else can ever subscribe to it.

**Talking points.**
- Everything you just watched exists because I hand-instrumented every agent to report to this one console.
- Close this tab and the system goes dark - and those events are gone forever. Nothing retains them.
- Observability here is one more thing you must build, deploy and keep alive. Hold that thought for the mesh.

---

# Stream 2 - Event-Driven (`event-driven/`, console :8002)

The same conductor and specialists as first-class participants on **Solace
Agent Mesh**: every A2A delegation travels the broker on topics, each agent has
a durable A2A queue (its mailbox), ingress is guarded by a gateway with a
dead-message queue, and the broker keeps a replay log of the original flagged
events. The flow pane is a topology graph animated by real broker traffic.

## Beat E1 - Inject: same demo, decoupled substrate

**What is being tested.** The identical happy path with the wire swapped:
publish-and-forget for the producer, async A2A delegation between agents.

**How to run it.** Same buttons: scenario + **Inject** (also 🎲 Random,
⚠ Sanctioned, burst, poison). Inject publishes the event to
`acme/ops/fraud/flagged/...` over MQTT, like any real producer would.

**What to expect.** The producer is free the instant it publishes. "Topics
fly" in the Observer: every hop is a distinct, subscribable topic. Packets
animate the hub-and-spoke round trips (Orchestrator ⇄ each specialist); the
verdict chip lands the same way as in Stream 1 - same agents, same LLM, same
answer.

**Takeaway.** Choreography does not mean "no orchestrator". Same conductor,
different substrate: it stopped being the synchronous hub of waiting.

**Talking points.**
- Same conductor, same specialists, same LLM - now they meet on a broker instead of holding each other's sockets open.
- The producer publishes and is FREE, instantly. Nobody in this system waits on anybody.
- Topics fly: every hop is a real, named, subscribable event - not a private call between two parties.
- Same input, same verdict as the direct stream. Correctness did not change. Survivability is about to.
- Choreography ≠ no orchestrator. The conductor is still here - it just stopped being the hub of waiting.

## Beat E2 - Crash ≠ loss

**What is being tested.** The same crash as Beat D2 - but now every agent has
a durable queue holding its work.

**How to run it.** **Inject burst** (10), then **Kill Fraud-Scoring**
mid-burst, wait a beat, then **Restart Fraud-Scoring**. Try **Inject poison**
any time. (CLI deeper cut: `scripts/demo-op.sh kill orchestrator` - even the
conductor's in-flight task parks on its own queue and resumes on restart.)

**What to expect.** On kill, the flow visibly stalls at Fraud-Scoring while
its A2A queue depth climbs - the work is parked on the broker, not lost. (The
depth number itself is best shown in Solace Broker Manager or `/api/vitals`;
the console shows the stall and the running/stopped status.) On
restart it rebinds, drains the backlog and catches up; every burst transaction
still gets its verdict. Poison never reaches an agent: the gateway nacks it,
the broker redelivers 5 times, then quarantines it in the fraud DMQ
(`acme/q/dmq/fraud`) while the pipeline keeps flowing.

**Takeaway.** Durable queues turn crashes into pauses and bad messages into
quarantine. There is zero retry code in any agent - the broker held everything.

**Talking points.**
- Same kill as the direct stream - watch what does NOT happen: nothing is lost.
- The flow pauses at the dead agent while its queue depth climbs. The work is parked on the broker, waiting.
- Restart, and it drains the backlog and catches up. Every transaction still gets its verdict.
- There is ZERO retry code in these agents. The queue IS the retry logic.
- Even the conductor is just a participant with a mailbox: kill the orchestrator and its task waits for it.
- Poison never touches an agent: nack, five redeliveries, dead-letter queue. Quarantine, not outage.
- Crash ≠ loss. A crash here is a pause.

## Beat E3 - Add an agent to a live system

**What is being tested.** Extensibility via pub/sub: can a new capability join
a RUNNING system without touching anything else?

**How to run it.** With Sanctions down, **⚠ Sanctioned** → note the verdict.
Click **Sanctions up** - note that nothing else restarts. **⚠ Sanctioned**
again.

**What to expect.** Down: the sanctioned party **APPROVEs** (score 23 alone
clears him - the same gap as Stream 1). Up: Sanctions simply subscribes to the
existing `acme/agent/*/scored/>` stream, its tile un-dims, and the same inject
now ends **DECLINE: sanctions hit** - a regulatory override the fraud score
alone would never produce.

**Takeaway.** Same input, new outcome, purely because one subscriber joined.
No producer change, no orchestrator edit, no redeploy - new agents subscribe,
they don't integrate.

**Talking points.**
- Sanctions joins a RUNNING system by subscribing to a stream that already exists. Nothing else even notices.
- No producer change. No orchestrator edit. No restart of anything else. Compare that to the redeploy you just watched in the direct stream.
- Same sanctioned inject, opposite outcome - APPROVE became DECLINE purely because one subscriber appeared.
- This is the regulatory override the fraud score alone would never produce, added with zero coordination cost.
- New agents subscribe. They don't integrate.

## Beat E4 - Un-ship a bad decision

**What is being tested.** Recoverability with an event log: the broker
retained the ORIGINAL flagged events, so fixed logic can re-process history.

**How to run it.** 1) **Parser v1 (buggy)** → Inject `apac-high` → wrong
**APPROVE** (score 30, DOMESTIC). 2) **v2 (fixed)**. 3) **Clear dedup ↺**.
4) **Trigger replay** - native Solace Message Replay rebinds the ingress
consumer and the broker replays the original events. 5) Optional proof: click
**Trigger replay** again WITHOUT clearing dedup.

**What to expect.** The replayed original re-processes through the live v2
agents and the verdict FLIPS: APPROVE·30·v1·DOMESTIC → **DECLINE·75·v2·APAC**,
with no producer involvement whatsoever. The second replay prints
`decision/skipped` - idempotency guarantees replaying is always safe, never a
double decision.

**Takeaway.** The broker's event log is the recovery mechanism: fix the code,
replay the events. Compare with Beat D4's producer-dependent, two-runs-plus-
surgery recovery - here it was one button.

**Talking points.**
- Same shipped bug, same wrong APPROVE - but this time the broker KEPT the original events.
- Fix the parser, clear dedup, press replay: the broker rewinds history through the corrected logic. This is native Solace Message Replay, not glue code.
- The verdict flips: APPROVE, score 30, DOMESTIC becomes DECLINE, score 75, APAC - on the SAME correlationId, with zero producer involvement.
- Press replay again without clearing dedup: skipped. Replaying is always safe - idempotency guarantees no double decision.
- In the direct stream this exact scenario ended with "the wrong verdict stands". Here it ended with one button.
- Your event log is your recovery mechanism. Fix the code, replay the events.

## Throughout - Never fly blind (for free)

The Mesh Console is a **pure observer**: a late subscriber on `acme/agent/#`
over MQTT/WebSocket. Every agent-to-agent hop is a real topic that anything can
watch, animate or attach to mid-run - close the console and the pipeline does
not notice. Contrast Stream 1, where observability had to be hand-built into
every agent and dies with the console.

**Talking points.**
- This console is just a late subscriber. It wrote no instrumentation into any agent.
- Close it, reopen it mid-run - the pipeline never notices. It is not in anyone's critical path.
- Remember the direct stream: there, observability was bolt-on and load-bearing. Here it is a free subscription.
- Anything else can tap the same streams tomorrow - an auditor, a dashboard, a data lake - without asking anyone's permission.

---

# Summary

| Beat | Production failure it exposes | Direct Calls (what breaks) | Event-Driven (why it survives) |
|---|---|---|---|
| 1 | Synchronous coupling / hub of waiting | Producer BLOCKED for the whole chain; poison reaches agents | Publish-and-forget; poison dead-lettered at ingress |
| 2 | Lost work on crash | Chain snaps, verdict LOST; the hub is a single point of failure | Work parks on durable queues, drains on restart |
| 3 | Change one thing, touch everything | New capability = edit + redeploy the live hub | New agents subscribe to existing streams |
| 4 | Un-recoverable bad decisions | No event log: replay impossible; recovery = producer re-send + dedup surgery | Fix the code, replay the original events; idempotent |
| ∞ | Flying blind | Bolt-on telemetry, load-bearing console | Observability is a free subscription |
