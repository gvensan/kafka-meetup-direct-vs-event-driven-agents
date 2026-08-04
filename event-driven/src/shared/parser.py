"""Deterministic flagged-transaction parser + region derivation (spec §17).

This is the heart of the Beat-4 (replay) setup. The transaction's ``region`` and
``priority`` are derived here, and the derivation has TWO selectable versions:

* ``v1`` contains a deterministic parsing BUG — it ignores the cross-border
  indicator (``originCountry != txnCountry``) and tags every transaction as
  ``region=DOMESTIC, priority=low``. A genuinely cross-border, high-value,
  card-not-present APAC transaction is therefore mis-tagged as a sleepy domestic
  one, which makes the downstream fraud score low and Decision emit ``APPROVE``.
* ``v2`` is the corrected derivation — it honors the cross-border indicator and
  resolves the true region/priority, so the same APAC transaction is tagged
  ``region=APAC, priority=high``, the score climbs, and Decision flips to
  ``REVIEW``/``DECLINE``.

The active version is chosen by the ``PARSER_VERSION`` env var (default ``v1`` so
the bug is the *starting state* of the demo). Selection is deterministic: same
input + same version always yields the same canonical record, so killing and
replaying reproduce identical output. The bug lives in a deterministic tool (here),
NOT in the LLM, so it is repeatable on stage.
"""

from __future__ import annotations

import os
from typing import Any, Dict

# --- Region vocabulary -----------------------------------------------------
REGION_DOMESTIC = "DOMESTIC"
REGION_APAC = "APAC"
REGION_EMEA = "EMEA"
REGION_NAMER = "NAMER"
REGION_LATAM = "LATAM"
REGION_UNKNOWN = "UNKNOWN"

# ISO country code -> region. Small, deterministic lookup.
_COUNTRY_REGION = {
    "US": REGION_NAMER, "CA": REGION_NAMER, "MX": REGION_LATAM,
    "GB": REGION_EMEA, "DE": REGION_EMEA, "FR": REGION_EMEA, "AE": REGION_EMEA,
    "SG": REGION_APAC, "IN": REGION_APAC, "JP": REGION_APAC, "AU": REGION_APAC, "HK": REGION_APAC,
    "BR": REGION_LATAM, "AR": REGION_LATAM,
}

DEFAULT_VERSION = "v1"
_VERSIONS = {"v1", "v2"}

# Amount (in the txn currency) at/above which a transaction is "high value".
HIGH_VALUE_THRESHOLD = 1000.0


def active_version() -> str:
    """The currently selected parser version (env-driven, spec §17)."""
    version = os.environ.get("PARSER_VERSION", DEFAULT_VERSION).strip().lower()
    return version if version in _VERSIONS else DEFAULT_VERSION


def _region_for(country: str) -> str:
    return _COUNTRY_REGION.get((country or "").upper(), REGION_UNKNOWN)


def derive_region_priority(
    origin_country: str,
    txn_country: str,
    amount: float,
    card_present: bool,
    version: str,
) -> tuple[str, str]:
    """Derive (region, priority) from the transaction facts, per parser version.

    v1 (buggy): cross-border blind — always DOMESTIC / low.
    v2 (fixed): honors cross-border + value + card-not-present to resolve the
                true region and priority.
    """
    cross_border = bool(origin_country) and bool(txn_country) and \
        origin_country.upper() != txn_country.upper()

    if version == "v2" and cross_border:
        # v2 FIX: honor the cross-border indicator -> resolve the true foreign
        # region and escalate priority for high-value / card-not-present.
        region = _region_for(txn_country)
        if region == REGION_UNKNOWN:
            region = REGION_DOMESTIC
        high = (amount >= HIGH_VALUE_THRESHOLD) or (not card_present)
        priority = "high" if high else "low"
        return region, priority

    # v1 (ALWAYS) and v2-without-cross-border collapse to a quiet domestic txn.
    # The v1 BUG is precisely that it takes this path even when the txn IS
    # cross-border, mis-tagging a high-risk APAC transaction as DOMESTIC/low.
    return REGION_DOMESTIC, "low"


class TransactionParseError(ValueError):
    """Raised for malformed flagged-transaction events (poison input -> DMQ)."""


def normalize_transaction(event: Dict[str, Any], version: str | None = None) -> Dict[str, Any]:
    """Turn a raw flagged-transaction event into a canonical record (spec §7).

    Extracts the transaction facts and party, then derives ``region`` and
    ``priority`` using the selected parser version. Raises
    ``TransactionParseError`` on structurally bad input so the caller can route it
    to the DMQ rather than crash.

    Expected (lenient) raw shape::

        {
          "txnId": "TXN-8F3A",
          "amount": 4200.0, "currency": "USD", "mcc": "5732",
          "cardPresent": false, "channel": "ecommerce",
          "originCountry": "US", "txnCountry": "SG",
          "party": {"customerId": "C-1007", "name": "...", "accountAgeDays": 21}
        }
    """
    if not isinstance(event, dict):
        raise TransactionParseError(f"event must be an object, got {type(event).__name__}")

    txn_id = event.get("txnId") or event.get("txn_id") or event.get("id")
    if not txn_id:
        raise TransactionParseError("missing required field 'txnId'")

    amount_raw = event.get("amount")
    if amount_raw is None:
        raise TransactionParseError("missing required field 'amount'")
    try:
        amount = float(amount_raw)
    except (TypeError, ValueError):
        raise TransactionParseError(f"'amount' must be numeric, got {amount_raw!r}")

    party = event.get("party") or {}
    if not isinstance(party, dict):
        raise TransactionParseError("'party' must be an object")

    card_present = bool(event.get("cardPresent", True))
    origin_country = str(event.get("originCountry") or event.get("origin_country") or "")
    txn_country = str(event.get("txnCountry") or event.get("txn_country") or origin_country)

    chosen_version = (version or active_version())
    region, priority = derive_region_priority(
        origin_country, txn_country, amount, card_present, chosen_version
    )

    return {
        "txnId": str(txn_id),
        "occurredAt": event.get("occurredAt", ""),
        "amount": amount,
        "currency": str(event.get("currency", "USD")),
        "mcc": str(event.get("mcc", "")),
        "cardPresent": card_present,
        "channel": str(event.get("channel", "pos")),
        "originCountry": origin_country,
        "txnCountry": txn_country,
        "region": region,
        "priority": priority,
        "party": {
            "customerId": str(party.get("customerId", party.get("customer_id", ""))),
            "name": str(party.get("name", "")),
            "accountAgeDays": int(party.get("accountAgeDays", party.get("account_age_days", 0)) or 0),
        },
        "parserVersion": chosen_version,
        # True when this event was deliberately replayed (vs. a fresh ingestion or
        # an accidental broker redelivery). Decision uses it to decide whether the
        # idempotency guard's "skipped" path applies.
        "replay": bool(event.get("replay", False)),
    }
