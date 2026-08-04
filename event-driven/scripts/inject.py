#!/usr/bin/env python3
"""Publish flagged-transaction triggers to the ingress feed (spec §13).

A custom PubSub+ publisher (NOT an agent) — exactly what the dashboard's Inject
button does, but from the CLI. Publishes guaranteed (persistent) messages with a
correlationId user property so the durable ingress queue spools them.

correlationId is DERIVED from txnId (``corr-<txnId>``), so re-injecting the same
named scenario produces the SAME correlationId — used as the recorded-backup
fallback for the replay beat (Beat 4). A burst mints DISTINCT txnIds (and thus
distinct correlationIds) so the kill/resume queue depth climbs.

Usage:
    python scripts/inject.py --scenario apac-high
    python scripts/inject.py --scenario apac-high --burst 10
    python scripts/inject.py --txn TXN-9999 --scenario domestic-low
    python scripts/inject.py --poison
"""
from __future__ import annotations

import argparse
import json
import os
import sys

# Make src importable when run as `python scripts/inject.py`.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from solace.messaging.messaging_service import MessagingService  # noqa: E402
from solace.messaging.resources.topic import Topic               # noqa: E402

from src.shared.fixtures import SCENARIOS, get_scenario          # noqa: E402
from src.shared.topics import ingress_topic                      # noqa: E402


def _corr_for(txn_id: str) -> str:
    return f"corr-{txn_id}"


def build_event(scenario: str, txn_id: str | None, index: int | None) -> tuple[str, dict, str]:
    event = get_scenario(scenario)
    if txn_id:
        event["txnId"] = txn_id
    if index is not None:
        # Distinct txn per burst element so the queue depth climbs to N.
        event["txnId"] = f"{event['txnId']}-{index:03d}"
    txn = event["txnId"]
    corr = _corr_for(txn)
    event["correlationId"] = corr
    return ingress_topic(txn), event, corr


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="apac-high", choices=list(SCENARIOS),
                    help="named scenario from src.shared.fixtures")
    ap.add_argument("--txn", default="", help="override the txnId (single inject)")
    ap.add_argument("--count", type=int, default=1, help="how many distinct events to publish")
    ap.add_argument("--burst", type=int, default=0, help="alias for --count (kill/resume backlog)")
    ap.add_argument("--poison", action="store_true", help="publish one malformed event")
    args = ap.parse_args()

    host = os.environ.get("SOLACE_BROKER_URL", "tcp://localhost:55554")
    props = {
        "solace.messaging.transport.host": host,
        "solace.messaging.service.vpn-name": os.environ.get("SOLACE_BROKER_VPN", "default"),
        "solace.messaging.authentication.scheme.basic.username":
            os.environ.get("SOLACE_BROKER_USERNAME", "default"),
        "solace.messaging.authentication.scheme.basic.password":
            os.environ.get("SOLACE_BROKER_PASSWORD", "default"),
    }
    service = MessagingService.builder().from_properties(props).build()
    service.connect()
    publisher = service.create_persistent_message_publisher_builder().build()
    publisher.start()

    try:
        if args.poison:
            topic = ingress_topic("BAD999")
            msg = service.message_builder().build("{ this is : not valid json")
            publisher.publish(destination=Topic.of(topic), message=msg)
            print(f"published POISON -> {topic}")
            return 0

        n = args.burst or args.count
        if n <= 1 and not args.burst:
            topic, event, corr = build_event(args.scenario, args.txn or None, None)
            msg = (service.message_builder()
                   .with_property("correlationId", corr)
                   .build(json.dumps(event)))
            publisher.publish(destination=Topic.of(topic), message=msg)
            print(f"published {corr} -> {topic} (scenario={args.scenario})")
        else:
            for i in range(1, n + 1):
                topic, event, corr = build_event(args.scenario, args.txn or None, i)
                msg = (service.message_builder()
                       .with_property("correlationId", corr)
                       .build(json.dumps(event)))
                publisher.publish(destination=Topic.of(topic), message=msg)
                print(f"published {corr} -> {topic}")
    finally:
        publisher.terminate()
        service.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
