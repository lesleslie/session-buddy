"""Guard: the session-end merge trigger merges but does not push.

The merge logic lives in ``mahavishnu.core.merge_hook`` (REQ-HOSTINT-001);
``.claude/hooks/agent-merge-on-end.py`` is a thin adapter that pipes the
host's SessionEnd payload through ``python -m mahavishnu.core.merge_hook``.

The trigger fires unattended, on every way a session ends. Pushing to
``origin`` from that path is outward-facing and hard to reverse, so the
trigger invokes the pipeline with ``--no-push`` and the push stays the
operator's step.
"""

from __future__ import annotations

from typing import Protocol, cast

import pytest


class MergeHook(Protocol):
    """The trigger surface these tests use."""

    def _build_invoke_argv(self, worktree_path: str) -> list[str]: ...


@pytest.fixture
def hook_module() -> MergeHook:
    """Return the shared merge trigger module."""
    merge_hook = pytest.importorskip(
        "mahavishnu.core.merge_hook",
        reason="the shared merge trigger lives in the mahavishnu package",
    )
    return cast("MergeHook", merge_hook)


def test_invoke_argv_passes_no_push(hook_module: MergeHook) -> None:
    """The trigger's argv carries ``--no-push``.

    Dropping the flag puts the push back on the unattended path, so
    this test fails if it is removed.
    """
    argv = hook_module._build_invoke_argv("/tmp/does-not-matter")

    assert "--no-push" in argv
    assert "mahavishnu.core.merge_to_main" in argv


def test_invoke_argv_carries_no_force_flags(hook_module: MergeHook) -> None:
    """No force-push flag may ever appear in the trigger's argv.

    Belt-and-braces beside the decision doc's rule 2: the push command
    is a hard-coded string with no flags.
    """
    argv = hook_module._build_invoke_argv("/tmp/does-not-matter")

    assert "--force" not in argv
    assert "--force-with-lease" not in argv
    assert "-f" not in argv
