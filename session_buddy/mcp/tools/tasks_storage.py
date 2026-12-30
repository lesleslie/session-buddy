"""SQLModel-backed task metadata persistence.

T4 fix round 2 (2026-09-29): introduces SQLModel for the task system
ONLY. The rest of session-buddy keeps its existing raw-SQL adapter;
broader SQLModel adoption is a separate decision.

Architecture
------------
The task system needs to attach a ``metadata`` JSON blob to a stored
reflection so downstream ``tasks_list`` (T5) can filter by discriminator
fields like ``kind=task`` or ``owner=user:les``. The existing
``reflection_oneiric.store_reflection`` does not accept a
``metadata=`` kwarg, and the ``reflections`` table already has a
``metadata`` JSON column that the adapter never writes.

This module adds a *sidecar* SQLModel-managed SQLite table keyed by
reflection_id. We use SQLite (rather than extending the DuckDB adapter)
because SQLAlchemy has no in-tree DuckDB dialect and the brief scopes
this fix to ``sqlmodel>=0.0.16`` only — adding ``duckdb-engine`` is out
of scope.

The sidecar is logically "the metadata for the reflections table": each
row's ``id`` column mirrors a reflection_id in the canonical DuckDB
``reflections_v2`` table, and ``metadata_json`` holds the JSON blob the
caller passed to ``store_reflection(metadata=...)``. Cross-DB
consistency: a reflection row in DuckDB without a sidecar row simply
has no metadata; a sidecar row whose reflection was deleted from DuckDB
is orphaned and ignored by ``find_tasks_by_metadata`` consumers.
"""

from __future__ import annotations

import json
import re
import weakref
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import event, func, inspect, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import JSON, Field, Session, SQLModel, create_engine, select


class TaskWriteConflictError(RuntimeError):
    """The metadata document changed between this writer's read and write.

    Raised by the conditional (CAS) write when the stored ``revision`` is
    ahead of the revision the writer based its change on. Callers re-read and
    re-check (e.g. claimability) before retrying.
    """


class ReflectionMetadata(SQLModel, table=True):
    """Sidecar row mapping a reflection_id to its metadata JSON blob.

    ``__tablename__`` is ``"reflections"`` so the SQLModel schema mirrors
    the conceptual name from the brief. The physical database is a
    separate SQLite file (``tasks_metadata.sqlite`` by default) — this
    table is NOT the same physical table as the DuckDB ``reflections_v2``
    table managed by the reflection adapter. See the module docstring for
    the cross-DB consistency model.

    Only the columns the task system needs are declared; the underlying
    DuckDB ``reflections_v2`` table has many other columns (content,
    tags, embedding, etc.) that are invisible to this model. Inserting a
    row here does NOT create a reflection in DuckDB — it only attaches
    metadata to an already-stored reflection id.
    """

    __tablename__ = "reflections"

    # VARCHAR PK mirrors the reflection_id (a UUID7 hex string) written
    # by the existing reflection adapter. The brief's illustrative code
    # used ``id: int``; we use ``str`` because the production adapter
    # emits ``uuid7().hex`` and the tests use the same shape. Phase 5
    # of the UUID7-only migration plan (2026-10-11) flipped this from
    # ULID (26-char Crockford base32) to UUID7 (32-char lowercase hex).
    id: str = Field(primary_key=True)
    metadata_json: dict[str, Any] | None = Field(
        default=None,
        sa_column_kwargs={"name": "metadata"},
        sa_type=JSON,
    )
    updated_at: datetime = Field(
        default_factory=lambda: datetime.now(tz=UTC),
    )


_DEFAULT_DB_PATH = Path("tasks_metadata.sqlite")

# Module-level singleton engine. Lazy-initialized on first ``get_engine()``
# call; tests inject a per-test engine via ``set_engine``. The default is
# an in-memory SQLite engine so dev/test never accidentally writes to the
# production on-disk sidecar.
_engine: Engine | None = None


def get_engine() -> Engine:
    """Return the module-level metadata engine, creating one if needed.

    First-call default is an in-memory SQLite engine. Production callers
    that want persistence should call ``set_engine(create_metadata_engine(db_path))``
    at process start; tests should reset to in-memory between cases via
    ``set_engine(None)`` followed by ``get_engine()`` (or pass their own).
    """
    global _engine
    if _engine is None:
        _engine = create_metadata_engine()
    return _engine


def set_engine(engine: Engine | None) -> None:
    """Replace the module-level engine.

    Pass ``None`` to reset to the in-memory default on the next
    ``get_engine()`` call. Tests call this between cases so a previous
    test's SQLite file or in-memory state does not leak.
    """
    global _engine
    _engine = engine


