"""Nested payloads must survive ``BodaiEventsPublisher.publish``.

``task.updated`` carries a nested ``diff`` mapping. Redis stream field values
must be ``str | bytes | int | float``, so the adapter rejected it and the event
never reached ``bodai:events``. These tests pin that the nested value is
JSON-encoded into one string field while flat payloads keep their flat shape.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from session_buddy.mcp.events.bodai_events_publisher import (
    BodaiEventsPublisher,
    encode_stream_fields,
)
from session_buddy.mcp.tools.tasks_events import (
    TaskCompletedPayload,
    TaskCreatedPayload,
    TaskUpdatedPayload,
)

_TASK_ID = "t-" + "0" * 32
_NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
_VALID_TYPES = (str, bytes, int, float)


def _recording_publisher(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[BodaiEventsPublisher, list[dict]]:
    """Publisher whose adapter enforces Redis's field-value type rule."""
    pub = BodaiEventsPublisher()
    seen: list[dict] = []

    async def strict_enqueue(data: dict) -> str:
        for key, value in data.items():
            if not isinstance(value, _VALID_TYPES):
                msg = f"union[str, bytes, int, float] object expected; got {type(value).__name__} ({key})"
                raise TypeError(msg)
        seen.append(data)
        return "1-0"

    monkeypatch.setattr(pub._adapter, "enqueue", strict_enqueue)
    return pub, seen


@pytest.mark.asyncio
async def test_task_updated_with_nested_diff_enqueues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pub, seen = _recording_publisher(monkeypatch)
    payload = TaskUpdatedPayload(
        task_id=_TASK_ID,
        actor="alice",
        updated_at=_NOW,
        diff={"status": ("open", "done"), "priority": (1, 2)},
    )

    assert await pub.publish("task.updated", payload) == "1-0"

    assert pub.errors_total == 0
    assert pub.entities_count == 1
    (data,) = seen
    assert data["channel"] == "task.updated"
    assert data["task_id"] == _TASK_ID
    assert data["actor"] == "alice"
    assert isinstance(data["diff"], str)
    assert json.loads(data["diff"]) == {
        "status": ["open", "done"],
        "priority": [1, 2],
    }


@pytest.mark.asyncio
async def test_flat_payloads_keep_flat_shape(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pub, seen = _recording_publisher(monkeypatch)
    created = TaskCreatedPayload(
        task_id=_TASK_ID,
        owner="alice",
        actor="alice",
        created_at=_NOW,
        content_hash="a" * 64,
    )
    completed = TaskCompletedPayload(
        task_id=_TASK_ID,
        actor="alice",
        completed_at=_NOW,
        has_workflow_id=True,
    )

    await pub.publish("task.created", created)
    await pub.publish("task.completed", completed)

    assert seen[0] == {"channel": "task.created"} | created.model_dump(mode="json")
    assert seen[1] == {"channel": "task.completed"} | completed.model_dump(mode="json")
    assert seen[1]["has_workflow_id"] is True  # bool left untouched, not "true"
    assert pub.errors_total == 0


@pytest.mark.asyncio
async def test_enqueue_failure_still_degrades_gracefully(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pub = BodaiEventsPublisher()

    async def boom(data: dict) -> str:
        raise RuntimeError("redis down")

    monkeypatch.setattr(pub._adapter, "enqueue", boom)
    payload = TaskUpdatedPayload(
        task_id=_TASK_ID, actor="a", updated_at=_NOW, diff={"x": (1, 2)}
    )

    assert await pub.publish("task.updated", payload) is None
    assert pub.errors_total == 1
    assert pub.entities_count == 0


def test_encode_stream_fields_only_touches_containers() -> None:
    data = {"s": "x", "i": 1, "f": 1.5, "b": False, "d": {"k": [1]}, "l": [1, 2]}

    out = encode_stream_fields(data)

    assert {k: out[k] for k in ("s", "i", "f", "b")} == {
        "s": "x",
        "i": 1,
        "f": 1.5,
        "b": False,
    }
    assert json.loads(out["d"]) == {"k": [1]}
    assert json.loads(out["l"]) == [1, 2]
