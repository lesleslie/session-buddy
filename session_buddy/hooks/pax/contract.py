"""Narrow wire contract for Pax capture events (REQ-FLEETMEM-005).

The capture hook set publishes only what the corpus path needs to locate a
Pax session: the transcript or session-store reference, the session id, and
the harness identity (``pax``). Prompts, transcript rows and tool arguments
never enter this contract.

Channel names mirror ``mahavishnu.bodai_hook_bridge._channel_for``:
CamelCase and snake_case event names both kebab-case under the
``bodai.hooks.`` prefix, so this producer and the hook bridge land on the
same Redis Stream channels the spine's decoder consumes.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer

PAX_HARNESS = "pax"
CHANNEL_PREFIX = "bodai.hooks."

#: Canonical event spellings keyed by kebab-cased name so ``session_start``,
#: ``SessionStart`` and ``session-start`` resolve to one event.
_EVENT_CANONICAL: dict[str, str] = {
    "session-start": "SessionStart",
    "session-end": "SessionEnd",
    "pre-compact": "PreCompact",
    "compact": "PreCompact",
    "compaction": "PreCompact",
    "user-prompt-submit": "UserPromptSubmit",
    "turn-start": "turn_start",
    "turn-end": "turn_end",
    "stop": "Stop",
    "before-tool": "before_tool",
    "after-tool": "after_tool",
    "post-tool-use": "PostToolUse",
}


def _kebab(event: str) -> str:
    kebab = re.sub(r"(?<!^)(?=[A-Z])", "-", event).replace("_", "-").lower()
    return kebab.replace(" ", "-")


def channel_for(event: str) -> str:
    """Return the ``bodai.hooks.*`` channel for ``event``."""
    return CHANNEL_PREFIX + _kebab(event)


def normalize_event_name(event: str) -> str:
    """Return the canonical event name shared with the hook bridge."""
    raw = event.strip()
    if not raw:
        raise ValueError("event name must be non-empty")
    return _EVENT_CANONICAL.get(_kebab(raw), raw)


class PaxCaptureEvent(BaseModel):
    """Narrow capture envelope published on a ``bodai.hooks.*`` channel."""

    model_config = ConfigDict(extra="forbid")

    event: str = Field(min_length=1)
    harness: Literal["pax"] = PAX_HARNESS
    session_id: str = Field(min_length=1)
    store_kind: str | None = None
    store_ref: str | None = None
    transcript_path: str | None = None
    timestamp: str = Field(min_length=1)

    @model_serializer(mode="wrap")
    def _drop_none_fields(self, handler: Any) -> dict[str, Any]:
        """Omit unset reference fields so XADD only receives scalar values."""
        data = handler(self)
        return {key: value for key, value in data.items() if value is not None}


__all__ = [
    "CHANNEL_PREFIX",
    "PAX_HARNESS",
    "PaxCaptureEvent",
    "channel_for",
    "normalize_event_name",
]
