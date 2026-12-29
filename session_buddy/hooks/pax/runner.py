"""Stdin entrypoint for Session-Buddy's Pax capture hook set.

Invoked from a ``.pax/hooks/hooks.json`` manifest as
``python -m session_buddy.hooks.pax <event>``. Reads the hook JSON from
stdin, publishes the narrow capture event through the existing
``BodaiEventsPublisher``, and always exits 0 so a capture failure never
blocks Pax startup, a prompt, or a compaction.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from session_buddy.mcp.events.bodai_events_publisher import BodaiEventsPublisher
from session_buddy.settings import get_settings

from .capture import CapturePublisher, PaxCaptureHooks, build_pax_capture_event
from .store import PaxStoreConfig

logger = logging.getLogger(__name__)


def parse_hook_payload(raw: str) -> dict[str, object]:
    """Parse a Pax hook stdin payload; tolerate empty or malformed input."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError, ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _publisher_from_settings(settings: Any) -> BodaiEventsPublisher:
    events = getattr(settings, "bodai_events", None)
    if events is None:
        return BodaiEventsPublisher()
    return BodaiEventsPublisher(
        stream=events.stream,
        consumer_group=events.consumer_group,
        enabled=events.enabled,
    )


async def run_hook(
    event_name: str,
    *,
    raw_payload: str = "",
    publisher: CapturePublisher | BodaiEventsPublisher | None = None,
    store_config: PaxStoreConfig | None = None,
    settings: Any = None,
    payload: Mapping[str, object] | None = None,
) -> str | None:
    """Run one Pax capture hook and return the stream message id (or None)."""
    data = dict(payload) if payload is not None else parse_hook_payload(raw_payload)
    resolved_settings = settings
    if resolved_settings is None:
        try:
            resolved_settings = get_settings()
        except Exception as exc:  # noqa: BLE001 — cli_top_level: settings tolerated
            logger.warning("pax capture: settings unavailable: %s", exc)
            resolved_settings = None
    config = store_config
    if config is None:
        config = (
            PaxStoreConfig.from_settings(resolved_settings)
            if resolved_settings is not None
            else PaxStoreConfig()
        )
    try:
        event = build_pax_capture_event(event_name, data, store_config=config)
    except TypeError, ValueError:
        logger.warning("pax capture: invalid event %r", event_name)
        return None
    if event is None:
        return None
    owned: BodaiEventsPublisher | None = None
    active_publisher = publisher
    if active_publisher is None:
        if resolved_settings is None:
            return None
        try:
            owned = _publisher_from_settings(resolved_settings)
            await owned.init()
        except Exception as exc:  # noqa: BLE001 — cli_top_level: exit 0 with no bus
            logger.warning("pax capture: publisher init failed: %s", exc)
            return None
        active_publisher = owned
    try:
        hooks = PaxCaptureHooks(active_publisher, store_config=config)
        return await hooks.publish_event(event)
    except Exception as exc:  # noqa: BLE001 — cli_top_level: hook must exit 0
        logger.warning("pax capture: %s failed: %s", event_name, exc)
        return None
    finally:
        if owned is not None:
            try:
                await owned.cleanup()
            except Exception as exc:  # noqa: BLE001 — cli_top_level: cleanup tolerated
                logger.debug("pax capture: publisher cleanup failed: %s", exc)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m session_buddy.hooks.pax",
        description=(
            "Publish one narrow Pax capture event from a Pax hook stdin "
            "payload to a bodai.hooks.* channel."
        ),
    )
    parser.add_argument("event", nargs="?", default=None, help="Pax hook event")
    parser.add_argument(
        "--event",
        dest="event_option",
        default=None,
        help="Pax hook event (alternative to the positional argument)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Hook entry point: always returns 0."""
    parser = _build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit:
        return 0
    event_name = args.event_option or args.event
    if not event_name:
        return 0
    try:
        raw = sys.stdin.read()
    except OSError:
        raw = ""
    try:
        asyncio.run(run_hook(event_name, raw_payload=raw))
    except Exception as exc:  # noqa: BLE001 — cli_top_level: hook must exit 0
        sys.stderr.write(f"session_buddy pax capture hook failed: {exc}\n")
        sys.stderr.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
