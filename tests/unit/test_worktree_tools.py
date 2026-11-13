"""Tests for the new worktree tools and helpers added in 2026-07-26.

Covers:
- New helpers in ``session_buddy/utils/git_worktrees.py``
  (``create_worktree``, ``remove_worktree``)
- New ``register_worktree_tools`` MCP registration function
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def _load_git_worktrees_module() -> types.ModuleType:
    """Load ``session_buddy.utils.git_worktrees`` without importing the
    full session-buddy package (which has heavy init dependencies).

    Mirrors the pattern used in ``test_git_operations.py``.
    """
    repo_root = Path(__file__).resolve().parents[2]

    package_name = "session_buddy"
    if package_name not in sys.modules:
        package = types.ModuleType(package_name)
        package.__path__ = [str(repo_root / "session_buddy")]  # type: ignore[attr-defined]
        sys.modules[package_name] = package
    else:
        package = sys.modules[package_name]

    utils_package_name = "session_buddy.utils"
    if utils_package_name not in sys.modules:
        utils_package = types.ModuleType(utils_package_name)
        utils_package.__path__ = [str(repo_root / "session_buddy" / "utils")]  # type: ignore[attr-defined]
        sys.modules[utils_package_name] = utils_package
    else:
        utils_package = sys.modules[utils_package_name]
    setattr(package, "utils", utils_package)

    module_path = repo_root / "session_buddy" / "utils" / "git_worktrees.py"
    spec = importlib.util.spec_from_file_location(
        "session_buddy.utils.git_worktrees",
        module_path,
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    setattr(utils_package, "git_worktrees", module)
    spec.loader.exec_module(module)
    return module


git_worktrees = _load_git_worktrees_module()
create_worktree = git_worktrees.create_worktree
remove_worktree = git_worktrees.remove_worktree
WorktreeInfo = git_worktrees.WorktreeInfo


@pytest.fixture
def tmp_repo(tmp_path: Path) -> Path:
    """Create an empty git repo in tmp_path with one initial commit."""

    def _run(args: list[str]) -> None:
        subprocess.run(
            args,
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            check=True,
        )

    _run(["git", "init", "-q"])
    _run(["git", "config", "user.email", "test@example.com"])
    _run(["git", "config", "user.name", "Test"])
    _run(["git", "config", "commit.gpgsign", "false"])
    (tmp_path / "README.md").write_text("hello\n")
    _run(["git", "add", "README.md"])
    _run(["git", "commit", "-q", "-m", "init"])
    return tmp_path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class TestCreateWorktree:
    def test_returns_error_when_path_is_not_a_repo(self, tmp_path: Path) -> None:
        not_repo = tmp_path / "not-a-repo"
        not_repo.mkdir()
        ok, info = create_worktree(not_repo, str(tmp_path / "wt"), branch="feat")
        assert ok is False
        assert info["error_code"] == "not_git_repository"
        assert "Not a git repository" in info["error"]

    def test_creates_worktree_with_existing_branch(self, tmp_repo: Path) -> None:
        # Make a branch first
        subprocess.run(
            ["git", "checkout", "-q", "-b", "feat-x"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "checkout", "-q", "main"], cwd=str(tmp_repo), check=True
        )

        wt_path = tmp_repo / "wt"
        ok, info = create_worktree(tmp_repo, str(wt_path), branch="feat-x")
        assert ok is True, info
        assert info["branch"] == "feat-x"
        assert info["worktree_path"] == str(wt_path)
        assert isinstance(info["head"], str) and len(info["head"]) >= 7
        assert wt_path.exists()

    def test_create_branch_with_new_branch(self, tmp_repo: Path) -> None:
        wt_path = tmp_repo / "wt-new"
        ok, info = create_worktree(
            tmp_repo,
            str(wt_path),
            branch="brand-new-branch",
            create_branch=True,
        )
        assert ok is True, info
        assert info["branch"] == "brand-new-branch"


# ---------------------------------------------------------------------------
# remove_worktree
# ---------------------------------------------------------------------------


class TestRemoveWorktree:
    def test_returns_error_when_path_is_not_a_repo(self, tmp_path: Path) -> None:
        not_repo = tmp_path / "not-a-repo"
        not_repo.mkdir()
        ok, info = remove_worktree(not_repo, str(tmp_path / "wt"))
        assert ok is False
        assert info["error_code"] == "not_git_repository"

    def test_removes_a_clean_worktree(self, tmp_repo: Path) -> None:
        # Create a worktree first (branch must exist for `git worktree add`)
        wt_path = tmp_repo / "wt-clean"
        subprocess.run(
            ["git", "checkout", "-q", "-b", "feat-clean"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "checkout", "-q", "main"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            [
                "git",
                "worktree",
                "add",
                "-q",
                str(wt_path),
                "feat-clean",
            ],
            cwd=str(tmp_repo),
            check=True,
        )
        assert wt_path.exists()

        ok, info = remove_worktree(tmp_repo, str(wt_path), force=False)
        assert ok is True, info
        assert not wt_path.exists()

    def test_dirty_worktree_refuses_without_force(self, tmp_repo: Path) -> None:
        # Create a worktree (branch must exist for `git worktree add`)
        wt_path = tmp_repo / "wt-dirty"
        subprocess.run(
            ["git", "checkout", "-q", "-b", "feat-dirty"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "checkout", "-q", "main"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "worktree", "add", "-q", str(wt_path), "feat-dirty"],
            cwd=str(tmp_repo),
            check=True,
        )
        # Make it dirty
        (wt_path / "uncommitted.txt").write_text("dirty\n")

        ok, info = remove_worktree(tmp_repo, str(wt_path), force=False)
        assert ok is False
        assert info.get("force_required") is True
        assert info.get("safety_check") == "uncommitted_changes"
        assert wt_path.exists()  # Still present

        # Force=True should clean it up
        ok, info = remove_worktree(
            tmp_repo,
            str(wt_path),
            force=True,
            force_reason="test-cleanup",
        )
        assert ok is True, info
        assert not wt_path.exists()

    def test_force_reason_preserved_in_info(self, tmp_repo: Path) -> None:
        wt_path = tmp_repo / "wt-reason"
        subprocess.run(
            ["git", "checkout", "-q", "-b", "feat-reason"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "checkout", "-q", "main"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "worktree", "add", "-q", str(wt_path), "feat-reason"],
            cwd=str(tmp_repo),
            check=True,
        )

        ok, info = remove_worktree(
            tmp_repo,
            str(wt_path),
            force=False,
            force_reason="human explicitly requested",
        )
        # Cleaner path: should NOT echo force_reason (returned only on success/force=True)
        assert ok is True
        assert info["force_reason"] == "human explicitly requested"


# ---------------------------------------------------------------------------
# WorktreeInfo head field (added for the new MCP tool contract)
# ---------------------------------------------------------------------------


class TestWorktreeInfoHead:
    def test_worktree_info_has_head_field(self) -> None:
        info = WorktreeInfo(path=Path("/tmp"), branch="main", head="abc1234")
        assert info.head == "abc1234"

    def test_worktree_info_head_defaults_empty(self) -> None:
        info = WorktreeInfo(path=Path("/tmp"), branch="main")
        assert info.head == ""


# ---------------------------------------------------------------------------
# Module export surface
# ---------------------------------------------------------------------------


class TestModuleExports:
    def test_create_worktree_is_exported(self) -> None:
        assert "create_worktree" in git_worktrees.__all__

    def test_remove_worktree_is_exported(self) -> None:
        assert "remove_worktree" in git_worktrees.__all__


# ---------------------------------------------------------------------------
# register_worktree_tools MCP registration
# ---------------------------------------------------------------------------


class FakeFastMCP:
    """Minimal FastMCP stand-in that captures registered tools.

    Lets us call ``register_worktree_tools(mcp)`` and then assert the
    three tools were registered with the expected names.
    """

    def __init__(self) -> None:
        self.tools: dict[str, object] = {}

    def tool(self) -> "object":  # noqa: D401 — context-manager-like decorator
        outer_self = self

        class _Decor:
            def __enter__(self) -> None:
                pass

            def __exit__(self, *_exc: object) -> bool:
                return False

            def __call__(self, func: object) -> object:
                outer_self.tools[func.__name__] = func  # type: ignore[attr-defined]
                return func

        return _Decor()


def _import_register_worktree_tools() -> object:
    """Load ``session_buddy.mcp.tools.worktree_tools.register_worktree_tools``
    without importing the full session-buddy package.

    The module imports ``mcp_common.fastmcp``, which is available. If
    importing the package root would be expensive, fall back to loading
    the file directly via importlib.
    """
    repo_root = Path(__file__).resolve().parents[2]
    module_path = (
        repo_root / "session_buddy" / "mcp" / "tools" / "worktree_tools.py"
    )
    spec = importlib.util.spec_from_file_location(
        "session_buddy.mcp.tools.worktree_tools",
        module_path,
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.register_worktree_tools  # type: ignore[no-any-return]


class TestRegisterWorktreeTools:
    def test_registers_three_tools(self) -> None:
        register_fn = _import_register_worktree_tools()
        mcp = FakeFastMCP()
        register_fn(mcp)
        assert set(mcp.tools) == {
            "session_buddy_list_worktrees",
            "session_buddy_create_worktree",
            "session_buddy_remove_worktree",
        }

    @pytest.mark.asyncio
    async def test_list_worktrees_returns_json_with_worktrees_field(
        self, tmp_path: Path
    ) -> None:
        """The list_worktrees tool must return a JSON string with
        a 'worktrees' list — that's the contract the Mahavishnu
        SessionBuddyWorktreeProvider expects via coordinator.list_worktrees.
        """
        # Set up a tiny git repo and a worktree
        subprocess.run(
            ["git", "init", "-q", str(tmp_path)], check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "t@example.com"],
            cwd=str(tmp_path),
            check=True,
        )
        subprocess.run(
            ["git", "config", "user.name", "T"],
            cwd=str(tmp_path),
            check=True,
        )
        subprocess.run(
            ["git", "config", "commit.gpgsign", "false"],
            cwd=str(tmp_path),
            check=True,
        )
        (tmp_path / "f.txt").write_text("a")
        subprocess.run(
            ["git", "add", "f.txt"],
            cwd=str(tmp_path),
            check=True,
        )
        subprocess.run(
            ["git", "commit", "-q", "-m", "init"],
            cwd=str(tmp_path),
            check=True,
        )

        register_fn = _import_register_worktree_tools()
        mcp = FakeFastMCP()
        register_fn(mcp)

        list_fn = mcp.tools["session_buddy_list_worktrees"]  # type: ignore[attr-defined]
        result = await list_fn(repository_path=str(tmp_path))
        payload = json.loads(result)
        assert payload["success"] is True
        assert isinstance(payload["worktrees"], list)
        # First entry should be the main worktree itself.
        # git worktree list --porcelain emits the branch as the full ref
        # ("refs/heads/main") so accept that form.
        assert payload["worktrees"], "expected at least the main worktree"
        assert any(
            wt["branch"] in ("refs/heads/main", "refs/heads/master", "main", "master")
            for wt in payload["worktrees"]
        )

    @pytest.mark.asyncio
    async def test_list_worktrees_handles_missing_path_gracefully(self) -> None:
        register_fn = _import_register_worktree_tools()
        mcp = FakeFastMCP()
        register_fn(mcp)
        list_fn = mcp.tools["session_buddy_list_worktrees"]  # type: ignore[attr-defined]
        result = await list_fn(repository_path="/nonexistent/path/that/does/not/exist")
        payload = json.loads(result)
        # Should return success=False with a clear error rather than raising
        assert payload["success"] is False
        assert "error" in payload
        assert payload.get("error_code") == "not_git_repository"


@pytest.fixture
def mock_magic() -> MagicMock:
    return MagicMock()


# Smoke: ensure module loads cleanly even if parts of session-buddy aren't importable
def test_module_imports_cleanly() -> None:
    fn = _import_register_worktree_tools()
    assert callable(fn)


# ---------------------------------------------------------------------------
# Bug 2 regression: TIMEOUT_WORKTREE_OPS exists and is wired into add/remove
# ---------------------------------------------------------------------------


class TestTimeoutConstants:
    """Regression for bug session-buddy-mcp-remove-worktree-bugs.md.

    Before the fix, ``TIMEOUT_SECONDS=30`` was shared by every git
    subprocess call. Real Bodai worktrees (``.claude/worktrees/agent-*``
    paths with thousands of files) exceeded 30s on ``git worktree remove``
    because git has to scan and rewrite the main worktree's index.

    After the fix: a separate ``TIMEOUT_WORKTREE_OPS=120`` constant is
    used by ``_run_git_worktree_remove`` and ``_run_git_worktree_add``;
    the dirty-check fast path keeps ``TIMEOUT_SECONDS=30``.
    """

    def test_timeout_worktree_ops_constant_exists(self) -> None:
        assert hasattr(git_worktrees, "TIMEOUT_WORKTREE_OPS")
        # 120s = 2 minutes — enough headroom for repos with thousands of files
        # without making a hung dirty-check wait 2 minutes (kept at 30s).
        assert git_worktrees.TIMEOUT_WORKTREE_OPS == 120
        assert git_worktrees.TIMEOUT_SECONDS == 30

    def test_remove_worktree_uses_longer_timeout(self, tmp_repo: Path) -> None:
        """Patch ``subprocess.run`` and assert that the timeout passed to
        the remove subprocess is ``TIMEOUT_WORKTREE_OPS``, not the fast
        ``TIMEOUT_SECONDS`` constant.
        """
        # First create a real worktree so remove has something to operate on
        wt_path = tmp_repo / "wt-timeout"
        subprocess.run(
            ["git", "checkout", "-q", "-b", "feat-timeout"],
            cwd=str(tmp_repo),
            check=True,
        )
        subprocess.run(
            ["git", "checkout", "-q", "main"], cwd=str(tmp_repo), check=True
        )
        subprocess.run(
            ["git", "worktree", "add", "-q", str(wt_path), "feat-timeout"],
            cwd=str(tmp_repo),
            check=True,
        )

        observed: dict[str, float] = {}

        real_run = subprocess.run

        def spy_run(*args: object, **kwargs: object) -> object:
            # Only record timeouts for ``git worktree remove`` invocations
            cmd = args[0] if args else kwargs.get("args")
            if (
                isinstance(cmd, list)
                and len(cmd) >= 3
                and cmd[0] == "git"
                and cmd[1] == "worktree"
                and cmd[2] == "remove"
            ):
                observed["timeout"] = float(kwargs.get("timeout", 0))
                # Synthesize a successful CompletedProcess so the helper returns
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout="", stderr=""
                )
            return real_run(*args, **kwargs)

        # Patch via the module's imported subprocess reference
        original = git_worktrees.subprocess.run
        git_worktrees.subprocess.run = spy_run  # type: ignore[assignment]
        try:
            ok, info = remove_worktree(tmp_repo, str(wt_path), force=False)
        finally:
            git_worktrees.subprocess.run = original  # type: ignore[assignment]

        assert ok is True, info
        assert observed.get("timeout") == git_worktrees.TIMEOUT_WORKTREE_OPS, (
            f"expected TIMEOUT_WORKTREE_OPS ({git_worktrees.TIMEOUT_WORKTREE_OPS}),"
            f" got {observed.get('timeout')}"
        )



# ---------------------------------------------------------------------------
# Security hardening: input validation (worktree_tools.py) and stderr
# sanitization (_sanitize_git_error)
# ---------------------------------------------------------------------------


class TestBranchValidation:
    """Tests that ``_is_valid_branch`` rejects unsafe branch names."""

    def test_rejects_branch_starting_with_dash(self) -> None:
        """Branches starting with ``-`` could be parsed as CLI flags by git."""
        from session_buddy.mcp.tools.worktree_tools import _is_valid_branch

        assert _is_valid_branch("-rf") is False
        assert _is_valid_branch("--upload-pack=evil") is False

    def test_rejects_path_traversal(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_valid_branch

        assert _is_valid_branch("main..feature") is False

    def test_rejects_empty(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_valid_branch

        assert _is_valid_branch("") is False

    def test_rejects_overlong(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_valid_branch

        assert _is_valid_branch("a" * 100) is False

    def test_accepts_normal_branch(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_valid_branch

        assert _is_valid_branch("feat/some-name_2.0") is True


class TestWorktreePathValidation:
    """Tests that ``_is_safe_worktree_path`` rejects unsafe paths."""

    def test_rejects_relative_paths(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_safe_worktree_path

        assert _is_safe_worktree_path("relative/path") is False
        assert _is_safe_worktree_path("./foo") is False

    def test_rejects_path_traversal(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_safe_worktree_path

        assert _is_safe_worktree_path("/tmp/../etc/passwd") is False

    def test_rejects_leading_dash(self) -> None:
        """Defense against argument injection at git subprocess level."""
        from session_buddy.mcp.tools.worktree_tools import _is_safe_worktree_path

        assert _is_safe_worktree_path("/tmp/-rf") is False

    def test_rejects_control_characters(self) -> None:
        """Control characters (NUL, TAB, newline) must be rejected.

        NUL bytes cannot appear in source code (PEP 751) so the test path
        is built at runtime via ``chr(0)``.
        """
        from session_buddy.mcp.tools.worktree_tools import _is_safe_worktree_path

        for ctrl in (chr(0), chr(9), chr(10), chr(13)):
            bad_path = "/tmp/foo" + ctrl + "bar"
            assert _is_safe_worktree_path(bad_path) is False, ctrl

    def test_accepts_normal_absolute_path(self) -> None:
        from session_buddy.mcp.tools.worktree_tools import _is_safe_worktree_path

        assert _is_safe_worktree_path("/tmp/worktrees/mahavishnu/feat") is True


class TestStderrSanitization:
    """Tests that ``_sanitize_git_error`` redacts sensitive info."""

    def test_redacts_absolute_paths(self) -> None:
        from session_buddy.utils.git_worktrees import _sanitize_git_error

        result = _sanitize_git_error(
            "fatal: /Users/secret/owner/path/.git/worktrees/foo: bad ref",
            "/Users/secret/owner/path/.git/worktrees/foo",
        )
        # Both the absolute path pattern AND the specific worktree path
        # should be redacted
        assert "secret" not in result
        assert "bad ref" in result  # non-path text preserved

    def test_empty_input_returns_empty(self) -> None:
        from session_buddy.utils.git_worktrees import _sanitize_git_error

        assert _sanitize_git_error("", "/anywhere") == ""

    def test_real_worktree_error_keeps_meaningful_message(self) -> None:
        """Regression for bug session-buddy-mcp-remove-worktree-bugs.md.

        Before the fix, the broader ``/[\w./_-]+`` regex matched the
        actual worktree path and replaced it with the literal text
        ``<path>``, producing ``fatal: '<path>' is not a working tree``.
        Operators had no idea what failed. The fix replaces the explicit
        worktree path FIRST so the broader regex cannot match it.
        """
        from session_buddy.utils.git_worktrees import _sanitize_git_error

        wt = "/Users/les/Projects/example-repo/.worktrees/feat-x"
        result = _sanitize_git_error(
            f"fatal: '{wt}' is not a working tree",
            wt,
        )
        # The meaningful git message MUST survive
        assert "is not a working tree" in result, result
        # The literal placeholders are fine; the actual path must NOT appear
        assert wt not in result
        assert "/Users/les/Projects/example-repo" not in result

    def test_single_segment_path_not_redacted(self) -> None:
        """Two-segment minimum prevents collateral redaction of short tokens.

        ``/foo`` inside an error message should pass through, not become
        ``<path>``.
        """
        from session_buddy.utils.git_worktrees import _sanitize_git_error

        result = _sanitize_git_error(
            "fatal: bad ref /x in object",
            "/Users/les/Projects/example-repo/.worktrees/feat-x",
        )
        assert "<path>" not in result
        assert "/x in object" in result
