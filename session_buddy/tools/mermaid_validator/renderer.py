from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.console import Console

console = Console()


class MermaidToolchainUnavailableError(RuntimeError):
    """The mermaid toolchain is not installed, so no diagram can be checked.

    Raised when mermaid-cli, jsdom, or node itself cannot be found. This is
    an environment condition, not a validation failure: the caller could not
    check the diagrams at all. It is deliberately distinct from the plain
    RuntimeError raised when the validator runs and fails, which is a real
    problem with the diagrams or the validator itself.
    """


# Match a fenced ```mermaid block. Captures the body.
MERMAID_FENCE_RE = re.compile(
    r"^```mermaid\b[^\n]*\n(.*?)^```\s*$",
    re.MULTILINE | re.DOTALL,
)


@dataclass(frozen=True)
class MermaidBlock:
    """A fenced mermaid block found in a `.md` file."""

    file: Path
    line: int
    code: str


@dataclass(frozen=True)
class MermaidValidationError:
    """A mermaid block that failed to parse."""

    file: Path
    line: int
    error: str

    @property
    def relpath(self) -> str:
        try:
            return str(self.file.resolve().relative_to(Path.cwd().resolve()))
        except ValueError:
            return str(self.file)


# Paths we skip when scanning. The .venv/.git/etc. defaults are honored by
# `iter_markdown_files`; the docs extras are about ignoring generated /
# vendored material that doesn't ship with the project.
DEFAULT_SKIP_DIRS = (
    ".venv",
    "venv",
    "env",
    ".git",
    "node_modules",
    "dist",
    "build",
    ".egg-info",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".worktrees",
    ".claude",
    ".crackerjack",
    "uv",
)


def iter_markdown_files(
    root: Path,
    skip_dirs: tuple[str, ...] = DEFAULT_SKIP_DIRS,
) -> list[Path]:
    """Return all `.md` files under `root`, skipping default noisiness."""
    root = root.resolve()
    out: list[Path] = []
    for path in root.rglob("*.md"):
        if any(part in skip_dirs for part in path.parts):
            continue
        out.append(path)
    return out


