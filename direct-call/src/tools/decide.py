"""Decision agent tool (spec §8.4, G7).

``decide`` applies policy to (fraudScore + enrichment + sanctionsHit) and emits a
verdict in {APPROVE, REVIEW, DECLINE}. It is IDEMPOTENT on correlationId: the
first time a correlationId reaches Decision it claims the key and publishes
``decision/decided``; a re-seen correlationId (replay / redelivery) publishes
``decision/skipped`` instead — never a duplicate decision.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from google.adk.tools import ToolContext

from ..shared import idempotency, record_store, topics
from ..shared.events import TYPE_DECISION_DECIDED, TYPE_DECISION_SKIPPED, TYPE_ERROR
from ..shared.publisher import publish_event
from ..shared.scoring import decide_verdict

log = logging.getLogger("fraud.decision")
_PRODUCER = "decision-agent"
_STAGE = "decided"


def decide(correlation_id: str, tool_context: ToolContext) -> Dict[str, Any]:
    """Apply fraud policy and emit a verdict (idempotent on correlationId).

    Args:
        correlation_id: The correlationId from the Enrichment handoff. The
            canonical record (score + enrichment) is loaded from the shared store.

    Returns:
        ``{"status": "decided", "verdict": ...}`` on a first-time decision, or
        ``{"status": "skipped", ...}`` when this correlationId was already decided
        (replay / redelivery — no duplicate verdict is emitted).
    """
    record = record_store.get(correlation_id)
    if record is None:
        publish_event(
            tool_context, topics.error_topic(topics.CAP_DECISION, "UNKNOWN"),
            {"error": f"no record for correlationId {correlation_id}"},
            correlation_id=correlation_id, event_type=TYPE_ERROR, produced_by=_PRODUCER,
        )
        return {"status": "error", "reason": f"no record for correlationId {correlation_id}",
                "correlationId": correlation_id}

    txn_id = record.get("txnId", "UNKNOWN")

    # Idempotency guard BEFORE emitting the decision (spec G7). A re-seen
    # correlationId (replay / accidental redelivery) short-circuits to "skipped".
    if not idempotency.claim(correlation_id, _STAGE, detail=txn_id):
        prior = record.get("verdict")
        log.info("decision SKIP (already decided) corr=%s txn=%s verdict=%s", correlation_id, txn_id, prior)
        publish_event(
            tool_context, topics.decision_skipped(txn_id),
            {"txnId": txn_id, "reason": "already_decided", "priorVerdict": prior},
            correlation_id=correlation_id,
            event_type=TYPE_DECISION_SKIPPED, produced_by=_PRODUCER,
        )
        return {"status": "skipped", "reason": "already_decided", "correlationId": correlation_id,
                "verdict": prior}

    verdict, reason = decide_verdict(record)
    record["verdict"] = verdict
    record["verdictReason"] = reason
    record_store.put(correlation_id, record)

    publish_event(
        tool_context, topics.decision_decided(txn_id),
        {
            "txnId": txn_id,
            "verdict": verdict,
            "verdictReason": reason,
            "fraudScore": record.get("fraudScore"),
            "sanctionsHit": record.get("sanctionsHit"),
            "region": record.get("region"),
            "priority": record.get("priority"),
            "parserVersion": record.get("parserVersion"),
        },
        correlation_id=correlation_id,
        event_type=TYPE_DECISION_DECIDED, produced_by=_PRODUCER,
    )
    log.info("DECIDED corr=%s txn=%s verdict=%s (%s)", correlation_id, txn_id, verdict, reason)
    return {"status": "decided", "correlationId": correlation_id, "verdict": verdict}