def create_metadata_engine(db_path: str | Path | None = None) -> Engine:
    """Create (or open) the SQLite engine for the metadata sidecar.

    Pass ``db_path=None`` for an in-memory engine (used by tests).
    Pass ``db_path=":memory:"`` for the same effect via SQLAlchemy URL.

    File-backed engines enable SQLite WAL mode and a 5 s ``busy_timeout`` so
    concurrent writers (the asyncio lock covers one process; CAS covers
    cross-process) wait for the write lock instead of failing with
    ``database is locked``.
    """
    if db_path is None or str(db_path) == ":memory:":
        url = "sqlite:///:memory:"
    else:
        url = f"sqlite:///{Path(db_path)}"
    engine = create_engine(url, echo=False, connect_args={"timeout": 5})

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

    return engine


#: Engines whose schema this process has already bootstrapped. ``create_all``
#: reflects the database on every call, and the sidecar is read on hot paths
#: (every task tool call, every row of a scan), so remember per engine.
#: ``WeakSet`` keyed on the engine object itself (not ``id``) so a garbage
#: collected engine whose address is reused is never mistaken for a checked
#: one.
_SCHEMA_BOOTSTRAPPED: weakref.WeakSet[Engine] = weakref.WeakSet()

#: JSON keys interpolated into ``json_extract`` paths must be plain
#: identifiers (values stay bound parameters).
_METADATA_FILTER_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ensure_task_id_index(engine: Engine) -> None:
    """Create the ``task_id`` expression index if absent (idempotent).

    Every by-id mutation path resolves the reflection row by ``task_id``;
    without this index SQLite parses every sidecar JSON document on each
    lookup.
    """
    table = inspect(ReflectionMetadata).local_table
    metadata_col = table.c["metadata"].name
    with engine.begin() as conn:
        conn.execute(
            text(
                f"CREATE INDEX IF NOT EXISTS idx_{table.name}_task_id "
                f"ON {table.name} (json_extract({metadata_col}, '$.task_id'))"
            )
        )


def ensure_metadata_schema(engine: Engine) -> None:
    """Idempotent schema bootstrap.

    Creates the ``reflections`` sidecar table (and any future
    ``SQLModel.metadata``-registered tables) if absent. Safe to call on
    every process start; matches the brief's migration option (a)
    (``create_all`` for dev/test) — option (c) (idempotent
    ``ALTER TABLE``) is unnecessary here because the sidecar schema
    starts empty.

    Once an engine has been bootstrapped in this process the work is
    recorded in ``_SCHEMA_BOOTSTRAPPED`` and later calls return without
    re-running ``create_all``.
    """
    if engine in _SCHEMA_BOOTSTRAPPED:
        return
    SQLModel.metadata.create_all(engine)
    _ensure_task_id_index(engine)
    _SCHEMA_BOOTSTRAPPED.add(engine)


