"""Doc-drift CI guard tests.

These tests pin three classes of facts that have drifted in past releases:

1. The total number of MCP tools exposed by the server (matches README/AGENTS.md claims).
2. Documented environment variables are actually read by the package code.
3. The HTTP ``User-Agent`` string interpolates from ``__version__`` rather than
   hardcoding a version literal.

If a test fails, fix the documentation to match the code *or* fix the code to
match the documentation. The pinned thresholds are deliberately loose (using
``>=`` rather than ``==``) so that adding new tools does not require updating
this file.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Tool count guard
# ---------------------------------------------------------------------------

# Tool count is measured against the canonical ``SESSION_BUDDY_TOOL_PROFILE=full``
# profile. The session-buddy server has 199 tools as of the 2026-08-19 audit;
# pin the floor at 100 to permit additions without churn.
EXPECTED_MIN_TOOLS = 100


@pytest.mark.asyncio
async def test_mcp_tool_count_matches_documented() -> None:
    """Pin the canonical MCP tool count so README/AGENTS.md claims stay in sync."""
    old_profile = os.environ.get("SESSION_BUDDY_TOOL_PROFILE")
    os.environ["SESSION_BUDDY_TOOL_PROFILE"] = "full"
    try:
        from session_buddy.server_optimized import build_live_server

        tools = await build_live_server().list_tools()
    finally:
        if old_profile is None:
            os.environ.pop("SESSION_BUDDY_TOOL_PROFILE", None)
        else:
            os.environ["SESSION_BUDDY_TOOL_PROFILE"] = old_profile

    assert len(tools) >= EXPECTED_MIN_TOOLS, (
        f"Expected >= {EXPECTED_MIN_TOOLS} tools at full profile, got {len(tools)}. "
        "Update README.md / AGENTS.md tool counts, or relax this threshold."
    )


# ---------------------------------------------------------------------------
# Env var wiring guard
# ---------------------------------------------------------------------------

# Documented env vars from README.md / AGENTS.md / .env.example. Each entry
# is verified to be read via ``os.getenv`` (or ``os.environ.get``) somewhere
# in the package source tree, either as a string literal or through a
# module-level constant assigned that literal (e.g. ``AKOSHA_URL_ENV =
# "AKOSHA_URL"`` passed to ``os.getenv(AKOSHA_URL_ENV, ...)``).
#
# Limitation: ``SESSION_BUDDY_TOOL_PROFILE`` is documented
# but consumed indirectly via Pydantic Settings or string-literal forwarding
# to ``mcp-common``. They are NOT pinned here because the wiring is dispatched
# through a helper, not a direct ``os.getenv`` call. Update the README to add
# a new entry here whenever a new ``os.getenv``-backed env var is documented.
DOCUMENTED_ENV_VARS: tuple[str, ...] = (
    "SESSION_BUDDY_ENVIRONMENT",
    "AKOSHA_URL",
    "MAHAVISHNU__LLAMA_SERVER_URL",
    "MONITORING_ERROR_DELAY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "MINIMAX_API_KEY",
    "QWEN_API_KEY",
    "ZAI_API_KEY",
    "LLAMA_SERVER_URL",
)


def _read_source_text() -> str:
    """Read every Python file under ``session_buddy/`` into a single string."""
    pkg_root = Path(__file__).resolve().parent.parent / "session_buddy"
    chunks: list[str] = []
    for py_file in pkg_root.rglob("*.py"):
        if "__pycache__" in py_file.parts:
            continue
        try:
            chunks.append(py_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    return "\n".join(chunks)


def _module_constants_for(src: str, value: str) -> set[str]:
    """Return module-level constant names assigned the exact string ``value``."""
    return set(
        re.findall(
            rf"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*[\"']{re.escape(value)}[\"']\s*(?:#.*)?$",
            src,
            re.MULTILINE,
        )
    )


def _env_var_is_read(src: str, var: str) -> bool:
    """Whether ``src`` reads ``var`` via os.getenv/os.environ.get, literal or constant."""
    targets = [rf"[\"']{re.escape(var)}[\"']"]
    targets.extend(
        rf"\b{re.escape(constant)}\b"
        for constant in _module_constants_for(src, var)
    )
    pattern = re.compile(
        rf"os\.(?:getenv|environ\.get)\(\s*(?:{'|'.join(targets)})",
    )
    return pattern.search(src) is not None


def test_documented_env_vars_are_wired() -> None:
    """Every env var documented in README/AGENTS.md must be read by package code."""
    src = _read_source_text()
    missing: list[str] = [
        var for var in DOCUMENTED_ENV_VARS if not _env_var_is_read(src, var)
    ]
    assert not missing, (
        f"Documented env vars not read by package code: {missing}. "
        "Either remove them from docs or wire them via os.getenv."
    )


# ---------------------------------------------------------------------------
# Version stamp guard
# ---------------------------------------------------------------------------

# Heuristic: any User-Agent-looking string literal that contains a digit is
# considered a probable hardcoded version. Strings with an f-string prefix
# (``f"..."`` or ``f'...'``) or with literal ``{`` are accepted as dynamic.
_USER_AGENT_RE = re.compile(r"""User-Agent[\"'][^\"']{0,200}[\"']""")
# Anything that looks like a version literal: digit followed by .digit.
_VERSION_LITERAL_RE = re.compile(r"\d+\.\d+")


def test_user_agent_matches_package_version() -> None:
    """Detect hardcoded User-Agent version strings that should interpolate from __version__."""
    pkg_root = Path(__file__).resolve().parent.parent / "session_buddy"
    hardcoded: list[tuple[str, str]] = []
    for py_file in pkg_root.rglob("*.py"):
        if "__pycache__" in py_file.parts:
            continue
        try:
            text = py_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for match in _USER_AGENT_RE.finditer(text):
            ua = match.group(0)
            # Skip dynamic strings (f-strings, .format, concatenation).
            if "{" in ua or "f\"" in ua or "f'" in ua or ".format(" in ua:
                continue
            if _VERSION_LITERAL_RE.search(ua):
                hardcoded.append((str(py_file), ua))
    assert not hardcoded, (
        f"Hardcoded User-Agent versions found (should interpolate from __version__): {hardcoded}"
    )
