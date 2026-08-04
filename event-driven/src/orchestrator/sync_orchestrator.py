"""Synchronous orchestrator — Beat 1, OPTIONAL (spec §11, G10).

This is the slide-7 code: direct, blocking, in-process calls
``intake -> fraud -> enrich -> decision`` with NO broker and NO recovery. It
exists ONLY to be killed on stage: when the fraud step is killed (or
``--fail-at fraud`` is set), the chain HANGS and the request DIES mid-flight —
the work and any spent tokens are lost, nothing is recoverable. That is the whole
point: the orchestrated, synchronous version cannot survive a mid-request failure.

Contrast with the mesh demo (Beats 2-4), where the same work is choreographed over
the broker and a killed agent's work simply parks on a durable queue.

Run:
    python -m src.orchestrator.sync_orchestrator --scenario apac-high
    python -m src.orchestrator.sync_orchestrator --scenario apac-high --fail-at fraud
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any, Dict

from ..shared.fixtures import customer_history, get_scenario, is_sanctioned
from ..shared.parser import normalize_transaction
from ..shared.scoring import decide_verdict, deterministic_score

STEPS = ("intake", "fraud", "enrich", "decision")


def _log(step: str, msg: str) -> None:
    print(f"[{step:8}] {msg}", flush=True)


def _maybe_fail(step: str, fail_at: str) -> None:
    """Simulate the agent dying mid-request: block forever, then the request dies.

    On stage you would instead literally kill the process here. Either way the
    synchronous caller is stuck — there is no queue, no retry, no recovery.
    """
    if step == fail_at:
        _log(step, "!! step crashed / unreachable — synchronous chain now HANGS "
                   "(no broker, no durable queue). The request is lost. Ctrl-C to give up.")
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            _log(step, "request abandoned — work and any spent tokens are gone. Nothing recoverable.")
            sys.exit(1)


def run(scenario: str, fail_at: str = "") -> Dict[str, Any]:
    raw = get_scenario(scenario)

    # --- intake (blocking, in-process) ---
    _maybe_fail("intake", fail_at)
    record = normalize_transaction(raw)
    _log("intake", f"normalized txn={record['txnId']} region={record['region']} "
                   f"priority={record['priority']} (parser={record['parserVersion']})")

    # --- fraud scoring (blocking, in-process) ---
    _maybe_fail("fraud", fail_at)
    score, rationale, flags = deterministic_score(record)
    record["fraudScore"] = score
    record["scoreRationale"] = rationale
    record["redFlags"] = flags
    _log("fraud", f"score={score} flags={flags}")

    # --- enrichment (blocking, in-process) ---
    _maybe_fail("enrich", fail_at)
    record["customerHistory"] = customer_history((record.get("party") or {}).get("customerId"))
    _log("enrich", f"history={record['customerHistory']}")

    # --- decision (blocking, in-process) ---
    _maybe_fail("decision", fail_at)
    record["sanctionsHit"] = is_sanctioned(record.get("party") or {})
    verdict, reason = decide_verdict(record)
    record["verdict"] = verdict
    record["verdictReason"] = reason
    _log("decision", f"VERDICT={verdict} ({reason})")
    return record


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Synchronous orchestrator (Beat 1, optional).")
    ap.add_argument("--scenario", default="apac-high",
                    help="named scenario from src.shared.fixtures (default apac-high)")
    ap.add_argument("--fail-at", default="", choices=("", *STEPS),
                    help="inject a mid-request failure at this step (e.g. fraud)")
    args = ap.parse_args(argv)

    print(f"=== Synchronous orchestrator: scenario={args.scenario} "
          f"fail_at={args.fail_at or 'none'} ===", flush=True)
    record = run(args.scenario, args.fail_at)
    print(f"=== Completed: {record['txnId']} -> {record['verdict']} ===", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
