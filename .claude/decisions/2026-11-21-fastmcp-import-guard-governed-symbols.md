---
status: active
role: canonical
date: 2026-11-21
last_reviewed: 2026-11-21
topic: fastmcp-import-guard
---

# FastMCP Import Guard — Governed Symbols Only

One-line summary: the import-path guard forbids an upstream `from fastmcp import ...` only when the import brings in a symbol mcp-common governs,
and the governed set is read at test time from
`mcp_common.fastmcp.__all__` — never hardcoded.

## Context

`tests/unit/test_fastmcp_migration.py` is the regression guard for the
fleet's import-path migration. As first written it forbade **every**
`from fastmcp... import ...` under `session_buddy/` and `tests/`, on the
theory that all FastMCP usage must arrive through the centralised
re-export surface `mcp_common.fastmcp`.

That guard was unsatisfiable. Two test files need FastMCP's *client*
API, which mcp-common does not re-export:

- `tests/unit/test_search_by_concept.py` — `from fastmcp import Client`
  and `from fastmcp.client.transports.memory import FastMCPTransport`
- `tests/unit/test_quick_search.py` — the same two imports

The installed `mcp_common.fastmcp` re-export surface is exactly:

```
Context, FastMCP, Middleware, MiddlewareContext, OneiricMCPConfig,
RateLimitingMiddleware
```

There is no `Client`, no `FastMCPTransport`, no `CallToolResult`.
Renaming those imports to something mcp-common exports would break the
tests, and the only way to satisfy the guard as written would be to
extend mcp-common's re-export surface and republish it — an operator
publish plus a version-pin bump in this repo, deliberately out of scope
for this change.

`test_no_upstream_fastmcp_imports_in_tests` therefore failed for a
reason that had nothing to do with the migration it was written to
protect.

The semantic point is that the guard's stated purpose — in its own
docstring — is that "centralised re-exports give mcp-common a single
place to absorb FastMCP version drift" and that "direct `from fastmcp import ...` in consumer code defeats the purpose". The contract is about
the **server framework**: the objects mcp-common actually governs. The
client-side test helpers drive a server over the wire instead of
composing one; importing them upstream defeats nothing.

## Decision rule

The guard forbids an upstream `fastmcp` import **iff the import brings in
a symbol mcp-common governs**.

1. **The governed set is `mcp_common.fastmcp.__all__`, read at test
   time.** Never a hardcoded list. If mcp-common later widens its
   re-export surface, the guard immediately starts requiring the new
   symbol to be imported through `mcp_common.fastmcp` — the self-
   maintaining property that makes the narrowing safe rather than a
   loosening.
2. **A wildcard import (`from fastmcp import *`) is a violation.** The
   imported set is unknown, and it could pull in a governed symbol, so
   the guard stays conservative.
3. **Client-side test helpers are outside the contract** until
   mcp-common re-exports them. `Client` and `FastMCPTransport` may be
   imported from upstream by the tests that need them.
4. **The server framework stays governed.** `from fastmcp import FastMCP`, `Context`, `Middleware` and friends remain violations in
   both `session_buddy/` and `tests/`.

## The alternative that was not taken

Extend mcp-common's re-export surface to cover `Client` and
`FastMCPTransport`, publish it, and bump the `mcp-common` pin in this
repo so the client imports can move to `mcp_common.fastmcp` too.

Not taken here: it needs an operator publish and a version-pin bump,
and it changes the meaning of mcp-common's surface (client helpers in a
*server* re-export module) for every repo in the fleet, to satisfy a
guard in one repo. If mcp-common does add those symbols later, the
guard tightens on its own — `__all__` grows, the governed set grows,
and the two client imports become violations that must move.

## Status

`active` — adopted 2026-11-21. The guard in
`tests/unit/test_fastmcp_migration.py` derives its governed set from
`mcp_common.fastmcp.__all__` as of this date.

## Related

- Guard: `tests/unit/test_fastmcp_migration.py`
- mcp-common re-export surface: `mcp_common/fastmcp/__init__.py`
