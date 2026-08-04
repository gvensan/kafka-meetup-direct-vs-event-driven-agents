"""Fraud ingress adapter (spec §9) — native Solace Python Messaging API.

A ``GatewayAdapter`` for SAM's GenericGateway. On startup it opens a durable
``PersistentMessageReceiver`` (the official Solace Python Messaging API) bound to
``acme/ops/fraud/>`` with guaranteed delivery, and turns each received
flagged-transaction event into an A2A task addressed to the Intake agent,
preserving the source ``correlationId``.

Poison handling (spec G6): payloads that are not valid JSON are settled
``Outcome.FAILED`` (nacked) so the broker redelivers them up to the queue's
``max_redelivery_count`` and then dead-letters them to the fraud DMQ — they never
reach an agent and never crash the gateway.

Message Replay (Beat 4, spec §11.1) is done the NATIVE way — there is no separate
replay app and no re-publish. When the gateway is started with ``INGRESS_REPLAY``
set, this same consumer binds with ``with_message_replay(ReplayStrategy...)``, so
the broker replays the original flagged-transaction events directly to the ingress
consumer; they flow through Intake (now v2) and the live agents reprocess them.
Because the replayed events are identical, the ``correlationId`` is identical and
Decision's idempotency guard fires. ``demo-op.sh replay`` simply restarts the
gateway with ``INGRESS_REPLAY=all`` (or a replication-group-message-id).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from typing import Any, Optional

from pydantic import BaseModel

from solace_agent_mesh.gateway.adapter.base import GatewayAdapter
from solace_agent_mesh.gateway.adapter.types import SamDataPart, SamTask, SamTextPart

from solace.messaging.messaging_service import MessagingService
from solace.messaging.resources.queue import Queue
from solace.messaging.config.replay_strategy import ReplayStrategy
from solace.messaging.config.message_acknowledgement_configuration import Outcome

log = logging.getLogger("fraud.ingress")

CORRELATION_PROPERTY = "correlationId"


def _resolve_rgmid(rgmid: str):
    """Build a ReplicationGroupMessageId across SDK module-path variants."""
    for path in (
        "solace.messaging.utils.replication_group_message_id",
        "solace.messaging.config.replication_group_message_id",
        "solace.messaging.receiver.replication_group_message_id",
    ):
        try:
            mod = __import__(path, fromlist=["ReplicationGroupMessageId"])
            return mod.ReplicationGroupMessageId.of(rgmid)
        except Exception:
            continue
    raise RuntimeError("ReplicationGroupMessageId not found in this SDK build; use INGRESS_REPLAY=all.")


class FraudIngressConfig(BaseModel):
    """Validated ``adapter_config`` block from the gateway YAML."""

    broker_url: str = "tcp://localhost:55554"
    broker_vpn: str = "default"
    broker_username: str = "default"
    broker_password: str = "default"
    queue_name: str = "acme/q/ingress/fraud"
    topic: str = "acme/ops/fraud/>"
    target_agent: str = "Intake"


class FraudIngressAdapter(GatewayAdapter):
    """Subscribes to the raw flagged-transaction feed and emits A2A tasks to Intake."""

    ConfigModel = FraudIngressConfig

    def __init__(self) -> None:
        self.context: Any = None
        self.cfg: Optional[FraudIngressConfig] = None
        self._service: Optional[MessagingService] = None
        self._receiver = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _resolve_config(raw: Any) -> FraudIngressConfig:
        if isinstance(raw, FraudIngressConfig):
            return raw
        inner = getattr(raw, "_pydantic_model", None)
        if isinstance(inner, FraudIngressConfig):
            return inner
        if isinstance(raw, dict):
            return FraudIngressConfig(**raw)
        return FraudIngressConfig(**{
            k: getattr(raw, k) for k in FraudIngressConfig.model_fields if hasattr(raw, k)
        })

    @staticmethod
    def _replay_strategy():
        """Read INGRESS_REPLAY and return a ReplayStrategy, or None for live mode."""
        mode = os.environ.get("INGRESS_REPLAY", "").strip()
        if not mode:
            return None
        if mode.lower() == "all":
            log.info("INGRESS_REPLAY=all -> binding with ReplayStrategy.all_messages()")
            return ReplayStrategy.all_messages()
        log.info("INGRESS_REPLAY=%s -> binding with replication_group_message_id_based()", mode)
        return ReplayStrategy.replication_group_message_id_based(_resolve_rgmid(mode))

    # ---- lifecycle ----------------------------------------------------
    async def init(self, context: Any) -> None:
        self.context = context
        self.cfg = self._resolve_config(context.adapter_config)

        get_loop = getattr(context, "get_async_loop", None)
        self._loop = get_loop() if callable(get_loop) else asyncio.get_event_loop()

        props = {
            "solace.messaging.transport.host": self.cfg.broker_url,
            "solace.messaging.service.vpn-name": self.cfg.broker_vpn,
            "solace.messaging.authentication.scheme.basic.username": self.cfg.broker_username,
            "solace.messaging.authentication.scheme.basic.password": self.cfg.broker_password,
        }
        self._service = MessagingService.builder().from_properties(props).build()
        self._service.connect()

        # The durable ingress queue + its acme/ops/fraud/> subscription + the
        # fraud DMQ are provisioned out-of-band by scripts/broker-setup.sh (the
        # production pattern: infra provisions endpoints, apps just bind/consume).
        # So we do NOT add the subscription from the client here.
        builder = (
            self._service.create_persistent_message_receiver_builder()
            .with_message_client_acknowledgement()                       # manual ack/settle
            .with_required_message_outcome_support(Outcome.FAILED, Outcome.REJECTED)  # enable nack -> DMQ
        )

        strategy = self._replay_strategy()
        if strategy is not None:
            builder = builder.with_message_replay(strategy)  # NATIVE Solace replay

        queue = Queue.durable_exclusive_queue(self.cfg.queue_name)
        self._receiver = builder.build(queue)
        self._receiver.start()

        self._thread = threading.Thread(target=self._consume_loop, daemon=True, name="fraud-ingress")
        self._thread.start()
        log.info(
            "ingress consuming %s -> queue %s -> agent %s%s",
            self.cfg.topic, self.cfg.queue_name, self.cfg.target_agent,
            " (REPLAY MODE)" if strategy is not None else "",
        )

    async def cleanup(self) -> None:
        self._stop.set()
        try:
            if self._receiver is not None:
                self._receiver.terminate()
        except Exception:  # pragma: no cover - defensive
            pass
        try:
            if self._service is not None:
                self._service.disconnect()
        except Exception:  # pragma: no cover - defensive
            pass

    # ---- consume loop (runs in a background thread) -------------------
    def _consume_loop(self) -> None:
        while not self._stop.is_set():
            try:
                msg = self._receiver.receive_message(timeout=1000)
            except Exception as exc:  # pragma: no cover - transient broker errors
                log.warning("receive error: %s", exc)
                continue
            if msg is None:
                continue

            try:
                # Read as string (SMF string payload, e.g. scripts/inject.py) and
                # fall back to bytes: messages published over MQTT (the dashboard's
                # Inject button) arrive as a binary attachment, for which
                # get_payload_as_string() returns None.
                raw = msg.get_payload_as_string()
                if raw is None:
                    body = msg.get_payload_as_bytes()
                    raw = body.decode("utf-8") if body else None
                event = json.loads(raw)
                if not isinstance(event, dict):
                    raise ValueError("payload is not a JSON object")
            except Exception as exc:
                # Poison guard at ingress (G6): nack so the broker redelivers then
                # dead-letters to the fraud DMQ. Never reaches an agent.
                log.warning("poison event nacked at ingress: %s", exc)
                self._settle(msg, Outcome.FAILED)
                continue

            corr = msg.get_property(CORRELATION_PROPERTY) or event.get(CORRELATION_PROPERTY) or ""
            external_input = {
                "payload": event,
                "topic": msg.get_destination_name(),
                "user_properties": {CORRELATION_PROPERTY: corr} if corr else {},
            }
            try:
                future = asyncio.run_coroutine_threadsafe(
                    self.context.handle_external_input(external_input), self._loop
                )
                future.result(timeout=60)
                self._receiver.ack(msg)
                log.info("forwarded %s -> %s", msg.get_destination_name(), corr)
            except Exception as exc:
                log.warning("forward failed, nacking for redelivery: %s", exc)
                self._settle(msg, Outcome.FAILED)

    def _settle(self, msg: Any, outcome: Outcome) -> None:
        try:
            self._receiver.settle(msg, outcome)
        except Exception as exc:  # pragma: no cover - defensive
            log.warning("settle(%s) failed: %s", outcome, exc)

    # ---- the one required method: event -> A2A task ------------------
    async def prepare_task(self, external_input: Any, endpoint_context: Any = None) -> SamTask:
        event = external_input["payload"]
        props = external_input.get("user_properties") or {}
        correlation_id = (
            props.get(CORRELATION_PROPERTY)
            or event.get(CORRELATION_PROPERTY)
            or ""
        )
        if correlation_id:
            event = dict(event)
            event.setdefault(CORRELATION_PROPERTY, correlation_id)

        return SamTask(
            target_agent=self.cfg.target_agent,
            parts=[
                SamDataPart(
                    data=event,
                    metadata={
                        CORRELATION_PROPERTY: correlation_id,
                        "source_topic": external_input.get("topic"),
                    },
                ),
                SamTextPart(
                    text=(
                        "A new flagged-transaction event has arrived. "
                        "Call normalize_transaction with this event"
                        + (f" and correlationId '{correlation_id}'." if correlation_id else ".")
                    )
                ),
            ],
            session_id=correlation_id or None,
            # Streaming makes the gateway stamp a2aStatusTopic (gateway/status/
            # fraud-ingress-gw/...). Without it, agents fall back to publishing
            # status under their own name, which SAM Visualizer then draws as a
            # phantom gateway named after the agent. Updates land in the adapter's
            # default no-op handlers; the verdict still flows over mesh topics.
            is_streaming=True,
            platform_context={
                CORRELATION_PROPERTY: correlation_id,
                "source_topic": external_input.get("topic"),
            },
        )
