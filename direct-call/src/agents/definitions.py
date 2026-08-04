"""Agent definitions for the DIRECT-CALL demo.

Same five specialists as the event-driven demo, same LLM, same tools (the
copies under ``src/tools`` are identical business logic). The only difference
is the substrate: each agent is served as a standalone A2A HTTP endpoint
(``to_a2a``), and the OrchestratorAgent reaches its peers with BLOCKING
point-to-point ``message/send`` calls instead of durable broker queues.

That one difference is the whole demo:
* a killed specialist = connection refused = the chain breaks and the
  in-flight investigation is lost (no queue to park it on);
* adding Sanctions means EDITING THIS FILE's wiring (SANCTIONS_WIRED) and
  restarting the orchestrator, instead of a new subscriber just joining;
* there is no event log, so a bad verdict can never be replayed away.
"""

from __future__ import annotations

import os
import time
from typing import Any, Dict

from google.adk.agents import Agent

from .. import telemetry
from ..a2a_http import AgentCallError, AgentUnreachable, send_text
from ..tools.decide import decide
from ..tools.enrich_customer import enrich_customer
from ..tools.normalize_transaction import normalize_transaction
from ..tools.precheck_rules import precheck_rules
from ..tools.score_fraud import score_fraud
from ..tools.screen_party import screen_party

# --- static point-to-point wiring (the coupling IS the story) ----------------
HOST = os.environ.get("DIRECT_HOST", "127.0.0.1")

AGENT_PORTS: Dict[str, int] = {
    "OrchestratorAgent": int(os.environ.get("DIRECT_ORCH_PORT", "9101")),
    "Intake": int(os.environ.get("DIRECT_INTAKE_PORT", "9102")),
    "FraudScoring": int(os.environ.get("DIRECT_FRAUD_PORT", "9103")),
    "Enrichment": int(os.environ.get("DIRECT_ENRICH_PORT", "9104")),
    "Decision": int(os.environ.get("DIRECT_DECISION_PORT", "9105")),
    "Sanctions": int(os.environ.get("DIRECT_SANCTIONS_PORT", "9106")),
}

AGENT_URLS: Dict[str, str] = {name: f"http://{HOST}:{port}" for name, port in AGENT_PORTS.items()}

# One blocking HTTP call per hop. While a peer works, the orchestrator's request
# thread just WAITS (Beat 1's hub of waiting).
REQUEST_TIMEOUT = float(os.environ.get("DIRECT_A2A_TIMEOUT", "300"))

SANCTIONS_WIRED = os.environ.get("SANCTIONS_WIRED", "false").lower() in ("1", "true", "yes")


def _build_model():
    from google.adk.models.lite_llm import LiteLlm

    return LiteLlm(
        model=os.environ.get("LLM_SERVICE_PLANNING_MODEL_NAME", "anthropic/claude-haiku-4-5"),
        api_base=os.environ.get("LLM_SERVICE_ENDPOINT") or None,
        api_key=os.environ.get("LLM_SERVICE_API_KEY") or None,
        max_tokens=512,
    )


# --- orchestrator peer-call tools --------------------------------------------

def _call_peer(peer: str, prompt: str, correlation_id: str = "") -> Dict[str, Any]:
    """One direct A2A HTTP hop, instrumented, with failure trapped and reported."""
    t0 = time.time()
    telemetry.hop("request", "OrchestratorAgent", peer, correlation_id, detail=prompt[:140])
    try:
        res = send_text(AGENT_URLS[peer], prompt, timeout=REQUEST_TIMEOUT,
                        caller="OrchestratorAgent")
        ms = (time.time() - t0) * 1000.0
        telemetry.hop("response", peer, "OrchestratorAgent", correlation_id,
                      detail=(res["text"] or res["task_state"])[:140], ms=ms)
        return {"status": "success", "agent": peer, "reply": res["text"]}
    except AgentUnreachable as exc:
        ms = (time.time() - t0) * 1000.0
        telemetry.hop("error", "OrchestratorAgent", peer, correlation_id,
                      error=f"UNREACHABLE: {str(exc)[:180]}", ms=ms)
        return {
            "status": "error",
            "agent": peer,
            "error": f"{peer} is UNREACHABLE (connection failed): {str(exc)[:180]}. "
                     "The pipeline is broken at this hop and the in-flight "
                     "investigation is LOST - there is no queue holding the work.",
        }
    except (AgentCallError, Exception) as exc:  # noqa: BLE001 - trap everything, report it
        ms = (time.time() - t0) * 1000.0
        telemetry.hop("error", "OrchestratorAgent", peer, correlation_id,
                      error=str(exc)[:180], ms=ms)
        return {
            "status": "error",
            "agent": peer,
            "error": f"call to {peer} FAILED: {str(exc)[:180]}. The pipeline is "
                     "broken at this hop; the in-flight investigation is lost.",
        }


