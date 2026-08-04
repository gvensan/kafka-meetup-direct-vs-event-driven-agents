"""The wire: publish business outcome events from inside ADK tools (spec §8).

Tools reach the hosting ``SamAgentComponent`` through the ADK ToolContext and use
its ``publish_a2a_message`` primitive to emit observability events on our
``acme/agent/...`` topics (spec G2). ``correlationId`` is attached both as a
Solace user property (so the Observer can show it) and inside the payload (so it
survives every hop).

The component-access chain
(``tool_context._invocation_context.agent.host_component``) is the established
pattern used by SAM's own built-in tools. Publishing is best-effort: it returns
False (never raises) if the component is unreachable, so observability can never
crash the pipeline.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Optional

from .events import make_envelope
from .topics import CORRELATION_PROPERTY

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
    """Return the SamAgentComponent hosting the current tool, or None."""
    try:
        inv = tool_context._invocation_context
        agent = getattr(inv, "agent", None)
        return getattr(agent, "host_component", None)
    except Exception:  # pragma: no cover - defensive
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
    """Publish a business outcome event (slide-28 envelope) to ``topic``.

    ``payload`` becomes the envelope's ``data``. ``correlationId`` is attached as
    a user property and inside the envelope. Returns True on success, False if the
    component was unreachable — publishing is best-effort observability.
    """
    component = get_host_component(tool_context)
    if component is None:
        log.warning("host_component unavailable; cannot publish to %s", topic)
        return False

    if event_type:
        body = make_envelope(event_type, correlation_id, produced_by, payload, occurred_at)
    else:
        # Plain payload mode (still stamps correlationId for the observer).
        body = dict(payload)
        if correlation_id:
            body.setdefault(CORRELATION_PROPERTY, correlation_id)
    # Which INSTANCE of the agent produced this (horizontal scaling: instances are
    # started by demo-op.sh scale <agent> <n> with INSTANCE_ID=A/B/C...). Stamped
    # centrally so EVERY business event carries it, for any agent that scales out.
    body.setdefault("instance", os.environ.get("INSTANCE_ID", "A"))

    user_properties = {CORRELATION_PROPERTY: correlation_id} if correlation_id else {}
    try:
        component.publish_a2a_message(
            payload=body,
            topic=topic,
            user_properties=user_properties,
        )
        return True
    except Exception as exc:  # pragma: no cover - defensive
        log.warning("publish to %s failed: %s", topic, exc)
        return False
