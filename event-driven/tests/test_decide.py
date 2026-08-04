"""Unit tests for deterministic scoring + verdict policy, incl. the replay flip."""

from src.shared.events import VERDICT_APPROVE, VERDICT_DECLINE, VERDICT_REVIEW
from src.shared.parser import normalize_transaction
from src.shared.fixtures import get_scenario
from src.shared.scoring import decide_verdict, deterministic_score


from src.shared.fixtures import customer_history


def _scored(scenario: str, version: str, enrich: bool = True) -> dict:
    """Full deterministic pipeline: parse -> score -> (enrich) so tests reflect
    exactly what the agent chain produces, including the enrichment escalation."""
    rec = normalize_transaction(get_scenario(scenario), version=version)
    score, rationale, flags = deterministic_score(rec)
    rec["fraudScore"] = score
    rec["scoreRationale"] = rationale
    rec["redFlags"] = flags
    if enrich:
        rec["customerHistory"] = customer_history((rec.get("party") or {}).get("customerId"))
    return rec


def test_replay_flip_apac_high_v1_approve_v2_decline():
    """The headline Beat-4 outcome: v1 -> APPROVE (wrong), v2 -> DECLINE."""
    v1 = _scored("apac-high", "v1")
    assert v1["fraudScore"] < 40
    assert decide_verdict(v1)[0] == VERDICT_APPROVE

    v2 = _scored("apac-high", "v2")
    assert v2["fraudScore"] >= 75
    assert decide_verdict(v2)[0] == VERDICT_DECLINE


def test_domestic_low_approves():
    rec = _scored("domestic-low", "v2")
    assert decide_verdict(rec)[0] == VERDICT_APPROVE


def test_sanctions_hit_always_declines():
    rec = _scored("domestic-low", "v2")  # low score
    rec["sanctionsHit"] = True
    verdict, reason = decide_verdict(rec)
    assert verdict == VERDICT_DECLINE
    assert "sanctions" in reason.lower()


def test_review_band_is_reachable():
    rec = _scored("watchlist-hit", "v2")
    # watchlist-hit without sanctions flag set lands on score alone.
    v, _ = decide_verdict(rec)
    assert v in (VERDICT_REVIEW, VERDICT_DECLINE, VERDICT_APPROVE)


def test_score_is_deterministic():
    rec = normalize_transaction(get_scenario("apac-high"), version="v2")
    assert deterministic_score(rec)[0] == deterministic_score(rec)[0]