def persist_task_metadata(
    engine: Engine,
    reflection_id: str,
    metadata: dict[str, Any],
    ignore_revision: bool = False,
    already_screened: bool = False,
) -> None:
    """Upsert the metadata JSON blob for a stored reflection.

    If a sidecar row already exists for ``reflection_id``, the metadata
    is replaced and ``updated_at`` is refreshed. Otherwise a new row is
    inserted. Uses ``Session.exec`` with a SQLAlchemy 2.x-style ``select``
    + ``update_or_create`` pattern so the same call shape works against
    SQLite (dev/test) and any future SQLAlchemy-supported backend.

    The document is SCREENED and BOUNDED here, because the sidecar is a
    write path in its own right: the reflection store screens the
    document at the adapter, and a sidecar that kept the raw copy
    would hold a value the screen removed — and the read path merges
    the sidecar into the document, so it would come back.

    ``already_screened=True`` is an internal-contract fast path: the
    caller (the task mutation path, after ``_screen_and_bound_metadata``)
    already ran the screen over the exact document it is handing over, so
    the same document is not screened again at every layer of one write.
    The size bound is still enforced.
    """
    from session_buddy.security.memory_guard import (
        MAX_METADATA_BYTES,
        MemoryGuardAdapter,
    )

    screened: dict[str, Any] = metadata
    if not already_screened:
        screened = MemoryGuardAdapter().screen_metadata(metadata).metadata
    serialized = json.dumps(screened)
    size = len(serialized.encode("utf-8", errors="replace"))
    if size > MAX_METADATA_BYTES:
        raise ValueError(
            f"metadata document is {size} bytes; the limit is "
            f"{MAX_METADATA_BYTES} bytes",
        )

    # Conditional write (CAS): when the document carries a revision, the
    # update applies only when the stored revision is not AHEAD of the one
    # this write was based on (stored <= expected allows a lagging mirror to
    # heal; stored > expected means another writer won and we must re-read).
    desired_revision = screened.get("revision") if isinstance(screened, dict) else None
    expected_revision = (
        desired_revision - 1
        if isinstance(desired_revision, int)
        and not isinstance(desired_revision, bool)
        and desired_revision > 0
        else None
    )

    ensure_metadata_schema(engine)
    with Session(engine) as session:
        # ``select`` is SQLModel's, so it returns a ``SelectOfScalar`` and
        # ``exec(...).first()`` yields the entity itself, not a Row.
        existing: ReflectionMetadata | None = session.exec(
            select(ReflectionMetadata).where(ReflectionMetadata.id == reflection_id),
        ).first()
        if existing is None:
            session.add(
                ReflectionMetadata(
                    id=reflection_id,
                    metadata_json=screened,
                    updated_at=datetime.now(tz=UTC),
                ),
            )
            try:
                session.commit()
            except IntegrityError as exc:
                # A concurrent writer inserted this reflection_id between
                # our SELECT and this INSERT. That is the same lost race
                # the revision CAS reports on the update branch: the
                # primary key refused the write, so this writer lost. Map
                # it to the CAS error the callers already handle rather
                # than leaking a raw SQLAlchemy IntegrityError.
                session.rollback()
                raise TaskWriteConflictError(
                    f"metadata row for reflection_id={reflection_id!r} was "
                    f"created concurrently",
                ) from exc
            return
        table = inspect(ReflectionMetadata).local_table
        metadata_col = table.c["metadata"]
        stmt = update(table).where(table.c.id == reflection_id)
        if expected_revision is not None and not ignore_revision:
            stmt = stmt.where(
                func.coalesce(func.json_extract(metadata_col, "$.revision"), 0)
                <= expected_revision,
            )
        stmt = stmt.values(
            {
                metadata_col: screened,
                table.c.updated_at: datetime.now(tz=UTC),
            },
        )
        result = session.exec(stmt)
        session.commit()
        affected = result.rowcount or 0
        if not affected:
            raise TaskWriteConflictError(
                f"metadata revision conflict for reflection_id={reflection_id!r}: "
                f"expected revision {expected_revision}",
            )


def read_task_metadata(
    engine: Engine,
    reflection_id: str,
) -> dict[str, Any] | None:
    """Return the metadata JSON blob for ``reflection_id`` or ``None``."""
    ensure_metadata_schema(engine)
    with Session(engine) as session:
        row: ReflectionMetadata | None = session.exec(
            select(ReflectionMetadata).where(ReflectionMetadata.id == reflection_id),
        ).first()
        return dict(row.metadata_json) if row and row.metadata_json else None


def _decode_sidecar_metadata(raw: Any) -> dict[str, Any]:
    """Decode a raw sidecar ``metadata`` column value to a dict."""
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str | bytes | bytearray):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return dict(parsed) if isinstance(parsed, dict) else {}
    return {}


