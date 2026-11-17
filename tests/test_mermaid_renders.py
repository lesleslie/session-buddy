"""Wave-11 CI guard: every fenced mermaid block in this repo must parse.

Wraps `session_buddy.tools.mermaid_validator.renderer.find_broken_mermaid_blocks`,
which uses `mermaid.parse()` via Node.js (no chrome dependency). Mirrors
the ratchet pattern established by the crackerjack wave-9 guard.

The guard needs a Node toolchain: `mermaid-cli` (e.g. `brew install
mermaid-cli`), `jsdom` (`npm install -g jsdom` for a machine-wide install,
or `npm install` in the repo for the lockfile-pinned one), and `node` itself.
A machine-wide jsdom is what makes the guard work inside a git worktree:
`node_modules/` is gitignored, so a fresh worktree never carries the
repo-local copy.

A missing toolchain means the diagrams were never checked, which is a
different thing from a diagram being broken, so it is reported as such.
Whether that condition is tolerated is a property of the REPO, not of the
environment: see `[tool.mermaid_guard] policy` in pyproject.toml. The
SESSION_BUDDY_REQUIRE_MERMAID environment variable can only tighten the
policy to "required"; it can never loosen it, so no environment can disable a
guard the repo requires.

If this test fails, run
`python -c "import importlib.util as u; m=u.spec_from_file_location('r','session_buddy/tools/mermaid_validator/renderer.py'); r=u.module_from_spec(m); m.loader.exec_module(r); [print(e) for e in r.find_broken_mermaid_blocks()]"`
to see the broken blocks directly.

Note: We load `renderer.py` via importlib rather than `from session_buddy.tools
import renderer` because `session_buddy/tools/__init__.py` is a heavy MCP
backward-compat shim that imports all MCP tool modules. Loading the file
directly keeps the test fast and avoids dragging the full MCP stack into
this lightweight validator.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

# Load renderer.py directly to bypass session_buddy/tools/__init__.py.
_RENDERER_PATH = REPO_ROOT / "session_buddy" / "tools" / "mermaid_validator" / "renderer.py"
_spec = importlib.util.spec_from_file_location(
    "session_buddy.tools.mermaid_validator.renderer",
    _RENDERER_PATH,
)
if _spec is None or _spec.loader is None:
    raise ImportError(f"could not load spec for {_RENDERER_PATH}")
_renderer = importlib.util.module_from_spec(_spec)
sys.modules["session_buddy.tools.mermaid_validator.renderer"] = _renderer
sys.modules["session_buddy.tools.mermaid_validator"] = importlib.util.module_from_spec(
    importlib.util.spec_from_file_location(
        "session_buddy.tools.mermaid_validator",
        REPO_ROOT / "session_buddy" / "tools" / "mermaid_validator" / "__init__.py",
    )
) if (REPO_ROOT / "session_buddy" / "tools" / "mermaid_validator" / "__init__.py").exists() else importlib.util.module_from_spec(
    importlib.util.spec_from_file_location(
        "session_buddy.tools.mermaid_validator",
        REPO_ROOT / "session_buddy" / "tools" / "mermaid_validator",
    )
)
_spec.loader.exec_module(_renderer)

# The module object itself, so the tests below can monkeypatch the
# renderer's lookup helpers and reach its dataclasses.
renderer = _renderer

extract_mermaid_blocks = _renderer.extract_mermaid_blocks
find_broken_mermaid_blocks = _renderer.find_broken_mermaid_blocks
MermaidToolchainUnavailableError = _renderer.MermaidToolchainUnavailableError

REQUIRED = "required"
OPTIONAL = "optional"

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _repo_policy() -> str:
    """The guard policy declared by the repo, from pyproject.toml.

    A missing or unrecognised policy is a configuration error rather than a
    silent opt-out: a repo that has not said whether the guard is required
    has not chosen to skip it.
    """
    pyproject = REPO_ROOT / "pyproject.toml"
    try:
        with pyproject.open("rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        pytest.fail(f"could not read the mermaid guard policy from {pyproject}: {exc}")

    policy = data.get("tool", {}).get("mermaid_guard", {}).get("policy")
    if policy is None:
        pytest.fail(
            "no mermaid guard policy is configured: add "
            '[tool.mermaid_guard] policy = "required" or "optional" to pyproject.toml'
        )
    value = str(policy).strip().lower()
    if value not in (REQUIRED, OPTIONAL):
        pytest.fail(
            f"invalid mermaid guard policy {policy!r}: expected "
            f"{REQUIRED!r} or {OPTIONAL!r}"
        )
    return value


def _env_tightens_policy() -> bool:
    """Whether the environment asks for the guard to be required.

    This can only tighten the repo's policy. An unrecognised value is a
    configuration error, so a typo cannot silently disable the guard.
    """
    raw = os.environ.get("SESSION_BUDDY_REQUIRE_MERMAID")
    if raw is None:
        return False
    value = raw.strip().lower()
    if value in _TRUTHY:
        return True
    if value in _FALSY:
        return False
    pytest.fail(
        f"invalid SESSION_BUDDY_REQUIRE_MERMAID={raw!r}: expected one of "
        f"{sorted(_TRUTHY | _FALSY)}"
    )


def _effective_policy() -> str:
    """The policy in force: the repo's, tightened by the environment."""
    policy = _repo_policy()
    if _env_tightens_policy():
        return REQUIRED
    return policy


