"""Session-end idempotency tests: one session key, one checkpoint and handoff."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from session_buddy.core.session_manager import SessionLifecycleManager

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.asyncio
async def test_end_session_skips_when_session_already_ended(tmp_path: Path) -> None:
    """A second end for an ended session key does no work."""
    manager = SessionLifecycleManager()
    key = manager._session_dir_key(tmp_path)
    manager._active_session_keys[key] = "conv-1"
    manager._ended_session_keys.add("conv-1")

    result = await manager.end_session(str(tmp_path))

    assert result == {"success": True, "already_ended": True}


@pytest.mark.asyncio
async def test_end_session_marks_session_ended_after_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A successful end records the key so the follow-up end is skipped."""
    manager = SessionLifecycleManager()
    key = manager._session_dir_key(tmp_path)
    manager._active_session_keys[key] = "conv-1"
    stores: list[dict[str, Any]] = []

    async def fake_quality(
        project_dir: Path | None = None,
    ) -> tuple[int, dict[str, Any]]:
        return 80, {"recommendations": []}

    async def fake_store(**kwargs: Any) -> bool:
        stores.append(kwargs)
        return True

    async def fake_handoff(
        summary: dict[str, Any], quality_data: dict[str, Any]
    ) -> str:
        return "handoff"

    monkeypatch.setattr(manager, "_quality_assessment_with_deadline", fake_quality)
    monkeypatch.setattr(
        manager, "_store_conversation_checkpoint_if_enabled", fake_store
    )
    monkeypatch.setattr(manager, "_generate_handoff_documentation", fake_handoff)
    monkeypatch.setattr(
        manager, "_save_handoff_documentation", lambda content, current_dir: None
    )

    first = await manager.end_session(str(tmp_path))
    assert first["success"] is True
    assert "already_ended" not in first
    assert "conv-1" in manager._ended_session_keys
    assert len(stores) == 1

    second = await manager.end_session(str(tmp_path), session_id="conv-1")
    assert second == {"success": True, "already_ended": True}
    assert len(stores) == 1
