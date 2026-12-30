#!/usr/bin/env python3
"""Git operations utilities for session management."""

from __future__ import annotations

# ruff: noqa: EXE001
import logging
import subprocess  # nosec B404
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from session_buddy.utils.time import utc_now

logger = logging.getLogger(__name__)

# Default timeout for git subprocess calls (matches WorktreeManager).
TIMEOUT_SECONDS = 30
# Long-running operations (worktree add / remove) need more headroom for
# repos with thousands of files. Bug
# session-buddy-mcp-remove-worktree-bugs.md: ``TIMEOUT_SECONDS=30`` was
# too aggressive — real Bodai worktrees (especially in
# ``.claude/worktrees/agent-*`` paths with many untracked files) can take
# well over 30s for ``git worktree remove`` because git has to scan and
# rewrite the main worktree's index.
TIMEOUT_WORKTREE_OPS = 120

__all__ = [
    "TIMEOUT_SECONDS",
    "TIMEOUT_WORKTREE_OPS",
    "WorktreeInfo",
    "_optimize_git_repository",
    "_sanitize_git_error",
    "create_checkpoint_commit",
    "create_commit",
    "create_worktree",
    "get_git_root",
    "get_git_status",
    "get_staged_files",
    "get_worktree_info",
    "is_git_operation_in_progress",
    "is_git_repository",
    "is_git_worktree",
    "list_worktrees",
    "remove_worktree",
    "schedule_automatic_git_gc",
    "stage_files",
]


@dataclass
class WorktreeInfo:
    """Information about a git worktree."""

    path: Path
    branch: str
    head: str = ""
    is_bare: bool = False
    is_detached: bool = False
    is_main_worktree: bool = False
    locked: bool = False
    prunable: bool = False


def is_git_repository(directory: str | Path) -> bool:
    """Check if the given directory is a git repository or worktree."""
    if isinstance(directory, str):
        directory = Path(directory)
    git_dir = directory / ".git"
    # Check for both main repo (.git directory) and worktree (.git file)
    return git_dir.exists() and (git_dir.is_dir() or git_dir.is_file())


def is_git_worktree(directory: Path) -> bool:
    """Check if the directory is a git worktree (not the main repository)."""
    if isinstance(directory, str):
        directory = Path(directory)
    git_path = directory / ".git"
    # Worktrees have a .git file that points to the actual git directory
    return git_path.exists() and git_path.is_file()


def get_git_root(directory: str | Path) -> Path | None:
    """Get the root directory of the git repository."""
    if not is_git_repository(directory):
        return None

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )
        return Path(result.stdout.strip())
    except subprocess.CalledProcessError:
        return None


def get_worktree_info(directory: Path) -> WorktreeInfo | None:
    """Get information about the current worktree."""
    if not is_git_repository(directory):
        return None

    try:
        # Get current branch
        branch_result = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )
        branch = branch_result.stdout.strip()

        # Check if detached HEAD
        is_detached = False
        if not branch:
            head_result = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                cwd=directory,
                check=True,
            )
            branch = f"HEAD ({head_result.stdout.strip()})"
            is_detached = True

        # Get worktree path (normalized)
        toplevel_result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )
        path = Path(toplevel_result.stdout.strip())

        return WorktreeInfo(
            path=path,
            branch=branch,
            is_detached=is_detached,
            is_main_worktree=not is_git_worktree(directory),
        )

    except subprocess.CalledProcessError:
        return None


def _process_worktree_line(line: str, current_worktree: dict[str, Any]) -> None:
    """Process a single line from git worktree list --porcelain output."""
    if line.startswith("worktree "):
        current_worktree["path"] = line[9:]  # Remove 'worktree ' prefix
    elif line.startswith("HEAD "):
        current_worktree["head"] = line[5:]  # Remove 'HEAD ' prefix
    elif line.startswith("branch "):
        current_worktree["branch"] = line[7:]  # Remove 'branch ' prefix
    elif line == "bare":
        current_worktree["bare"] = True
    elif line == "detached":
        current_worktree["detached"] = True
    elif line.startswith("locked"):
        current_worktree["locked"] = True
    elif line == "prunable":
        current_worktree["prunable"] = True


