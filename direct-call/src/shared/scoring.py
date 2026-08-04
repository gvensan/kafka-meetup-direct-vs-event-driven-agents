"""Deterministic fraud scoring + verdict policy (spec §8.2, §8.4).

Kept in one place so the SAM tools, the sync orchestrator (Beat 1), and the unit
tests all share the EXACT same logic — the demo's correctness (v1 APPROVE -> v2
DECLINE flip) depends on this being deterministic and repeatable.

The LLM never owns these numbers. In STUB_MODE the Fraud-scoring tool returns
``deterministic_score()`` directly; with a live model the LLM may supply its own
narrative score, but the deterministic floor still runs in tests and Beat 1.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .events import VERDICT_APPROVE, VERDICT_DECLINE, VERDICT_REVIEW
from .parser import (
    HIGH_VALUE_THRESHOLD,
    REGION_DOMESTIC,
    REGION_UNKNOWN,
)

# MCCs commonly abused in card-not-present fraud.
_RISKY_MCC = {"5732", "6051", "7995", "5967", "4829"}

# Verdict thresholds (spec §21 Q2 — sensible defaults, easy to tweak).
#   score < REVIEW_AT            -> APPROVE
#   REVIEW_AT <= score < DECLINE_AT -> REVIEW
#   score >= DECLINE_AT         -> DECLINE
REVIEW_AT = 40
DECLINE_AT = 75


def precheck_rules(record: Dict[str, Any]) -> List[str]:
    """Deterministic red-flag detection (spec §8.2 ``precheck_rules``).

    Returns the list of triggered rule names. These are facts about the
    transaction, independent of any model — the LLM (or stub) reasons over them.
    """
    flags: List[str] = []
    if not record.get("cardPresent", True):
        flags.append("card_not_present")
    try:
        amount = float(record.get("amount", 0) or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if amount >= HIGH_VALUE_THRESHOLD:
        flags.append("high_value")
    if str(record.get("mcc", "")) in _RISKY_MCC:
        flags.append("risky_mcc")
    party = record.get("party") or {}
    try:
        if int(party.get("accountAgeDays", 9999) or 9999) < 30:
            flags.append("new_account")
    except (TypeError, ValueError):
        pass
    # The two parser-derived flags — this is where the v1 bug suppresses risk and
    # the v2 fix surfaces it (region/priority come from parser.derive_region_priority).
    region = record.get("region")
    if region not in (None, "", REGION_DOMESTIC, REGION_UNKNOWN):
        flags.append("foreign_region")
    if record.get("priority") == "high":
        flags.append("priority_high")
    return flags


# Per-flag weights. Tuned so the apac-high scenario flips cleanly across the
# v1/v2 parser switch (see tests/test_decide.py). The version-INVARIANT flags
# (card_not_present, high_value, risky_mcc, new_account) are kept small so v1
# stays under the APPROVE line; the two version-DEPENDENT flags (foreign_region,
# priority_high) carry the weight that pushes v2 over the DECLINE line:
#   v1 apac-high (DOMESTIC/low): 5 + 7+7+4+7              = 30 -> APPROVE (<40)
#   v2 apac-high (APAC/high):    30 + foreign(20)+priority(25) = 75 -> DECLINE (>=75)
_WEIGHTS = {
    "card_not_present": 7,
    "high_value": 7,
    "risky_mcc": 4,
    "new_account": 7,
    "foreign_region": 20,
    "priority_high": 25,
}

_BASE = 5


def deterministic_score(record: Dict[str, Any]) -> Tuple[int, str, List[str]]:
    """Compute a deterministic fraud score 0-100 + a rationale + the red flags.

    This is the STUB_MODE scorer and the test/Beat-1 scorer. Same record in,
    same score out — which is exactly what makes the replay beat reproducible.
    """
    flags = precheck_rules(record)
    score = _BASE + sum(_WEIGHTS.get(f, 0) for f in flags)
    score = max(0, min(100, score))
    if flags:
        rationale = (
            f"Score {score}: {len(flags)} red flag(s) — "
            + ", ".join(flags)
            + f". Region={record.get('region')}, priority={record.get('priority')}."
        )
    else:
        rationale = f"Score {score}: no red flags; routine transaction."
    return score, rationale, flags


def decide_verdict(record: Dict[str, Any]) -> Tuple[str, str]:
    """Apply policy to (fraudScore + enrichment + sanctions) -> (verdict, reason).

    Order of authority:
      1. A sanctions hit always DECLINEs (regulatory).
      2. Otherwise the fraud score drives APPROVE/REVIEW/DECLINE.
      3. Heavy customer-history (chargebacks/disputes) can escalate a borderline
         APPROVE to REVIEW.
    """
    if record.get("sanctionsHit") is True:
        return VERDICT_DECLINE, "sanctions watchlist hit"

    try:
        score = int(record.get("fraudScore") or 0)
    except (TypeError, ValueError):
        score = 0

    history = record.get("customerHistory") or {}
    chargebacks = int(history.get("chargebacks90d", 0) or 0)
    disputes = int(history.get("priorDisputes", 0) or 0)

    if score >= DECLINE_AT:
        return VERDICT_DECLINE, f"fraud score {score} >= {DECLINE_AT}"
    if score >= REVIEW_AT:
        return VERDICT_REVIEW, f"fraud score {score} in review band [{REVIEW_AT},{DECLINE_AT})"
    if chargebacks >= 1 or disputes >= 3:
        return VERDICT_REVIEW, f"low score {score} but adverse history (chargebacks={chargebacks}, disputes={disputes})"
    return VERDICT_APPROVE, f"fraud score {score} < {REVIEW_AT}"
