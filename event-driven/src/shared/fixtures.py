"""Static fixtures: named scenarios, customer history, sanctions watchlist (spec §17).

Deterministic mocks only — no live lookups, no randomness — so the same input
always yields the same enrichment / screening result and replay reproduces
identical output.

Required named scenarios (spec §17):
  * ``apac-high``     cross-border, high-value, card-not-present APAC txn.
                      v1 parser mis-tags it DOMESTIC/low -> APPROVE (wrong);
                      v2 tags it APAC/high -> REVIEW/DECLINE.
  * ``domestic-low``  ordinary domestic POS txn -> low score -> APPROVE.
  * ``watchlist-hit`` party matches the sanctions watchlist (Beat 3).
  * ``poison``        schema-invalid payload for the poison/DMQ beat.
"""

from __future__ import annotations

from typing import Any, Dict

# --- Named transaction scenarios -------------------------------------------
# These are the RAW event shapes published on acme/ops/fraud/flagged/v1/{txnId}.
# region/priority are intentionally NOT set here — the parser derives them
# (that's where the v1/v2 bug lives).
SCENARIOS: Dict[str, Dict[str, Any]] = {
    "apac-high": {
        "txnId": "TXN-8F3A",
        "amount": 4200.0,
        "currency": "USD",
        "mcc": "5732",            # electronics — a commonly abused MCC
        "cardPresent": False,
        "channel": "ecommerce",
        "originCountry": "US",     # card issued in the US
        "txnCountry": "SG",        # transacting in Singapore -> cross-border APAC
        "party": {"customerId": "C-1007", "name": "Jordan Avery", "accountAgeDays": 21},
    },
    "domestic-low": {
        "txnId": "TXN-1A2B",
        "amount": 38.50,
        "currency": "USD",
        "mcc": "5411",            # grocery
        "cardPresent": True,
        "channel": "pos",
        "originCountry": "US",
        "txnCountry": "US",        # domestic
        "party": {"customerId": "C-2001", "name": "Riley Brooks", "accountAgeDays": 1450},
    },
    "watchlist-hit": {
        "txnId": "TXN-W9X8",
        "amount": 980.0,
        "currency": "USD",
        "mcc": "6051",            # quasi-cash / crypto
        "cardPresent": False,
        "channel": "ecommerce",
        "originCountry": "AE",
        "txnCountry": "AE",
        "party": {"customerId": "C-3003", "name": "Dmitri Volkov", "accountAgeDays": 12},
    },
}

# --- Customer history table (deterministic enrichment, spec §8.3) ----------
_CUSTOMER_HISTORY: Dict[str, Dict[str, Any]] = {
    # Benign-enough history that v1 (low score) cleanly APPROVES the apac-high
    # txn — the bug is in the *region* derivation, not the customer. v2 surfaces
    # the real risk via region/priority, flipping the verdict to DECLINE.
    "C-1007": {"priorDisputes": 1, "avgTicket": 180.0, "chargebacks90d": 0, "tenureDays": 21},
    "C-2001": {"priorDisputes": 0, "avgTicket": 52.0, "chargebacks90d": 0, "tenureDays": 1450},
    "C-3003": {"priorDisputes": 1, "avgTicket": 640.0, "chargebacks90d": 0, "tenureDays": 12},
}

_FALLBACK_HISTORY = {"priorDisputes": 0, "avgTicket": 0.0, "chargebacks90d": 0, "tenureDays": 0}

# --- Sanctions watchlist (deterministic screening, spec §8.5) -------------
# Names and customer ids on the watchlist. Screening matches either.
_WATCHLIST_NAMES = {"dmitri volkov", "ivan petrov", "global shell holdings"}
_WATCHLIST_CUSTOMERS = {"C-3003"}


def get_scenario(name: str) -> Dict[str, Any]:
    """Return a copy of a named scenario's raw event, or raise KeyError."""
    return dict(SCENARIOS[name])


def customer_history(customer_id: Any) -> Dict[str, Any]:
    """Deterministic customer-history lookup; falls back for unknown customers."""
    if not isinstance(customer_id, str):
        return dict(_FALLBACK_HISTORY)
    return dict(_CUSTOMER_HISTORY.get(customer_id, _FALLBACK_HISTORY))


def is_sanctioned(party: Dict[str, Any]) -> bool:
    """Deterministic watchlist check against name or customerId."""
    if not isinstance(party, dict):
        return False
    name = str(party.get("name", "")).strip().lower()
    customer_id = str(party.get("customerId", ""))
    return name in _WATCHLIST_NAMES or customer_id in _WATCHLIST_CUSTOMERS