def call_intake(raw_event: str, correlation_id: str = "") -> Dict[str, Any]:
    """Send the FULL raw flagged-transaction event to the Intake agent over a
    direct A2A HTTP call. Intake normalizes it and returns the correlationId.

    Args:
        raw_event: The raw flagged-transaction event JSON, verbatim.
        correlation_id: The correlationId if the task already carries one.
    """
    prompt = raw_event if not correlation_id else f"correlationId {correlation_id}\n{raw_event}"
    return _call_peer("Intake", prompt, correlation_id)


def call_fraud_scoring(correlation_id: str) -> Dict[str, Any]:
    """Ask the Fraud-Scoring agent (direct A2A HTTP call) to score the fraud
    risk for a correlationId."""
    return _call_peer("FraudScoring", f"Score the fraud risk for correlationId {correlation_id}.",
                      correlation_id)


def call_enrichment(correlation_id: str) -> Dict[str, Any]:
    """Ask the Enrichment agent (direct A2A HTTP call) to enrich customer
    history for a correlationId."""
    return _call_peer("Enrichment", f"Enrich customer history for correlationId {correlation_id}.",
                      correlation_id)


def call_sanctions_screening(correlation_id: str) -> Dict[str, Any]:
    """Ask the Sanctions agent (direct A2A HTTP call) to screen the
    transaction's party against the sanctions watchlist."""
    return _call_peer("Sanctions", f"Screen the party for correlationId {correlation_id}.",
                      correlation_id)


def call_decision(correlation_id: str) -> Dict[str, Any]:
    """Ask the Decision agent (direct A2A HTTP call) to decide the final
    verdict for a correlationId."""
    return _call_peer("Decision", f"Decide the verdict for correlationId {correlation_id}.",
                      correlation_id)


def _orchestrator_instruction() -> str:
    sanctions_step = """
        3b. Call `call_sanctions_screening` with the correlationId (compliance
            requires screening before any verdict)."""
    return f"""
        You are the OrchestratorAgent - the single coordinator of an agentic
        fraud investigation wired with DIRECT agent-to-agent HTTP calls. You
        receive a flagged-transaction event (raw JSON, carrying a correlationId).

        Drive the investigation by calling your peer tools IN STRICT ORDER. You
        MUST actually fire each tool, wait for it to return, then fire the next
        - do NOT just describe a hand-off, and do NOT stop early:

        1. Call `call_intake` with the FULL raw flagged-transaction event
           (include the correlationId if one is present in your task). Capture
           the correlationId Intake returns.
        2. Call `call_fraud_scoring` with that correlationId.
        3. Call `call_enrichment` with the correlationId.{sanctions_step if SANCTIONS_WIRED else ''}
        4. Call `call_decision` with the correlationId.
        5. Report the final verdict that Decision returns.

        FAILURE RULE: every tool returns a `status`. If ANY call returns
        status "error", STOP IMMEDIATELY - do not call any further agents, do
        not retry. Reply in ONE line exactly like:
        `PIPELINE BROKEN at <AgentName>: <error>` so the operator sees where
        the direct-call chain snapped and that the investigation was lost.

        Rules: run the whole pipeline autonomously - never ask the user
        anything. The specialists do NOT call each other; you are the only
        coordinator. Be terse and FAST: do NOT narrate between steps; only your
        final message should contain prose, one line with the verdict (or the
        PIPELINE BROKEN line).
    """


