"""Integration tests for Session-Buddy's Pax capture hook set.

Demonstrable check for Phase 5 (REQ-FLEETMEM-005):
``pytest tests/integration/test_capture_harness.py -k pax`` asserts a Pax
hook event reaches ``bodai.hooks.*`` with its transcript or store reference,
``session_id`` and ``harness: pax`` set. Redis is mocked at the
``BodaiEventsPublisher`` adapter boundary so the test is deterministic and
offline.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from session_buddy.hooks.pax import (
    PAX_HARNESS,
    PaxCaptureHooks,
    PaxStoreConfig,
    capture_coverage,
    resolve_store_reference,
    run_hook,
)
from session_buddy.ingesters.redaction import ALLOWED_METADATA_KEYS
from session_buddy.mcp.events.bodai_events_publisher import BodaiEventsPublisher
from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.storage.akosha_sync import HttpSyncMethod

pytestmark = [pytest.mark.integration]


def _recording_publisher(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[BodaiEventsPublisher, list[dict[str, Any]]]:
    """Return a publisher whose Redis stream write is captured in memory."""
    publisher = BodaiEventsPublisher()
    captured: list[dict[str, Any]] = []

    async def fake_enqueue(data: dict[str, Any]) -> str:
        captured.append(data)
        return f"{len(captured)}-0"

    monkeypatch.setattr(publisher._adapter, "enqueue", fake_enqueue)
    return publisher, captured


@pytest.mark.asyncio
async def test_pax_session_start_publishes_store_reference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """SessionStart carries the configured store reference, session and harness."""
    publisher, captured = _recording_publisher(monkeypatch)
    store_path = tmp_path / "sessions.db"
    payload = {
        "session_id": "pax-sess-1",
        "cwd": str(tmp_path),
        "hook_event_name": "SessionStart",
        "transcript_path": "",
        "source": "startup",
        "prompt": "content must never enter the capture contract",
    }
    hooks = PaxCaptureHooks(
        publisher,
        store_config=PaxStoreConfig(session_store_path=str(store_path)),
    )

    message_id = await hooks.on_session_start(payload)

    assert message_id == "1-0"
    assert len(captured) == 1
    event = captured[0]
    assert event["channel"] == "bodai.hooks.session-start"
    assert event["event"] == "SessionStart"
    assert event["harness"] == PAX_HARNESS
    assert event["session_id"] == "pax-sess-1"
    assert event["store_kind"] == "session_store"
    assert event["store_ref"] == str(store_path)
    assert "prompt" not in event
    assert "transcript_path" not in event
    coverage = capture_coverage()
    pax_coverage = coverage["harnesses"][PAX_HARNESS]  # type: ignore[index]
    assert "session_start" in pax_coverage["hooks_wired"]
    assert pax_coverage["last_event_at"]


@pytest.mark.asyncio
async def test_pax_turn_end_publishes_transcript_reference(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A turn event captures the transcript path Pax wrote for the session."""
    publisher, captured = _recording_publisher(monkeypatch)
    transcript = tmp_path / "transcripts" / "pax-sess-2.jsonl"
    payload = {
        "session_id": "pax-sess-2",
        "cwd": str(tmp_path),
        "hook_event_name": "Stop",
        "transcript_path": str(transcript),
        "outcome": "completed",
    }
    hooks = PaxCaptureHooks(publisher)

    message_id = await hooks.on_turn_end(payload)

    assert message_id == "1-0"
    event = captured[0]
    assert event["channel"] == "bodai.hooks.stop"
    assert event["event"] == "Stop"
    assert event["harness"] == "pax"
    assert event["session_id"] == "pax-sess-2"
    assert event["store_kind"] == "transcript"
    assert event["store_ref"] == str(transcript)
    assert event["transcript_path"] == str(transcript)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("event_name", "hook_event_name", "expected_channel"),
    [
        ("pre_compact", "PreCompact", "bodai.hooks.pre-compact"),
        ("compaction", "PreCompact", "bodai.hooks.pre-compact"),
        (
            "user_prompt_submit",
            "UserPromptSubmit",
            "bodai.hooks.user-prompt-submit",
        ),
        ("turn_end", None, "bodai.hooks.turn-end"),
    ],
)
async def test_pax_lifecycle_events_publish_expected_channels(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    event_name: str,
    hook_event_name: str | None,
    expected_channel: str,
) -> None:
    """Compaction and turn events land on the bridge-compatible channels."""
    publisher, captured = _recording_publisher(monkeypatch)
    transcript = tmp_path / "pax-sess-3.jsonl"
    payload: dict[str, object] = {
        "session_id": "pax-sess-3",
        "transcript_path": str(transcript),
    }
    if hook_event_name is not None:
        payload["hook_event_name"] = hook_event_name
    hooks = PaxCaptureHooks(publisher)

    await hooks.publish(event_name, payload)

    event = captured[0]
    assert event["channel"] == expected_channel
    assert event["harness"] == "pax"
    assert event["session_id"] == "pax-sess-3"
    assert event["transcript_path"] == str(transcript)


