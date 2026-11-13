"""Regression test for missing MCP tool descriptions.

FastMCP derives a tool's published ``description`` from the docstring of
the function behind its ``@mcp.tool(...)`` decorator.  When the docstring
is absent, the tool is published with ``description: null``.

That matters because MCP clients that count a tool as usable only when
it has BOTH a name and a description report those tools as *invalid*
(qwen-code does exactly this:
``invalidToolCount: serverTools.filter(x => !x.name || !x.description).length``).
Such a tool is invisible to the model's tool chooser even though it is
registered and callable.

This test walks every ``.py`` file under ``session_buddy/mcp/tools/``,
finds the functions carrying a tool decorator, and asserts each one has
a non-empty docstring.  The check is purely static (``ast``) -- it never
imports the tools package and never starts an MCP server, so it is
CI-safe and offline.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).resolve().parents[3]
_TOOLS_PKG_ROOT = _REPO_ROOT / "session_buddy" / "mcp" / "tools"

# The number of tool-decorated functions the scan must keep matching.
# A guard that silently stops matching would pass vacuously, so the
# floor is asserted explicitly.  Bump this when the tool surface grows.
_MIN_MATCHED_TOOL_FUNCTIONS = 11


def _tool_decorated_functions(
    py_file: Path,
) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    """Return the tool-decorated functions defined in ``py_file``.

    A function counts as tool-decorated when it carries a decorator of
    the form ``<expr>.tool(...)`` -- i.e. the decorator is an
    ``ast.Call`` whose ``func`` is an ``ast.Attribute`` named ``tool``.
    That covers ``@mcp.tool(...)``, ``@mcp_app.tool(...)`` and
    ``@app.tool(...)``.

    Args:
        py_file: The Python source file to parse.

    Returns:
        Every matching function node, in source order.
    """
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    matched: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and decorator.func.attr == "tool"
            ):
                matched.append(node)
                break
    return matched


def _all_tool_files() -> list[Path]:
    """Return every ``.py`` file under the tools package."""
    return sorted(
        path
        for path in _TOOLS_PKG_ROOT.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def _scan_missing_descriptions() -> list[tuple[str, int, str]]:
    """Scan the tools package for tool functions lacking a docstring.

    Returns:
        A list of ``(relative_path, lineno, function_name)`` tuples, one
        per tool-decorated function whose docstring is missing or blank.
    """
    missing: list[tuple[str, int, str]] = []
    for py_file in _all_tool_files():
        rel_path = str(py_file.relative_to(_REPO_ROOT))
        for node in _tool_decorated_functions(py_file):
            docstring = ast.get_docstring(node)
            if docstring is None or not docstring.strip():
                missing.append((rel_path, node.lineno, node.name))
    return missing


# ---------------------------------------------------------------------------
# Fixture: drop a per-test timeout ceiling on all tests in this module.
# ---------------------------------------------------------------------------


pytestmark = pytest.mark.timeout(30)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_every_tool_has_a_description() -> None:
    """Every tool-decorated function must carry a non-empty docstring.

    FastMCP publishes a tool's ``description`` from the decorated
    function's docstring; a missing docstring publishes
    ``description: null``.  MCP clients that require a description
    count such a tool as invalid, so the tool is registered but
    unusable.
    """
    missing = _scan_missing_descriptions()
    assert not missing, (
        "Tools published with description=null (FastMCP derives the "
        "description from the function docstring; MCP clients that "
        "require both a name and a description count these as invalid "
        "tools):\n"
        + "\n".join(f"  {path}:{lineno} {name}" for path, lineno, name in missing)
    )


def test_scan_matches_tool_decorated_functions() -> None:
    """The scan must still match a meaningful number of tool functions.

    Without this floor, a change to the decorator shape (or to the
    package path) could make the scan match nothing and the assertion
    above would pass vacuously.
    """
    matched = sum(
        len(_tool_decorated_functions(py_file)) for py_file in _all_tool_files()
    )
    assert matched >= _MIN_MATCHED_TOOL_FUNCTIONS, (
        f"Tool-decorated function scan matched only {matched} functions "
        f"(expected at least {_MIN_MATCHED_TOOL_FUNCTIONS}); the scan is "
        "no longer finding the tool decorators it is supposed to guard."
    )