def list_worktrees(directory: Path) -> list[WorktreeInfo]:
    """List all worktrees for the repository."""
    if not is_git_repository(directory):
        return []

    result = _run_git_worktree_list(directory)
    if result is None:
        return []

    return _parse_worktree_list_output(result.stdout)


def _run_git_worktree_list(directory: Path) -> subprocess.CompletedProcess[str] | None:
    """Run git worktree list command and return result or None on error."""
    try:
        return subprocess.run(
            ["git", "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )
    except subprocess.CalledProcessError:
        return None


def _parse_worktree_list_output(output: str) -> list[WorktreeInfo]:
    """Parse the output of git worktree list command."""
    worktrees = []
    current_worktree: dict[str, Any] = {}

    for line in output.strip().split("\n"):
        if not line:
            if current_worktree:
                worktrees.append(_parse_worktree_entry(current_worktree))
                current_worktree = {}
            continue

        _process_worktree_line(line, current_worktree)

    # Handle last worktree if exists
    if current_worktree:
        worktrees.append(_parse_worktree_entry(current_worktree))

    return worktrees


def _parse_worktree_entry(entry: dict[str, Any]) -> WorktreeInfo:
    """Parse a single worktree entry from git worktree list output."""
    path = Path(entry.get("path", ""))
    branch = entry.get("branch", entry.get("head", "unknown"))

    # Check if this is the main worktree (bare repos don't have .git file).
    # An empty ``Path("")`` resolves to ``Path(".")`` which appears to
    # "exist", so guard against that — a missing/empty path has no
    # worktree parent to inspect and is never the main worktree.
    raw_path = entry.get("path", "")
    if not raw_path:
        is_main = False
    else:
        is_main = (
            path.exists() and not (path / ".git").is_file() if path.exists() else False
        )

    return WorktreeInfo(
        path=path,
        branch=str(branch),
        head=str(entry.get("head", "")),
        is_bare=entry.get("bare", False),
        is_detached=entry.get("detached", False),
        is_main_worktree=is_main,
        locked=entry.get("locked", False),
        prunable=entry.get("prunable", False),
    )


def _run_git_worktree_add(
    repository_path: Path,
    worktree_path: str,
    branch: str,
    create_branch: bool,
) -> subprocess.CompletedProcess[str]:
    """Run ``git worktree add`` and return the result (does not raise).

    The ``--`` separator goes between options and positional arguments, so
    a ``worktree_path`` that begins with ``-`` is treated as a path, not
    a flag (defends against argument injection).
    """
    if create_branch:
        # ``git worktree add -b <branch> [--] <path>``
        cmd = ["git", "worktree", "add", "-b", branch, "--", worktree_path]
    else:
        # ``git worktree add [--] <path> <commit-ish>``
        cmd = ["git", "worktree", "add", "--", worktree_path, branch]
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(repository_path),
        check=False,
        timeout=TIMEOUT_WORKTREE_OPS,
    )


def _sanitize_git_error(stderr: str, worktree_path: str) -> str:
    """Strip absolute paths and redact the worktree_path from git stderr.

    Used by ``create_worktree`` and ``remove_worktree`` so the caller JSON
    does not leak filesystem layout to operators / logs.

    Order matters: replace the explicit ``worktree_path`` FIRST so the
    broader regex below does not match it and replace it with a literal
    ``<path>`` marker (which would swallow the meaningful part of the
    message — see bug ``session-buddy-mcp-remove-worktree-bugs.md``).
    """
    if not stderr:
        return ""
    import re as _re_sanitize

    sanitized = stderr
    # 1. Redact the specific worktree_path FIRST. Use a non-overlapping
    #    replacement so the broader regex below cannot re-match what we
    #    just replaced.
    if worktree_path:
        sanitized = sanitized.replace(worktree_path, "<wt>")
    # 2. Then replace remaining absolute paths. Require at least two path
    #    segments so single-char placeholders (``/f``) inside error messages
    #    are not collateral damage.
    sanitized = _re_sanitize.sub(r"/[\w./_-]{2,}/[\w./_-]+", "<path>", sanitized)
    # 3. Normalize our marker so the operator sees a single shape.
    sanitized = sanitized.replace("<wt>", "<path>")
    return sanitized.strip()


def create_worktree(
    repository_path: Path,
    worktree_path: str,
    branch: str,
    create_branch: bool = False,
) -> tuple[bool, dict[str, Any]]:
    """Create a git worktree in ``repository_path`` at ``worktree_path``.

    Returns:
        ``(success, info)`` where ``info`` includes ``head`` and ``branch``
        on success, or ``error``/``error_code`` on failure.
    """
    if not is_git_repository(repository_path):
        return False, {
            "error": f"Not a git repository: {repository_path}",
            "error_code": "not_git_repository",
        }

    try:
        result = _run_git_worktree_add(
            repository_path, worktree_path, branch, create_branch
        )
    except subprocess.TimeoutExpired:
        return False, {
            "error": "git worktree add timed out",
            "error_code": "timeout",
        }

    if result.returncode != 0:
        stderr_snip = (result.stderr or "").strip()
        logger.warning(
            "git worktree add failed (rc=%s) for %s: %s",
            result.returncode,
            worktree_path,
            stderr_snip,
        )
        return False, {
            "error": _sanitize_git_error(stderr_snip, worktree_path)
            or f"git worktree add failed with code {result.returncode}",
            "error_code": "worktree_add_failed",
        }

    # Capture the new worktree's HEAD SHA so callers have a stable identifier
    head_result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        cwd=worktree_path,
        check=False,
        timeout=TIMEOUT_WORKTREE_OPS,
    )
    head = head_result.stdout.strip() if head_result.returncode == 0 else ""
    return True, {
        "head": head,
        "branch": branch,
        "worktree_path": worktree_path,
    }


