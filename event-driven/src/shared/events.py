"""Event contract — the API between agents (spec §7).

Every business event published on a canonical ``acme/agent/...`` topic uses the
slide-28 envelope::

    {
      "type": "fraud.scored",
      "version": 1,
      "correlationId": "8f3a-...",
      "producedBy": "fraud-scorer-07",
      "occurredAt": "2026-07-04T09:14:02Z",
      "data": { ... }
    }

* ``version`` lives in the topic (``/v1/``) AND in the envelope, so versions
  coexist and consumers migrate on their own clock.
* ``correlationId`` is the idempotency key, copied unchanged through every hop.
* ``data`` carries the event-specific payload; the canonical flagged-transaction
  record (which evolves as it flows) is described by :class:`CanonicalRecord`.

This module is the *contract*; ``publisher.py`` is the wire (it calls the host
component's ``publish_a2a_message``).
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, List, Optional

ENVELOPE_VERSION = 1

# --- Event type names (the envelope ``type`` field) -----------------------
TYPE_INTAKE_RECEIVED = "intake.received"
TYPE_INTAKE_NORMALIZED = "intake.normalized"
TYPE_FRAUD_SCORED = "fraud.scored"
TYPE_ENRICH_ENRICHED = "enrich.enriched"
TYPE_DECISION_DECIDED = "decision.decided"
TYPE_DECISION_SKIPPED = "decision.skipped"
TYPE_SANCTIONS_SCREENED = "sanctions.screened"
TYPE_ERROR = "agent.error"


def make_envelope(
    event_type: str,
    correlation_id: str,
    produced_by: str,
    data: Dict[str, Any],
    occurred_at: str = "",
) -> Dict[str, Any]:
    """Build a slide-28 event envelope around a ``data`` payload."""
    return {
        "type": event_type,
        "version": ENVELOPE_VERSION,
        "correlationId": correlation_id,
        "producedBy": produced_by,
        "occurredAt": occurred_at,
        "data": dict(data or {}),
    }


# --- Canonical flagged-transaction record (carried in ``data``) -----------
# It is created by Intake and ENRICHED IN PLACE as it flows (each agent appends
# its own fields). Stored in the shared record_store keyed by correlationId so
# the LLM only ever carries the short id between agents (see record_store.py).


@dataclasses.dataclass
class Party:
    customerId: str = ""
    name: str = ""
    accountAgeDays: int = 0


@dataclasses.dataclass
class CanonicalRecord:
    # --- identity / provenance ---
    txnId: str = ""
    correlationId: str = ""
    occurredAt: str = ""
    # --- transaction facts ---
    amount: float = 0.0
    currency: str = "USD"
    mcc: str = ""                 # merchant category code
    cardPresent: bool = True
    channel: str = "pos"         # ecommerce | pos | atm
    originCountry: str = ""       # where the card/account is based
    txnCountry: str = ""          # where the transaction occurred
    region: str = "DOMESTIC"     # derived by the parser (v1 bug lives here)
    priority: str = "low"        # low | high (drives metadata-rich topic levels)
    party: Dict[str, Any] = dataclasses.field(default_factory=dict)
    # --- appended by Fraud-scoring ---
    fraudScore: Optional[int] = None
    scoreRationale: Optional[str] = None
    parserVersion: Optional[str] = None
    redFlags: Optional[List[str]] = None
    # --- appended by Enrichment ---
    customerHistory: Optional[Dict[str, Any]] = None
    # --- appended by Decision ---
    verdict: Optional[str] = None
    verdictReason: Optional[str] = None
    # --- appended by Sanctions (Beat 3) ---
    sanctionsHit: Optional[bool] = None
    # --- provenance flag for the replay beat ---
    replay: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


# Verdict vocabulary (spec §2 / §8.4)
VERDICT_APPROVE = "APPROVE"
VERDICT_REVIEW = "REVIEW"
VERDICT_DECLINE = "DECLINE"
