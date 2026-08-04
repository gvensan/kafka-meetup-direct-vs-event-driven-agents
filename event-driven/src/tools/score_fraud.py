"""Fraud-scoring tool — the one place a real LLM reasons (spec §8.2, §10).

``score_fraud`` produces ``{fraudScore: 0-100, rationale}`` for the canonical
record, persists it, publishes ``fraud/scored``, and returns the correlationId so
the agent can delegate onward to Enrichment.

STUB_MODE (default ``true``): the score is computed by the deterministic
``scoring.deterministic_score`` — free, zero variance, repeatable on stage. The
chain runs without model spend or drift; this is the safe on-stage default.

Live LLM (``STUB_MODE=false``): the agent's instruction tells the model to reason
over the red flags and pass its own ``llm_score`` / ``llm_rationale``. If the model
supplies them they are used (clamped); otherwise we fall back to the deterministic
floor so the pipeline never stalls. The bug that drives Beat 4 lives in the
deterministic parser, NOT here, so the replay outcome is reproducible either way.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

from google.adk.tools import ToolContext

from ..shared import record_store, topics
from ..shared.events import TYPE_FRAUD_SCORED, TYPE_ERROR
from ..shared.publisher import publish_event
from ..shared.scoring import deterministic_score

log = logging.getLogger("fraud.score")
_PRODUCER = "fraud-scorer"


def _stub_mode() -> bool:
    return os.environ.get("STUB_MODE", "true").strip().lower() in ("1", "true", "yes", "on")


def score_fraud(
    correlation_id: str,
    tool_context: ToolContext,
    llm_score: Optional[int] = None,
    llm_rationale: Optional[str] = None,
) -> Dict[str, Any]:
    """Score the fraud risk of a transaction (0-100) with a rationale.

    Args:
        correlation_id: The correlationId from the Intake handoff. The canonical
            record is loaded from the shared store by this id.
        llm_score: OPTIONAL — when running with a live model (STUB_MODE=false),
            the model's own 0-100 fraud score. Ignored in STUB_MODE.
        llm_rationale: OPTIONAL — the model's one-line justification for the score.

    Returns:
        ``{"status": "success", "correlationId": ..., "fraudScore": ...}``. The
        record is enriched in place with fraudScore / scoreRationale / redFlags.
    """
    record = record_store.get(correlation_id)
    if record is None:
        publish_event(
            tool_context, topics.error_topic(topics.CAP_FRAUD, "UNKNOWN"),
            {"error": f"no record for correlationId {correlation_id}"},
            correlation_id=correlation_id, event_type=TYPE_ERROR, produced_by=_PRODUCER,
        )
        return {"status": "error", "reason": f"no record for correlationId {correlation_id}",
                "correlationId": correlation_id}

    det_score, det_rationale, flags = deterministic_score(record)

    if _stub_mode() or llm_score is None:
        score, rationale = det_score, det_rationale
        source = "stub"
    else:
        try:
            score = max(0, min(100, int(llm_score)))
        except (TypeError, ValueError):
            score = det_score
        rationale = (llm_rationale or det_rationale)
        source = "llm"

    record["fraudScore"] = score
    record["scoreRationale"] = rationale
    record["redFlags"] = flags
    record_store.put(correlation_id, record)

    txn_id = record.get("txnId", "UNKNOWN")
    publish_event(
        tool_context, topics.fraud_scored(txn_id),
        {
            "txnId": txn_id,
            "fraudScore": score,
            "rationale": rationale,
            "redFlags": flags,
            "region": record.get("region"),
            "priority": record.get("priority"),
            "scoreSource": source,
            "parserVersion": record.get("parserVersion"),
            # Which FraudScoring INSTANCE scored it (competing-consumers demo):
            # instance B is started by `demo-op.sh scale2 up` with INSTANCE_ID=B.
            "instance": os.environ.get("INSTANCE_ID", "A"),
        },
        correlation_id=correlation_id,
        event_type=TYPE_FRAUD_SCORED, produced_by=_PRODUCER,
    )
    log.info("scored corr=%s txn=%s score=%d (%s) flags=%s", correlation_id, txn_id, score, source, flags)
    return {"status": "success", "correlationId": correlation_id, "fraudScore": score, "scoreSource": source}
