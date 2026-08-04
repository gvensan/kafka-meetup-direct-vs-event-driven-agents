"""Topic taxonomy for the Agentic Fraud Investigation demo.

Two topic spaces are in play (spec §6):

* Business / observability topics under ``acme/`` — published by tools via
  ``publish_a2a_message`` and watched by the Observer (spec G2). These are OUR
  topics, hard-coded here and INDEPENDENT of the SAM ``NAMESPACE``.
* SAM's own A2A control topics under the configured ``NAMESPACE`` (e.g. ``sam/``)
  — managed by the framework. We never publish to those directly.

The canonical, buildable taxonomy uses the slides' SINGULAR form (spec §6.1):

    acme/agent/{capability}/{event}/v{ver}/{txnId}

The flagged-transaction trigger enters on ``acme/ops/fraud/flagged/v1/{txnId}``.
"""

from __future__ import annotations

# --- Ingress feed (raw flagged-transaction events) ------------------------
INGRESS_PREFIX = "acme/ops/fraud"
INGRESS_EVENT = "flagged"
INGRESS_VERSION = "v1"
INGRESS_WILDCARD = f"{INGRESS_PREFIX}/>"  # the ingress gateway subscribes here


def ingress_topic(txn_id: str) -> str:
    """Topic a raw flagged-transaction event is published on (the trigger)."""
    return f"{INGRESS_PREFIX}/{INGRESS_EVENT}/{INGRESS_VERSION}/{txn_id}"


# --- Business outcome events (one per agent) ------------------------------
# Canonical shape: acme/agent/{capability}/{event}/v1/{txnId}  (singular "agent")
AGENT_PREFIX = "acme/agent"
AGENT_VERSION = "v1"
AGENT_WILDCARD = f"{AGENT_PREFIX}/>"      # the Observer subscribes here (SMF form)
AGENT_WILDCARD_MQTT = f"{AGENT_PREFIX}/#"  # the Observer subscribes here (MQTT form)

# Capability slugs (the {capability} level of the topic)
CAP_INTAKE = "intake"
CAP_FRAUD = "fraud"
CAP_ENRICH = "enrich"
CAP_DECISION = "decision"
CAP_SANCTIONS = "sanctions"

# Event slugs (the {event} level)
EV_RECEIVED = "received"
EV_NORMALIZED = "normalized"
EV_SCORED = "scored"
EV_ENRICHED = "enriched"
EV_DECIDED = "decided"
EV_SKIPPED = "skipped"     # idempotency short-circuit, visible for G7
EV_SCREENED = "screened"
EV_ERROR = "error"


def agent_topic(capability: str, event: str, txn_id: str) -> str:
    """Build a business event topic for {capability}/{event}/{txnId}."""
    return f"{AGENT_PREFIX}/{capability}/{event}/{AGENT_VERSION}/{txn_id}"


# Convenience builders (one per business event the pipeline emits) ----------
def intake_received(txn_id: str) -> str:
    return agent_topic(CAP_INTAKE, EV_RECEIVED, txn_id)


def intake_normalized(txn_id: str) -> str:
    return agent_topic(CAP_INTAKE, EV_NORMALIZED, txn_id)


def fraud_scored(txn_id: str) -> str:
    return agent_topic(CAP_FRAUD, EV_SCORED, txn_id)


def enrich_enriched(txn_id: str) -> str:
    return agent_topic(CAP_ENRICH, EV_ENRICHED, txn_id)


def decision_decided(txn_id: str) -> str:
    return agent_topic(CAP_DECISION, EV_DECIDED, txn_id)


def decision_skipped(txn_id: str) -> str:
    return agent_topic(CAP_DECISION, EV_SKIPPED, txn_id)


def sanctions_screened(txn_id: str) -> str:
    return agent_topic(CAP_SANCTIONS, EV_SCREENED, txn_id)


def error_topic(capability: str, txn_id: str) -> str:
    return agent_topic(capability, EV_ERROR, txn_id)


# --- Wildcard subscriptions demonstrated on stage (slide 24, spec §6.1) ----
# Every scoring result, any capability — this is what SANCTIONS subscribes to
# in Beat 3. SMF form uses ``*`` (one level) + ``>`` (rest).
SUB_ALL_SCORED = f"{AGENT_PREFIX}/*/{EV_SCORED}/>"
SUB_ALL_SCORED_MQTT = f"{AGENT_PREFIX}/+/{EV_SCORED}/#"
# Everything the fraud capability emits.
SUB_FRAUD_ALL = f"{AGENT_PREFIX}/{CAP_FRAUD}/>"
# Every failure anywhere in the mesh.
SUB_ALL_ERRORS = f"{AGENT_PREFIX}/*/{EV_ERROR}/>"


# Correlation id travels as a Solace user property under this key end-to-end
# (spec §7). Tools set it on every publish; it is the idempotency key.
CORRELATION_PROPERTY = "correlationId"