def test_pax_store_reference_prefers_payload_and_never_invents_path() -> None:
    """Payload references win; an unconfigured resolver returns None."""
    assert resolve_store_reference({"session_id": "s"}, PaxStoreConfig()) is None

    from_payload = resolve_store_reference(
        {"session_store": {"path": "/tmp/from-payload/sessions.db"}}
    )
    assert from_payload is not None
    assert from_payload.kind == "session_store"
    assert from_payload.location == "/tmp/from-payload/sessions.db"

    configured = resolve_store_reference(
        {"session_id": "s", "transcript_path": ""},
        PaxStoreConfig(session_store_path="/tmp/configured/sessions.db"),
    )
    assert configured is not None
    assert configured.location == "/tmp/configured/sessions.db"


def test_pax_store_reference_uses_configured_transcript_dir(tmp_path: Path) -> None:
    """A configured transcript directory is a store reference, not a path guess."""
    reference = resolve_store_reference(
        {"session_id": "s", "transcript_path": ""},
        PaxStoreConfig(transcript_dir=str(tmp_path / "transcripts")),
    )
    assert reference is not None
    assert reference.kind == "transcript_dir"
    assert reference.location == str(tmp_path / "transcripts")


@pytest.mark.asyncio
async def test_pax_runner_reads_stdin_and_publishes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The hook entrypoint parses stdin and emits one narrow capture event."""
    publisher, captured = _recording_publisher(monkeypatch)
    transcript = tmp_path / "pax-sess-4.jsonl"
    raw = json.dumps(
        {
            "session_id": "pax-sess-4",
            "hook_event_name": "SessionEnd",
            "transcript_path": str(transcript),
            "reason": "exit",
        }
    )
    settings = SimpleNamespace(
        session=SimpleNamespace(
            pax_transcript_ingest_source_dir=None,
            pax_session_store_path=None,
        )
    )

    message_id = await run_hook(
        "session_end",
        raw_payload=raw,
        publisher=publisher,
        settings=settings,
    )

    assert message_id == "1-0"
    event = captured[0]
    assert event["channel"] == "bodai.hooks.session-end"
    assert event["event"] == "SessionEnd"
    assert event["harness"] == "pax"
    assert event["session_id"] == "pax-sess-4"
    assert event["transcript_path"] == str(transcript)
    assert event["store_ref"] == str(transcript)


@pytest.mark.asyncio
async def test_pax_runner_malformed_payload_is_safe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Malformed stdin or a missing session_id never publishes or raises."""
    publisher, captured = _recording_publisher(monkeypatch)
    settings = SimpleNamespace(session=None)

    assert (
        await run_hook(
            "session_start",
            raw_payload="{not json",
            publisher=publisher,
            settings=settings,
        )
        is None
    )
    assert captured == []


def test_pax_projection_payload_records_harness() -> None:
    """The projection payload carries harness identity for origin filtering."""
    assert "harness" in ALLOWED_METADATA_KEYS
    config = AkoshaSyncConfig(
        system_id="test-system",
        cloud_endpoint="",
        upload_timeout_seconds=5,
    )
    sync = object.__new__(HttpSyncMethod)
    sync.config = config

    pax_payload = sync._serialize_conversation(
        {
            "id": "row-1",
            "content": "pax turn",
            "source_type": "pax_session",
            "metadata": {"harness": "pax"},
            "timestamp": "2026-12-28T00:00:00+00:00",
        }
    )
    claude_payload = sync._serialize_conversation(
        {
            "id": "row-2",
            "content": "claude turn",
            "source_type": "claude_code",
            "timestamp": "2026-12-28T00:00:00+00:00",
        }
    )

    assert pax_payload["metadata"]["harness"] == "pax"
    assert claude_payload["metadata"]["harness"] == "claude"
