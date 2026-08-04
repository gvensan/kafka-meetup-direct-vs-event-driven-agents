"""The wire, DIRECT-CALL edition: business events go out as HTTP telemetry.

This module keeps the exact same surface the tools use in the event-driven demo
(``as_dict`` + ``publish_event``), so every tool under ``src/tools`` is
byte-for-byte identical business logic in both demos. What changed is only the
wire underneath:

* event-driven: ``publish_event`` reaches the hosting SamAgentComponent and
  publishes the envelope on an ``acme/agent/...`` broker topic - anything can
  subscribe, including a console that attaches mid-run.
* direct-call (this file): there IS no broker, so the envelope is POSTed to the
  dashboard backend as bolt-on telemetry. If the console is down the event is
  simply lost - nobody else can ever see it. That asymmetry is part of the demo.

Publishing stays best-effort: it never raises, so observability can never crash
the pipeline.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Optional

from .events import make_envelope
from .topics import CORRELATION_PROPERTY
from .. import telemetry

log = logging.getLogger("fraud.publisher")


def as_dict(value: Any) -> Any:
    """Coerce an LLM-supplied argument into a dict when possible.

    ADK tool arguments come from the LLM, which frequently serializes a JSON
    object into a *string* rather than passing a structured object. Tools that
    expect a dict call this first so a stringified payload still works; anything
    that can't be made into a dict is returned unchanged for the caller to reject.
    """
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            parsed = json.loads(value)
        except Exception:
            return value
        return parsed if isinstance(parsed, dict) else value
    return value


def get_host_component(tool_context: Any) -> Optional[Any]:
    """Kept for interface parity with the event-driven publisher. There is no
    broker-connected host component in the direct-call demo."""
    return None


def publish_event(
    tool_context: Any,
    topic: str,
    payload: Dict[str, Any],
    correlation_id: str = "",
    event_type: str = "",
    produced_by: str = "",
    occurred_at: str = "",
) -> bool:
    """Report a business outcome event (slide-28 envelope) as HTTP telemetry.

    Same call sites, same envelope, same topic string (used as a label) as the
    event-driven demo - but delivered point-to-point to the one console that was
    hand-wired to receive it, because nothing else can observe a direct call.
    """
    if event_type:
        body = make_envelope(event_type, correlation_id, produced_by, payload, occurred_at)
    else:
        body = dict(payload)
        if correlation_id:
            body.setdefault(CORRELATION_PROPERTY, correlation_id)
    try:
        telemetry.business(topic, body)
        return True
    except Exception as exc:  # pragma: no cover - telemetry already swallows
        log.debug("business telemetry drop for %s: %s", topic, exc)
        return False
