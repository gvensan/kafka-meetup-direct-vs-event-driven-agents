"""Intake agent tool (spec §8.1).

``normalize_transaction`` turns a raw flagged-transaction event into a canonical
record using the deterministic, version-selectable parser (the v1/v2 region bug
lives in ``src.shared.parser``), persists it to the shared record store keyed by
correlationId, publishes ``intake/received`` then ``intake/normalized``, and
returns ONLY the correlationId for the agent to delegate onward to Fraud-scoring.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any, Dict, Optional

from google.adk.tools import ToolContext

from ..shared import record_store, topics
from ..shared.events import TYPE_INTAKE_NORMALIZED, TYPE_INTAKE_RECEIVED, TYPE_ERROR
from ..shared.parser import TransactionParseError, normalize_transaction as _normalize
from ..shared.publisher import as_dict, publish_event

log = logging.getLogger("fraud.intake")
_PRODUCER = "intake-agent"


def _derive_correlation_id(event: Dict[str, Any]) -> str:
    """Deterministic fallback correlationId when the source carries none.

    Stable across replay because it is a pure function of the source event's
    identifying fields — same event in, same id out.
    """
    txn = str(event.get("txnId") or event.get("id") or "")
    seed = f"{txn}|{event.get('amount','')}|{event.get('txnCountry','')}"
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    return f"corr-{digest}"


def normalize_transaction(
    event: Dict[str, Any],
    tool_context: ToolContext,
    correlation_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Normalize a raw flagged-transaction event into a canonical record.

    Args:
        event: The raw flagged-transaction event (JSON delivered on
            ``acme/ops/fraud/flagged/v1/{txnId}``). Contains txnId, amount,
            currency, mcc, cardPresent, channel, originCountry, txnCountry, party.
        correlation_id: Correlation id from the source event, preserved end to
            end. If omitted, it is read from the event or derived deterministically.

    Returns:
        On success: ``{"status": "success", "correlationId": ...}``. The canonical
        record (with derived region/priority) is saved in the shared store. On bad
        input: ``{"status": "error", ...}`` — the tool does NOT raise, so the agent
        host never crashes; poison events are dead-lettered at ingress instead.
    """
    event = as_dict(event)  # LLM may hand us the event as a JSON string
    corr = correlation_id or (event.get(topics.CORRELATION_PROPERTY) if isinstance(event, dict) else None) \
        or _derive_correlation_id(event if isinstance(event, dict) else {})

    txn_id = str(event.get("txnId") or event.get("id") or "UNKNOWN") if isinstance(event, dict) else "UNKNOWN"

    # "Received" beat — visible the instant the event lands (G2 "topics fly").
    publish_event(
        tool_context, topics.intake_received(txn_id),
        {"txnId": txn_id}, correlation_id=corr,
        event_type=TYPE_INTAKE_RECEIVED, produced_by=_PRODUCER,
    )

    try:
        record = _normalize(event)
    except TransactionParseError as exc:
        log.warning("normalize failed for corr=%s: %s", corr, exc)
        publish_event(
            tool_context, topics.error_topic(topics.CAP_INTAKE, txn_id),
            {"error": str(exc), "rawEvent": event}, correlation_id=corr,
            event_type=TYPE_ERROR, produced_by=_PRODUCER,
        )
        return {"status": "error", "reason": str(exc), "correlationId": corr}

    record[topics.CORRELATION_PROPERTY] = corr
    record_store.put(corr, record)

    publish_event(
        tool_context, topics.intake_normalized(record["txnId"]),
        {
            "txnId": record["txnId"],
            "amount": record["amount"],
            "currency": record["currency"],
            "region": record["region"],
            "priority": record["priority"],
            "cardPresent": record["cardPresent"],
            "originCountry": record["originCountry"],
            "txnCountry": record["txnCountry"],
            "parserVersion": record["parserVersion"],
        },
        correlation_id=corr,
        event_type=TYPE_INTAKE_NORMALIZED, produced_by=_PRODUCER,
    )
    log.info(
        "intake ok corr=%s txn=%s region=%s priority=%s (parser=%s)",
        corr, record["txnId"], record["region"], record["priority"], record["parserVersion"],
    )
    return {
        "status": "success",
        "correlationId": corr,
        "txnId": record["txnId"],
        "region": record["region"],
        "priority": record["priority"],
    }
