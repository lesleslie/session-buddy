"""explicit_files plumbing through the Session-Buddy checkpoint path.

The MCP checkpoint tool accepts ``explicit_files`` so a caller working on the
main checkout can scope the auto-commit to the paths it changed (main checkout
refuses an unscoped ``git add -A``). These tests pin the forwarding through
``SessionManager`` to ``create_checkpoint_commit``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from session_buddy.core import session_manager as sm_module
from session_buddy.core.session_manager import SessionLifecycleManager


def _manager() -> SessionLifecycleManager:
    manager = object.__new__(SessionLifecycleManager)
    manager.current_project = "demo"
    manager.logger = SimpleNamespace(
        info=lambda *a, **k: None,
        warning=lambda *a, **k: None,
        debug=lambda *a, **k: None,
        error=lambda *a, **k: None,
        exception=lambda *a, **k: None,
    )
    return manager


@pytest.mark.asyncio
async def test_perform_git_checkpoint_forwards_explicit_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, object] = {}

    def fake_create(directory, project, quality_score, *, explicit_files=None):
        seen["explicit_files"] = explicit_files
        return True, "abc12345", ["ok"]

    monkeypatch.setattr(sm_module, "create_checkpoint_commit", fake_create)
    manager = _manager()
    manager._schedule_git_maintenance = AsyncMock()  # type: ignore[method-assign]

    output = await manager.perform_git_checkpoint(
        tmp_path, 80, explicit_files=["src/a.py"]
    )

    assert seen["explicit_files"] == ["src/a.py"]
    assert any("ok" in line for line in output)


@pytest.mark.asyncio
async def test_lite_checkpoint_capture_forwards_explicit_files(
    tmp_path: Path,
) -> None:
    manager = _manager()
    manager._mode_config = SimpleNamespace(enable_auto_checkpoint=False)
    manager.perform_git_checkpoint = AsyncMock(return_value=["ok"])  # type: ignore[method-assign]

    output = await manager._checkpoint_with_safety_capture(
        phase="end_of_task",
        current_dir=tmp_path,
        quality_score=80,
        explicit_files=["src/a.py"],
    )

    manager.perform_git_checkpoint.assert_awaited_once_with(
        tmp_path, 80, explicit_files=["src/a.py"]
    )
    assert output == ["ok"]


@pytest.mark.asyncio
async def test_lite_checkpoint_capture_defaults_to_no_explicit_files(
    tmp_path: Path,
) -> None:
    manager = _manager()
    manager._mode_config = SimpleNamespace(enable_auto_checkpoint=False)
    manager.perform_git_checkpoint = AsyncMock(return_value=["ok"])  # type: ignore[method-assign]

    await manager._checkpoint_with_safety_capture(
        phase="end_of_task",
        current_dir=tmp_path,
        quality_score=80,
    )

    manager.perform_git_checkpoint.assert_awaited_once_with(
        tmp_path, 80, explicit_files=None
    )
