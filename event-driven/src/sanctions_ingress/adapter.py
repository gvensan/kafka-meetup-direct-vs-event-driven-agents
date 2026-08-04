"""Sanctions subscriber adapter (spec §8.5, Beat 3) — native Solace Python API.

A ``GatewayAdapter`` that makes the Sanctions agent a PURE EVENT SUBSCRIBER. Using
the official Solace Python Messaging API, it binds a durable
``PersistentMessageReceiver`` to ``acme/agent/*/scored/>`` — every scoring result,
any capability (the slide-24 wildcard) — and turns each one into an A2A task
addressed to the Sanctions agent, carrying the scored transaction's
``correlationId``.

This is the slide-38 payoff: bringing Sanctions online means starting this adapter
+ the Sanctions agent. NO existing agent or producer changes — Sanctions simply
subscribes to events that were already flowing. It is deliberately NOT wired into
the A2A delegation chain.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from typing import Any, Optional

from pydantic import BaseModel

from solace_agent_mesh.gateway.adapter.base import GatewayAdapter
from solace_agent_mesh.gateway.adapter.types import SamDataPart, SamTask, SamTextPart

from solace.messaging.messaging_service import MessagingService
from solace.messaging.resources.queue import Queue
from solace.messaging.resources.topic_subscription import TopicSubscription
from solace.messaging.config.message_acknowledgement_configuration import Outcome

try:
    from solace.messaging.config.missing_resources_creation_configuration import (
        MissingResourcesCreationStrategy,
    )
except Exception:  # pragma: no cover
    MissingResourcesCreationStrategy = None

log = logging.getLogger("fraud.sanctions_ingress")

CORRELATION_PROPERTY = "correlationId"


class SanctionsIngressConfig(BaseModel):
    """Validated ``adapter_config`` block from the gateway YAML."""

    broker_url: str = "tcp://localhost:55554"
    broker_vpn: str = "default"
    broker_username: str = "default"
    broker_password: str = "default"
    queue_name: str = "acme/q/sanctions/scored"
    topic: str = "acme/agent/*/scored/>"   # every scoring result, any capability
    target_agent: str = "Sanctions"


class SanctionsIngressAdapter(GatewayAdapter):
    """Subscribes to every scoring result and emits A2A tasks to Sanctions."""

    ConfigModel = SanctionsIngressConfig

    def __init__(self) -> None:
        self.context: Any = None
        self.cfg: Optional[SanctionsIngressConfig] = None
        self._service: Optional[MessagingService] = None
        self._receiver = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _resolve_config(raw: Any) -> SanctionsIngressConfig:
        if isinstance(raw, SanctionsIngressConfig):
            return raw
        inner = getattr(raw, "_pydantic_model", None)
        if isinstance(inner, SanctionsIngressConfig):
            return inner
        if isinstance(raw, dict):
            return SanctionsIngressConfig(**raw)
        return SanctionsIngressConfig(**{
            k: getattr(raw, k) for k in SanctionsIngressConfig.model_fields if hasattr(raw, k)
        })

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

        builder = (
            self._service.create_persistent_message_receiver_builder()
            .with_message_client_acknowledgement()
            .with_required_message_outcome_support(Outcome.FAILED, Outcome.REJECTED)
            .with_subscriptions([TopicSubscription.of(self.cfg.topic)])
        )
        if MissingResourcesCreationStrategy is not None:
            builder = builder.with_missing_resources_creation_strategy(
                MissingResourcesCreationStrategy.CREATE_ON_START
            )

        queue = Queue.durable_exclusive_queue(self.cfg.queue_name)
        self._receiver = builder.build(queue)
        self._receiver.start()

        self._thread = threading.Thread(target=self._consume_loop, daemon=True, name="sanctions-ingress")
        self._thread.start()
        log.info("sanctions subscriber consuming %s -> queue %s -> agent %s",
                 self.cfg.topic, self.cfg.queue_name, self.cfg.target_agent)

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

    def _consume_loop(self) -> None:
        while not self._stop.is_set():
            try:
                msg = self._receiver.receive_message(timeout=1000)
            except Exception as exc:  # pragma: no cover
                log.warning("receive error: %s", exc)
                continue
            if msg is None:
                continue

            try:
                # String for SMF payloads; fall back to bytes for MQTT/binary
                # attachments (see fraud_ingress adapter for the same guard).
                raw = msg.get_payload_as_string()
                if raw is None:
                    body = msg.get_payload_as_bytes()
                    raw = body.decode("utf-8") if body else None
                envelope = json.loads(raw)
                if not isinstance(envelope, dict):
                    raise ValueError("scored payload is not a JSON object")
            except Exception as exc:
                log.warning("unparseable scored event nacked: %s", exc)
                self._settle(msg, Outcome.FAILED)
                continue

            corr = (
                msg.get_property(CORRELATION_PROPERTY)
                or envelope.get(CORRELATION_PROPERTY)
                or (envelope.get("data") or {}).get(CORRELATION_PROPERTY)
                or ""
            )
            external_input = {
                "payload": envelope,
                "topic": msg.get_destination_name(),
                "user_properties": {CORRELATION_PROPERTY: corr} if corr else {},
            }
            try:
                future = asyncio.run_coroutine_threadsafe(
                    self.context.handle_external_input(external_input), self._loop
                )
                future.result(timeout=60)
                self._receiver.ack(msg)
            except Exception as exc:
                log.warning("sanctions forward failed, nacking: %s", exc)
                self._settle(msg, Outcome.FAILED)

    def _settle(self, msg: Any, outcome: Outcome) -> None:
        try:
            self._receiver.settle(msg, outcome)
        except Exception as exc:  # pragma: no cover
            log.warning("settle(%s) failed: %s", outcome, exc)

    async def prepare_task(self, external_input: Any, endpoint_context: Any = None) -> SamTask:
        envelope = external_input["payload"]
        props = external_input.get("user_properties") or {}
        correlation_id = (
            props.get(CORRELATION_PROPERTY)
            or envelope.get(CORRELATION_PROPERTY)
            or (envelope.get("data") or {}).get(CORRELATION_PROPERTY)
            or ""
        )
        return SamTask(
            target_agent=self.cfg.target_agent,
            parts=[
                SamDataPart(
                    data={CORRELATION_PROPERTY: correlation_id},
                    metadata={CORRELATION_PROPERTY: correlation_id,
                              "source_topic": external_input.get("topic")},
                ),
                SamTextPart(
                    text=(
                        "A transaction was just scored. Screen its party against the "
                        "sanctions watchlist by calling screen_party with correlationId "
                        f"'{correlation_id}'."
                    )
                ),
            ],
            session_id=correlation_id or None,
            # Streaming makes the gateway stamp a2aStatusTopic (gateway/status/
            # sanctions-ingress-gw/...). Without it, the Sanctions agent falls back
            # to publishing status under its own name, which SAM Visualizer draws
            # as a phantom "Sanctions" gateway (same fix as fraud_ingress).
            is_streaming=True,
            platform_context={CORRELATION_PROPERTY: correlation_id,
                              "source_topic": external_input.get("topic")},
        )
