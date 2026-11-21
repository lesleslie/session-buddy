"""Typed-envelope contract for ``_start_impl``.

Task 1.5 of the 2026-08-05 cross-repo-checkpoint-accounting plan:

- ``_start_impl`` must return ``tuple[str, str]`` — ``(prose, conversation_id)``.
  The ``conversation_id`` is a UUIDv7 in 32-char lowercase hex form
  (``uuid.uuid7().hex``, Python 3.14 stdlib), persisted to the
  ``session_windows.id`` column. It was a 26-char Crockford ULID before the
  2026-10-11 uuid7 consolidation.
- The ``start_session_tool`` wrapper (re-exported from
  ``session_buddy.tools.session_tools``) keeps returning ``str`` so existing
  callers do not break.

The ``session_windows`` table is added in Task 2 of the plan; during the
Task 1.5 cycle the test fixture creates it ad-hoc against the test's
isolated reflection DB (see :data:`SESSION_BUDDY_REFLECTION_DB_PRECONDITION`).

Important precondition — env var
-------------------------------
The brief originally instructed the fixture to set ``SESSION_BUDDY_REFLECTION_DB``.
``require_reflection_database()`` does NOT read that env var directly.
The resolution chain is:

  ``require_reflection_database()``
    -> :func:`get_reflection_database` (``session_buddy.utils.instance_managers``)
    -> :func:`init_reflection_adapter` (``session_buddy.adapters.lifecycle``)
    -> :func:`get_reflection_settings`
    -> :func:`ReflectionAdapterSettings.from_settings`
       (``session_buddy.adapters.settings``)
    -> :func:`get_settings().data_dir` (``session_buddy.settings``)

``SessionMgmtSettings`` extends Oneiric's ``OneiricMCPConfig`` which sets
``env_prefix="ONEIRIC_MCP_"``. So the correct env var for overriding the
DB path is ``ONEIRIC_MCP_DATABASE_PATH`` (or ``ONEIRIC_MCP_DATA_DIR`` to
shift the parent dir from which ``reflection.duckdb`` is derived).

The autouse ``isolated_test_db_path`` fixture in ``tests/conftest.py``
already redirects the singleton via :func:`monkeypatch.setattr`; our
fixture only needs to create the ``session_windows`` table on top of
that. Documented here to keep the brief's verification step honest.
"""

from __future__ import annotations

import re
import uuid

import duckdb
import pytest

from session_buddy.mcp.tools.session.session_tools import _start_impl
from session_buddy.tools.session_tools import start_session_tool


#: ``session_buddy/core/session_manager.py`` mints the conversation id with
#: ``uuid.uuid7().hex`` (Python 3.14 stdlib) -- 32 lowercase hex chars.
#: It was a 26-char Crockford ULID before the 2026-10-11 uuid7 consolidation.
UUID7_HEX_RE = re.compile(r"^[0-9a-f]{32}$")

# Honesty note for the verification step (see module docstring): the env var
# that the actual code reads is ONEIRIC_MCP_DATABASE_PATH, not
# SESSION_BUDDY_REFLECTION_DB. The autouse isolated_test_db_path fixture in
# tests/conftest.py is what actually redirects the DB; this is the canonical
# pattern in this codebase.
SESSION_BUDDY_REFLECTION_DB_PRECONDITION = "ONEIRIC_MCP_DATABASE_PATH"


@pytest.fixture
async def session_windows_setup(tmp_path):
    """Create the ``session_windows`` table in the test's reflection DB.

    Tests rely on the autouse ``isolated_test_db_path`` fixture from
    :mod:`tests.conftest` to redirect the reflection database to
    ``tmp_path / session-buddy-data / reflection.duckdb``. That fixture
    sets the **nested** ``database.path`` field on the settings singleton
    (Phase 5 shape), so the path is read through the canonical
    :func:`session_buddy.settings.get_database_path` resolver rather than
    a flat ``get_settings().database_path`` attribute -- the flat
    attribute does not exist on ``SessionBuddySettings``. This fixture
    creates the ``session_windows`` table on that same file so the
    ``initialize_session`` path can INSERT into it.

    The table DDL matches what Task 2 will emit; we add it eagerly here so
    the test runs before Task 2 lands.

    Also initializes the reflection adapter so the production code's
    ``require_reflection_database()`` returns a connected adapter whose
    INSERT can succeed. Without this, the adapter singleton is created
    lazily and not ``initialize()``-ed by the time ``_start_impl`` runs.
    """
    from session_buddy.settings import get_database_path

    db_path = get_database_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS session_windows ("
        "id TEXT PRIMARY KEY, working_directory TEXT NOT NULL, project TEXT, "
        "started_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP, "
        "ended_at TIMESTAMP WITH TIME ZONE, session_metadata JSON NOT NULL DEFAULT '{}')"
    )
    conn.close()

    # Ensure the reflection adapter is initialized against the redirected
    # DB path so the production code can INSERT into ``session_windows``.
    # ``init_reflection_adapter`` short-circuits when the adapter is
    # already registered with DI, so fetch the singleton and explicitly
    # call ``initialize`` (idempotent) to guarantee the DuckDB connection
    # is open before ``_start_impl`` runs.
    from session_buddy.adapters.lifecycle import init_reflection_adapter
    from session_buddy.adapters.reflection_adapter_oneiric import (
        ReflectionDatabaseAdapterOneiric,
    )
    from session_buddy.di.container import depends

    await init_reflection_adapter()
    adapter = depends.get_sync(ReflectionDatabaseAdapterOneiric)
    if adapter is not None and not getattr(adapter, "_initialized", False):
        await adapter.initialize()

    return db_path


@pytest.mark.asyncio
async def test_start_impl_returns_parseable_conversation_id(
    tmp_path,
    monkeypatch,
    session_windows_setup,
) -> None:
    """``_start_impl`` must return ``(prose, conversation_id)`` and the id is a canonical UUIDv7."""
    prose, conversation_id = await _start_impl(working_directory=str(tmp_path))
    assert UUID7_HEX_RE.match(conversation_id), (
        f"conversation_id {conversation_id!r} is not a 32-char lowercase UUIDv7 hex"
    )
    assert uuid.UUID(conversation_id).version == 7, (
        f"conversation_id {conversation_id!r} is not a version-7 UUID"
    )
    # Sanity: prose is a non-empty string (the existing contract is preserved).
    assert isinstance(prose, str)
    assert prose, "prose must not be empty"


def test_start_session_tool_wrapper_preserves_prose_string() -> None:
    """Wrapper must still return ``str`` (not the tuple) so existing callers don't break.

    The brief's reference used ``inspect.signature(...).return_annotation is str``,
    but ``session_buddy/tools/session_tools.py`` declares
    ``from __future__ import annotations``, which turns annotations into
    forward-reference strings. ``get_type_hints`` evaluates them, so this
    check catches a real regression to ``tuple[str, str]`` while passing
    for the unchanged ``-> str`` contract.
    """
    from typing import get_type_hints

    hints = get_type_hints(start_session_tool)
    assert hints["return"] is str, (
        f"start_session_tool return type regressed: {hints['return']!r}"
    )
