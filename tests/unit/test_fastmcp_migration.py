"""Regression test for Plan 7 Phase 2: import-path migration.

Asserts that session-buddy's production and test code imports the
FastMCP *server framework* (FastMCP / Context / Middleware / ...) from
the centralised re-export surface (``mcp_common.fastmcp``) and **not**
directly from the upstream ``fastmcp`` package.

Why:

- Centralised re-exports give mcp-common a single place to absorb
  FastMCP version drift (Plan 7 Phase 1 contract).
- Direct ``from fastmcp import ...`` in consumer code defeats the
  purpose and is a code-review smell that this test fails loudly.

Scope: every ``.py`` file under ``session_buddy/`` and ``tests/`` is
scanned for the upstream import shape.

**What the contract covers.** An upstream import is a violation *iff* it
brings in a symbol mcp-common governs. The governed set is read at test
time from ``mcp_common.fastmcp.__all__`` — never hardcoded — so the
guard tightens on its own the moment mcp-common widens its re-export
surface.

Client-side test helpers (``Client``, ``FastMCPTransport``) are not
governed symbols: they drive a server over the wire instead of
composing one, and mcp-common does not re-export them. Importing them
from upstream defeats nothing, so the guard leaves them alone. See
``.claude/decisions/2026-11-21-fastmcp-import-guard-governed-symbols.md``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_DIRS: tuple[Path, ...] = (REPO_ROOT / "session_buddy", REPO_ROOT / "tests")

# The upstream import shapes the migration forbids: every
# ``from fastmcp import ...`` and ``from fastmcp.<submodule> import ...``
# in the production code and tests, including function-local lazy imports
# inside ``TYPE_CHECKING`` blocks. The imported names are captured too, so
# the guard can tell a governed symbol from a client-side helper.
# Docstring examples (lines starting with ``>>>``) are excluded because
# they are illustrative, not executable.
_UPSTREAM_IMPORT_PATTERN = re.compile(
    r"^[ \t]*from\s+fastmcp(?:\.\w+)*\s+import\s+(?P<names>[^\n#]+)",
    re.MULTILINE,
)
_DOCSTRING_EXAMPLE_PATTERN = re.compile(r"^\s*>>>")

# ``from fastmcp import FastMCP as Server`` — the ORIGINAL name is the
# symbol upstream exports, so the alias is dropped.
_IMPORT_ALIAS_PATTERN = re.compile(r"\s+as\s+\w+$")


def _iter_python_files(roots: Iterable[Path]) -> Iterable[Path]:
    for root in roots:
        if not root.exists():
            continue
        yield from root.rglob("*.py")


def _governed_symbols() -> set[str]:
    """Symbols the fleet must import through ``mcp_common.fastmcp``.

    Derived from mcp-common's own ``__all__`` so the guard tightens
    automatically when mcp-common widens its re-export surface.
    """
    import mcp_common.fastmcp as mcp_fastmcp  # noqa: PLC0415

    # ``__all__`` is the contract. Fall back to the public names if a
    # future mcp-common drops it.
    exported = getattr(mcp_fastmcp, "__all__", None)
    if exported is None:
        return {name for name in dir(mcp_fastmcp) if not name.startswith("_")}
    return set(exported)


def _parse_imported_names(raw: str) -> set[str] | None:
    """Return the symbol names in an ``import`` clause.

    ``None`` means a wildcard import (``from fastmcp import *``): the
    imported set is unknown, so the caller must treat it as a violation.
    """
    text = raw.strip()
    if text.startswith("("):
        text = text[1:]
    if text.endswith(")"):
        text = text[:-1]

    names: set[str] = set()
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if chunk == "*":
            return None
        chunk = _IMPORT_ALIAS_PATTERN.sub("", chunk).strip()
        if chunk:
            names.add(chunk)
    return names


def _iter_upstream_imports(text: str) -> Iterator[tuple[str, int, str]]:
    """Yield ``(line_text, lineno, raw_names)`` for each upstream import.

    A parenthesised import may span several lines; the names of the
    whole statement are gathered so the guard still sees every symbol.
    """
    lines = text.splitlines()
    total = len(lines)
    index = 0
    while index < total:
        lineno = index + 1
        line = lines[index]
        index += 1
        if _DOCSTRING_EXAMPLE_PATTERN.match(line):
            continue
        match = _UPSTREAM_IMPORT_PATTERN.match(line)
        if match is None:
            continue
        raw_names = match.group("names")
        # Keep reading while the import statement is unterminated.
        while raw_names.count("(") > raw_names.count(")") and index < total:
            raw_names += " " + lines[index].split("#", 1)[0]
            index += 1
        yield line, lineno, raw_names


def _scan_upstream_fastmcp_imports() -> dict[str, list[tuple[str, int]]]:
    """Return {filepath: [(line_text, lineno), ...]} for upstream imports."""
    hits: dict[str, list[tuple[str, int]]] = {}
    governed = _governed_symbols()
    for path in _iter_python_files(SCAN_DIRS):
        # Skip this test file itself and any vendored or generated code.
        if path.name in {"test_fastmcp_migration.py", "test_fastmcp_version.py"}:
            continue
        text = path.read_text(encoding="utf-8")
        matches: list[tuple[str, int]] = []
        for line, lineno, raw_names in _iter_upstream_imports(text):
            names = _parse_imported_names(raw_names)
            # ``None`` is a wildcard import: it could pull in a governed
            # symbol, so it counts as a violation too.
            #
            # An EMPTY set means the clause parsed to nothing, which is
            # not valid Python -- so it means the detector did not
            # understand the statement. That is a violation as well: a
            # guard that cannot fail is not a guard, and silently
            # allowing an import it could not parse is exactly how the
            # guard would end up passing everything.
            if names is None or not names or names & governed:
                matches.append((line.strip(), lineno))
        if matches:
            hits[str(path.relative_to(REPO_ROOT))] = matches
    return hits


def test_no_upstream_fastmcp_imports_in_session_buddy() -> None:
    """session_buddy/ must not import directly from upstream fastmcp."""
    hits = _scan_upstream_fastmcp_imports()
    production_hits = {
        path: lines for path, lines in hits.items() if path.startswith("session_buddy/")
    }
    assert not production_hits, (
        "Upstream `from fastmcp import ...` found in session_buddy/; "
        "migrate to `from mcp_common.fastmcp import ...`. "
        f"Hits: {production_hits}"
    )


def test_no_upstream_fastmcp_imports_in_tests() -> None:
    """tests/ must not import directly from upstream fastmcp either."""
    hits = _scan_upstream_fastmcp_imports()
    test_hits = {
        path: lines for path, lines in hits.items() if path.startswith("tests/")
    }
    assert not test_hits, (
        "Upstream `from fastmcp import ...` found in tests/; "
        "migrate to `from mcp_common.fastmcp import ...`. "
        f"Hits: {test_hits}"
    )


@pytest.mark.parametrize(
    "module_path",
    [
        "session_buddy.server_optimized",
        "session_buddy.mcp.tools.session.session_tools",
        "session_buddy.mcp.tools.infrastructure.pools",
        "session_buddy.mcp.tools.monitoring.monitoring_tools",
    ],
)
def test_module_imports_clean(module_path: str) -> None:
    """Spot-check: a representative set of modules must import without errors.

    These modules register MCP tools; if any of them still pulls in
    upstream ``fastmcp`` directly, the migration is incomplete and
    the central re-export contract is broken.
    """
    importlib = pytest.importorskip("importlib")
    importlib.import_module(module_path)


def test_mcp_common_fastmcp_reexports_match_upstream() -> None:
    """The centralised re-exports must match the upstream objects.

    FastMCP may be an mcp-common subclass that installs the behaviour-
    annotation transform at construction (REQ-FLEETMEM-004); the other
    re-exports are identity-equal upstream objects.
    """
    import fastmcp
    import fastmcp.server.middleware

    from mcp_common.fastmcp import (  # noqa: PLC0415
        Context,
        FastMCP,
        Middleware,
        MiddlewareContext,
        RateLimitingMiddleware,
    )

    assert issubclass(FastMCP, fastmcp.FastMCP)
    assert Context is fastmcp.Context
    assert Middleware is fastmcp.server.middleware.Middleware
    assert MiddlewareContext is fastmcp.server.middleware.MiddlewareContext
    # RateLimitingMiddleware is re-exported but identity-equal upstream
    assert RateLimitingMiddleware is fastmcp.server.middleware.rate_limiting.RateLimitingMiddleware


class TestGuardDetector:
    """The guard's own detector, against synthetic input.

    The guard's value rests on a property the decision doc claims: it
    TIGHTENS on its own as mcp-common widens its re-export surface.
    That only holds if the detector correctly tells a governed symbol
    from an ungoverned one. A detector that silently parsed nothing
    would pass every file -- and a guard that cannot fail is not a
    guard.

    These cases are synthetic on purpose: they do not depend on what
    the tree happens to contain today, so they keep their value as the
    codebase moves underneath them.
    """

    def test_governed_symbols_are_non_empty_and_include_the_core(self) -> None:
        """An EMPTY governed set would make the guard pass everything."""
        governed = _governed_symbols()
        assert governed, "the governed set is empty -- the guard would pass every file"
        assert {"FastMCP", "Context", "Middleware"} <= governed

    def test_parse_names_reads_a_plain_import(self) -> None:
        assert _parse_imported_names("FastMCP") == {"FastMCP"}

    def test_parse_names_reads_a_comma_separated_import(self) -> None:
        assert _parse_imported_names("FastMCP, Context, Middleware") == {
            "FastMCP",
            "Context",
            "Middleware",
        }

    def test_parse_names_reads_a_parenthesised_import(self) -> None:
        assert _parse_imported_names("(FastMCP, Context)") == {"FastMCP", "Context"}

    def test_parse_names_drops_the_alias(self) -> None:
        """``FastMCP as Server`` imports the symbol upstream exports."""
        assert _parse_imported_names("FastMCP as Server") == {"FastMCP"}

    def test_parse_names_reports_a_wildcard(self) -> None:
        """A wildcard could pull in a governed symbol: None, not a set."""
        assert _parse_imported_names("*") is None
        assert _parse_imported_names("FastMCP, *") is None

    def test_parse_names_reports_an_unparsable_clause_as_empty(self) -> None:
        """An empty set means the detector did not understand the clause."""
        assert _parse_imported_names("") == set()
        assert _parse_imported_names("   ") == set()

    def test_iter_upstream_imports_finds_a_single_line_import(self) -> None:
        found = list(_iter_upstream_imports("from fastmcp import FastMCP\n"))
        assert len(found) == 1
        assert "FastMCP" in found[0][2]

    def test_iter_upstream_imports_gathers_a_multiline_import(self) -> None:
        text = "from fastmcp import (\n    FastMCP,\n    Context,\n)\n"
        found = list(_iter_upstream_imports(text))
        assert len(found) == 1
        assert _parse_imported_names(found[0][2]) == {"FastMCP", "Context"}

    def test_iter_upstream_imports_ignores_a_docstring_example(self) -> None:
        text = ">>> from fastmcp import FastMCP\n"
        assert list(_iter_upstream_imports(text)) == []

    def test_iter_upstream_imports_ignores_a_different_package(self) -> None:
        text = "from fastmcp_common import FastMCP\n"
        assert list(_iter_upstream_imports(text)) == []

    def test_a_governed_import_is_reported_as_a_violation(self) -> None:
        """The end-to-end shape the guard relies on: governed -> hit."""
        governed = _governed_symbols()
        found = list(_iter_upstream_imports("from fastmcp import FastMCP\n"))
        assert len(found) == 1
        names = _parse_imported_names(found[0][2])
        assert names is not None
        assert names & governed

    def test_an_ungoverned_import_is_not_a_violation(self) -> None:
        """The other end: a client-side helper is allowed through."""
        governed = _governed_symbols()
        found = list(_iter_upstream_imports("from fastmcp import Client\n"))
        assert len(found) == 1
        names = _parse_imported_names(found[0][2])
        assert names is not None
        assert not (names & governed)

    def test_an_unparsable_clause_is_a_violation(self) -> None:
        """Fail-closed: what the detector cannot read, it reports."""
        governed = _governed_symbols()
        names = _parse_imported_names("")
        assert names is None or not names or names & governed
