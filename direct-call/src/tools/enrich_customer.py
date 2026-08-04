"""Enrichment agent tool (spec §8.3).

``enrich_customer`` attaches deterministic customer history (prior disputes, avg
ticket, chargebacks) from fixtures, persists it, publishes ``enrich/enriched``,
and returns the correlationId for the agent to delegate onward to Decision.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from google.adk.tools import ToolContext

from ..shared import record_store, topics
from ..shared.events import TYPE_ENRICH_ENRICHED, TYPE_ERROR
from ..shared.fixtures import customer_history
from ..shared.publisher import publish_event

log = logging.getLogger("fraud.enrich")
_PRODUCER = "enrichment-agent"


def enrich_customer(correlation_id: str, tool_context: ToolContext) -> Dict[str, Any]:
    """Attach customer history + contextual signals to a transaction.

    Args:
        correlation_id: The correlationId from the Fraud-scoring handoff. The
            canonical record is loaded from the shared store by this id.

    Returns:
        ``{"status": "success", "correlationId": ...}``. The record is enriched in
        place with a ``customerHistory`` block. Deterministic lookup against
        fixtures — same customer always yields the same history.
    """
    record = record_store.get(correlation_id)
    if record is None:
        publish_event(
            tool_context, topics.error_topic(topics.CAP_ENRICH, "UNKNOWN"),
            {"error": f"no record for correlationId {correlation_id}"},
            correlation_id=correlation_id, event_type=TYPE_ERROR, produced_by=_PRODUCER,
        )
        return {"status": "error", "reason": f"no record for correlationId {correlation_id}",
                "correlationId": correlation_id}

    party = record.get("party") or {}
    history = customer_history(party.get("customerId"))
    record["customerHistory"] = history
    record_store.put(correlation_id, record)

    txn_id = record.get("txnId", "UNKNOWN")
    publish_event(
        tool_context, topics.enrich_enriched(txn_id),
        {
            "txnId": txn_id,
            "customerId": party.get("customerId"),
            "customerHistory": history,
        },
        correlation_id=correlation_id,
        event_type=TYPE_ENRICH_ENRICHED, produced_by=_PRODUCER,
    )
    log.info("enriched corr=%s txn=%s history=%s", correlation_id, txn_id, history)
    return {"status": "success", "correlationId": correlation_id}
