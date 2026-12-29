"""Publish Pax capture events to the ``bodai:events`` stream.

The publisher is the existing Session-Buddy ``BodaiEventsPublisher`` — the
same producer the task system uses to write ``bodai:events``. This module
adds only the narrow ``bodai.hooks.*`` event construction; it does not
create a new transport and it never parses or stores transcript content.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Protocol

from prometheus_client import Counter
from pydantic import BaseModel

from session_buddy.mcp.events.bodai_events_publisher import BodaiEventsPublisher

from .contract import (
    PAX_HARNESS,
    PaxCaptureEvent,
    channel_for,
    normalize_event_name,
)
from .store import PaxStoreConfig, PaxStoreReference, resolve_store_reference

logger = logging.getLogger(__name__)

_CAPTURE_EVENTS_PUBLISHED = Counter(
    "session_buddy_capture_events_published_total",
    "Pax capture events published to bodai.hooks.*",
    ["harness"],
)
_CAPTURE_PUBLISH_FAILURES = Counter(
    "session_buddy_capture_publish_failures_total",
    "Pax capture events that failed to publish",
    ["harness"],
)

_LAST_EVENT_AT: dict[str, str] = {}
_CAPTURE_HOOK_EVENTS: tuple[str, ...] = (
    "session_start",
    "session_end",
    "pre_compact",
    "user_prompt_submit",
    "turn_end",
)


def capture_coverage() -> dict[str, object]:
    """Return the wired harness hooks and last published event time."""
    return {
        "harnesses": {
            PAX_HARNESS: {
                "hooks_wired": list(_CAPTURE_HOOK_EVENTS),
                "last_event_at": _LAST_EVENT_AT.get(PAX_HARNESS),
            }
        }
    }


class CapturePublisher(Protocol):
    """Publish one channel event on the ``bodai:events`` stream."""

    async def publish(self, event_type: str, payload: BaseModel) -> str | None: ...


def _first_string(
    payload: Mapping[str, object],
    *keys: str,
) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def build_pax_capture_event(
    event_name: str,
    payload: Mapping[str, object] | None = None,
    *,
    store_config: PaxStoreConfig | None = None,
    timestamp: str | None = None,
) -> PaxCaptureEvent | None:
    """Build the narrow event for one Pax hook payload.

    Returns ``None`` when the payload carries no usable ``session_id``: the
    hook still exits 0 and leaves no half-formed event on the stream.
    """
    data = payload or {}
    session_id = _first_string(data, "session_id", "sessionId")
    if session_id is None:
        logger.warning("pax capture: skipping %r without session_id", event_name)
        return None
    raw_event = _first_string(data, "hook_event_name", "event") or event_name
    event = normalize_event_name(raw_event)
    reference = resolve_store_reference(data, store_config)
    stamp = (
        _first_string(data, "timestamp") or timestamp or datetime.now(UTC).isoformat()
    )
    return _event_with_reference(event, session_id, stamp, reference)


def _event_with_reference(
    event: str,
    session_id: str,
    timestamp: str,
    reference: PaxStoreReference | None,
) -> PaxCaptureEvent:
    if reference is None:
        return PaxCaptureEvent(event=event, session_id=session_id, timestamp=timestamp)
    if reference.kind == "transcript":
        return PaxCaptureEvent(
            event=event,
            session_id=session_id,
            timestamp=timestamp,
            store_kind=reference.kind,
            store_ref=reference.location,
            transcript_path=reference.location,
        )
    return PaxCaptureEvent(
        event=event,
        session_id=session_id,
        timestamp=timestamp,
        store_kind=reference.kind,
        store_ref=reference.location,
    )


class PaxCaptureHooks:
    """Hook handlers for Pax capture events through the existing publisher."""

    def __init__(
        self,
        publisher: CapturePublisher | BodaiEventsPublisher | None,
        *,
        store_config: PaxStoreConfig | None = None,
    ) -> None:
        self.publisher = publisher
        self.store_config = store_config

    async def publish(
        self,
        event_name: str,
        payload: Mapping[str, object] | None = None,
        *,
        timestamp: str | None = None,
    ) -> str | None:
        """Publish one Pax capture event; failures are counted, never raised."""
        try:
            event = build_pax_capture_event(
                event_name,
                payload,
                store_config=self.store_config,
                timestamp=timestamp,
            )
        except TypeError, ValueError:
            _CAPTURE_PUBLISH_FAILURES.labels(harness=PAX_HARNESS).inc()
            logger.warning("pax capture: invalid event %r", event_name)
            return None
        if event is None:
            return None
        return await self.publish_event(event)

    async def publish_event(self, event: PaxCaptureEvent) -> str | None:
        """Publish an already-built narrow capture event."""
        if self.publisher is None:
            _CAPTURE_PUBLISH_FAILURES.labels(harness=PAX_HARNESS).inc()
            logger.warning("pax capture: no bodai_events publisher configured")
            return None
        channel = channel_for(event.event)
        try:
            message_id = await self.publisher.publish(channel, event)
        except Exception as exc:  # noqa: BLE001 — cli_top_level: publish errors counted
            _CAPTURE_PUBLISH_FAILURES.labels(harness=PAX_HARNESS).inc()
            logger.warning("pax capture: publish %s failed: %s", channel, exc)
            return None
        if message_id is None:
            _CAPTURE_PUBLISH_FAILURES.labels(harness=PAX_HARNESS).inc()
            return None
        _CAPTURE_EVENTS_PUBLISHED.labels(harness=PAX_HARNESS).inc()
        _LAST_EVENT_AT[PAX_HARNESS] = datetime.now(UTC).isoformat()
        return message_id

    async def on_session_start(
        self, payload: Mapping[str, object] | None = None
    ) -> str | None:
        return await self.publish("session_start", payload)

    async def on_session_end(
        self, payload: Mapping[str, object] | None = None
    ) -> str | None:
        return await self.publish("session_end", payload)

    async def on_pre_compact(
        self, payload: Mapping[str, object] | None = None
    ) -> str | None:
        return await self.publish("pre_compact", payload)

    async def on_turn_start(
        self, payload: Mapping[str, object] | None = None
    ) -> str | None:
        return await self.publish("turn_start", payload)

    async def on_user_prompt_submit(
        self, payload: Mapping[str, object] | None = None
    ) -> str | None:
        return await self.publish("user_prompt_submit", payload)

    async def on_turn_end(
        self, payload: Mapping[str, object] | None = None
    ) -> str | None:
        return await self.publish("turn_end", payload)


async def publish_pax_capture_event(
    event_name: str,
    payload: Mapping[str, object] | None = None,
    *,
    publisher: CapturePublisher | BodaiEventsPublisher | None,
    store_config: PaxStoreConfig | None = None,
    timestamp: str | None = None,
) -> str | None:
    """Build and publish one Pax capture event."""
    hooks = PaxCaptureHooks(publisher, store_config=store_config)
    return await hooks.publish(event_name, payload, timestamp=timestamp)


__all__ = [
    "CapturePublisher",
    "PaxCaptureHooks",
    "build_pax_capture_event",
    "capture_coverage",
    "publish_pax_capture_event",
]