def _run_mermaid_guard(root: Path, policy: str) -> None:
    """Fail on a broken diagram; skip when the toolchain is absent.

    Args:
        root: Directory to scan for markdown files.
        policy: ``required`` to fail when the toolchain is missing,
            ``optional`` to skip.
    """
    try:
        errors = find_broken_mermaid_blocks(root=root)
    except MermaidToolchainUnavailableError as exc:
        if policy == REQUIRED:
            pytest.fail(f"mermaid validator required but unavailable: {exc}")
        pytest.skip(f"mermaid validator unavailable: {exc}")
    if errors:
        formatted = "\n".join(f"  {e.relpath}:{e.line}  {e.error}" for e in errors)
        pytest.fail(f"{len(errors)} broken mermaid block(s):\n{formatted}")


def test_all_mermaid_blocks_parse() -> None:
    """Every fenced ```mermaid block in the repo must parse via mermaid.parse()."""
    _run_mermaid_guard(REPO_ROOT, _effective_policy())


def test_extract_mermaid_blocks_finds_expected_count() -> None:
    """Sanity check: the extractor should find at least one block in the repo.

    If this fails, the extractor is silently broken (e.g., regex changed).
    """
    skip_dirs = {
        ".venv", "venv", "env", ".git", "node_modules", "dist", "build",
        ".egg-info", ".pytest_cache", ".ruff_cache", ".mypy_cache",
        ".worktrees", ".claude",
    }
    markdown_files = [
        p for p in REPO_ROOT.rglob("*.md")
        if not any(part in skip_dirs for part in p.parts)
    ]
    blocks: list = []
    for md_file in markdown_files:
        blocks.extend(extract_mermaid_blocks(md_file))
    assert len(blocks) >= 1, (
        f"expected at least one mermaid block across {len(markdown_files)} markdown files"
    )


