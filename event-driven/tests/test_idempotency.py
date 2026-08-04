"""Unit tests for the idempotency claim store (spec G7)."""

import os
import tempfile

import pytest


@pytest.fixture()
def idem(monkeypatch):
    """Fresh idempotency module bound to a temp DB per test."""
    tmp = tempfile.mkdtemp()
    monkeypatch.setenv("IDEMPOTENCY_DB_PATH", os.path.join(tmp, "idem.db"))
    import importlib

    from src.shared import idempotency as mod
    importlib.reload(mod)  # rebind the module-level connection to the temp DB
    return mod


def test_first_claim_succeeds_second_fails(idem):
    assert idem.claim("corr-1", "decided") is True
    assert idem.claim("corr-1", "decided") is False   # replay / redelivery


def test_different_stage_is_independent(idem):
    assert idem.claim("corr-1", "decided") is True
    assert idem.claim("corr-1", "screened") is True


def test_already_seen(idem):
    assert idem.already_seen("corr-2", "decided") is False
    idem.claim("corr-2", "decided")
    assert idem.already_seen("corr-2", "decided") is True


def test_empty_correlation_fails_open(idem):
    # No id => cannot dedupe; both calls "succeed" so work still happens.
    assert idem.claim("", "decided") is True
    assert idem.claim("", "decided") is True


def test_reset_clears(idem):
    idem.claim("corr-3", "decided")
    idem.reset()
    assert idem.claim("corr-3", "decided") is True