def extract_mermaid_blocks(path: Path) -> list[MermaidBlock]:
    """Parse a `.md` file and return every fenced ```mermaid block."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return []
    blocks: list[MermaidBlock] = []
    for match in MERMAID_FENCE_RE.finditer(text):
        start = match.start()
        # Line numbers are 1-indexed for human display.
        line = text.count("\n", 0, start) + 1
        blocks.append(MermaidBlock(file=path, line=line, code=match.group(1)))
    return blocks


# Allow-listed prefixes for the mermaid-cli install. The validator trusts
# only paths that resolve under one of these. This prevents an attacker
# from planting a directory tree on PATH and having it picked up by a
# parent-walk — the walker must still land in a trusted prefix.
DEFAULT_MERMAID_PREFIXES: tuple[str, ...] = (
    "/usr/local/Cellar/mermaid-cli/",
    "/opt/homebrew/Cellar/mermaid-cli/",
    "/usr/local/lib/node_modules/",
    "/opt/homebrew/lib/node_modules/",
)

# Allow-list for the jsdom install. Like mermaid, jsdom is dynamically
# imported and executed as code, so only these locations are trusted.
#
# The global npm prefix is searched first because mermaid-cli is a global
# install too: a global jsdom matches that shape, and unlike the repo-local
# copy it resolves from every checkout AND every git worktree. That matters
# because `node_modules/` is gitignored, so a fresh worktree -- which is
# where the quality gate runs -- never carries the repo-local install and
# the guard would silently skip instead of checking the diagrams.
#
# The repo-local `node_modules/jsdom/` is still searched by
# `_locate_jsdom`; it is the version pinned by package-lock.json.
DEFAULT_JSDOM_LOCATIONS: tuple[str, ...] = (
    "/usr/local/lib/node_modules/jsdom/lib/api.js",
    "/opt/homebrew/lib/node_modules/jsdom/lib/api.js",
)


def _locate_mermaid_core() -> Path | None:
    """Return the absolute path to `mermaid/dist/mermaid.core.mjs`, if reachable.

    Resolution order (fail-closed; returns None if no trusted path):

    1. ``SESSION_BUDDY_MERMAID_CORE`` env var (operator-pinned). Must pass
       the allow-list check.
    2. ``mmdc`` symlink resolution, validated against the allow-list.

    The Node.js runner takes the resolved path as argv[2] and uses dynamic
    ``import()`` to load it (Node ESM does NOT honor NODE_PATH for static
    imports in v18+). The path is then executed as code, so it must
    resolve to a verified, allow-listed install.
    """
    # 1. Explicit env var override (preferred for CI / production).
    env_override = os.environ.get("SESSION_BUDDY_MERMAID_CORE")
    if env_override:
        path = Path(env_override).resolve()
        if _is_trusted_mermaid_path(path):
            return path
        raise RuntimeError(
            f"SESSION_BUDDY_MERMAID_CORE={env_override} is not under a "
            f"trusted mermaid-cli prefix; refusing to import. Allowed "
            f"prefixes: {DEFAULT_MERMAID_PREFIXES}"
        )

    # 2. Walk from `mmdc` on PATH, but only return matches inside the
    # allow-list. This prevents an attacker who plants a directory on
    # PATH from having the walker resolve to a malicious install.
    bin_path = shutil.which("mmdc")
    if not bin_path:
        return None
    real = Path(bin_path).resolve()
    if not _is_trusted_mermaid_path(real):
        return None
    for candidate in real.parents:
        nm = candidate / "node_modules"
        if not (nm.is_dir() and (nm / "@mermaid-js" / "mermaid-cli").is_dir()):
            continue
        core = (
            nm
            / "@mermaid-js"
            / "mermaid-cli"
            / "node_modules"
            / "mermaid"
            / "dist"
            / "mermaid.core.mjs"
        )
        if core.is_file() and _is_trusted_mermaid_path(core):
            return core
    return None


def _locate_jsdom() -> Path | None:
    """Return the absolute path to the installed jsdom package.

    Resolution order (first match wins):

    1. ``SESSION_BUDDY_JSDOM`` env var (operator pin) -- must be a file.
    2. The global npm prefix (``DEFAULT_JSDOM_LOCATIONS``). mermaid-cli is
       a global install, so a global jsdom matches that shape, and it
       resolves from any checkout or git worktree.
    3. The repo-local ``node_modules/jsdom/``, pinned by
       ``package-lock.json``, found by walking up from this file.

    The result is the package's main entry point, `jsdom/lib/api.js`,
    which exposes the `JSDOM` class.
    """
    env_override = os.environ.get("SESSION_BUDDY_JSDOM")
    if env_override:
        path = Path(env_override).resolve()
        if path.is_file():
            return path
        raise RuntimeError(
            f"SESSION_BUDDY_JSDOM={env_override} does not exist or is not a file"
        )

    for location in DEFAULT_JSDOM_LOCATIONS:
        candidate = Path(location)
        if candidate.is_file():
            return candidate

    # Walk up from this file to find the session-buddy repo root.
    repo_root = Path(__file__).resolve()
    while repo_root != repo_root.parent:
        candidate = repo_root / "node_modules" / "jsdom" / "lib" / "api.js"
        if candidate.is_file():
            return candidate
        repo_root = repo_root.parent
    return None


def _is_trusted_mermaid_path(path: Path) -> bool:
    """Allow-list check: `path` must live under a known-good mermaid prefix."""
    resolved = str(path.resolve())
    return any(resolved.startswith(prefix) for prefix in DEFAULT_MERMAID_PREFIXES)


def validate_mermaid_blocks(
    blocks: list[MermaidBlock],
    timeout: float = 30.0,
) -> list[MermaidValidationError]:
    """Run mermaid.parse() on each block via Node.js subprocess.

    Returns a list of MermaidValidationError. Empty list means every block
    passed. The Node.js runner is
    `session_buddy/tools/mermaid_validator/validate_mermaid.mjs`,
    which uses `mermaid.parse()` (lexer-only, no chrome needed).
    """
    if not blocks:
        return []

    runner = Path(__file__).parent / "validate_mermaid.mjs"
    if not runner.exists():
        raise FileNotFoundError(f"validate_mermaid.mjs not found at {runner}")

    mermaid_core = _locate_mermaid_core()
    if not mermaid_core:
        raise MermaidToolchainUnavailableError(
            "could not find mermaid/dist/mermaid.core.mjs; install "
            "@mermaid-js/mermaid-cli (e.g. `brew install mermaid-cli`) "
            "or set a path that exposes mmdc on PATH"
        )

    jsdom = _locate_jsdom()
    if not jsdom:
        raise MermaidToolchainUnavailableError(
            "could not find jsdom at node_modules/jsdom/lib/api.js or "
            "under the global npm prefix; run `npm install -g jsdom` for a "
            "machine-wide install, or `npm install` in the session-buddy repo for "
            "the lockfile-pinned one, or set SESSION_BUDDY_JSDOM to its absolute path"
        )

    payload = _build_payload(blocks)
    completed = _run_mermaid_subprocess(runner, mermaid_core, jsdom, payload, timeout)

    if completed.returncode != 0:
        raise RuntimeError(
            f"validate_mermaid.mjs exited {completed.returncode}: "
            f"{completed.stderr.strip()[:500]}"
        )

    try:
        results = json.loads(completed.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"validate_mermaid.mjs returned invalid JSON: {e}; "
            f"stdout={completed.stdout[:200]!r}"
        ) from e

    return _parse_results(results)


def _build_payload(blocks: list[MermaidBlock]) -> str:
    """Serialize the blocks into the JSON shape the Node runner expects."""
    return json.dumps(
        [{"file": str(b.file), "line": b.line, "code": b.code} for b in blocks]
    )


def _run_mermaid_subprocess(
    runner: Path,
    mermaid_core: Path,
    jsdom: Path,
    payload: str,
    timeout: float,
) -> subprocess.CompletedProcess[str]:
    """Invoke the Node validator, translating subprocess errors into RuntimeError."""
    try:
        return subprocess.run(
            ["node", str(runner), str(mermaid_core), str(jsdom)],
            input=payload,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as e:
        raise MermaidToolchainUnavailableError(
            "node is not on PATH; install Node.js to run the mermaid CI guard"
        ) from e
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(
            f"validate_mermaid.mjs timed out after {timeout}s on {len(payload)} bytes"
        ) from e


def _parse_results(
    results: list[dict[str, Any]],
) -> list[MermaidValidationError]:
    """Filter the runner output down to entries that flagged an error."""
    return [
        MermaidValidationError(
            file=Path(entry["file"]),
            line=entry["line"],
            error=entry.get("error", "<unknown error>"),
        )
        for entry in results
        if entry.get("status") == "error"
    ]


def find_broken_mermaid_blocks(
    root: Path | None = None,
    paths: list[Path] | None = None,
) -> list[MermaidValidationError]:
    """Top-level entry point: scan `.md` files and return parse failures.

    Pass either `root` (scan recursively) or `paths` (defaults to Path.cwd()).
    """
    if paths is None:
        if root is None:
            root = Path.cwd()
        paths = iter_markdown_files(root)
    all_blocks: list[MermaidBlock] = []
    for path in paths:
        all_blocks.extend(extract_mermaid_blocks(path))
    return validate_mermaid_blocks(all_blocks)


def print_errors(errors: list[MermaidValidationError]) -> None:
    """Pretty-print the broken blocks for `session-buddy docs check-mermaid`."""
    if not errors:
        console.print("[green]✓ All mermaid blocks parse cleanly.[/green]")
        return
    console.print(f"[red]✗ {len(errors)} broken mermaid block(s):[/red]")
    for err in errors:
        console.print(f"  [red]{err.relpath}:{err.line}[/red]  {err.error}")