def _run_git_worktree_remove(
    repository_path: Path,
    worktree_path: str,
    force: bool,
) -> subprocess.CompletedProcess[str]:
    """Run ``git worktree remove`` and return the result (does not raise).

    The ``--`` separator ensures a ``worktree_path`` that begins with ``-``
    is treated as a path, not a flag (defends against argument injection).
    """
    cmd = ["git", "worktree", "remove"]
    if force:
        cmd.append("--force")
    cmd.extend(("--", worktree_path))
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(repository_path),
        check=False,
        timeout=TIMEOUT_WORKTREE_OPS,
    )


def remove_worktree(
    repository_path: Path,
    worktree_path: str,
    force: bool = False,
    force_reason: str | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Remove a git worktree.

    Returns:
        ``(success, info)``. When the worktree has uncommitted changes and
        ``force=False``, ``info`` includes ``force_required=True`` and
        ``safety_check="uncommitted_changes"`` so the caller can escalate.

        ``force_reason`` is preserved in ``info`` for audit trail purposes
        (git worktree remove does not accept a reason flag).
    """
    if not is_git_repository(repository_path):
        return False, {
            "error": f"Not a git repository: {repository_path}",
            "error_code": "not_git_repository",
        }

    # Pre-flight: refuse dirty worktrees unless the caller explicitly forces
    if not force:
        try:
            status = subprocess.run(
                ["git", "status", "--porcelain"],
                capture_output=True,
                text=True,
                cwd=worktree_path,
                check=False,
                timeout=TIMEOUT_SECONDS,
            )
            if status.returncode == 0 and status.stdout.strip():
                return False, {
                    "error": "Worktree has uncommitted changes; force required",
                    "force_required": True,
                    "safety_check": "uncommitted_changes",
                }
        except OSError, subprocess.TimeoutExpired:
            # Path may not exist / git hangs — let git worktree remove report
            pass

    try:
        result = _run_git_worktree_remove(repository_path, worktree_path, force)
    except subprocess.TimeoutExpired:
        return False, {
            "error": "git worktree remove timed out",
            "force_required": True,
            "safety_check": "dependency_block",
            "error_code": "timeout",
        }

    if result.returncode != 0:
        stderr_snip = (result.stderr or "").strip()
        logger.warning(
            "git worktree remove failed (rc=%s, force=%s) for %s: %s",
            result.returncode,
            force,
            worktree_path,
            stderr_snip,
        )
        sanitized = _sanitize_git_error(stderr_snip, worktree_path)
        if not force:
            return False, {
                "error": sanitized
                or f"git worktree remove failed with code {result.returncode}",
                "force_required": True,
                "safety_check": "dependency_block",
            }
        return False, {
            "error": sanitized
            or f"git worktree remove failed with code {result.returncode}",
            "error_code": "worktree_remove_failed",
        }

    return True, {
        "force": force,
        "force_reason": force_reason,
        "worktree_path": worktree_path,
    }


def get_git_status(directory: Path) -> tuple[list[str], list[str]]:
    """Get modified and untracked files from git status."""
    if not is_git_repository(directory):
        return [], []

    try:
        status_result = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )

        status_lines = (
            status_result.stdout.strip().split("\n")
            if status_result.stdout.strip()
            else []
        )

        return _parse_git_status(status_lines)
    except subprocess.CalledProcessError:
        return [], []


def _parse_git_status(status_lines: list[str]) -> tuple[list[str], list[str]]:
    """Parse git status output into modified and untracked files."""
    modified_files = []
    untracked_files = []

    for line in status_lines:
        if line:
            # Extract the status (first 2 characters) and file path
            status = line[:2]
            filepath = line[2:].lstrip()  # Remove leading whitespace

            if status == "??":
                untracked_files.append(filepath)
            elif status.strip():  # If status has meaningful content (not just spaces)
                modified_files.append(filepath)

    return modified_files, untracked_files


def _is_worktree(directory: Path) -> bool:
    """Detect whether ``directory`` is inside a git worktree (vs. main checkout).

    In a worktree, ``<directory>/.git`` is a file containing
    ``gitdir: <main-repo>/.git/worktrees/<name>``. In a main checkout,
    ``.git`` is a directory. This distinction is the session boundary
    for auto-checkpoints: ``git add -A`` inside a worktree is scoped to
    that worktree's working tree, while on main it sweeps the entire
    project's dirty tree. See ``stage_files`` for the policy that uses
    this check.

    Returns False when ``directory`` is not a git repository at all
    (no ``.git`` file or directory present).
    """
    git_path = Path(directory) / ".git"
    return git_path.is_file()


def stage_files(directory: Path, files: list[str]) -> bool:
    """Stage files for commit.

    Policy (worktree isolation):
    - In a worktree, ``files`` is unused — the worktree IS the session
      boundary, so ``git add -A`` is scoped to that worktree's working
      tree. ``files`` is accepted for API parity but ignored.
    - On the main checkout, ``files`` MUST be the explicit set to stage.
      An empty ``files`` on main refuses, preventing an accidental
      ``git add -A`` that would sweep unrelated dirty files into the
      checkpoint commit.
    - When ``files`` is non-empty, ``git add -- <files>`` is used (the
      ``--`` guards against filenames that start with ``-``).

    Crackerjack commit stages do not call this helper; they go through
    their own path that intentionally uses ``git add -A`` to catch
    straggler files before release. The ``files`` argument becomes
    load-bearing only on main checkouts, where the per-session boundary
    must be supplied explicitly.
    """
    if not is_git_repository(directory):
        return False

    is_worktree = _is_worktree(directory)

    # Main checkout without explicit list → refuse (unsafe sweep).
    if not is_worktree and not files:
        logger.warning(
            "stage_files_refused_unsafe_sweep",
            extra={
                "reason": "main checkout without explicit file list",
                "directory": str(directory),
            },
        )
        return False

    # Choose command: explicit list → selective; otherwise worktree bulk.
    cmd = ["git", "add", "--", *files] if files else ["git", "add", "-A"]

    try:
        subprocess.run(
            cmd,
            cwd=directory,
            capture_output=True,
            text=True,
            check=True,
        )
        return True
    except subprocess.CalledProcessError as e:
        logger.debug(
            "stage_files_git_failed",
            extra={
                "cmd": cmd,
                "stderr": e.stderr.strip() if e.stderr else "",
                "directory": str(directory),
            },
        )
        return False


def get_staged_files(directory: Path) -> list[str]:
    """Get list of staged files."""
    if not is_git_repository(directory):
        return []

    try:
        staged_result = subprocess.run(
            ["git", "diff", "--cached", "--name-only"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )

        return (
            staged_result.stdout.strip().split("\n")
            if staged_result.stdout.strip()
            else []
        )
    except subprocess.CalledProcessError:
        return []


def create_commit(directory: Path, message: str) -> tuple[bool, str]:
    """Create a git commit with the given message.

    Returns:
        tuple: (success, commit_hash or error_message)

    """
    if not is_git_repository(directory):
        return False, "Not a git repository"

    try:
        subprocess.run(
            ["git", "commit", "-m", message],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )

        # Get commit hash
        hash_result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            cwd=directory,
            check=True,
        )

        commit_hash = hash_result.stdout.strip()[:8]
        return True, commit_hash

    except subprocess.CalledProcessError as e:
        return False, e.stderr.strip() if e.stderr else str(e)


def _add_worktree_context_output(
    worktree_info: WorktreeInfo | None,
    output: list[str],
) -> None:
    """Add worktree context information to output."""
    if worktree_info:
        if worktree_info.is_main_worktree:
            output.append(f"📝 Main repository on branch '{worktree_info.branch}'")
        else:
            output.append(
                f"🌿 Worktree on branch '{worktree_info.branch}' at {worktree_info.path}",
            )


def _create_checkpoint_message(
    project: str,
    quality_score: int,
    worktree_info: WorktreeInfo | None,
) -> str:
    """Create the checkpoint commit message."""
    timestamp = utc_now().strftime("%Y-%m-%d %H:%M:%S")

    # Enhanced commit message with worktree info
    worktree_suffix = ""
    if worktree_info and not worktree_info.is_main_worktree:
        worktree_suffix = f" [worktree: {worktree_info.branch}]"

    commit_message = (
        f"checkpoint: Session checkpoint - {timestamp}{worktree_suffix}\n\n"
        f"Automatic checkpoint commit via session-management MCP server\n"
        f"Project: {project}\n"
        f"Quality Score: {quality_score}/100"
    )

    if worktree_info:
        commit_message += f"\nBranch: {worktree_info.branch}"
        if not worktree_info.is_main_worktree:
            commit_message += f"\nWorktree: {worktree_info.path}"

    return commit_message


def _validate_git_repository(directory: Path) -> tuple[bool, str, list[str]]:
    """Validate that the directory is a git repository."""
    output = []
    if not is_git_repository(directory):
        output.append("ℹ️ Not a git repository - skipping commit")
        return False, "Not a git repository", output
    return True, "", output


def _check_for_changes(directory: Path) -> tuple[list[str], list[str], list[str]]:
    """Check for modified and untracked files."""
    worktree_info = get_worktree_info(directory)
    modified_files, untracked_files = get_git_status(directory)

    output = []
    if not modified_files and not untracked_files:
        output.append("✅ Working directory is clean - no changes to commit")
        return [], [], output

    _add_worktree_context_output(worktree_info, output)
    output.append(
        f"📝 Found {len(modified_files)} modified files and {len(untracked_files)} untracked files",
    )

    if untracked_files:
        output.extend(_format_untracked_files(untracked_files))

    return modified_files, untracked_files, output


def _normalize_explicit_files(
    explicit_files: list[str] | None,
) -> list[str] | None:
    """Keep only repository-relative, non-escaping explicit paths; `None` if none remain."""
    if not explicit_files:
        return None
    cleaned: list[str] = []
    for raw in explicit_files:
        if not isinstance(raw, str):
            continue
        path = raw.strip()
        if not path or "\x00" in path or Path(path).is_absolute():
            continue
        if any(part == ".." for part in Path(path).parts):
            continue
        if path not in cleaned:
            cleaned.append(path)
    return cleaned or None


def _perform_staging_and_commit(
    directory: Path,
    project: str,
    quality_score: int,
    *,
    explicit_files: list[str] | None = None,
) -> tuple[bool, str, list[str]]:
    """Stage changes and create commit.

    Pass ``explicit_files`` to restrict the staged set on the main
    checkout. In a worktree, ``explicit_files`` is optional — the
    worktree boundary gives session scope, so an empty list falls back
    to ``git add -A`` (which is safe there). On main, an empty list
    refuses (see ``stage_files`` policy).
    """
    explicit_files = _normalize_explicit_files(explicit_files)
    output = []

    # Create commit message
    timestamp = utc_now().strftime("%Y-%m-%d %H:%M:%S")
    commit_message = (
        f"checkpoint: {project} (quality: {quality_score}/100) - {timestamp}"
    )

    # Decide the staging command (and whether to refuse up front). The
    # same worktree/main-checkout policy that ``stage_files`` enforces
    # is mirrored here so this function can capture the git stderr from
    # a real ``git add`` failure and surface it to the caller. The
    # policy only applies inside real git repositories — non-git
    # directories simply get passed through to git so callers can see
    # the underlying error.
    in_git_repo = is_git_repository(directory)
    is_worktree = _is_worktree(directory) if in_git_repo else False
    if explicit_files:
        stage_cmd = ["git", "add", "-A", "--", *explicit_files]
    elif in_git_repo and is_worktree:
        stage_cmd = ["git", "add", "-A"]
    elif in_git_repo and not explicit_files:
        # Main checkout with no explicit files — refuse to avoid sweep.
        logger.warning(
            "stage_files_refused_unsafe_sweep",
            extra={
                "reason": "main checkout without explicit file list",
                "directory": str(directory),
            },
        )
        output.append(
            "⚠️ Failed to stage changes: refused or errored "
            "(main checkout requires explicit_files)"
        )
        return False, "staging failed", output
    else:
        # Non-git directory — let ``git add`` surface the underlying error.
        stage_cmd = ["git", "add", "-A"]

    stage_result = subprocess.run(
        stage_cmd,
        cwd=directory,
        capture_output=True,
        text=True,
        check=False,
    )
    if stage_result.returncode != 0:
        stderr = stage_result.stderr.strip() if stage_result.stderr else "unknown"
        output.append(f"⚠️ Failed to stage changes: {stderr}")
        return False, "staging failed", output

    # Create commit
    commit_result = subprocess.run(
        ["git", "commit", "-m", commit_message],
        cwd=directory,
        capture_output=True,
        text=True,
        check=False,
    )

    if commit_result.returncode != 0:
        output.append(f"⚠️ Commit failed: {commit_result.stderr.strip()}")
        return False, "commit failed", output

    # Get commit hash
    hash_result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=directory,
        capture_output=True,
        text=True,
        check=False,
    )

    commit_hash = (
        hash_result.stdout.strip()[:8] if hash_result.returncode == 0 else "unknown"
    )

    output.extend(
        (
            f"✅ Checkpoint commit created successfully ({commit_hash})",
            f"   Message: {commit_message}",
        )
    )
    return True, commit_hash, output


def create_checkpoint_commit(
    directory: Path,
    project: str,
    quality_score: int,
    *,
    explicit_files: list[str] | None = None,
) -> tuple[bool, str, list[str]]:
    """Create an automatic checkpoint commit.

    Pass ``explicit_files`` when running on the main checkout to
    restrict the commit to that exact set. In a worktree the parameter
    is optional — the worktree boundary gives session scope and an
    empty list falls back to ``git add -A``. On main, an empty list
    refuses the commit to avoid sweeping unrelated dirty files.

    Returns:
        tuple: (success, commit_hash_or_error, output_messages)

    """
    # Validate git repository
    valid, error, output = _validate_git_repository(directory)
    if not valid:
        return False, error, output
    explicit_files = _normalize_explicit_files(explicit_files)

    try:
        # Check for changes
        modified_files, untracked_files, check_output = _check_for_changes(directory)
        output.extend(check_output)

        if not modified_files and not untracked_files:
            return True, "clean", output

        # Explicit paths may include new (untracked) files, which the
        # modified-only branch below would otherwise refuse.
        if explicit_files:
            success, result, commit_output = _perform_staging_and_commit(
                directory,
                project,
                quality_score,
                explicit_files=explicit_files,
            )
            output.extend(commit_output)
            return success, result, output

        # Handle modified files
        if modified_files:
            success, result, commit_output = _perform_staging_and_commit(
                directory,
                project,
                quality_score,
                explicit_files=explicit_files,
            )
            output.extend(commit_output)
            return success, result, output

        # Only untracked files remain
        if untracked_files:
            output.extend(
                (
                    "ℹ️ No staged changes to commit",
                    "   💡 Add untracked files with 'git add' if you want to include them",
                )
            )
            return False, "No staged changes", output

    except Exception as e:  # noqa: BLE001 - best-effort git operations wrapper: must return a (False, error_msg, output) tuple so the caller can render the failure
        error_msg = f"Git operations error: {e}"
        output.append(f"⚠️ {error_msg}")
        return False, error_msg, output

    return False, "Unexpected error", output


def _format_untracked_files(untracked_files: list[str]) -> list[str]:
    """Format untracked files display."""
    output = []
    output.append("🆕 Untracked files found:")

    for file in untracked_files[:10]:  # Limit to first 10 for display
        output.append(f"   • {file}")

    if len(untracked_files) > 10:
        output.append(f"   ... and {len(untracked_files) - 10} more")

    output.extend(
        (
            "⚠️ Please manually review and add untracked files if needed:",
            "   Use: git add <file> for files you want to include",
        )
    )

    return output


def _validate_numeric_range(value: int) -> tuple[bool, str]:
    """Validate numeric value is within acceptable range.

    Args:
        value: Numeric value to validate

    Returns:
        tuple: (is_valid, error_message_or_empty)
    """
    if value > 1000:
        return False, f"Value too large: {value}. Maximum allowed is 1000."
    if value < 1:
        return False, f"Value too small: {value}. Must be at least 1."
    return True, ""


def _matches_safe_pattern(prune_delay: str) -> tuple[bool, str]:
    """Check if prune delay matches any safe pattern.

    Args:
        prune_delay: Prune delay string to validate

    Returns:
        tuple: (is_valid, error_message_or_empty)
    """
    import re

    keyword_pattern = re.match(r"^(now|never)$", prune_delay, re.IGNORECASE)
    if keyword_pattern:
        return True, ""

    numeric_pattern = re.match(
        r"^(\d+)\.(seconds?|minutes?|hours?|days?|weeks?|months?|years?)$",
        prune_delay,
        re.IGNORECASE,
    )
    if numeric_pattern:
        try:
            value = int(numeric_pattern.group(1))
            return _validate_numeric_range(value)
        except ValueError:
            return False, f"Invalid numeric value in: {prune_delay}"

    return False, ""


def _validate_prune_delay(prune_delay: str) -> tuple[bool, str]:
    """Validate prune delay parameter to prevent command injection.

    SECURITY ENHANCEMENT: Added numeric range validation to prevent excessive values.

    Uses strict allowlist validation to ensure only safe git prune delays
    are accepted. Git's prune delay format is: <number>.<timeunit> or 'now'.

    Args:
        prune_delay: Prune delay string to validate

    Returns:
        tuple: (is_valid, error_message_or_empty)

    """
    is_valid, error_msg = _matches_safe_pattern(prune_delay)

    if not is_valid and not error_msg:
        return False, (
            f"Invalid prune delay '{prune_delay}'. "
            "Must be in format '<number>.<unit>' (e.g., '2.weeks') or 'now'."
        )

    return is_valid, error_msg


def is_git_operation_in_progress(directory: Path | str) -> bool:
    """Check if a git operation (rebase, merge, bisect) is in progress.

    Args:
        directory: Path to the git repository

    Returns:
        True if a git operation is in progress, False otherwise

    """
    if isinstance(directory, str):
        directory = Path(directory)

    if not is_git_repository(directory):
        return False

    git_dir = directory / ".git"

    # Check for various in-progress operation indicators
    operation_indicators = [
        "rebase-merge",  # Interactive rebase
        "rebase-apply",  # Non-interactive rebase
        "MERGE_HEAD",  # Merge in progress
        "BISECT_LOG",  # Bisect in progress
        "CHERRY_PICK_HEAD",  # Cherry-pick in progress
        "REVERT_HEAD",  # Revert in progress
        "PATCH_APPLY",  # Apply in progress
    ]

    for indicator in operation_indicators:
        if (git_dir / indicator).exists():
            return True

    return False


def schedule_automatic_git_gc(
    directory: Path | str,
    prune_delay: str = "2.weeks",
    auto_threshold: int = 6700,
) -> tuple[bool, str]:
    """Schedule automatic git garbage collection in the background.

    This runs git gc --auto in the background to avoid blocking the
    checkpoint process. The --auto flag ensures gc only runs when
    the number of loose objects exceeds the threshold.

    Args:
        directory: Path to the git repository
        prune_delay: Prune delay (e.g., 'now', '2.weeks', '1.month')
        auto_threshold: Loose object threshold to trigger gc

    Returns:
        tuple: (success, message)

    """
    if isinstance(directory, str):
        directory = Path(directory)

    if not is_git_repository(directory):
        return False, "Not a git repository"

    # Validate prune delay to prevent command injection
    is_valid, error_msg = _validate_prune_delay(prune_delay)
    if not is_valid:
        return False, error_msg

    try:
        # Configure gc.auto threshold
        subprocess.run(
            ["git", "config", "gc.auto", str(auto_threshold)],
            cwd=directory,
            capture_output=True,
            check=False,
        )

        # Schedule gc in background (non-blocking)
        # Note: prune_delay is now validated, so this is safe
        # SECURITY: Use sanitized environment to prevent sensitive data leakage
        from .subprocess_executor import SafeSubprocess

        SafeSubprocess.popen_safe(
            ["git", "gc", "--auto", f"--prune={prune_delay}"],
            allowed_commands={"git"},
            cwd=directory,
        )

        return True, f"Scheduled git gc (prune delay: {prune_delay})"

    except Exception as e:  # noqa: BLE001 - best-effort git gc scheduler: must return (False, message) so caller renders the failure rather than receiving an unhandled exception
        return False, f"Failed to schedule git gc: {e}"


def _optimize_git_repository(directory: Path) -> list[str]:
    """Optimize git repository with garbage collection and pruning.

    Performs git optimization operations to reduce repository size and improve performance.
    Returns a list of status messages for each optimization operation.

    Args:
        directory: Path to git repository to optimize

    Returns:
        List of status messages describing optimization results

    """
    results = []
    directory = Path(directory) if not isinstance(directory, Path) else directory

    # Verify it's a git repository
    if not is_git_repository(directory):
        results.append("⚠️  Not a git repository, skipping optimization")
        return results

    # Check for in-progress git operations
    if is_git_operation_in_progress(directory):
        results.append("⚠️  Git operation in progress, skipping optimization")
        return results

    # Schedule git gc with auto threshold
    success, message = schedule_automatic_git_gc(
        directory=directory,
        prune_delay="2.weeks",
        auto_threshold=6700,
    )
    results.append(message if success else f"❌ {message}")

    return results
