"""Fraud-scoring deterministic pre-check tool (spec §8.2).

``precheck_rules`` runs the deterministic red-flag detection over the canonical
record and returns the triggered rules. It does NOT score or delegate — it gives
the LLM (or the STUB scorer) a clean, model-independent set of facts to reason
over. The actual score is produced by ``score_fraud``.
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from google.adk.tools import ToolContext

from ..shared import record_store
from ..shared.scoring import precheck_rules as _precheck

log = logging.getLogger("fraud.precheck")


def precheck_rules(correlation_id: str, tool_context: ToolContext) -> Dict[str, Any]:
    """Return deterministic fraud red-flags for a transaction.

    Args:
        correlation_id: The correlationId from the Intake handoff. The canonical
            record is loaded from the shared store by this id.

    Returns:
        ``{"status": "success", "redFlags": [...], "region": ..., "priority": ...}``
        — the facts the fraud reasoning is grounded in. No score, no delegation.
    """
    record = record_store.get(correlation_id)
    if record is None:
        return {"status": "error", "reason": f"no record for correlationId {correlation_id}",
                "correlationId": correlation_id}
    flags = _precheck(record)
    log.info("precheck corr=%s flags=%s", correlation_id, flags)
    return {
        "status": "success",
        "correlationId": correlation_id,
        "redFlags": flags,
        "region": record.get("region"),
        "priority": record.get("priority"),
        "cardPresent": record.get("cardPresent"),
        "amount": record.get("amount"),
    }