class TestToolchainUnavailable:
    """An absent toolchain is an environment condition, not a broken diagram."""

    def _block(self) -> renderer.MermaidBlock:
        return renderer.MermaidBlock(
            file=Path("doc.md"), line=1, code="graph TD; A-->B"
        )

    def test_missing_jsdom_is_toolchain_unavailable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(renderer, "_locate_jsdom", lambda: None)
        with pytest.raises(MermaidToolchainUnavailableError, match="jsdom"):
            renderer.validate_mermaid_blocks([self._block()])

    def test_missing_mermaid_core_is_toolchain_unavailable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(renderer, "_locate_mermaid_core", lambda: None)
        with pytest.raises(MermaidToolchainUnavailableError, match="mermaid"):
            renderer.validate_mermaid_blocks([self._block()])

    def test_missing_node_is_toolchain_unavailable(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(renderer, "_locate_mermaid_core", lambda: Path("core.mjs"))
        monkeypatch.setattr(renderer, "_locate_jsdom", lambda: Path("api.js"))

        def _no_node(*args, **kwargs):
            raise FileNotFoundError("node")

        monkeypatch.setattr(subprocess, "run", _no_node)
        with pytest.raises(
            MermaidToolchainUnavailableError, match="node is not on PATH"
        ):
            renderer.validate_mermaid_blocks([self._block()])

    def test_guard_skips_when_the_policy_is_optional(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _unavailable(root=None, paths=None):
            raise MermaidToolchainUnavailableError("jsdom not found")

        monkeypatch.setattr(
            sys.modules[__name__], "find_broken_mermaid_blocks", _unavailable
        )
        with pytest.raises(pytest.skip.Exception):
            _run_mermaid_guard(REPO_ROOT, OPTIONAL)

    def test_guard_fails_when_the_policy_is_required(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _unavailable(root=None, paths=None):
            raise MermaidToolchainUnavailableError("jsdom not found")

        monkeypatch.setattr(
            sys.modules[__name__], "find_broken_mermaid_blocks", _unavailable
        )
        with pytest.raises(pytest.fail.Exception):
            _run_mermaid_guard(REPO_ROOT, REQUIRED)

    def test_jsdom_resolves_from_the_global_npm_prefix(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """jsdom is found under the global npm prefix, not only in the repo.

        `node_modules/` is gitignored, so a fresh git worktree -- which is
        where the quality gate runs -- has no repo-local jsdom. Without
        this path the guard silently skips there instead of checking.
        """
        fake = tmp_path / "node_modules" / "jsdom" / "lib" / "api.js"
        fake.parent.mkdir(parents=True)
        fake.write_text("// jsdom\n", encoding="utf-8")
        monkeypatch.delenv("SESSION_BUDDY_JSDOM", raising=False)
        monkeypatch.setattr(renderer, "DEFAULT_JSDOM_LOCATIONS", (str(fake),))
        assert renderer._locate_jsdom() == fake

    def test_guard_still_fails_on_a_broken_diagram(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _broken(root=None, paths=None):
            return [
                renderer.MermaidValidationError(
                    file=Path("doc.md"), line=3, error="parse error"
                )
            ]

        monkeypatch.setattr(
            sys.modules[__name__], "find_broken_mermaid_blocks", _broken
        )
        for policy in (OPTIONAL, REQUIRED):
            with pytest.raises(pytest.fail.Exception):
                _run_mermaid_guard(REPO_ROOT, policy)


class TestGuardPolicy:
    """The policy is owned by the repo; the environment can only tighten it."""

    def test_repo_declares_a_valid_policy(self) -> None:
        assert _repo_policy() in (REQUIRED, OPTIONAL)

    def test_repo_requires_the_guard(self) -> None:
        """The guard is required, so it cannot quietly stop guarding.

        Relaxing the policy to "optional" has to change this test as well,
        which turns the downgrade into a visible diff instead of a silent
        one.
        """
        assert _repo_policy() == REQUIRED

    def test_environment_can_tighten_the_policy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SESSION_BUDDY_REQUIRE_MERMAID", "1")
        assert _effective_policy() == REQUIRED

    def test_environment_cannot_loosen_a_required_policy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SESSION_BUDDY_REQUIRE_MERMAID", "0")
        monkeypatch.setattr(sys.modules[__name__], "_repo_policy", lambda: REQUIRED)
        assert _effective_policy() == REQUIRED

    def test_unrecognised_environment_value_is_a_configuration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SESSION_BUDDY_REQUIRE_MERMAID", "treu")
        with pytest.raises(
            pytest.fail.Exception, match="SESSION_BUDDY_REQUIRE_MERMAID"
        ):
            _effective_policy()

    def test_missing_repo_policy_is_a_configuration_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            sys.modules[__name__], "REPO_ROOT", Path("/nonexistent-repo-root")
        )
        with pytest.raises(pytest.fail.Exception, match="policy"):
            _repo_policy()