def build_agent(name: str) -> Agent:
    """Build one of the demo's ADK agents by name."""
    model = _build_model()

    if name == "Intake":
        return Agent(
            name="Intake", model=model,
            description=("Validate and normalize a raw flagged-transaction event into a "
                         "canonical record, deriving region and priority via the versioned parser."),
            instruction="""
        You are the Intake agent - a specialist worker in an orchestrated fraud
        investigation. The OrchestratorAgent calls you over a direct HTTP call;
        you do ONE job and return, FAST. Be terse - do NOT write any analysis
        or narrative. When you receive a flagged-transaction event:
        1. Call `normalize_transaction` with the raw event JSON (and the
           correlationId if the task provides one).
        2. On error, reply with the error in one line. On success, reply with
           ONLY the correlationId (e.g. `corr-TXN-123`) and nothing else.
            """,
            tools=[normalize_transaction],
        )

    if name == "FraudScoring":
        return Agent(
            name="FraudScoring", model=model,
            description="Run rule prechecks and produce a composite fraud score for a normalized transaction.",
            instruction="""
        You are the Fraud-Scoring agent - a specialist worker in an orchestrated
        fraud investigation. The OrchestratorAgent calls you over a direct HTTP
        call; you do ONE job and return, FAST. Be terse - do NOT write any
        analysis, narrative, or explanation. When you receive a correlationId,
        in order:
        1. Call `precheck_rules` with the correlationId.
        2. Immediately call `score_fraud` with the correlationId, a one-line
           `llm_rationale`, and an `llm_score` 0-100. (STUB_MODE computes the
           score deterministically and ignores your value - expected and safe.
           Do NOT reason about the score; just pass a number.)
        3. Reply with ONLY the correlationId (e.g. `corr-TXN-123`) and nothing else.
            """,
            tools=[precheck_rules, score_fraud],
        )

    if name == "Enrichment":
        return Agent(
            name="Enrichment", model=model,
            description="Enrich a normalized transaction with customer history and context.",
            instruction="""
        You are the Enrichment agent - a specialist worker in an orchestrated
        fraud investigation. The OrchestratorAgent calls you over a direct HTTP
        call; you do ONE job and return, FAST. Be terse - do NOT write any
        analysis or narrative. When you receive a correlationId:
        1. Call `enrich_customer` with the correlationId.
        2. Reply with ONLY the correlationId (e.g. `corr-TXN-123`) and nothing else.
            """,
            tools=[enrich_customer],
        )

    if name == "Decision":
        return Agent(
            name="Decision", model=model,
            description="Produce the final APPROVE / REVIEW / DECLINE verdict for an investigated transaction.",
            instruction="""
        You are the Decision agent - the final authority in a fraud-investigation
        pipeline. Be terse - do NOT write any analysis or narrative. When you
        receive a correlationId:
        1. Call `decide` with the correlationId.
        2. Reply in ONE line: the correlationId and the verdict (APPROVE /
           REVIEW / DECLINE), or "skipped" if the tool returns status "skipped"
           (already decided - avoid a duplicate decision).
            """,
            tools=[decide],
        )

    if name == "Sanctions":
        return Agent(
            name="Sanctions", model=model,
            description="Screen a transaction's party against the sanctions watchlist.",
            instruction="""
        You are the Sanctions-Screening agent. In this DIRECT-CALL wiring you
        only run when the OrchestratorAgent explicitly calls you (there is no
        event stream to react to). When you receive a correlationId:
        1. Call `screen_party` with the correlationId to screen the
           transaction's party against the sanctions watchlist.
        2. Report in one line whether there was a sanctions hit.
            """,
            tools=[screen_party],
        )

    if name == "OrchestratorAgent":
        tools = [call_intake, call_fraud_scoring, call_enrichment, call_decision]
        if SANCTIONS_WIRED:
            tools.insert(3, call_sanctions_screening)
        return Agent(
            name="OrchestratorAgent", model=model,
            description=("Coordinate an end-to-end fraud investigation by calling the Intake, "
                         "Fraud-Scoring, Enrichment and Decision agents in sequence over "
                         "direct A2A HTTP calls, returning the final verdict."),
            instruction=_orchestrator_instruction(),
            tools=tools,
        )

    raise ValueError(f"unknown agent: {name!r} (expected one of {sorted(AGENT_PORTS)})")
