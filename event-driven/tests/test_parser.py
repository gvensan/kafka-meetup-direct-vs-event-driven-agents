"""Unit tests for the deterministic parser + the v1/v2 region-derivation bug."""

from src.shared.parser import (
    REGION_APAC,
    REGION_DOMESTIC,
    TransactionParseError,
    normalize_transaction,
)
from src.shared.fixtures import get_scenario

import pytest


def test_apac_high_v1_misderives_region_domestic():
    """v1 BUG: a cross-border APAC txn is wrongly tagged DOMESTIC/low."""
    raw = get_scenario("apac-high")
    rec = normalize_transaction(raw, version="v1")
    assert rec["region"] == REGION_DOMESTIC
    assert rec["priority"] == "low"
    assert rec["parserVersion"] == "v1"


def test_apac_high_v2_fixes_region_to_apac_high():
    """v2 FIX: same input now resolves to APAC/high."""
    raw = get_scenario("apac-high")
    rec = normalize_transaction(raw, version="v2")
    assert rec["region"] == REGION_APAC
    assert rec["priority"] == "high"
    assert rec["parserVersion"] == "v2"


def test_domestic_low_is_domestic_in_both_versions():
    raw = get_scenario("domestic-low")
    assert normalize_transaction(raw, version="v1")["region"] == REGION_DOMESTIC
    assert normalize_transaction(raw, version="v2")["region"] == REGION_DOMESTIC


def test_determinism_same_input_same_output():
    raw = get_scenario("apac-high")
    a = normalize_transaction(raw, version="v2")
    b = normalize_transaction(raw, version="v2")
    assert a == b


def test_missing_txn_id_raises():
    with pytest.raises(TransactionParseError):
        normalize_transaction({"amount": 10}, version="v2")


def test_non_numeric_amount_raises():
    with pytest.raises(TransactionParseError):
        normalize_transaction({"txnId": "X", "amount": "abc"}, version="v2")


def test_non_dict_event_raises():
    with pytest.raises(TransactionParseError):
        normalize_transaction("{not a dict}", version="v2")
