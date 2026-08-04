"""Sanctions agent tool (spec §8.5, Beat 3).

``screen_party`` runs a deterministic watchlist check on the transaction's party
and publishes ``sanctions/screened``. Sanctions is a PURE event subscriber: its
adapter subscribes to ``acme/agent/*/scored/>`` and hands the correlationId to
this agent. It is NOT in the A2A delegation chain and starting it requires ZERO
changes to any running agent or producer — that is the slide-38 payoff.

The screening writes ``sanctionsHit`` back onto the shared record so that if/when
the same correlationId is decided, Decision policy can honor it (a hit DECLINEs).
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from google.adk.tools import ToolContext

from ..shared import record_store, topics
from ..shared.events import TYPE_SANCTIONS_SCREENED, TYPE_ERROR
from ..shared.fixtures import is_sanctioned
from ..shared.publisher import publish_event

log = logging.getLogger("fraud.sanctions")
_PRODUCER = "sanctions-agent"


def screen_party(correlation_id: str, tool_context: ToolContext) -> Dict[str, Any]:
    """Screen the transaction party against the sanctions watchlist.

    Args:
        correlation_id: The correlationId from the scored event the Sanctions
            adapter subscribed to. The canonical record is loaded by this id.

    Returns:
        ``{"status": "success", "sanctionsHit": bool, "correlationId": ...}``.
        Deterministic watchlist check against fixtures.
    """
    record = record_store.get(correlation_id)
    if record is None:
        publish_event(
            tool_context, topics.error_topic(topics.CAP_SANCTIONS, "UNKNOWN"),
            {"error": f"no record for correlationId {correlation_id}"},
            correlation_id=correlation_id, event_type=TYPE_ERROR, produced_by=_PRODUCER,
        )
        return {"status": "error", "reason": f"no record for correlationId {correlation_id}",
                "correlationId": correlation_id}

    party = record.get("party") or {}
    hit = is_sanctioned(party)
    record["sanctionsHit"] = hit
    record_store.put(correlation_id, record)

    txn_id = record.get("txnId", "UNKNOWN")
    publish_event(
        tool_context, topics.sanctions_screened(txn_id),
        {
            "txnId": txn_id,
            "customerId": party.get("customerId"),
            "name": party.get("name"),
            "sanctionsHit": hit,
        },
        correlation_id=correlation_id,
        event_type=TYPE_SANCTIONS_SCREENED, produced_by=_PRODUCER,
    )
    log.info("screened corr=%s txn=%s party=%s hit=%s", correlation_id, txn_id, party.get("name"), hit)
    return {"status": "success", "correlationId": correlation_id, "sanctionsHit": hit}