def read_all_task_metadata(
    engine: Engine,
    metadata_filter: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Return ``{reflection_id: metadata}`` for matching sidecar rows.

    ``metadata_filter`` applies the same all-pairs-equality semantics as
    ``find_tasks_by_metadata``, pushed down into SQL with ``json_extract``
    so only the matching rows are returned and JSON-parsed. Callers that
    need each candidate's metadata (the ``tasks_next`` scan) use this
    instead of ``find_tasks_by_metadata`` followed by one
    ``read_task_metadata`` per row — that was N+1 SQLite reads per poll.
    """
    ensure_metadata_schema(engine)
    table = inspect(ReflectionMetadata).local_table
    metadata_col = table.c["metadata"].name
    clauses: list[str] = []
    params: dict[str, Any] = {}
    for index, (key, value) in enumerate((metadata_filter or {}).items()):
        if not _METADATA_FILTER_KEY.fullmatch(key):
            raise ValueError(f"invalid metadata filter key {key!r}")
        param = f"filter_{index}"
        clauses.append(f"json_extract({metadata_col}, '$.{key}') = :{param}")
        params[param] = value
    sql = f"SELECT id, {metadata_col} FROM {table.name}"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    with engine.connect() as conn:
        rows = conn.execute(text(sql), params).fetchall()
    return {
        str(row[0]): _decode_sidecar_metadata(row[1])
        for row in rows
        if isinstance(row[0], str)
    }


def find_reflection_id_by_task_id(
    engine: Engine,
    task_id: str,
    *,
    require_kind: bool = True,
) -> str | None:
    """Return the reflection id whose sidecar metadata carries ``task_id``.

    Backed by the ``json_extract`` expression index created in
    ``ensure_metadata_schema`` so every mutation's lookup is one indexed
    query rather than a full-table read with a Python JSON filter.

    ``require_kind=False`` drops the ``kind='task'`` predicate for the
    defensive lookup of a stray task row that lost its discriminator; it
    is still one indexed id-only query, never a full document scan.
    """
    ensure_metadata_schema(engine)
    table = inspect(ReflectionMetadata).local_table
    metadata_col = table.c["metadata"].name
    kind_clause = (
        f"json_extract({metadata_col}, '$.kind') = 'task' AND " if require_kind else ""
    )
    sql = (
        f"SELECT id FROM {table.name} "
        f"WHERE {kind_clause}"
        f"json_extract({metadata_col}, '$.task_id') = :task_id "
        "LIMIT 1"
    )
    with engine.connect() as conn:
        row = conn.execute(text(sql), {"task_id": task_id}).first()
    if row is None or not isinstance(row[0], str):
        return None
    return row[0]


def delete_task_metadata(
    engine: Engine,
    reflection_id: str,
) -> bool:
    """Delete the task-metadata sidecar row for ``reflection_id``.

    The sidecar lives in a separate SQLite database from the DuckDB
    ``reflections_v2`` table, so deleting the reflection cannot cascade
    into it. Callers that remove a reflection should call this too, or the
    sidecar row is orphaned — ignored by ``find_tasks_by_metadata``, but
    still stale state on disk.

    Returns:
        True if a row was removed, False if none existed.
    """
    ensure_metadata_schema(engine)
    with Session(engine) as session:
        row: ReflectionMetadata | None = session.exec(
            select(ReflectionMetadata).where(ReflectionMetadata.id == reflection_id),
        ).first()
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True


def find_tasks_by_metadata(
    engine: Engine,
    metadata_filter: dict[str, Any],
    limit: int | None = 100,
) -> list[str]:
    """Return reflection_ids whose metadata JSON contains every filter pair.

    Uses a Python-side filter for portability — works against SQLite
    (dev/test) without depending on JSON1 extensions. Each candidate
    row's ``metadata_json`` dict is checked with ``all(md.get(k) == v)``
    so partial overlap returns nothing (matches the spec's "contains all
    key/value pairs" semantics).

    ``limit=None`` means NO limit. The filter already loads every row
    into memory, so a limit is not a performance guard — it is pure
    truncation of the result set, and a truncated scan looks exactly
    like a complete one to the caller. Callers that must see every row
    (the reconcilers, the backfill) pass ``None``.
    """
    ensure_metadata_schema(engine)
    with Session(engine) as session:
        rows: list[ReflectionMetadata] = list(
            session.exec(select(ReflectionMetadata)).all(),
        )
        matching: list[str] = []
        for row in rows:
            md = dict(row.metadata_json) if row.metadata_json else {}
            if all(md.get(k) == v for k, v in metadata_filter.items()):
                matching.append(row.id)
                if limit is not None and len(matching) >= limit:
                    break
        return matching


def is_task_reflection(
    engine: Engine,
    reflection_id: str,
    tags: Sequence[str] | None = None,
) -> bool:
    """True when the reflection is a task.

    Two independent sources, because either one alone can be wrong:

    - The sidecar metadata carries ``kind="task"``. It is authoritative
      while it is there, but the default engine is in-memory SQLite
      (``get_engine`` builds ``sqlite:///:memory:``), so the sidecar
      starts empty in every new process.
    - The reflection row's tags carry the ``"task"`` discriminator. The
      ``Task`` model validator rejects any tag list without it, so every
      row created through ``tasks_create`` has it, and it lives in DuckDB
      -- so it survives a restart that empties the sidecar.

    ``tasks_search`` already treats the tag as the fallback for a missing
    sidecar entry (``tasks_tools.py``: ``if kind != "task" and "task" not
    in tags_in``). This helper exists so there is ONE definition of "this
    is a task" for every caller that has to decide destructively, rather
    than each path re-deriving it and drifting.

    Args:
        engine: The sidecar engine.
        reflection_id: The reflection to classify.
        tags: The reflection row's tags, when the caller already has the
            row. Passing them avoids a needless sidecar read for rows
            that are obviously not tasks.

    Returns:
        True when the reflection is a task.

    Raises:
        Exception: Whatever the sidecar read raises. Callers making a
            destructive decision must fail closed on that — "could not
            check" is not "not a task".
    """
    if "task" in (tags or ()):
        return True
    metadata = read_task_metadata(engine, reflection_id) or {}
    kind = metadata.get("kind") if isinstance(metadata, dict) else None
    return kind == "task"


__all__ = [
    "ReflectionMetadata",
    "TaskWriteConflictError",
    "create_metadata_engine",
    "delete_task_metadata",
    "ensure_metadata_schema",
    "find_reflection_id_by_task_id",
    "find_tasks_by_metadata",
    "get_engine",
    "is_task_reflection",
    "persist_task_metadata",
    "read_all_task_metadata",
    "read_task_metadata",
    "set_engine",
]
