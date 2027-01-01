"""Task-system MCP tools — system of record for the Bodai task system.

Implements the spec at docs/superpowers/specs/2026-09-29-task-system-design.md
(v1.1, commit b1e2ed76).

Server-side identity derivation: ``owner`` / ``created_by`` are ALWAYS set
from the MCP caller identity, regardless of caller-supplied values. Caller
identity is NOT user-controlled — it comes from auth context carried on
the FastMCP ``Context.request_state``.

T4 lands ``tasks_create`` only. T5-T9 add the remaining ``tasks_*`` tools;
T12 wires ``register_tasks_tools(mcp)`` into the FastMCP server.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal, cast

from mcp_common.auth.permissions import Permission

# ``Context`` is imported at module level (not behind ``TYPE_CHECKING``)
# so FastMCP can resolve the forward reference ``ctx: Context`` when
# introspecting the tool signature for parameter-schema generation. With
# ``from __future__ import annotations`` active, every annotation is
# stored as a string; FastMCP / Pydantic resolve those strings against
# the function's ``__globals__``, and ``TYPE_CHECKING``-gated imports
# leave no runtime symbol to resolve. The same runtime import is used by
# ``session_buddy/mcp/tools/advanced/rewriting_tools.py`` etc., so the
# pattern is already established in this package.
from mcp_common.fastmcp import Context
from pydantic import Field
from sqlalchemy.engine import Engine

# Sidecar module imported into the module namespace so tests can patch the
# ``find_tasks_by_metadata`` / ``get_engine`` pair without round-tripping
# through ``session_buddy.mcp.tools.tasks_storage``.
# Phase 5 of the UUID7-only migration plan (2026-10-11) deleted
# ``session_buddy.mcp.tools.tasks_legacy`` (the legacy-ULID-vs-UUID7 split
# exists only because ULID existed; with UUID7 only, ``tasks_models`` is
# the single path per plan §5 task 4). The ``_coerce_legacy_row`` helper
# is the legacy coercion path for backwards-compatible
# ``tags=["todo"]`` rows surfaced by ``tasks_list(include_legacy=True)``.
# It is inlined here (its only call site) and uses the same validation
# rules as new tasks (length cap, control chars) so malformed legacy
# rows are silently dropped. Per spec §Migration & Backwards
# Compatibility line 696-706: ``id`` is the reflection ID (NOT a
# synthetic ``t-{32hex}``; legacy rows predate UUID7) and ``coerced``
# marker is set by the ``LegacyTaskRow`` default.
from session_buddy.mcp.tools import tasks_metrics, tasks_storage
from session_buddy.mcp.tools.tasks_events import (
    _CONTROL_CHARS,
    TaskCompletedPayload,
    TaskCreatedPayload,
    TaskUpdatedPayload,
    publish_task_event,
)
from session_buddy.mcp.tools.tasks_identity import derive_caller_identity
from session_buddy.mcp.tools.tasks_link_storage import (
    LINK_OUTCOME_ALREADY_LINKED,
    LINK_OUTCOME_CONFLICT,
    LINK_OUTCOME_NOT_FOUND,
    link_task_workflow,
)
from session_buddy.mcp.tools.tasks_models import (
    COMMIT_SHA_PATTERN,
    DEFAULT_LEASE_TTL_SECONDS,
    HISTORY_MAX_BYTES,
    HISTORY_MAX_ENTRIES,
    MAX_LEASE_TTL_SECONDS,
    MIN_LEASE_TTL_SECONDS,
    TASK_ID_PATTERN,
    WORKFLOW_ID_FORBIDDEN_SEGMENTS,
    WORKFLOW_ID_PATTERN,
    FieldDiff,
    JsonValue,
    LegacyTaskRow,
    Task,
    TaskEvent,
    TaskHistoryResult,
    TaskListResult,
    UpdateTaskRequest,
    new_task_id,
)
from session_buddy.mcp.tools.tasks_security import (
    MAX_CONTENT_BYTES,
    MAX_TAG_LEN,
    RateLimiter,
    RateLimitError,
    enforce_visibility_filter,
)

# Imported into the module namespace (rather than referenced as
# ``tasks_tools.store_reflection`` from a non-module path) so tests can
# ``patch.object(tasks_tools, "store_reflection", ...)`` and intercept the
# DB call without standing up a real reflection adapter.
from session_buddy.tools.memory_tools import search_reflections, store_reflection

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level rate limiter
# ---------------------------------------------------------------------------
#
# Spec §Input Limits: ``tasks_create`` is throttled to 60/min per caller.
# One limiter per process; tests reset it via ``tasks_tools._create_rate_limiter``.
_create_rate_limiter: RateLimiter | None = None


def _get_create_limiter() -> RateLimiter:
    """Return the module-level ``tasks_create`` rate limiter (lazy init).

    A module-scoped singleton is required by spec §Input Limits so that
    quota state survives across calls within a single process. Each
    per-caller bucket is keyed on the ``derive_caller_identity`` result
    (already namespaced as ``user:<email>`` or ``agent:<id>``), so two
    callers don't share state.
    """
    global _create_rate_limiter
    if _create_rate_limiter is None:
        _create_rate_limiter = RateLimiter(limit=60, window_seconds=60)
    return _create_rate_limiter


# ---------------------------------------------------------------------------
# Module-level rate limiter (tasks_update)
# ---------------------------------------------------------------------------
#
# Spec §Input Limits: ``tasks_update`` + ``tasks_complete`` are throttled
# to 120/min per caller. Separate ``RateLimiter`` instance from
# ``tasks_create`` (60/min) so one tool's burst does not consume the
# other's quota.
_update_rate_limiter: RateLimiter | None = None


def _get_update_limiter() -> RateLimiter:
    """Return the module-level ``session_buddy_tasks_update`` rate limiter (lazy init)."""
    global _update_rate_limiter
    if _update_rate_limiter is None:
        _update_rate_limiter = RateLimiter(limit=120, window_seconds=60)
    return _update_rate_limiter


# ---------------------------------------------------------------------------
# Per-task write lock + claim-lease helpers
# ---------------------------------------------------------------------------
#
# Every task metadata mutator (update / complete / link_workflow / claim /
# renew / release / comment) takes the same per-task asyncio.Lock keyed by
# reflection_id, plus the conditional dual-store CAS implemented in
# ``_persist_task_update`` / ``tasks_storage.persist_task_metadata`` /
# ``ReflectionDatabaseAdapter.update_reflection``. The lock serializes
# writers in this process; the revision CAS covers cross-process writers.
_task_locks: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = {}

#: Generation counter for the ``tasks_next`` scan cache. Every mutator
#: bumps it so repeated polls with no writes reuse one scan.
_tasks_cache_generation = 0
_next_scan_cache: dict[str, Any] = {}

#: Seconds a cached ``tasks_next`` scan stays valid. The generation counter
#: only observes THIS process's writes, and lease expiry happens with no
#: write at all, so the cache also needs a wall-clock deadline. Bounded by
#: ``MIN_LEASE_TTL_SECONDS`` so a lease can never expire and stay hidden for
#: longer than its shortest possible lifetime (req: REQ-TASKLEASE-002).
_NEXT_SCAN_CACHE_TTL_SECONDS = float(MIN_LEASE_TTL_SECONDS)

#: Bounded memo of the read-path screen, keyed by reflection id. A cold
#: ``tasks_next`` scan re-reads every non-terminal task; without this memo
#: it also re-screened every task's merged document (up to 200 history
#: entries / 200 KiB each) after every local mutation. The signature covers
#: both stores' revision + updated_at + history length, so any write that
#: changes the merged document misses the memo and is screened again.
_READ_SCREEN_CACHE_MAX = 512
_read_screen_cache: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}


def _invalidate_tasks_cache() -> None:
    """Drop the cached ``tasks_next`` scan (called after every mutation)."""
    global _tasks_cache_generation
    _tasks_cache_generation += 1
    _next_scan_cache.clear()


def _task_lock(reflection_id: str) -> asyncio.Lock:
    """Return the per-task lock for ``reflection_id`` bound to this loop."""
    loop = asyncio.get_running_loop()
    entry = _task_locks.get(reflection_id)
    if entry is None or entry[0] is not loop:
        lock = asyncio.Lock()
        _task_locks[reflection_id] = (loop, lock)
        return lock
    return entry[1]


@contextlib.asynccontextmanager
async def _task_write_lock(reflection_id: str) -> AsyncGenerator[None]:
    """Serialize task metadata mutations for ``reflection_id``."""
    lock = _task_lock(reflection_id)
    loop = asyncio.get_running_loop()
    async with lock:
        yield
    # Prune an idle lock so the registry does not grow without bound. Skip
    # when waiters are already queued: popping here would let the next
    # caller create a second lock while the waiter still holds the old one.
    if (
        not lock.locked()
        and not getattr(lock, "_waiters", None)
        and _task_locks.get(reflection_id) == (loop, lock)
    ):
        _task_locks.pop(reflection_id, None)


def _error_envelope(
    error_code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    envelope: dict[str, Any] = {
        "status": "error",
        "error_code": error_code,
        "message": message,
    }
    if details is not None:
        envelope["details"] = details
    return envelope


def _not_found_envelope(task_id: str) -> dict[str, Any]:
    return _error_envelope("not_found", f"No task with id {task_id}")


def _rate_limit_envelope(
    caller: str,
    limiter: RateLimiter,
    exc: Exception,
) -> dict[str, Any]:
    return _error_envelope(
        "rate_limited",
        str(exc),
        {
            "limit": limiter.limit,
            "window_seconds": limiter.window_seconds,
            "caller": caller,
        },
    )


def _diff_map(diff_events: list[FieldDiff]) -> dict[str, list[Any]]:
    """Convert field diffs to a JSON-friendly ``{field: [before, after]}`` map."""
    return {
        diff.field: [_jsonify_value(diff.before), _jsonify_value(diff.after)]
        for diff in diff_events
    }


def _hash_lease_token(token: str) -> str:
    """Hash a per-claim secret lease token (only the hash is stored)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _lease_token_matches(task: Task, lease_token: str | None) -> bool:
    """True when ``lease_token`` hashes to the task's stored claim token hash."""
    if not lease_token or not task.lease_token_hash:
        return False
    return secrets.compare_digest(_hash_lease_token(lease_token), task.lease_token_hash)


def _has_active_lease(task: Task) -> bool:
    """True when the task carries a lease that has not expired."""
    return task.claimed_by is not None and not task.lease_expired


def _caller_holds_lease(task: Task, caller: str, lease_token: str | None) -> bool:
    """True when ``caller`` has proven possession of the task's lease.

    Under the default loopback deployment every caller derives the same
    ``user:<local>`` identity (see ``docs/task-claim-leases.md``), so
    ``claimed_by == caller`` is NOT holder proof. Whenever the lease carries
    a token hash the matching one-time ``lease_token`` is required. Identity
    equality is only a fallback for legacy lease records that have no hash
    to check against. (req: REQ-TASKLEASE-001)
    """
    if task.claimed_by is None:
        return False
    if task.lease_token_hash:
        return _lease_token_matches(task, lease_token)
    return task.claimed_by == caller


def _active_lease_conflict(
    caller: str,
    task: Task,
    lease_token: str | None,
) -> dict[str, Any] | None:
    """Return ``already_claimed`` when another caller holds the live lease.

    Only a proven holder (the matching lease token, or identity on a legacy
    hash-less lease) is exempt from the conflict.
    """
    if not _has_active_lease(task):
        return None
    if _caller_holds_lease(task, caller, lease_token):
        return None
    holder = "redacted" if task.visibility in ("public", "team") else task.claimed_by
    expiry = (
        task.lease_expires_at.isoformat() if task.lease_expires_at is not None else None
    )
    return _error_envelope(
        "already_claimed",
        f"Task {task.id} is held under an active lease",
        {"claimed_by": holder, "lease_expires_at": expiry},
    )


def _is_expired_in_progress(task: Task) -> bool:
    """True when a task is stuck ``in_progress`` on an expired lease."""
    return (
        task.status == "in_progress"
        and task.claimed_by is not None
        and task.lease_expired
    )


def _is_claimable(task: Task, caller: str) -> bool:
    """True when ``caller`` may claim ``task`` (req: REQ-TASKLEASE-002).

    Claimable = visible per visibility rules AND status in {open, blocked}
    (or ``in_progress`` whose lease has expired — lazy reclaim) AND no active
    lease AND (owner is None OR owner == caller OR visibility is
    public/queue).
    """
    if not enforce_visibility_filter(caller, task):
        return False
    if task.status not in ("open", "blocked") and not _is_expired_in_progress(task):
        return False
    if _has_active_lease(task):
        return False
    # ``owner`` set by a previous claim is claim provenance, not a real
    # owner: ``_apply_claim_fields`` clears it before assigning the new
    # claim, so it must not block reclaiming an expired lease.
    owner = None if task.owner_set_by_claim else task.owner
    return owner in (None, caller) or task.visibility in ("public", "queue")


async def _load_task_and_meta(
    engine: Engine,
    reflection_id: str,
) -> tuple[Task | None, dict[str, Any] | None, int]:
    """Read the reflection row + sidecar blob; return (task, sidecar, revision).

    The returned revision is the snapshot revision the task was built from,
    carried into ``_persist_task_update`` as the CAS expectation.
    """
    reflection = await _read_reflection(reflection_id)
    sidecar_meta = tasks_storage.read_task_metadata(
        engine=engine,
        reflection_id=reflection_id,
    )
    merged = _read_task_metadata(reflection, sidecar_meta, cache_key=reflection_id)
    task = _build_task(reflection, merged)
    return task, sidecar_meta, _doc_revision(merged)


def _screen_text(value: str) -> str:
    """Screen arbitrary caller text (comment body) via MemoryGuard.

    When the guard drops the value (prompt injection) the safe result is
    the empty string, never the raw text.
    """
    from session_buddy.security.memory_guard import MemoryGuardAdapter

    screened = MemoryGuardAdapter().screen_metadata({"text": value}).metadata
    result = screened.get("text") if isinstance(screened, dict) else None
    return result if isinstance(result, str) else ""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _ctx_to_auth_context(ctx: Context) -> dict[str, Any]:
    """Adapt a FastMCP ``Context`` to the dict shape ``derive_caller_identity`` expects.

    FastMCP's request state is exposed via ``Context.set_state(key, value)``
    / ``Context.get_state(key)`` — ``Context.request_state`` is a separate
    string-typed channel for the SEP-2322 multi-round-trip guard protocol
    and is NOT a middleware-injectable dict.

    ``Context.get_state`` is a coroutine function (FastMCP 4.x), so both
    reads are awaited. Reading it synchronously yields the coroutine
    object itself, which is truthy -- so an unauthenticated caller would
    be handed ``user:<coroutine object ...>`` and fail the ``Task``
    owner pattern with a validation error that says nothing about
    authentication.

    Auth middleware populates the auth keys via ``ctx.set_state(...)``.
    This adapter reads them and packs them into the dict shape
    ``derive_caller_identity`` expects.

    Three sources are read, in the order
    ``derive_caller_identity`` prefers them:

    * ``principal`` -- the key ``mcp_common.auth.middleware``'s
      ``BearerTokenMiddleware`` writes. This is the authenticated path
      and the one the rest of the fleet reads.
    * ``auth_user_email`` / ``auth_agent_id`` -- the task system's
      original contract, kept so a middleware that populates those keys
      directly still works.
    * Neither -> ``derive_caller_identity`` falls back to the local
      trust domain when the substrate's auth gate is off.

    All keys resolve to ``None`` for an unauthenticated caller.
    """
    return {
        "auth": {
            "principal": await ctx.get_state("principal"),
            "user_email": await ctx.get_state("auth_user_email"),
            "agent_id": await ctx.get_state("auth_agent_id"),
        },
    }


# ---------------------------------------------------------------------------
# tasks_create
# ---------------------------------------------------------------------------


async def session_buddy_tasks_create(
    ctx: Context,
    content: Annotated[str, Field(min_length=1, max_length=MAX_CONTENT_BYTES)],
    tags: list[Annotated[str, Field(min_length=1, max_length=MAX_TAG_LEN)]],
    owner: str | None = None,  # server overwrites with caller_identity
    due: datetime | None = None,
    priority: Literal["critical", "high", "normal", "low"] = "normal",
    effort: Literal["xs", "s", "m", "l", "xl"] | None = None,
    parent_task_id: Annotated[str | None, Field(pattern=TASK_ID_PATTERN)] = None,
    metadata: dict[str, JsonValue] | None = None,
    visibility: Literal["private", "team", "public", "queue"] = "private",
    unowned: bool = False,
) -> Task | dict[str, Any]:
    """Create a new task. ``owner`` / ``created_by`` are server-derived from caller identity.

    ``visibility="queue"`` (or ``unowned=True``) creates an unowned,
    shared task that any caller may see and claim (req: REQ-TASKLEASE-001).

    Returns either a :class:`Task` envelope on success or a
    ``{"status": "error", ...}`` envelope when the caller has exceeded
    the 60/min rate limit (spec §Input Limits + Error Handling Matrix).
    Pydantic ``ValidationError`` for missing ``"task"`` tag discriminator
    or oversize content propagates so the MCP layer surfaces a 400-class
    response to the caller.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    try:
        limiter = _get_create_limiter()
        limiter.check(caller)
    except RateLimitError as exc:
        # Per spec Error Handling Matrix: rate limit returns a typed
        # envelope, NOT an exception. The MCP wrapper surfaces this dict
        # as the tool result so dashboards / clients can render the
        # retry-after hint without parsing tracebacks.
        return {
            "status": "error",
            "error_code": "rate_limited",
            "message": str(exc),
            "details": {
                "limit": limiter.limit,
                "window_seconds": limiter.window_seconds,
                "caller": caller,
            },
        }

    # Build Task. Pydantic validators enforce the "task" tag discriminator,
    # the tz-aware ``due_at``, the metadata size cap, and the
    # ``parent_task_id`` pattern. ValidationError intentionally propagates
    # (caller bug, not an internal failure).
    now = datetime.now(UTC)
    # An unowned task cannot carry a visibility that only the owner can
    # see: ``team`` is treated as private in v1 (no team ACL yet), so an
    # unowned private OR team task is invisible to every caller, unclaimable
    # and absent from tasks_list — a permanent dead row. Any ownerless
    # non-public visibility lives on the shared queue instead.
    # (req: REQ-TASKLEASE-001)
    if unowned and visibility in ("private", "team"):
        visibility = "queue"
    # Unowned/queue tasks are claimable by any visible caller; every other
    # task is owned by its creator (caller-supplied owner stays ignored).
    task_owner = None if (unowned or visibility == "queue") else caller
    task = Task(
        id=new_task_id(),
        content=content,
        owner=task_owner,
        visibility=visibility,
        priority=priority,
        effort=effort,
        tags=tags,
        parent_task_id=parent_task_id,
        workflow_id=None,
        due_at=due,
        created_at=now,
        updated_at=now,
        created_by=caller,
        completed_at=None,
        completed_by=None,
        result_notes=None,
        metadata=metadata or {},
    )

    # Persist via the canonical reflection store. ``metadata.kind="task"``
    # is the discriminator that downstream ``tasks_list`` uses to scope
    # semantic searches (so an ``akosha`` query for ``task`` rows does
    # not return store_reflection rows written by other tools).
    # ``metadata.task_id`` carries the full 32-hex id so the list/get/
    # update round-trip in T5-T7 can recover the original id (the
    # compact ``uuid_alias`` is display-only per spec §Data Model).
    uuid_alias = task.id[2:14]  # 12-hex compact form for display only
    await store_reflection(
        content=content,
        metadata={
            "kind": "task",
            "owner": task.owner,
            "visibility": visibility,
            "task_id": task.id,
            "uuid_alias": uuid_alias,
            "priority": priority,
            "effort": effort,
            "due_at": due.isoformat() if due is not None else None,
            "parent_task_id": parent_task_id,
            "workflow_id": None,
            "created_at": now.isoformat(),
            # Optimistic-concurrency revision; every mutator increments it.
            "revision": 1,
            # The caller's own metadata rides in its own blob key so it
            # survives the round trip -- ``_build_task`` reads it back
            # from here. It was previously accepted by the request model
            # and dropped.
            "metadata": task.metadata.copy(),
        },
        tags=task.tags,
    )
    _invalidate_tasks_cache()

    # Emit ``task.created`` with a typed payload per T2.
    content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
    # ``owner`` is server-derived from ``caller`` in the Task constructor
    # two lines above; Pydantic's ``owner: str | None`` model field stays
    # optional in the type system but is never None at this point.
    # ``cast`` documents the runtime invariant for ty without changing
    # the public model shape.
    await publish_task_event(
        "task.created",
        TaskCreatedPayload(
            task_id=task.id,
            owner=task.owner,
            actor=caller,
            created_at=now,
            content_hash=content_hash,
        ),
    )

    return task


# ---------------------------------------------------------------------------
# tasks_list — T5
# ---------------------------------------------------------------------------
#
# Spec §Data Flow path 2 + §Authz Model + §Migration. Server-side:
# - ``owner`` filter is forced to ``caller_identity`` (the security-
#   critical invariant from §Authz Model; callers cannot read other
#   users' private tasks).
# - The visibility filter is enforced on every row.
# - ``include_legacy=True`` is the only way to surface legacy
#   ``tags=["todo"]`` rows (default ``False`` per spec §Migration).
# - ``tasks_list`` is read-only — no event emission.

# Status / priority / effort are stored as ``<kind>:<value>`` tag prefixes
# per spec §Data Flow path 1 ("strip priority:/status:/effort: tags"). The
# following Literal values are the only legal coercions.
_TAG_PREFIX_STATUS_VALUES = {"open", "in_progress", "blocked", "done", "cancelled"}
_TAG_PREFIX_PRIORITY_VALUES = {"critical", "high", "normal", "low"}
_TAG_PREFIX_EFFORT_VALUES = {"xs", "s", "m", "l", "xl"}


def _coerce_tag_prefix(tag: str) -> tuple[str | None, str | None]:
    """Parse a ``<kind>:<value>`` tag; return (kind, value) or (None, None).

    Tags without a recognised prefix are returned as ``(None, None)`` so
    callers can fall through to the literal list. Used to derive
    ``status``/``priority``/``effort`` from the legacy tag-prefix storage
    convention.
    """
    if ":" not in tag:
        return None, None
    kind, _, value = tag.partition(":")
    if not kind or not value:
        return None, None
    return kind, value


async def _read_reflection(reflection_id: str) -> dict[str, Any] | None:
    """Read a reflection row by ID; return None for orphans / deletions.

    Thin wrapper around ``ReflectionDatabaseAdapter.get_reflection_by_id``
    so tests can ``patch.object(tasks_tools, "_read_reflection", ...)``
    without standing up the canonical reflection adapter. Callers
    ``await`` this helper; tests that patch the symbol provide an
    ``AsyncMock``.
    """
    from session_buddy.reflection_tools import get_reflection_database

    db = await get_reflection_database()
    assert db is not None  # get_reflection_database() never returns None
    return await db.get_reflection_by_id(reflection_id)


def _synthetic_task_id(reflection_id: str) -> str:
    """Return a stable ``t-{32 hex}`` identifier derived from the reflection row.

    The original task ID is only stored compactly as ``uuid_alias`` (12 hex)
    on the sidecar; the full 32-hex form cannot be recovered, so list
    surfaces a deterministic synthetic id. The pattern check still passes.
    """
    digest = hashlib.sha256(reflection_id.encode("utf-8", "surrogatepass")).hexdigest()
    return f"t-{digest[:32]}"


def _parse_iso_optional(value: Any) -> datetime | None:
    """Parse an ISO-8601 string into a tz-aware ``datetime``; return None on missing/garbage."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value))
    except TypeError, ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _doc_revision(meta: dict[str, Any] | None) -> int:
    """Return the document's integer revision (0 when absent/invalid)."""
    if not isinstance(meta, dict):
        return 0
    raw = meta.get("revision")
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return 0


def _read_task_metadata(
    reflection: dict[str, Any] | None,
    sidecar_meta: dict[str, Any] | None,
    *,
    screen: bool = True,
    cache_key: str | None = None,
) -> dict[str, Any]:
    """Return the task metadata for a reflection, merging both stores.

    The reflection row's ``metadata`` document is authoritative; the
    sidecar blob fills the gaps. The sidecar remains the fallback for
    rows written before the backfill — see
    ``docs/plans/2026-11-07-task-metadata-single-store.md``.

    Merging (rather than preferring one store wholesale) keeps a partial
    reflection document from silently dropping fields the sidecar still
    has. The reflection store wins per key, so a stale sidecar field can
    never override a fresher one.

    ONE EXCEPTION — the workflow link. ``workflow_id`` is write-once:
    ``tasks_link_workflow`` is its only writer, and the sidecar write is
    the atomic conditional UPDATE that enforces link-once. A reflection
    document that says "no link" therefore cannot override a sidecar
    that holds one; otherwise a failed mirror into the reflection store
    would make the binding invisible, and the next ``tasks_update``
    would merge that "no link" back over the sidecar and erase it.

    ONE MORE EXCEPTION — ``history``. The history is append-only: every
    writer appends to the merged list and writes the FULL list to both
    stores, so one store's history is always a prefix of the other's.
    The LONGER list is therefore the fresher one, whichever store it
    came from. Without this, a write that reached one store but not the
    other would silently drop the newer entries from the audit trail —
    and "a shorter history" looks exactly like "a task with no
    history".
    """
    reflection_meta = (
        reflection.get("metadata") if isinstance(reflection, dict) else None
    )
    merged = _merge_metadata_documents(reflection_meta, sidecar_meta)

    if not screen:
        # The caller is about to screen the mutated document itself (the
        # write path in ``_persist_task_update``) — screening here as well
        # would screen the same document twice per mutation.
        return merged

    return _screen_merged_metadata(merged, reflection_meta, sidecar_meta, cache_key)


def _merge_metadata_documents(
    reflection_meta: dict[str, Any] | None,
    sidecar_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge the reflection document (authoritative) with the sidecar fallback.

    The reflection store wins per key, so a stale sidecar field can never
    override a fresher one, except where a rule says otherwise:

    * a strictly newer sidecar revision (a mirror write failed after a
      sidecar-first operation such as the workflow link) wins per key;
    * the write-once workflow link is carried from the sidecar untouched;
    * ``history`` is append-only, so the longer of the two lists is the
      fresher one (see :func:`_freshest_history`).
    """
    reflection_doc = reflection_meta if isinstance(reflection_meta, dict) else {}
    sidecar_doc = sidecar_meta if isinstance(sidecar_meta, dict) else {}
    merged: dict[str, Any] = {}
    if _sidecar_is_ahead(reflection_doc, sidecar_doc):
        merged.update(reflection_doc)
        merged.update(sidecar_doc)
    else:
        merged.update(sidecar_doc)
        merged.update(reflection_doc)
    _carry_workflow_link(merged, sidecar_doc)
    freshest_history = _freshest_history(
        sidecar_doc.get("history"),
        reflection_doc.get("history"),
    )
    # Only override when there IS a history. Adding an empty ``history``
    # key to a document that never had one would make the drift
    # reconciler report every such row as divergent.
    if freshest_history:
        merged["history"] = freshest_history
    return merged


def _sidecar_is_ahead(
    reflection_doc: dict[str, Any],
    sidecar_doc: dict[str, Any],
) -> bool:
    """True when the sidecar carries a strictly newer revision than the reflection document.

    A mirror write can fail after a sidecar-first operation such as the
    workflow link, leaving the sidecar fresher than the reflection row.
    With equal/absent revisions the reflection store stays authoritative.
    """
    return 0 < _doc_revision(reflection_doc) < _doc_revision(sidecar_doc)


def _carry_workflow_link(
    merged: dict[str, Any],
    sidecar_doc: dict[str, Any],
) -> None:
    """Copy the write-once workflow link keys from the sidecar onto ``merged``.

    ``workflow_id`` is write-once: ``tasks_link_workflow`` is its only
    writer, and the sidecar write is the atomic conditional UPDATE that
    enforces link-once. A reflection document that says "no link"
    therefore cannot override a sidecar that holds one; otherwise a
    failed mirror into the reflection store would make the binding
    invisible, and the next ``tasks_update`` would merge that "no link"
    back over the sidecar and erase it.
    """
    if sidecar_doc.get("workflow_id") is None:
        return
    for key in ("workflow_id", "workflow_linked_at", "workflow_linked_by"):
        if key in sidecar_doc:
            merged[key] = sidecar_doc[key]


def _screen_merged_metadata(
    merged: dict[str, Any],
    reflection_meta: Any,
    sidecar_meta: dict[str, Any] | None,
    cache_key: str | None,
) -> dict[str, Any]:
    """Screen the merged document, reusing the cached result when its fingerprint matches.

    The MERGED document is screened on the read path too. The merge
    fills gaps from the sidecar, so a store that still holds a value
    the screen dropped (written before the screen existed, or by a
    path that skipped it) would otherwise hand the value back — the
    read path is where that resurrection would happen.
    """
    signature = _screen_signature(reflection_meta, sidecar_meta)
    if cache_key is not None:
        cached = _read_screen_cache.get(cache_key)
        if cached is not None and cached[0] == signature:
            return dict(cached[1])

    from session_buddy.security.memory_guard import MemoryGuardAdapter

    screened = MemoryGuardAdapter().screen_metadata(merged).metadata
    if cache_key is not None:
        if len(_read_screen_cache) >= _READ_SCREEN_CACHE_MAX:
            _read_screen_cache.clear()
        _read_screen_cache[cache_key] = (signature, screened)
    return screened


def _screen_signature(
    reflection_meta: Any,
    sidecar_meta: Any,
) -> tuple[Any, ...]:
    """Cheap fingerprint of the inputs that determine the merged document."""
    reflection_doc = reflection_meta if isinstance(reflection_meta, dict) else {}
    sidecar_doc = sidecar_meta if isinstance(sidecar_meta, dict) else {}
    reflection_history = reflection_doc.get("history")
    sidecar_history = sidecar_doc.get("history")
    return (
        _doc_revision(reflection_doc),
        _doc_revision(sidecar_doc),
        reflection_doc.get("updated_at"),
        sidecar_doc.get("updated_at"),
        len(reflection_history) if isinstance(reflection_history, list) else 0,
        len(sidecar_history) if isinstance(sidecar_history, list) else 0,
    )


def _freshest_history(
    sidecar_history: Any,
    reflection_history: Any,
) -> list[Any]:
    """Return the fresher of two append-only history lists.

    The history is append-only and every writer writes the full merged
    list to both stores, so one list is normally a PREFIX of the other
    and the longer one is the fresher — that is the case where a write
    reached one store but not the other, and the newer entries must not
    be dropped.

    When the two lists DIVERGE (two writers raced, each appending its
    own entry to the same base) neither is a prefix of the other, and
    length alone says nothing about freshness. Then the AUTHORITATIVE
    document wins: the sidecar is the store being retired, and it must
    not win on length alone.
    """
    sidecar_list = list(sidecar_history) if isinstance(sidecar_history, list) else []
    reflection_list = (
        list(reflection_history) if isinstance(reflection_history, list) else []
    )
    if not reflection_list:
        return sidecar_list
    if not sidecar_list:
        return reflection_list
    if len(reflection_list) > len(sidecar_list) and _is_prefix(
        sidecar_list,
        reflection_list,
    ):
        return reflection_list
    if len(sidecar_list) > len(reflection_list) and _is_prefix(
        reflection_list,
        sidecar_list,
    ):
        return sidecar_list
    return reflection_list


def _is_prefix(shorter: list[Any], longer: list[Any]) -> bool:
    """True when ``shorter`` is a leading prefix of ``longer``."""
    return longer[: len(shorter)] == shorter


def _optional_str(value: Any) -> str | None:
    """Coerce a truthy value to ``str``; ``None`` when it is missing or empty."""
    return str(value) if value else None


def _coerce_task_tags(
    tags_in: list[Any],
    sidecar_meta: dict[str, Any],
) -> tuple[str, str, str | None]:
    """Resolve status, priority and effort for a task.

    ``<kind>:<value>`` tag prefixes win over the sidecar metadata, which in
    turn wins over the type defaults. Values outside the validated sets are
    ignored, so the caller only ever sees valid members.
    """
    sidecar_status = sidecar_meta.get("status")
    status: str = (
        sidecar_status if sidecar_status in _TAG_PREFIX_STATUS_VALUES else "open"
    )
    priority: str = sidecar_meta.get("priority") or "normal"
    effort: str | None = sidecar_meta.get("effort")
    for tag in tags_in:
        kind, value = _coerce_tag_prefix(tag)
        if kind == "status" and value in _TAG_PREFIX_STATUS_VALUES:
            status = value
        elif kind == "priority" and value in _TAG_PREFIX_PRIORITY_VALUES:
            priority = value
        elif kind == "effort" and value in _TAG_PREFIX_EFFORT_VALUES:
            effort = value
    return status, priority, effort


def _resolve_task_id(sidecar_meta: dict[str, Any], reflection_id: str) -> str:
    """The persisted task id, or a synthetic one derived from the reflection.

    ``task_id`` is the full 32-hex id persisted at create time so the
    list/get/update round-trip recovers the original id. The synthetic
    SHA-256 fallback exists only for rows that pre-date the metadata
    extension (should be zero in practice — kept for defensive correctness
    so a stray legacy row can't crash ``tasks_list``).
    """
    persisted_task_id = sidecar_meta.get("task_id")
    if isinstance(persisted_task_id, str) and persisted_task_id.startswith("t-"):
        return persisted_task_id
    return _synthetic_task_id(reflection_id)


def _build_task(
    reflection: dict[str, Any] | None, sidecar_meta: dict[str, Any] | None
) -> Task | None:
    """Build a :class:`Task` from a reflection row + sidecar metadata.

    Returns ``None`` if the reflection row is missing required fields
    (e.g. no ``id``) or absent. Coerces status/priority/effort from
    ``<kind>:<value>`` tag prefixes per spec §Data Flow path 1; falls
    back to sidecar metadata, then to type defaults.

    Both ``reflection`` and ``sidecar_meta`` are accepted as ``dict |
    None`` to match the optional returns of ``_read_reflection`` and
    ``tasks_storage.read_task_metadata`` at the call site without
    extra narrowing helpers. The body starts with two guards that
    rebind either parameter to a concrete ``dict[str, Any]()`` if it
    was ``None`` so the rest of the function sees a non-Optional type
    — fewer downstream ``Any | None`` annotations to maintain.
    """
    if reflection is None:
        return None
    if sidecar_meta is None:
        sidecar_meta = dict[str, Any]()
    reflection_id = reflection.get("id")
    if not isinstance(reflection_id, str) or not reflection_id:
        return None
    content = reflection.get("content")
    if not isinstance(content, str) or not content:
        return None
    tags_in = list(reflection.get("tags") or [])
    if "task" not in tags_in:
        return None

    status, priority, effort = _coerce_task_tags(tags_in, sidecar_meta)

    owner = sidecar_meta.get("owner")
    created_at = _parse_iso_optional(sidecar_meta.get("created_at")) or datetime.now(
        UTC
    )
    updated_at = _parse_iso_optional(sidecar_meta.get("updated_at")) or created_at
    due_at = _parse_iso_optional(sidecar_meta.get("due_at"))
    parent_task_id = sidecar_meta.get("parent_task_id")
    # Caller-supplied metadata travels in its own blob key so it survives
    # the round trip. It is the caller's own data and is never treated as
    # a server-set field -- notably NOT ``workflow_id``: the spec makes
    # that server-set only, and promoting it out of caller metadata would
    # let any caller claim a task is bound to a workflow it never
    # dispatched.
    task_metadata = sidecar_meta.get("metadata")
    task_metadata = dict(task_metadata) if isinstance(task_metadata, dict) else {}
    workflow_id = sidecar_meta.get("workflow_id")
    # Provenance of the link. Written by ``tasks_link_workflow`` only,
    # alongside the top-level ``workflow_id`` key above — never inside the
    # caller-supplied ``metadata`` bag, so a caller cannot forge them.
    workflow_linked_at = _parse_iso_optional(sidecar_meta.get("workflow_linked_at"))
    workflow_linked_by = sidecar_meta.get("workflow_linked_by")

    # Claim/lease fields (req: REQ-TASKLEASE-001). Old task records lack
    # these keys; every one defaults to None/False so they still deserialize.
    claimed_by = _optional_str(sidecar_meta.get("claimed_by"))
    claimed_at = _parse_iso_optional(sidecar_meta.get("claimed_at"))
    lease_expires_at = _parse_iso_optional(sidecar_meta.get("lease_expires_at"))
    lease_ttl_raw = sidecar_meta.get("lease_ttl_seconds")
    lease_ttl_seconds = (
        lease_ttl_raw
        if isinstance(lease_ttl_raw, int)
        and not isinstance(lease_ttl_raw, bool)
        and MIN_LEASE_TTL_SECONDS <= lease_ttl_raw <= MAX_LEASE_TTL_SECONDS
        else None
    )
    claimed_from_status_raw = sidecar_meta.get("claimed_from_status")
    claimed_from_status = (
        claimed_from_status_raw
        if claimed_from_status_raw in ("open", "blocked")
        else None
    )
    owner_set_by_claim_raw = sidecar_meta.get("owner_set_by_claim")
    owner_set_by_claim = (
        owner_set_by_claim_raw if isinstance(owner_set_by_claim_raw, bool) else False
    )
    lease_token_hash = _optional_str(sidecar_meta.get("lease_token_hash"))
    completion_commit_raw = sidecar_meta.get("completion_commit")
    completion_commit = (
        completion_commit_raw
        if isinstance(completion_commit_raw, str)
        and re.fullmatch(COMMIT_SHA_PATTERN, completion_commit_raw)
        else None
    )

    resolved_id = _resolve_task_id(sidecar_meta, reflection_id)

    try:
        return Task(
            id=resolved_id,
            content=content,
            owner=_optional_str(owner),
            visibility=sidecar_meta.get("visibility", "private"),
            # status / priority / effort are validated against the
            # ``_TAG_PREFIX_*_VALUES`` sets in ``_coerce_task_tags`` so the
            # runtime values are guaranteed Literal members. ``cast``
            # documents the invariant for ty without weakening the local
            # ``str`` typing used to drive the validation loop.
            status=cast(
                "Literal['open', 'in_progress', 'blocked', 'done', 'cancelled']",
                status,
            ),
            priority=cast(
                "Literal['critical', 'high', 'normal', 'low']",
                priority,
            ),
            effort=cast(
                "Literal['xs', 's', 'm', 'l', 'xl'] | None",
                effort,
            ),
            tags=tags_in,
            parent_task_id=_optional_str(parent_task_id),
            workflow_id=_optional_str(workflow_id),
            workflow_linked_at=workflow_linked_at,
            workflow_linked_by=_optional_str(workflow_linked_by),
            due_at=due_at,
            created_at=created_at,
            updated_at=updated_at,
            created_by=_optional_str(owner),
            completed_at=_parse_iso_optional(sidecar_meta.get("completed_at")),
            completed_by=_optional_str(sidecar_meta.get("completed_by")),
            result_notes=_optional_str(sidecar_meta.get("result_notes")),
            claimed_by=claimed_by,
            claimed_at=claimed_at,
            lease_expires_at=lease_expires_at,
            lease_ttl_seconds=lease_ttl_seconds,
            claimed_from_status=cast(
                "Literal['open', 'blocked'] | None", claimed_from_status
            ),
            owner_set_by_claim=owner_set_by_claim,
            lease_token_hash=lease_token_hash,
            completion_commit=completion_commit,
            metadata=cast("dict[str, JsonValue]", task_metadata),
        )
    except ValueError, TypeError:
        return None


async def _query_legacy_reflections(
    caller: str,
) -> list[tuple[str, dict[str, Any]]]:
    """Return legacy ``tags ⊇ ["todo"]`` reflections eligible for ``include_legacy``.

    Only returns rows whose coerced ``owner`` matches ``caller`` (the
    spec §Migration conservative default leaves unowned rows hidden).
    The actual SQL/IO is delegated to a helper so tests can stub it
    via ``patch.object(tasks_tools, "_query_legacy_reflections", ...)``.
    """
    from session_buddy.reflection_tools import get_reflection_database

    db = await get_reflection_database()
    assert db is not None  # get_reflection_database() never returns None
    rows = await db.search_reflections(query="", limit=1000, use_embeddings=False)
    out: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        tags = list(row.get("tags") or [])
        if "todo" not in tags or "task" in tags:
            continue  # exclude typed rows
        reflection = await _read_reflection(row["id"])
        if reflection is None:
            continue
        coerced_owner = reflection.get("project") or reflection.get("created_by")
        if coerced_owner != caller:
            continue
        out.append((row["id"], reflection))
    return out


# Pagination cursor: opaque, base64-urlsafe JSON of ``{"offset": int}``.
def _encode_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = json.loads(
            base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        )
    except ValueError, KeyError, TypeError:
        return 0
    offset = decoded.get("offset", 0)
    return int(offset) if isinstance(offset, int) and offset >= 0 else 0


def _passes_post_filters(
    task: Task,
    status: str | None,
    tag: str | None,
    parent_task_id: str | None,
) -> bool:
    if status is not None and task.status != status:
        return False
    if tag is not None and tag not in task.tags:
        return False
    return parent_task_id is None or task.parent_task_id == parent_task_id


def _coerce_legacy_row(reflection: dict[str, Any]) -> LegacyTaskRow | None:
    """Coerce a legacy ``store_reflection(tags=["todo"])`` row to ``LegacyTaskRow``.

    Phase 5 inlined this from the deleted ``session_buddy.mcp.tools.tasks_legacy``
    module. The function is the only call site for the legacy
    backwards-compat coercion path; ``tasks_legacy`` was deleted per
    plan §5 task 4 because the legacy-ULID-vs-UUID7 split existed
    only because ULID existed (with UUID7 only, ``tasks_models`` is
    the single path).

    Returns ``None`` when the row is malformed (missing ``id`` /
    ``content``) or when the content fails the same validation as new
    tasks (length cap, control chars). Rejected rows are silently
    dropped — they do NOT appear in any list output. The spec
    documents this exclusion policy.

    Per spec §Migration & Backwards Compatibility line 696-706:
    - ``id`` = reflection ID (NOT a synthetic ``t-{32hex}``; legacy
      rows predate UUID7)
    - ``content`` = as-is (must pass validation)
    - ``tags`` = as-is
    - ``coerced`` marker = True (set by ``LegacyTaskRow`` default)
    """
    reflection_id = reflection.get("id")
    content = reflection.get("content")
    if not isinstance(reflection_id, str) or not reflection_id:
        return None
    if not isinstance(content, str):
        return None

    # Reject content failing same validation as new tasks (spec §Migration).
    if len(content) > MAX_CONTENT_BYTES:
        return None
    if _CONTROL_CHARS.search(content):
        return None

    return LegacyTaskRow(
        id=reflection_id,
        content=content,
        tags=list(reflection.get("tags") or []),
    )


async def session_buddy_tasks_list(
    ctx: Context,
    status: (
        Literal["open", "in_progress", "blocked", "done", "cancelled"] | None
    ) = None,
    owner: str | None = None,
    tag: str | None = None,
    parent_task_id: Annotated[str | None, Field(pattern=TASK_ID_PATTERN)] = None,
    include_legacy: bool = False,
    k: int = 20,
    cursor: str | None = None,
) -> TaskListResult:
    """List tasks owned by the caller with optional filters and pagination.

    Server-side (spec §Authz Model + §Migration):

    - ``owner`` filter is forced to ``caller_identity``. A caller-supplied
      ``owner`` that doesn't match the caller returns an empty result —
      callers cannot widen past their own privilege to read other users'
      private tasks.
    - ``enforce_visibility_filter(caller, task)`` is applied to every
      candidate row (public rows pass; private/team rows require owner
      match).
    - ``include_legacy=True`` is the only way to surface legacy
      ``tags=["todo"]`` rows (default ``False`` per §Migration).
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.READ)

    # Security boundary: caller cannot filter by another user's owner. The
    # brief pins the empty-result behaviour; the spec is more nuanced
    # (return caller's rows + public ones) but the brief is the binding
    # contract for T5.
    if owner is not None and owner != caller:
        return TaskListResult(items=[], next_cursor=None, total=0)

    metadata_filter: dict[str, Any] = {"kind": "task", "owner": caller}
    candidate_ids = tasks_storage.find_tasks_by_metadata(
        tasks_storage.get_engine(),
        metadata_filter,
        limit=1000,
    )

    typed_items: list[Task] = []
    unreadable_ids: list[str] = []
    for rid in candidate_ids:
        reflection = await _read_reflection(rid)
        if reflection is None:
            # The sidecar row resolves but the backing reflection row is
            # not readable. That is a durability fault, not a filter --
            # skipping it silently made a lost task indistinguishable from
            # a task that was never created (proven 2026-11-07). Count it
            # and report it instead.
            unreadable_ids.append(rid)
            continue
        sidecar_meta = (
            tasks_storage.read_task_metadata(
                tasks_storage.get_engine(),
                rid,
            )
            or {}
        )
        task = _build_task(
            reflection, _read_task_metadata(reflection, sidecar_meta, cache_key=rid)
        )
        if task is None:
            continue
        if not enforce_visibility_filter(caller, task):
            continue
        if not _passes_post_filters(task, status, tag, parent_task_id):
            continue
        typed_items.append(task)

    legacy_items: list[LegacyTaskRow] = []
    if include_legacy:
        for rid, reflection in await _query_legacy_reflections(caller):
            row = _coerce_legacy_row(reflection)
            if row is not None:
                legacy_items.append(row)

    # Sort by created_at DESC. Legacy rows lack created_at; sort them last
    # (treated as oldest).
    typed_items.sort(key=lambda t: t.created_at, reverse=True)

    # Apply pagination to the typed list. Legacy rows are appended after
    # pagination since they bypass owner-side filtering at the sidecar
    # level (their visibility is enforced inside ``_query_legacy_reflections``).
    offset = _decode_cursor(cursor)
    page_items: list[Task | LegacyTaskRow]
    # ``typed_items`` is invariantly ``list[Task]``; the wider
    # ``list[Task | LegacyTaskRow]`` annotation comes from the legacy
    # concat below. Slicing preserves the runtime type so cast is safe.
    page_items = cast("list[Task | LegacyTaskRow]", typed_items[offset : offset + k])
    next_cursor = _encode_cursor(offset + k) if offset + k < len(typed_items) else None

    # When ``include_legacy`` is on, append legacy rows after the typed
    # page (they're surfaced as a separate category — the spec marks them
    # with ``_coerced=True`` so consumers render distinctly).
    if include_legacy:
        page_items = page_items.copy() + legacy_items

    total_count = len(typed_items) + (len(legacy_items) if include_legacy else 0)
    if unreadable_ids:
        logger.warning(
            "tasks_list: %d task reflection(s) unreadable and therefore not listed: %s",
            len(unreadable_ids),
            unreadable_ids[:10],
        )
    return TaskListResult(
        items=page_items,
        next_cursor=next_cursor,
        total=total_count,
        unreadable_count=len(unreadable_ids),
    )


# ---------------------------------------------------------------------------
# T6: tasks_get + tasks_update helpers + tools
# ---------------------------------------------------------------------------
#
# ``tasks_get`` and ``tasks_update`` share the reflection-id lookup
# (``_find_reflection_id_by_task_id``) and the same visibility-filter
# surface. Helpers are kept private to this module so future tasks can
# extend them without breaking the public surface.


def _find_reflection_id_by_task_id(engine: Engine, task_id: str) -> str | None:
    """Return the reflection_id whose sidecar metadata carries ``task_id``.

    The full 32-hex ``task_id`` is persisted in the sidecar metadata at
    ``tasks_create`` time (T5 fix round 1); the indexed
    ``json_extract`` lookup is unambiguous even when many task rows exist
    for the same owner. The defensive fallback scans all task rows in one
    query in case a pre-T5-fix row lacks the ``task_id`` sidecar key (zero
    in practice — kept so a stray legacy writer cannot crash ``tasks_get``).
    """
    candidate_id = tasks_storage.find_reflection_id_by_task_id(engine, task_id)
    if candidate_id is not None:
        return candidate_id
    # A stray task row that lost its ``kind="task"`` discriminator still
    # resolves through the same indexed ``task_id`` lookup — the old
    # fallback loaded every task metadata document (histories included)
    # into Python just to read one id.
    return tasks_storage.find_reflection_id_by_task_id(
        engine, task_id, require_kind=False
    )


async def _find_reflection_id_in_store(task_id: str) -> str | None:
    """Fallback lookup in the canonical reflection store (DuckDB).

    ``tasks_next`` surfaces task rows whose sidecar was lost across a
    restart; every by-id tool must still resolve them so a claim can
    re-create the missing sidecar row. Failures (store unavailable)
    resolve to ``None``, the same answer as not found.
    """
    from session_buddy.reflection_tools import get_reflection_database

    try:
        db = await get_reflection_database()
        return await db.find_reflection_id_by_metadata("task_id", task_id)
    except Exception:
        logger.debug(
            "task id lookup in reflection store unavailable for %s",
            task_id,
            exc_info=True,
        )
        return None


async def _resolve_reflection_id(engine: Engine, task_id: str) -> str | None:
    """Resolve ``task_id`` to its reflection id via sidecar, then DuckDB."""
    rid = _find_reflection_id_by_task_id(engine=engine, task_id=task_id)
    if rid is not None:
        return rid
    return await _find_reflection_id_in_store(task_id)


def _compute_diff(before: dict[str, Any], after: dict[str, Any]) -> list[FieldDiff]:
    """Return ``FieldDiff`` rows for every key whose before/after differ.

    Compares ``task.model_dump()`` snapshots from before/after the mutation.
    ``updated_at`` always changes (server-set ``datetime.now(UTC)``) so it
    shows up in the diff and is emitted as its own event — downstream
    consumers can render timestamp changes distinctly from content changes
    by inspecting ``diff.field``.
    """
    return [
        FieldDiff(field=key, before=before.get(key), after=after.get(key))
        for key in sorted(set(before) | set(after))
        if before.get(key) != after.get(key)
    ]


def _jsonify_value(value: Any) -> Any:
    """JSON-serialize a single diff value so it survives SQLAlchemy JSON storage.

    ``task.model_dump()`` returns raw ``datetime`` objects; the sidecar's
    JSON column rejects those with ``Object of type datetime is not JSON
    serializable``. Convert datetimes to ISO-8601 strings; pass through
    everything else (str, int, float, bool, None, dict, list) unchanged.
    """
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, list):
        return [_jsonify_value(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _jsonify_value(v) for k, v in value.items()}
    return value


async def _update_reflection(
    reflection_id: str,
    content: str,
    tags: list[str],
    metadata: dict[str, Any] | None = None,
) -> None:
    """Persist updated content + tags (+ metadata) to the canonical reflection DB.

    Delegates to the reflection adapter's ``update_reflection`` primitive
    (added in T6 fix round 1). Raises if the row doesn't exist or the
    adapter is unavailable.

    ``metadata`` is written to the reflection row's ``metadata`` column.
    The task system passes the full task metadata blob so the reflection
    store stays authoritative; the sidecar write is the transition
    fallback until the sidecar is retired.

    Every caller has already screened (and bounded) the document and added
    any quarantine tag, so the adapter is told not to screen it a second
    time: one write screens the document once, not at every layer.
    """
    from session_buddy.reflection_tools import get_reflection_database

    db = await get_reflection_database()
    assert db is not None  # get_reflection_database() never returns None
    expected_revision: int | None = None
    if isinstance(metadata, dict):
        rev = metadata.get("revision")
        if isinstance(rev, int) and not isinstance(rev, bool) and rev > 0:
            expected_revision = rev - 1
    if expected_revision is None:
        updated = await db.update_reflection(
            reflection_id,
            content=content,
            tags=tags,
            metadata=metadata,
            metadata_prescreened=True,
        )
    else:
        updated = await db.update_reflection(
            reflection_id,
            content=content,
            tags=tags,
            metadata=metadata,
            expected_revision=expected_revision,
            metadata_prescreened=True,
        )
    if not updated:
        if expected_revision is not None:
            raise tasks_storage.TaskWriteConflictError(
                f"_update_reflection: reflection_id={reflection_id!r} changed "
                f"(expected revision {expected_revision})"
            )
        raise RuntimeError(
            f"_update_reflection: reflection_id={reflection_id!r} not found"
        )


def _sync_tags_after_field_change(
    tags: list[str],
    field: Literal["status", "priority", "effort"],
    new_value: str | None,
) -> list[str]:
    """Sync the ``<field>:<value>`` tag prefix to match ``new_value``.

    ``_build_task`` reads ``priority`` / ``status`` / ``effort`` from the
    sidecar first, then OVERRIDES from a ``<field>:<value>`` tag in the
    reflection row's tags list (the legacy tag-prefix convention). To
    prevent a subsequent read from reverting a successful update, we
    rewrite the prefix entry whenever a status / priority / effort
    mutation lands. ``new_value=None`` removes the prefix entry.
    """
    out: list[str] = []
    found = False
    for tag in tags:
        kind, _ = _coerce_tag_prefix(tag)
        if kind == field:
            found = True
            if new_value is not None:
                out.append(f"{field}:{new_value}")
        else:
            out.append(tag)
    if not found and new_value is not None:
        out.append(f"{field}:{new_value}")
    return out


async def _persist_task_update(
    reflection_id: str,
    task: Task,
    sidecar_meta: dict[str, Any] | None,
    diff_events: list[FieldDiff],
    actor: str,
    extra_history_entries: list[dict[str, Any]] | None = None,
    expected_revision: int | None = None,
) -> None:
    """Persist an updated task to the sidecar + sync tag-prefix + history entry.

    Sidecar fields mirror the Task fields that T4 wrote at create time:
    ``priority``, ``effort``, ``due_at``, ``parent_task_id``, plus a
    refreshed ``updated_at``. The ``history`` list is appended (not
    replaced) so T9's ``tasks_history`` can render the diff timeline.
    The reflection row update is delegated to ``_update_reflection``
    (a T6 stub; T12 wires the real adapter).

    ``sidecar_meta`` is accepted as ``dict[str, Any] | None`` to match
    the optional return of ``tasks_storage.read_task_metadata`` at the
    call site. The body guards with a rebind to ``dict[str, Any]()``
    if it was ``None`` so the subsequent ``.get()`` calls see a
    non-Optional type.

    The blob written here is the CURRENT row merged with this update's
    own fields — not the snapshot the tool read at the top of its body.
    There is an ``await`` between that read and this write, so the
    snapshot can be stale; writing it back wholesale would erase a
    workflow link written by ``tasks_link_workflow`` while this update
    was in flight. Re-reading immediately before the write shrinks that
    window to the gap between two local SQLite calls, and the link keys
    are carried through from the current row untouched.
    """
    if sidecar_meta is None:
        sidecar_meta = dict[str, Any]()
    engine = tasks_storage.get_engine()
    current = tasks_storage.read_task_metadata(
        engine=engine,
        reflection_id=reflection_id,
    )
    sidecar_base = dict(current) if isinstance(current, dict) else dict(sidecar_meta)
    # The reflection row's metadata document is authoritative; the sidecar
    # blob fills the gaps for rows written before the backfill.
    reflection = await _read_reflection(reflection_id)
    # This re-read merges the freshest stored document only to rebuild the
    # write base; ``_screen_and_bound_with_decision`` below screens the
    # mutated result once, so the read-time screen is skipped here.
    new_meta = _read_task_metadata(reflection, sidecar_base, screen=False)
    # Optimistic-concurrency revision: the expectation is the revision of the
    # snapshot the mutation was computed from, NOT this fresh read. If the
    # fresh document has moved ahead, another writer won and this persist must
    # not overwrite it. Both stores also enforce the same condition.
    fresh_revision = _doc_revision(new_meta)
    if expected_revision is not None and fresh_revision > expected_revision:
        raise tasks_storage.TaskWriteConflictError(
            f"task metadata changed since snapshot (expected revision "
            f"{expected_revision}, stored {fresh_revision})"
        )
    base_revision = (
        max(expected_revision, fresh_revision)
        if expected_revision is not None
        else fresh_revision
    )
    new_meta["revision"] = base_revision + 1
    _apply_task_fields(new_meta, task)

    synced_tags = _synced_tags(task.tags, diff_events)

    # ``history`` is append-only: extend the STORED list with this
    # update's entries. The base above already carries the stored
    # history, so the new entries are appended to it.
    now_iso = datetime.now(UTC).isoformat()
    history = list(new_meta.get("history") or [])
    history.extend(_history_entries(diff_events, actor, now_iso))
    if extra_history_entries:
        history.extend(extra_history_entries)
    new_meta["history"] = history
    # Screen the merged document (comments/history are arbitrary caller
    # text) and apply the bounded-history policy before EITHER store write,
    # so both stores receive the same screened, bounded document. This is
    # the ONE screen of the mutation: both store writers are told the
    # document is prescreened.
    new_meta, quarantined, screen_hash = _screen_and_bound_with_decision(new_meta)
    if quarantined:
        synced_tags = _quarantine_tags(synced_tags, screen_hash)

    # The AUTHORITATIVE store is written first, the fallback second.
    #
    # The read path prefers the reflection document per key, so the
    # reflection row is the authoritative copy during the transition and
    # the sidecar is the fallback being retired. Writing the fallback
    # first means a failure of the authoritative write leaves the
    # fallback AHEAD — and the merge then out-votes the fresh fallback
    # with the stale authoritative row. The concrete damage: an owner
    # tightens a task's visibility from public to private, the
    # reflection write fails (the DuckDB WAL poison is a recurring
    # failure in this environment), and the task stays publicly
    # readable while the sidecar says "private".
    #
    # A failure of the FALLBACK write leaves the authoritative copy
    # current and propagates to the caller, which is the correct
    # report: the update landed, the fallback lagged, and the operator
    # is told the write was not clean.
    await _update_reflection(
        reflection_id=reflection_id,
        content=task.content,
        tags=synced_tags,
        metadata=new_meta,
    )
    _write_task_sidecar(reflection_id, new_meta)
    _invalidate_tasks_cache()


def _apply_task_fields(new_meta: dict[str, Any], task: Task) -> None:
    """Write this update's Task fields onto the sidecar document in place.

    Sidecar fields mirror the Task fields that T4 wrote at create time:
    ``priority``, ``effort``, ``due_at``, ``parent_task_id``, plus a
    refreshed ``updated_at``.

    Completion fields are written only when set, so an update to a task
    that was never completed cannot blank a completion recorded earlier:
    ``_build_task`` reads them back from the blob, so without writing
    them here the values the tools compute are returned to the caller and
    then dropped (the task comes back with ``completed_by=None`` on the
    next read).

    Owner + claim/lease fields are written unconditionally (including
    ``None``) so releasing or completing a lease clears the stored claim
    rather than leaving stale values behind. req: REQ-TASKLEASE-001

    Caller-supplied ``metadata`` is part of the task contract -- it is
    accepted by the request model and was then dropped on the floor. It
    is stored under its own blob key, never merged into the top level, so
    it cannot forge a server-set field such as ``kind`` or ``owner``.
    Written unconditionally: an update to ``metadata={}`` must clear the
    stored bag, not leave the old values behind.
    """
    new_meta["status"] = task.status
    new_meta["priority"] = task.priority
    new_meta["effort"] = task.effort
    if getattr(task, "visibility", None) is not None:
        new_meta["visibility"] = task.visibility
    new_meta["due_at"] = task.due_at.isoformat() if task.due_at is not None else None
    new_meta["parent_task_id"] = task.parent_task_id
    new_meta["updated_at"] = task.updated_at.isoformat()
    if task.completed_at is not None:
        new_meta["completed_at"] = task.completed_at.isoformat()
    if task.completed_by is not None:
        new_meta["completed_by"] = task.completed_by
    if task.result_notes is not None:
        new_meta["result_notes"] = task.result_notes
    new_meta["owner"] = task.owner
    new_meta["claimed_by"] = task.claimed_by
    new_meta["claimed_at"] = (
        task.claimed_at.isoformat() if task.claimed_at is not None else None
    )
    new_meta["lease_expires_at"] = (
        task.lease_expires_at.isoformat() if task.lease_expires_at is not None else None
    )
    new_meta["lease_ttl_seconds"] = task.lease_ttl_seconds
    new_meta["claimed_from_status"] = task.claimed_from_status
    new_meta["owner_set_by_claim"] = task.owner_set_by_claim
    new_meta["lease_token_hash"] = task.lease_token_hash
    new_meta["completion_commit"] = task.completion_commit
    new_meta["metadata"] = task.metadata.copy()


def _synced_tags(tags: list[str], diff_events: list[FieldDiff]) -> list[str]:
    """Return ``tags`` with the priority/status/effort tag prefixes synced to the diffs."""
    synced = tags.copy()
    for diff in diff_events:
        if diff.field in ("priority", "status", "effort"):
            synced = _sync_tags_after_field_change(synced, diff.field, diff.after)
    return synced


def _write_task_sidecar(reflection_id: str, new_meta: dict[str, Any]) -> None:
    """Write the fallback sidecar document, healing a diverged revision.

    The authoritative reflection write already landed and passed its own
    CAS. A sidecar revision conflict here means the mirror holds a
    diverged revision; heal it to the committed document instead of
    reporting failure for a mutation that committed (a claim would
    otherwise hide its own lease token).
    """
    engine = tasks_storage.get_engine()
    try:
        tasks_storage.persist_task_metadata(
            engine, reflection_id, new_meta, already_screened=True
        )
    except tasks_storage.TaskWriteConflictError:
        logger.warning(
            "tasks sidecar revision conflict after authoritative write for "
            "reflection_id=%s; resyncing the mirror",
            reflection_id,
        )
        tasks_storage.persist_task_metadata(
            engine,
            reflection_id,
            new_meta,
            ignore_revision=True,
            already_screened=True,
        )


def _history_entries(
    diff_events: list[FieldDiff],
    actor: str,
    now_iso: str,
) -> list[dict[str, Any]]:
    """Return one history record per changed field.

    Shared by ``_persist_task_update`` and ``_persist_task_link`` so both
    write the same record shape into the task's ``history`` list. Values
    are JSON-ified because the sidecar's JSON column rejects raw
    ``datetime`` objects.
    """
    return [
        {
            "field": diff.field,
            "before": _jsonify_value(diff.before),
            "after": _jsonify_value(diff.after),
            "actor": actor,
            "at": now_iso,
        }
        for diff in diff_events
    ]


def _screen_and_bound_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Screen the task metadata document and bound its history list.

    Screens comment/history text before both the DuckDB reflection write and
    the SQLite sidecar write (both stores hold the same document). Trims the
    oldest history entries first until the list is at most
    ``HISTORY_MAX_ENTRIES`` entries and ``HISTORY_MAX_BYTES`` bytes, and the
    whole document fits under ``MAX_METADATA_BYTES``.
    """
    return _screen_and_bound_with_decision(metadata)[0]


def _screen_and_bound_with_decision(
    metadata: dict[str, Any],
) -> tuple[dict[str, Any], bool, str | None]:
    """Screen + bound ``metadata``; return ``(doc, quarantined, hash)``.

    One screen per mutation: the caller passes the resulting document to
    both store writers with the prescreened flag, and adds the quarantine
    tags itself when the screen quarantined it (parity with what the
    reflection adapter did when it screened).
    """
    from session_buddy.security.memory_guard import (
        MAX_METADATA_BYTES,
        GuardAction,
        MemoryGuardAdapter,
    )

    decision = MemoryGuardAdapter().screen_metadata(metadata)
    quarantined = decision.action == GuardAction.QUARANTINE
    screened = decision.metadata
    if not isinstance(screened, dict):
        return metadata, quarantined, decision.content_hash
    history = screened.get("history")
    if not isinstance(history, list) or not history:
        return screened, quarantined, decision.content_hash
    if len(history) > HISTORY_MAX_ENTRIES:
        history = history[-HISTORY_MAX_ENTRIES:]
    # Compute each entry's serialized size ONCE so trimming is O(n) rather
    # than re-serializing the whole list per dropped entry.
    sizes = [len(json.dumps(entry).encode("utf-8")) + 2 for entry in history]
    total = sum(sizes)
    start = 0
    while start < len(history) and total > HISTORY_MAX_BYTES:
        total -= sizes[start]
        start += 1
    history = history[start:]
    sizes = sizes[start:]
    screened["history"] = history
    doc_bytes = len(json.dumps(screened).encode("utf-8"))
    if doc_bytes > MAX_METADATA_BYTES and history:
        excess = doc_bytes - MAX_METADATA_BYTES
        drop = 0
        removed = 0
        while drop < len(history) and removed < excess:
            removed += sizes[drop]
            drop += 1
        history = history[drop:]
        screened["history"] = history
        # Safety net for non-history content at the cap (rare): trim in
        # chunks of 8 entries instead of one-at-a-time re-serialization.
        while (
            history and len(json.dumps(screened).encode("utf-8")) > MAX_METADATA_BYTES
        ):
            history = history[min(8, len(history)) :]
            screened["history"] = history
    return screened, quarantined, decision.content_hash


def _quarantine_tags(tags: list[str], content_hash: str | None) -> list[str]:
    """Mark a task row quarantined with the same tags the adapter adds."""
    if "quarantine" in tags:
        return tags
    return ["quarantine", f"hash:{content_hash or ''}", *tags]


def _task_snapshot(task: Task) -> dict[str, Any]:
    """Serialize a task for diffing, excluding computed/secret fields.

    ``lease_expired`` is computed from the clock (not a stored field), and
    ``lease_token``/``lease_token_hash`` are claim credentials that must not
    appear in history or event diffs.
    """
    return task.model_dump(exclude={"lease_expired", "lease_token", "lease_token_hash"})


def _event_history_entry(
    event_type: str,
    actor: str,
    timestamp: str,
    notes: str | None = None,
    diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a new-style history entry shape for claim/comment/completion.

    Stored history entries for the new flows use
    ``{"event_type", "actor", "timestamp", "notes", "diff"}``; existing
    ``{"field", "before", "after", "actor", "at"}`` entries keep mapping to
    ``updated`` in ``tasks_history``.
    """
    return {
        "event_type": event_type,
        "actor": actor,
        "timestamp": timestamp,
        "notes": notes,
        "diff": diff,
    }


def _apply_update_request(task: Task, request: UpdateTaskRequest) -> None:
    """Mutate ``task`` in place with every non-None field from ``request``.

    Extracted from ``tasks_update`` to keep its branch count under the
    15-branch pylint limit. Server-set fields (owner, created_at,
    created_by, completed_at, completed_by, workflow_id) are never on
    UpdateTaskRequest, so they cannot be mutated via this path.
    """
    if request.content is not None:
        task.content = request.content
    if request.visibility is not None:
        task.visibility = request.visibility
    if request.status is not None:
        task.status = request.status
    if request.priority is not None:
        task.priority = request.priority
    if request.effort is not None:
        task.effort = request.effort
    if request.due_at is not None:
        task.due_at = request.due_at
    if request.tags is not None:
        task.tags = request.tags
    if request.parent_task_id is not None:
        task.parent_task_id = request.parent_task_id
    if request.result_notes is not None:
        task.result_notes = request.result_notes
    if request.metadata is not None:
        task.metadata = request.metadata


async def _emit_update_events(
    task: Task,
    diff_events: list[FieldDiff],
    actor: str,
) -> None:
    """Publish one ``task.updated`` event per diff field.

    Each event carries a single-entry ``diff`` dict so consumers can
    render field-level changes distinctly. T2's ``TaskUpdatedPayload``
    is the canonical envelope.
    """
    for diff in diff_events:
        await publish_task_event(
            "task.updated",
            TaskUpdatedPayload(
                task_id=task.id,
                actor=actor,
                updated_at=task.updated_at,
                diff={diff.field: (diff.before, diff.after)},
            ),
        )


# ---------------------------------------------------------------------------
# tasks_get — T6
# ---------------------------------------------------------------------------
#
# Spec §Tool Surface + §Authz Model. Server-side visibility filter;
# private tasks are 404 to non-owners (no info leak about existence).
# ``task_id`` is pattern-validated by Pydantic via the ``Annotated[..., Field(pattern=...)]``
# signature; an invalid id raises ``ValidationError`` BEFORE this body runs.


def _sidecar_visible_to(caller: str, sidecar_meta: dict[str, Any] | None) -> bool:
    """Return True iff ``caller`` may read the task described by ``sidecar_meta``.

    Mirrors :func:`enforce_visibility_filter` but works from the raw
    metadata dict, so it can run BEFORE the backing reflection row is
    read. ``tasks_get`` needs that ordering: when the reflection row is
    unreadable there is no :class:`Task` to hand to the real filter, and
    the ``reflection_unreadable`` error code must not become an existence
    oracle for a caller who does not own the task.

    A missing sidecar blob is treated as "not visible" -- an ownerless row
    is not disclosed to anyone.
    """
    if not sidecar_meta:
        return False
    if sidecar_meta.get("visibility", "private") in ("public", "queue"):
        return True
    return caller == sidecar_meta.get("owner")


async def session_buddy_tasks_get(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
) -> Task | dict[str, Any]:
    """Fetch a single task by id. Returns 404 (not 403) on visibility failure."""
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.READ)

    # Explicit pattern validation (the Annotated[...] hint is documentation-only
    # on a plain async function; the spec §Error Handling Matrix pins an
    # ``invalid_id_format`` envelope so the caller can distinguish bad input
    # from a not-found / not-visible task).
    if not re.match(TASK_ID_PATTERN, task_id):
        return {
            "status": "error",
            "error_code": "invalid_id_format",
            "message": f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        }

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    sidecar_meta = tasks_storage.read_task_metadata(engine=engine, reflection_id=target)
    reflection = await _read_reflection(target)
    if reflection is None:
        # The task's metadata resolves but its backing reflection row is
        # not readable. That is a durability fault, not a deletion --
        # answering "not_found" would report a delete that never happened.
        # Proven on 2026-11-07: a DuckDB WAL-poison recovery dropped two
        # tasks from the live connection's view while both stores still
        # held their rows.
        #
        # Only disclose it to a caller who could have read the task, so
        # the new error code cannot be used as an existence oracle (the
        # spec §Authz Model pins 404 over 403 for exactly this reason).
        if not _sidecar_visible_to(caller, sidecar_meta):
            return {
                "status": "error",
                "error_code": "not_found",
                "message": f"No task with id {task_id}",
            }
        return {
            "status": "error",
            "error_code": "reflection_unreadable",
            "message": (
                f"Task {task_id} exists but its backing reflection "
                f"{target} could not be read."
            ),
            "details": {"task_id": task_id, "reflection_id": target},
        }

    task = _build_task(
        reflection, _read_task_metadata(reflection, sidecar_meta, cache_key=target)
    )
    if task is None:
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    if not enforce_visibility_filter(caller, task):
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    return task


# ---------------------------------------------------------------------------
# tasks_update — T6
# ---------------------------------------------------------------------------
#
# Spec §Tool Surface + §Authz Model + §UpdateTaskRequest + §Rate Limits +
# §Error Handling. Pre-flight rejection of caller-supplied identity fields
# (defense in depth; ``UpdateTaskRequest`` already excludes them per T1
# contract but we re-check at the tool body to be paranoid). Rate limit
# 120/min per caller — separate from ``tasks_create``'s 60/min.


async def session_buddy_tasks_update(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    request: UpdateTaskRequest,
    lease_token: str | None = None,
) -> Task | dict[str, Any]:
    """Update mutable fields on a task. Server rejects owner mutation; 120/min per caller."""
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    # Defense in depth: even if a future UpdateTaskRequest change re-exposes
    # owner/created_by/completed_by, we still reject at the tool body so the
    # security-critical invariant holds. ``getattr(..., None)`` because
    # Pydantic ``extra='forbid'`` raises AttributeError on unknown fields
    # rather than returning None.
    if (
        getattr(request, "owner", None) is not None
        or getattr(request, "created_by", None) is not None
        or getattr(request, "completed_by", None) is not None
    ):
        return {
            "status": "error",
            "error_code": "owner_mutation_forbidden",
            "message": "owner/created_by/completed_by are server-derived; caller cannot mutate.",
        }

    # Explicit pattern validation (Pydantic Field(pattern=...) only fires
    # inside model construction; this is a plain async function so the
    # signature annotation is documentation-only).
    if not re.match(TASK_ID_PATTERN, task_id):
        return {
            "status": "error",
            "error_code": "invalid_id_format",
            "message": f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        }

    # Rate limit (120/min per spec §Input Limits; separate from create).
    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return {
            "status": "error",
            "error_code": "rate_limited",
            "message": str(exc),
            "details": {
                "limit": limiter.limit,
                "window_seconds": limiter.window_seconds,
                "caller": caller,
            },
        }

    # Locate + load the task (same lookup path as tasks_get).
    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    async with _task_write_lock(target):
        task, sidecar_meta, base_revision = await _load_task_and_meta(engine, target)
        if task is None or not enforce_visibility_filter(caller, task):
            return _not_found_envelope(task_id)

        # A live lease blocks any other writer (including the owner) from
        # mutating a leased public/queue task.
        conflict = _active_lease_conflict(caller, task, lease_token)
        if conflict is not None:
            return conflict

        # Snapshot before-state for the diff.
        before = _task_snapshot(task)

        # Apply caller-supplied changes (extracted to keep this function under
        # the 15-branch pylint limit).
        _apply_update_request(task, request)
        task.updated_at = datetime.now(UTC)

        after = _task_snapshot(task)
        diff_events = _compute_diff(before, after)

        # Persist + sync tag-prefix + append history under the dual-store CAS.
        try:
            await _persist_task_update(
                reflection_id=target,
                task=task,
                sidecar_meta=sidecar_meta,
                diff_events=diff_events,
                actor=caller,
                expected_revision=base_revision,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            return _error_envelope("write_conflict", str(exc))

        # Emit one task.updated per diff field (T2 payload contract).
        await _emit_update_events(task=task, diff_events=diff_events, actor=caller)

        return task


# ---------------------------------------------------------------------------
# tasks_complete — T7
# ---------------------------------------------------------------------------
#
# v1.1 multi-agent-review hardening. ``tasks_complete`` is a pure state
# mutation: status='done', completed_at=now, completed_by=caller, and
# optionally result_notes. It MUST NOT inspect ``result_notes`` for any
# dispatch trigger; the only dispatch edge is ``tasks_handoff_to_workflow``
# (T17, mahavishnu PR #2). The regression test
# ``test_tasks_complete_does_NOT_dispatch_even_with_handoff_prefix`` pins
# this contract.
#
# Rate limit: shared 120/min limiter with ``tasks_update`` per spec
# §Input Limits. Authz: only the ``owner`` may complete a task (spec line
# 565). Visibility check returns 404 (not 403) — same info-leak parity as
# ``tasks_get`` / ``tasks_update``.


def _apply_complete_fields(
    task: Task,
    completed_by: str,
    now: datetime,
    result_notes: str | None,
    commit: str | None = None,
) -> None:
    """Mutate ``task`` in place to mark it done.

    Server-set fields only: ``status``, ``completed_at``, ``completed_by``,
    ``updated_at``, and (optionally) ``result_notes`` / ``completion_commit``.
    Completing clears any active lease fields and restores the owner per
    claim provenance. ``workflow_id`` is NEVER touched — it is server-set by
    T17's ``tasks_handoff_to_workflow`` only and ``tasks_complete`` MUST NOT
    mutate it.
    """
    task.status = "done"
    task.completed_at = now
    task.completed_by = completed_by
    task.updated_at = now
    if result_notes is not None:
        task.result_notes = result_notes
    if commit is not None:
        task.completion_commit = commit
    # Completing clears the lease; a claim-set owner is restored (None).
    task.claimed_by = None
    task.claimed_at = None
    task.lease_expires_at = None
    task.lease_ttl_seconds = None
    task.claimed_from_status = None
    task.lease_token_hash = None
    task.lease_token = None
    if task.owner_set_by_claim:
        task.owner = None
    task.owner_set_by_claim = False


def _may_complete(caller: str, task: Task, lease_token: str | None) -> bool:
    """Owner or the proven active lease holder may complete.

    An active lease held by another caller blocks the owner too (the lease
    cannot be wiped from under its holder). Holding the lease requires the
    matching token whenever the lease carries a hash — caller identity alone
    is not proof under the loopback deployment.
    """
    holds_lease = _has_active_lease(task) and _caller_holds_lease(
        task, caller, lease_token
    )
    if task.owner == caller:
        return not _has_active_lease(task) or holds_lease
    if task.visibility not in ("public", "queue"):
        return False
    if task.lease_expired:
        return False
    return holds_lease


async def session_buddy_tasks_complete(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    result_notes: Annotated[str | None, Field(max_length=4096)] = None,
    commit: str | None = None,
    lease_token: str | None = None,
) -> Task | dict[str, Any]:
    """Mark a task as done. Server-sets completed_by from caller identity.

    Strictly a state mutation: ``status='done'``, ``completed_at=now``,
    ``completed_by=caller``, optionally ``result_notes`` and a validated
    ``commit`` SHA (req: REQ-TASKLEASE-004). Does NOT inspect
    ``result_notes`` or ``commit`` for any dispatch trigger — the only
    dispatch edge in the system is ``tasks_handoff_to_workflow`` (T17,
    mahavishnu PR #2). Returns the updated :class:`Task`, or an error
    envelope on invalid commit / rate limit / pattern mismatch /
    not_found / not_visible.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    if not re.match(TASK_ID_PATTERN, task_id):
        return _error_envelope(
            "invalid_id_format",
            f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        )

    # Validate the commit before any mutation (req: REQ-TASKLEASE-004).
    if commit is not None and not re.fullmatch(COMMIT_SHA_PATTERN, commit):
        return _error_envelope(
            "invalid_commit",
            f"commit {commit!r} must match {COMMIT_SHA_PATTERN}",
        )

    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return _rate_limit_envelope(caller, limiter, exc)

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return _not_found_envelope(task_id)

    async with _task_write_lock(target):
        task, sidecar_meta, base_revision = await _load_task_and_meta(engine, target)
        if task is None or not enforce_visibility_filter(caller, task):
            return _not_found_envelope(task_id)

        # Authz: owner, or the active lease holder on a public/queue task.
        # The 404 envelope hides existence from everyone else; an owner
        # blocked by someone else's live lease gets already_claimed.
        if not _may_complete(caller, task, lease_token):
            if task.owner == caller:
                conflict = _active_lease_conflict(caller, task, lease_token)
                if conflict is not None:
                    return conflict
            return _not_found_envelope(task_id)

        before = _task_snapshot(task)

        # Server-set mutation; ``workflow_id`` is intentionally untouched.
        now = datetime.now(UTC)
        _apply_complete_fields(
            task=task,
            completed_by=caller,
            now=now,
            result_notes=result_notes,
            commit=commit,
        )

        after = _task_snapshot(task)
        diff_events = _compute_diff(before, after)
        completed_entry = _event_history_entry(
            "completed",
            caller,
            now.isoformat(),
            notes=result_notes,
            diff=_diff_map(diff_events),
        )
        if commit is not None:
            completed_entry["commit"] = commit

        try:
            await _persist_task_update(
                reflection_id=target,
                task=task,
                sidecar_meta=sidecar_meta,
                diff_events=diff_events,
                actor=caller,
                extra_history_entries=[completed_entry],
                expected_revision=base_revision,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            return _error_envelope("write_conflict", str(exc))

        await publish_task_event(
            "task.completed",
            TaskCompletedPayload(
                task_id=task.id,
                actor=caller,
                # ``_apply_complete_fields`` set ``task.completed_at = now``
                # before this event is emitted, so the field is non-None at
                # runtime. ``cast`` documents the invariant for ty.
                completed_at=cast("datetime", task.completed_at),
                has_workflow_id=task.workflow_id is not None,
            ),
        )

        return task


async def session_buddy_tasks_comment(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    body: str,
    lease_token: str | None = None,
) -> Task | dict[str, Any]:
    """Append a bounded comment to a task's history (req: REQ-TASKLEASE-003).

    ``body`` is 1..2000 chars after stripping. Visibility is inherited from
    the task (no visibility parameter). Caller must be the owner or the
    active claimant (or present the active claim's lease token); others get
    the existing ``not_found`` convention. Comment bodies are screened and
    never published on the task event bus.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    if not re.match(TASK_ID_PATTERN, task_id):
        return _error_envelope(
            "invalid_id_format",
            f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        )
    stripped = body.strip() if isinstance(body, str) else ""
    if not 1 <= len(stripped) <= 2000:
        return _error_envelope(
            "invalid_body",
            "comment body must be 1..2000 characters after stripping",
        )

    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return _rate_limit_envelope(caller, limiter, exc)

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return _not_found_envelope(task_id)

    async with _task_write_lock(target):
        task, sidecar_meta, base_revision = await _load_task_and_meta(engine, target)
        if task is None or not enforce_visibility_filter(caller, task):
            return _not_found_envelope(task_id)
        active_claimant = not task.lease_expired and _caller_holds_lease(
            task, caller, lease_token
        )
        if task.owner != caller and not active_claimant:
            return _not_found_envelope(task_id)

        now = datetime.now(UTC)
        screened_body = _screen_text(stripped)
        task.updated_at = now
        entry = _event_history_entry(
            "commented",
            caller,
            now.isoformat(),
            notes=screened_body,
        )
        try:
            await _persist_task_update(
                reflection_id=target,
                task=task,
                sidecar_meta=sidecar_meta,
                diff_events=[],
                actor=caller,
                extra_history_entries=[entry],
                expected_revision=base_revision,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            return _error_envelope("write_conflict", str(exc))

        return task


# ---------------------------------------------------------------------------
# tasks_link_workflow — the back-link channel
# ---------------------------------------------------------------------------
#
# ``Task.workflow_id`` is written by exactly one tool: this one. The
# caller-supplied ``metadata`` bag on ``tasks_update`` can never reach the
# field — a metadata dict is caller content whatever key it carries, and
# the field itself lives in a top-level sidecar key, not inside the bag.
#
# Contract: docs/specs/2026-10-30-task-workflow-backlink-design.md
# (mahavishnu repo) — C1 (single writer), C2 (owner-scoped), C3
# (link-once), C4 (provenance), C5 (workflow-id pattern).
#
# Authz: the gate is the task's OWNER, not the visibility filter. A
# link is a privileged mutation of the task's binding, and the
# visibility filter lets ANY caller write a PUBLIC task — which would
# let a stranger bind someone else's public task to a workflow it never
# dispatched. So the link takes the same owner check ``tasks_complete``
# uses, with one addition: an explicitly configured service principal
# (``task_system.link_service_principals``) may also link. That is how
# mahavishnu's orphan sweeper recovers a task it does not own, without
# opening the channel to every caller.


def _may_link(caller: str, task: Task) -> bool:
    """Return whether ``caller`` may bind a workflow to ``task``.

    The task's owner always may. A service principal listed in
    ``task_system.link_service_principals`` may as well — that is how
    mahavishnu's orphan sweeper recovers a task on behalf of the
    dispatch edge.

    Fail-closed: if the settings cannot be read, only the owner may
    link.
    """
    if task.owner == caller:
        return True
    try:
        from session_buddy.settings import get_settings

        allowed = get_settings().task_system.link_service_principals
    except Exception:  # noqa: BLE001 - settings unavailable: fail closed
        return False
    return caller in allowed


async def session_buddy_tasks_link_workflow(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    workflow_id: Annotated[str, Field(pattern=WORKFLOW_ID_PATTERN)],
) -> Task | dict[str, Any]:
    """Bind a task to the workflow it was dispatched to. Link-once.

    The only writer of ``Task.workflow_id``. The caller-supplied
    ``metadata`` bag on ``tasks_update`` cannot reach the field — server-set
    fields are never sourced from a caller-supplied container.

    Link-once semantics (contract C3): a task binds to exactly one
    workflow. Re-linking to the SAME id is an idempotent no-op that returns
    the task unchanged (the orphan sweeper retries a link after a step-3
    failure, and a retry must not be an error); re-linking to a DIFFERENT
    id is refused with ``workflow_already_linked``.

    Returns the updated :class:`Task``, or an error envelope on rate
    limit / pattern mismatch / not_found / not_visible / already linked.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    if not re.match(TASK_ID_PATTERN, task_id):
        return {
            "status": "error",
            "error_code": "invalid_id_format",
            "message": f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        }

    # ``fullmatch`` rather than ``match``: the pattern is anchored with
    # ``$``, which Python also accepts immediately before a trailing
    # newline. ``"wf_abc\\n"`` would pass ``re.match`` and then be spliced
    # into an MCP key path on the mahavishnu side. ``fullmatch`` rejects it.
    #
    # The dot-segments are rejected separately: they match the character
    # class but are path-traversal segments where the id is consumed.
    if not re.fullmatch(WORKFLOW_ID_PATTERN, workflow_id) or (
        workflow_id in WORKFLOW_ID_FORBIDDEN_SEGMENTS
    ):
        return {
            "status": "error",
            "error_code": "invalid_workflow_id",
            "message": (
                f"workflow_id {workflow_id!r} does not match WORKFLOW_ID_PATTERN "
                f"({WORKFLOW_ID_PATTERN}) or is a forbidden path segment"
            ),
        }

    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return {
            "status": "error",
            "error_code": "rate_limited",
            "message": str(exc),
            "details": {
                "limit": limiter.limit,
                "window_seconds": limiter.window_seconds,
                "caller": caller,
            },
        }

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    async with _task_write_lock(target):
        reflection = await _read_reflection(target)
        # ``read_task_metadata`` returns ``None`` when the sidecar row carries no
        # blob. Normalize it here so the reads below are on a dict: the target row
        # was located *through* the sidecar, so the row exists, but the blob on it
        # may not.
        sidecar_meta = (
            tasks_storage.read_task_metadata(engine=engine, reflection_id=target)
            or dict[str, Any]()
        )
        merged_meta = _read_task_metadata(reflection, sidecar_meta, cache_key=target)
        task = _build_task(reflection, merged_meta)
        if task is None:
            return _not_found_envelope(task_id)

        # Owner-scoped. A non-owner gets the same 404-shaped envelope as a
        # task that does not exist, so neither the task nor its existing
        # binding is disclosed.
        #
        # This gate REPLACES the visibility filter rather than adding to it:
        # the filter lets anyone read (and write) a PUBLIC task, which would
        # let a stranger bind it to a workflow it never dispatched. An
        # allow-listed service principal is deliberately able to see and link
        # a task it does not own — that is the orphan sweeper's recovery
        # path.
        if not _may_link(caller, task):
            return _not_found_envelope(task_id)

        # Idempotent re-link to the SAME workflow: no write, no event. The
        # caller is authorized at this point, so returning the task (and
        # therefore its existing link) discloses nothing new.
        if task.workflow_id == workflow_id:
            return task

        before = _task_snapshot(task)

        now = datetime.now(UTC)
        task.workflow_id = workflow_id
        task.workflow_linked_at = now
        task.workflow_linked_by = caller
        task.updated_at = now

        after = _task_snapshot(task)
        diff_events = _compute_diff(before, after)

        base_revision_raw = merged_meta.get("revision")
        base_revision = (
            base_revision_raw
            if isinstance(base_revision_raw, int)
            and not isinstance(base_revision_raw, bool)
            else 0
        )
        new_revision = base_revision + 1

        # The history the link appends to. Merge-patch replaces the array,
        # so the patch must carry the FULL list.
        #
        # The list comes from the MERGED document: the history is append-only
        # and the reflection document is the authoritative copy, so an entry
        # that never reached the sidecar must not be dropped by the write
        # that carries it forward.
        history = list(merged_meta.get("history") or [])
        history.extend(_history_entries(diff_events, caller, now.isoformat()))
        bounded, quarantined, screen_hash = _screen_and_bound_with_decision(
            {"history": history}
        )
        history = cast("list[dict[str, Any]]", bounded.get("history") or [])
        if quarantined:
            task.tags = _quarantine_tags(task.tags, screen_hash)

        outcome = link_task_workflow(
            engine,
            target,
            workflow_id,
            linked_at=now.isoformat(),
            linked_by=caller,
            updated_at=task.updated_at.isoformat(),
            history=history,
            revision=new_revision,
            expected_revision=base_revision,
        )
        if outcome == LINK_OUTCOME_NOT_FOUND:
            return _not_found_envelope(task_id)
        if outcome == LINK_OUTCOME_CONFLICT:
            return _error_envelope(
                "write_conflict",
                f"Task {task_id} changed while the link was in flight; retry",
            )
        if outcome == LINK_OUTCOME_ALREADY_LINKED:
            # A different workflow was linked between our read and our write.
            # The atomic update refused the write, so the first binding
            # stands. The existing id is NOT echoed: the caller is
            # authorized, but the binding is not needed to act on the error.
            return {
                "status": "error",
                "error_code": "workflow_already_linked",
                "message": (
                    f"Task {task_id} is already linked to a different workflow; "
                    f"a task binds to exactly one workflow."
                ),
                "details": {"task_id": task_id},
            }

        # Dual-write: the link must reach the reflection store too.
        #
        # The read path prefers the reflection row's ``metadata`` document
        # over the sidecar blob, so a link that lives only in the sidecar is
        # invisible to every reader — and the next ``tasks_update`` merges
        # that stale document back over the sidecar, destroying the binding
        # permanently. The sidecar write above stays the authority for the
        # link-once invariant (it is the atomic conditional UPDATE); this
        # write mirrors the result into the reflection store.
        #
        # The mirrored document is built from the MERGED document, not from
        # the reflection row's own. The reflection row's document may be
        # PARTIAL — a row written before the metadata column existed, or by
        # a writer that only set the link keys. Mirroring that subset would
        # persist a document without ``owner`` / ``visibility`` / ``task_id``
        # into the authoritative store, and the backfill skips any row whose
        # document is non-empty — so the row would never be completed, and
        # the task would lose its identity when the sidecar is retired.
        reflection_meta = merged_meta.copy()
        reflection_meta.update(
            {
                "workflow_id": workflow_id,
                "workflow_linked_at": now.isoformat(),
                "workflow_linked_by": caller,
                "updated_at": task.updated_at.isoformat(),
                "revision": new_revision,
                "history": history,
            }
        )
        try:
            await _update_reflection(
                reflection_id=target,
                content=task.content,
                tags=task.tags,
                metadata=reflection_meta,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            return _error_envelope("write_conflict", str(exc))
        except Exception:
            # The sidecar write above is the authority for link-once and it
            # already succeeded, so the link is NOT lost. The reflection
            # document is now stale, which the reconciler reports as drift
            # and the next task update repairs. Failing the tool here would
            # tell the caller the link did not happen when it did.
            logger.exception(
                "tasks_link_workflow: mirrored workflow_id %r into the "
                "reflection store for reflection_id=%r failed; the sidecar "
                "link stands",
                workflow_id,
                target,
            )

        _invalidate_tasks_cache()
        await _emit_update_events(task=task, diff_events=diff_events, actor=caller)

        return task


# ---------------------------------------------------------------------------
# Claim leases: tasks_claim / tasks_renew / tasks_release / tasks_next
# req: REQ-TASKLEASE-001, REQ-TASKLEASE-002
# ---------------------------------------------------------------------------


def _claim_precondition_error(
    task: Task,
    caller: str,
    lease_token: str | None = None,
) -> dict[str, Any] | None:
    """Return the error envelope blocking ``caller``'s claim, or None."""
    if _has_active_lease(task) and not _caller_holds_lease(task, caller, lease_token):
        # Details only describe a task the caller can already see; the holder
        # identity is redacted for public/team tasks.
        holder = (
            "redacted" if task.visibility in ("public", "team") else task.claimed_by
        )
        expiry = (
            task.lease_expires_at.isoformat()
            if task.lease_expires_at is not None
            else None
        )
        return _error_envelope(
            "already_claimed",
            f"Task {task.id} is already claimed",
            {"claimed_by": holder, "lease_expires_at": expiry},
        )
    if task.status not in ("open", "blocked") and not _is_expired_in_progress(task):
        return _error_envelope(
            "invalid_state",
            f"Task {task.id} is {task.status} and cannot be claimed",
        )
    # A claim-set owner is provenance from a previous claim, not a real
    # owner; ``_apply_claim_fields`` clears it before assigning the new
    # claim, so it must not block a reclaim after the lease expired.
    owner = None if task.owner_set_by_claim else task.owner
    if owner not in (None, caller) and task.visibility not in ("public", "queue"):
        return _error_envelope(
            "not_owner",
            f"Task {task.id} is owned by someone else",
        )
    return None


def _apply_claim_fields(
    task: Task,
    caller: str,
    ttl_seconds: int,
    now: datetime,
    token_hash: str,
) -> str | None:
    """Mutate ``task`` to carry a fresh claim lease; return displaced holder."""
    prior_holder = task.claimed_by if task.lease_expired else None
    # Restore/clear a claim-set owner before assigning the new claim.
    if task.owner_set_by_claim:
        task.owner = None
        task.owner_set_by_claim = False
    # Reclaiming an expired in_progress lease keeps the underlying status the
    # previous claim recorded (open or blocked) so release still restores it.
    if task.status in ("open", "blocked"):
        prior_status = task.status
    elif task.claimed_from_status in ("open", "blocked"):
        prior_status = task.claimed_from_status
    else:
        prior_status = "open"
    task.claimed_by = caller
    task.claimed_at = now
    task.lease_expires_at = now + timedelta(seconds=ttl_seconds)
    task.lease_ttl_seconds = ttl_seconds
    task.claimed_from_status = prior_status
    task.lease_token_hash = token_hash
    if task.owner is None:
        task.owner = caller
        task.owner_set_by_claim = True
    if task.status == "open":
        task.status = "in_progress"
    task.updated_at = now
    return prior_holder


def _release_claim_fields(task: Task, now: datetime) -> None:
    """Clear claim fields, restoring status and claim-set owner provenance."""
    restored = task.claimed_from_status
    if task.status == "in_progress" and restored in ("open", "blocked"):
        task.status = restored
    if task.owner_set_by_claim:
        task.owner = None
    task.claimed_by = None
    task.claimed_at = None
    task.lease_expires_at = None
    task.lease_ttl_seconds = None
    task.lease_token_hash = None
    task.lease_token = None
    task.claimed_from_status = None
    task.owner_set_by_claim = False
    task.updated_at = now


async def session_buddy_tasks_claim(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    ttl_seconds: Annotated[
        int,
        Field(ge=MIN_LEASE_TTL_SECONDS, le=MAX_LEASE_TTL_SECONDS),
    ] = DEFAULT_LEASE_TTL_SECONDS,
) -> Task | dict[str, Any]:
    """Claim a task with a bounded TTL lease (req: REQ-TASKLEASE-001).

    Runs under the per-task write lock, re-reads and re-checks claimability
    inside the lock, and persists through the dual-store CAS. Returns the
    task (carrying the one-time ``lease_token``) or a structured error
    envelope (``already_claimed``, ``not_owner``, ``invalid_state``,
    ``not_found``, ``write_conflict``).
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    if not re.match(TASK_ID_PATTERN, task_id):
        return _error_envelope(
            "invalid_id_format",
            f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        )
    if not MIN_LEASE_TTL_SECONDS <= ttl_seconds <= MAX_LEASE_TTL_SECONDS:
        return _error_envelope(
            "invalid_ttl",
            f"ttl_seconds must be between {MIN_LEASE_TTL_SECONDS} and "
            f"{MAX_LEASE_TTL_SECONDS}",
        )

    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return _rate_limit_envelope(caller, limiter, exc)

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        tasks_metrics.record_claim_outcome("not_found")
        return _not_found_envelope(task_id)

    async with _task_write_lock(target):
        task, sidecar_meta, base_revision = await _load_task_and_meta(engine, target)
        if task is None or not enforce_visibility_filter(caller, task):
            tasks_metrics.record_claim_outcome("not_found")
            return _not_found_envelope(task_id)
        if _has_active_lease(task) and _caller_holds_lease(task, caller, None):
            # Idempotent reclaim only for a proven holder. A token-hashed
            # lease cannot be proven from this call (claim takes no token),
            # so a second agent sharing the loopback identity falls through
            # to ``already_claimed`` below.
            tasks_metrics.record_claim_outcome("claimed")
            return task
        error = _claim_precondition_error(task, caller)
        if error is not None:
            tasks_metrics.record_claim_outcome(str(error["error_code"]))
            return error

        now = datetime.now(UTC)
        before = _task_snapshot(task)
        token = secrets.token_urlsafe(32)
        prior_holder = _apply_claim_fields(
            task,
            caller,
            ttl_seconds,
            now,
            _hash_lease_token(token),
        )
        task.lease_token = token
        after = _task_snapshot(task)
        diff_events = _compute_diff(before, after)
        notes = f"reclaimed expired lease from {prior_holder}" if prior_holder else None
        entry = _event_history_entry(
            "claimed",
            caller,
            now.isoformat(),
            notes=notes,
            diff=_diff_map(diff_events),
        )
        try:
            await _persist_task_update(
                reflection_id=target,
                task=task,
                sidecar_meta=sidecar_meta,
                diff_events=diff_events,
                actor=caller,
                extra_history_entries=[entry],
                expected_revision=base_revision,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            # Another writer won the race. Re-read and re-check claimability
            # so a concurrent claimant gets already_claimed, not write_conflict.
            fresh_task, _, _ = await _load_task_and_meta(engine, target)
            if fresh_task is not None and enforce_visibility_filter(caller, fresh_task):
                if _has_active_lease(fresh_task) and _lease_token_matches(
                    fresh_task, token
                ):
                    # Our own claim landed despite the conflict report
                    # (e.g. the authoritative write committed and the
                    # sidecar mirror lagged). Hand back the token instead
                    # of locking the caller out as already_claimed.
                    fresh_task.lease_token = token
                    tasks_metrics.record_claim_outcome("claimed")
                    return fresh_task
                if _has_active_lease(fresh_task) and _caller_holds_lease(
                    fresh_task, caller, None
                ):
                    tasks_metrics.record_claim_outcome("claimed")
                    return fresh_task
                recheck = _claim_precondition_error(fresh_task, caller)
                if recheck is not None:
                    tasks_metrics.record_claim_outcome(str(recheck["error_code"]))
                    return recheck
            tasks_metrics.record_claim_outcome("write_conflict")
            return _error_envelope("write_conflict", str(exc))

        await _emit_update_events(task=task, diff_events=diff_events, actor=caller)
        tasks_metrics.record_claim_outcome("claimed")
        return task


async def session_buddy_tasks_renew(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    ttl_seconds: Annotated[
        int,
        Field(ge=MIN_LEASE_TTL_SECONDS, le=MAX_LEASE_TTL_SECONDS),
    ] = DEFAULT_LEASE_TTL_SECONDS,
    lease_token: str | None = None,
) -> Task | dict[str, Any]:
    """Renew the caller's active claim lease (req: REQ-TASKLEASE-001)."""
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    if not re.match(TASK_ID_PATTERN, task_id):
        return _error_envelope(
            "invalid_id_format",
            f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        )
    if not MIN_LEASE_TTL_SECONDS <= ttl_seconds <= MAX_LEASE_TTL_SECONDS:
        return _error_envelope(
            "invalid_ttl",
            f"ttl_seconds must be between {MIN_LEASE_TTL_SECONDS} and "
            f"{MAX_LEASE_TTL_SECONDS}",
        )

    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return _rate_limit_envelope(caller, limiter, exc)

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        tasks_metrics.record_lease_renew_outcome("not_found")
        return _not_found_envelope(task_id)

    async with _task_write_lock(target):
        task, sidecar_meta, base_revision = await _load_task_and_meta(engine, target)
        if task is None or not enforce_visibility_filter(caller, task):
            tasks_metrics.record_lease_renew_outcome("not_found")
            return _not_found_envelope(task_id)
        if task.claimed_by is None:
            tasks_metrics.record_lease_renew_outcome("invalid_state")
            return _error_envelope(
                "invalid_state",
                f"Task {task_id} has no active lease to renew",
            )
        if task.lease_expired:
            tasks_metrics.record_lease_renew_outcome("lease_expired")
            return _error_envelope(
                "lease_expired",
                f"Task {task_id} has an expired lease; claim it again",
            )
        if not _caller_holds_lease(task, caller, lease_token):
            tasks_metrics.record_lease_renew_outcome("not_owner")
            return _error_envelope(
                "not_owner",
                f"Caller does not hold the lease on task {task_id}",
            )

        now = datetime.now(UTC)
        before = _task_snapshot(task)
        task.lease_expires_at = now + timedelta(seconds=ttl_seconds)
        task.lease_ttl_seconds = ttl_seconds
        task.updated_at = now
        after = _task_snapshot(task)
        diff_events = _compute_diff(before, after)
        entry = _event_history_entry(
            "lease_renewed",
            caller,
            now.isoformat(),
            diff=_diff_map(diff_events),
        )
        try:
            await _persist_task_update(
                reflection_id=target,
                task=task,
                sidecar_meta=sidecar_meta,
                diff_events=diff_events,
                actor=caller,
                extra_history_entries=[entry],
                expected_revision=base_revision,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            tasks_metrics.record_lease_renew_outcome("write_conflict")
            return _error_envelope("write_conflict", str(exc))

        await _emit_update_events(task=task, diff_events=diff_events, actor=caller)
        tasks_metrics.record_lease_renew_outcome("renewed")
        return task


async def session_buddy_tasks_release(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    lease_token: str | None = None,
) -> Task | dict[str, Any]:
    """Release a task claim lease (req: REQ-TASKLEASE-001)."""
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.WRITE)

    if not re.match(TASK_ID_PATTERN, task_id):
        return _error_envelope(
            "invalid_id_format",
            f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        )

    limiter = _get_update_limiter()
    try:
        limiter.check(caller)
    except RateLimitError as exc:
        return _rate_limit_envelope(caller, limiter, exc)

    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return _not_found_envelope(task_id)

    async with _task_write_lock(target):
        task, sidecar_meta, base_revision = await _load_task_and_meta(engine, target)
        if task is None or not enforce_visibility_filter(caller, task):
            return _not_found_envelope(task_id)
        if task.claimed_by is None:
            return _error_envelope(
                "invalid_state",
                f"Task {task_id} has no active lease to release",
            )
        # The owner may clear an EXPIRED lease (cleanup), but not a live one
        # held by someone else — a live lease needs the holder's proof.
        authorized = _caller_holds_lease(task, caller, lease_token) or (
            caller == task.owner and task.lease_expired
        )
        if not authorized:
            return _error_envelope(
                "not_owner",
                f"Caller cannot release the lease on task {task_id}",
            )

        now = datetime.now(UTC)
        before = _task_snapshot(task)
        _release_claim_fields(task, now)
        after = _task_snapshot(task)
        diff_events = _compute_diff(before, after)
        entry = _event_history_entry(
            "lease_released",
            caller,
            now.isoformat(),
            diff=_diff_map(diff_events),
        )
        try:
            await _persist_task_update(
                reflection_id=target,
                task=task,
                sidecar_meta=sidecar_meta,
                diff_events=diff_events,
                actor=caller,
                extra_history_entries=[entry],
                expected_revision=base_revision,
            )
        except tasks_storage.TaskWriteConflictError as exc:
            return _error_envelope("write_conflict", str(exc))

        await _emit_update_events(task=task, diff_events=diff_events, actor=caller)
        return task


async def _list_store_task_rows(limit: int = 1000) -> list[dict[str, Any]]:
    """Task-tagged rows from the canonical reflection store (DuckDB).

    This is how DuckDB-only tasks (whose sidecar metadata was lost across a
    restart) surface. An unavailable store returns ``[]``.
    """
    from session_buddy.reflection_tools import get_reflection_database

    try:
        db = await get_reflection_database()
        rows = await db.list_reflections_by_tag("task", limit=limit)
    except Exception:
        logger.debug(
            "tasks_next: reflection store task scan unavailable", exc_info=True
        )
        return []
    return [row for row in rows if isinstance(row, dict)]


async def _read_reflections_batched(
    ids: list[str],
) -> dict[str, dict[str, Any]]:
    """Read reflection rows by id as ONE batch query.

    The DuckDB adapter fetches all ids in one query. When that query succeeds,
    an id it did not return does not exist — re-reading it row by row would
    be the N+1 the batch exists to avoid. Only when the batch read itself is
    unavailable do we fall back to the single-row reader (so tests patching
    ``_read_reflection`` keep working), and that fallback is bounded and
    swallows a store outage: it returns the rows it already has instead of
    failing the whole scan.
    """
    if not ids:
        return {}
    from session_buddy.reflection_tools import get_reflection_database

    rows: list[dict[str, Any]] | None = None
    try:
        db = await get_reflection_database()
        rows = await db.get_reflections_by_ids(ids)
    except Exception:
        logger.debug("tasks_next: batch reflection read unavailable", exc_info=True)
    out: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            out[row["id"]] = row
    if rows is not None:
        return out
    for rid in ids:
        if rid in out:
            continue
        try:
            reflection = await _read_reflection(rid)
        except Exception:
            logger.debug(
                "tasks_next: per-id reflection read unavailable; keeping %d row(s)",
                len(out),
                exc_info=True,
            )
            return out
        if reflection is not None:
            out[rid] = reflection
    return out


async def _scan_tasks_for_next() -> list[Task]:
    """Return every task row (sidecar + DuckDB-only), built and screened.

    Scans ``kind=task`` WITHOUT the forced-owner filter used by
    ``tasks_list`` so public/queue/unowned tasks created by other callers are
    visible, and includes DuckDB-only rows whose sidecar was lost across a
    restart. Results are cached per engine + mutation generation for at most
    ``_NEXT_SCAN_CACHE_TTL_SECONDS`` so repeated polls without writes do not
    repeat the scan while a lease expiring (or another process's claim) still
    becomes visible within one minimum lease TTL.

    Sidecar metadata is fetched in one filtered query and the reflection
    rows are listed/batched from the store (no per-id reads on a cold scan).
    Only terminal (``done``/``cancelled``) rows are skipped. Leased rows are
    NOT prefiltered: an active lease can expire while the scan sits in the
    cache, and ``tasks_next`` needs those rows so the expired-in-progress
    gauge and lazy reclaim still see them.
    """
    engine = tasks_storage.get_engine()
    cached_tasks = _next_scan_cache.get("tasks")
    cached_at = _next_scan_cache.get("cached_at")
    now_mono = time.monotonic()
    if (
        _next_scan_cache.get("engine") is engine
        and _next_scan_cache.get("generation") == _tasks_cache_generation
        and isinstance(cached_tasks, list)
        and isinstance(cached_at, float)
        and now_mono - cached_at < _NEXT_SCAN_CACHE_TTL_SECONDS
    ):
        return list(cached_tasks)

    sidecar_rows = tasks_storage.read_all_task_metadata(
        engine,
        {"kind": "task"},
    )
    ids = list(sidecar_rows)
    seen = set(ids)
    reflections: dict[str, dict[str, Any]] = {}
    for row in await _list_store_task_rows():
        rid = row.get("id")
        row_tags = cast("list[str]", row.get("tags") or [])
        if isinstance(rid, str) and rid and "task" in row_tags:
            reflections[rid] = row
            if rid not in seen:
                ids.append(rid)
                seen.add(rid)
    # Any sidecar task row the store listing did not include (store
    # unavailable, list truncated, or row missing from DuckDB) is read in
    # one batch with a per-id fallback.
    missing_ids = [
        rid
        for rid in ids
        if rid not in reflections
        and (sidecar_rows.get(rid) or {}).get("status") not in ("done", "cancelled")
    ]
    if missing_ids:
        reflections.update(await _read_reflections_batched(missing_ids))

    tasks: list[Task] = []
    for rid in ids:
        sidecar_meta = sidecar_rows.get(rid) or {}
        # Cheap sidecar prefilter: terminal tasks are never claimable and
        # cannot be stuck in_progress. No lease or expiry check here — see
        # the docstring.
        if sidecar_meta.get("status") in ("done", "cancelled"):
            continue
        reflection = reflections.get(rid)
        if reflection is None:
            continue
        task = _build_task(
            reflection, _read_task_metadata(reflection, sidecar_meta, cache_key=rid)
        )
        if task is not None:
            tasks.append(task)
    _next_scan_cache["engine"] = engine
    _next_scan_cache["generation"] = _tasks_cache_generation
    _next_scan_cache["tasks"] = tasks.copy()
    _next_scan_cache["cached_at"] = time.monotonic()
    return tasks


async def session_buddy_tasks_next(
    ctx: Context,
    k: int = 1,
    cursor: str | None = None,
    status: Literal["open", "in_progress", "blocked", "done", "cancelled"]
    | None = None,
    owner: str | None = None,
    tag: str | None = None,
    parent_task_id: Annotated[str | None, Field(pattern=TASK_ID_PATTERN)] = None,
    include_legacy: bool = False,
    limit: int | None = None,
) -> TaskListResult:
    """Return visible, claimable open/blocked tasks in priority order.

    Read-only: publishes no event (req: REQ-TASKLEASE-002). Ordered by
    priority (critical < high < normal < low) then ``created_at``.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.READ)
    _ = include_legacy  # accepted for tasks_list filter parity; legacy rows are not claimable

    if owner is not None and owner != caller:
        return TaskListResult(items=[], next_cursor=None, total=0)

    tasks = await _scan_tasks_for_next()
    expired_in_progress = sum(
        1
        for t in tasks
        if t.status == "in_progress" and t.claimed_by is not None and t.lease_expired
    )
    tasks_metrics.set_expired_in_progress(expired_in_progress)

    claimable: list[Task] = []
    for task in tasks:
        if not _is_claimable(task, caller):
            continue
        if status is not None and task.status != status:
            continue
        if owner is not None and task.owner != owner:
            continue
        if tag is not None and tag not in task.tags:
            continue
        if parent_task_id is not None and task.parent_task_id != parent_task_id:
            continue
        claimable.append(task)

    priority_rank = {"critical": 0, "high": 1, "normal": 2, "low": 3}
    claimable.sort(key=lambda t: (priority_rank.get(t.priority, 2), t.created_at))

    page_size = limit if limit is not None else k
    page_size = max(1, page_size)
    offset = _decode_cursor(cursor)
    page = claimable[offset : offset + page_size]
    next_cursor = (
        _encode_cursor(offset + page_size)
        if offset + page_size < len(claimable)
        else None
    )
    return TaskListResult(
        items=cast("list[Task | LegacyTaskRow]", page),
        next_cursor=next_cursor,
        total=len(claimable),
    )


# ---------------------------------------------------------------------------
# tasks_search — T8
# ---------------------------------------------------------------------------
#
# Spec line 121-126 + brief: ``tasks_search(query, project=None,
# min_score=None, k=10) -> list[Task]``. Semantic search over tasks with
# quick_search parity. Filters the underlying ``search_reflections``
# results to ``kind=task`` rows via the sidecar metadata (with ``"task"``
# tag as a defensive fallback), then applies the visibility filter and
# an optional ``min_score`` post-filter.
#
# Filter ordering per the brief's design notes:
#   1. kind=task gate (cheap, drops non-task reflections early)
#   2. visibility filter (security gate; private rows hidden unconditionally)
#   3. min_score filter (relevance gate; applied last)
#
# ``min_score`` is a post-filter (not a forwarded kwarg) because the
# module-level ``search_reflections`` wrapper at
# ``session_buddy/tools/memory_tools.py`` does not accept ``min_score`` —
# the underlying ``session_buddy.reflection.search`` primitive does, but
# plumbing it through the wrapper is T12 wiring territory. The post-filter
# here is correct under the spec's correctness contract: high-score
# private rows are still hidden; low-score public rows are still hidden.


async def session_buddy_tasks_search(
    ctx: Context,
    query: str,
    project: str | None = None,
    min_score: float | None = None,
    k: int = 10,
) -> list[Task]:
    """Semantic search over tasks with quick_search parity.

    Returns only ``kind=task`` rows (non-task reflections filtered via
    sidecar metadata, with the ``"task"`` tag as a defensive fallback).
    Visibility filter: private tasks excluded for non-owners. Project,
    ``min_score``, and ``k`` forward to or post-filter the underlying
    ``search_reflections`` call.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.READ)

    raw_results = await search_reflections(
        query=query,
        limit=k,
        project=project,
    )

    engine = tasks_storage.get_engine()
    tasks: list[Task] = []
    for hit in raw_results:
        rid = hit.get("id")
        if not isinstance(rid, str) or not rid:
            continue

        # kind=task gate via sidecar metadata; fall back to the "task" tag
        # discriminator when sidecar metadata is missing (defensive — every
        # row produced by ``tasks_create`` has a sidecar entry, but a
        # future writer may bypass that path).
        sidecar_meta = (
            tasks_storage.read_task_metadata(engine=engine, reflection_id=rid) or {}
        )
        kind = sidecar_meta.get("kind") if isinstance(sidecar_meta, dict) else None
        # ``hit`` is a TypedDict; ``get("tags")`` returns ``list[str] | None``
        # and ``or []`` widens to ``list[str] | list[Unknown]`` in ty's view.
        # The Pydantic ``Task.tags`` field requires ``list[str]`` so we
        # narrow here.
        tags_in = cast("list[str]", hit.get("tags") or [])
        if kind != "task" and "task" not in tags_in:
            continue

        # Re-read the reflection for the canonical ``_build_task`` shape.
        # The hit already carries ``content`` / ``tags`` / ``metadata`` but
        # ``_build_task`` expects the ``ReflectionDatabaseAdapter.get_reflection_by_id``
        # dict shape (id/content/tags/project/created_at/updated_at).
        reflection = await _read_reflection(rid)
        if reflection is None:
            # Not a silent skip: the task exists but its reflection row is
            # not readable, which is a durability fault. ``tasks_get``
            # answers ``reflection_unreadable`` for the same condition and
            # ``tasks_list`` counts it — a search that dropped it quietly
            # would make the loss invisible on the one path that has no
            # error envelope to carry it.
            logger.warning(
                "tasks_search: task reflection %r is unreadable and was "
                "omitted from the results",
                rid,
            )
            continue
        task = _build_task(reflection, _read_task_metadata(reflection, sidecar_meta))
        if task is None:
            continue

        # Visibility gate (security; private rows hidden unconditionally).
        if not enforce_visibility_filter(caller, task):
            continue

        # min_score post-filter (relevance; applied last per the brief).
        if min_score is not None:
            score = hit.get("score")
            if not isinstance(score, (int, float)) or float(score) < float(min_score):
                continue

        tasks.append(task)

    return tasks


# ---------------------------------------------------------------------------
# tasks_history — T9
# ---------------------------------------------------------------------------
#
# Spec line 128-133: ``tasks_history(task_id, k=50, cursor=None) ->
# TaskHistoryResult`` with envelope shape ``{items: list[TaskEvent],
# next_cursor: str | None}`` (NO ``total`` — spec is explicit).
#
# History source: sidecar ``metadata["history"]`` list written by T6's
# ``_persist_task_update``. Each entry is a dict ``{field, before,
# after, actor, at}``. ``event_type`` is hardcoded to ``"updated"`` for
# v1 — other types in the ``Literal`` enum are reserved for future
# T17 handoff events / completion events.
#
# Pagination: offset-based cursor (T5's ``base64-urlsafe JSON of
# {"offset": int}`` scheme). Reuses ``_decode_cursor`` / ``_encode_cursor``
# from T5 verbatim so callers can rely on a uniform cursor contract.
#
# Visibility filter: 404 (not 403) on missing / invisible — same
# info-leak parity as ``tasks_get`` / ``tasks_update`` / ``tasks_complete``.
#
# ``actor`` is server-set (the history dict's ``actor`` field, captured
# at update time by ``_persist_task_update``). Defaults to the current
# caller if the dict's actor is missing — defensive fallback so a torn
# sidecar row never crashes the reader.


async def session_buddy_tasks_history(
    ctx: Context,
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)],
    k: int = 50,
    cursor: str | None = None,
) -> TaskHistoryResult | dict[str, Any]:
    """Fetch the change history for a task with cursor-based pagination.

    History is read from the sidecar ``metadata["history"]`` list written
    by ``_persist_task_update``. Each entry is mapped to a :class:`TaskEvent`
    with ``event_type="updated"`` (T6 writes diff entries; other event
    types are reserved for future use by completion / handoff events).
    Empty history returns ``TaskHistoryResult(items=[], next_cursor=None)``
    — NOT an error envelope. Visibility filter is enforced: missing or
    invisible tasks return 404 (not 403) to avoid leaking existence.
    """
    caller = derive_caller_identity(await _ctx_to_auth_context(ctx), Permission.READ)

    # Explicit pattern validation (the Annotated[..., Field(pattern=...)]
    # signature hint is documentation-only on a plain async function;
    # spec §Error Handling Matrix pins an ``invalid_id_format`` envelope
    # so the caller can distinguish bad input from not-found / not-visible).
    if not re.match(TASK_ID_PATTERN, task_id):
        return {
            "status": "error",
            "error_code": "invalid_id_format",
            "message": f"task_id {task_id!r} does not match TASK_ID_PATTERN",
        }

    # Locate + load the task (same lookup path as tasks_get / tasks_update
    # / tasks_complete). Visibility check fires AFTER the lookup so a
    # missing reflection and an invisible row look identical to the caller.
    engine = tasks_storage.get_engine()
    target = await _resolve_reflection_id(engine=engine, task_id=task_id)
    if target is None:
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    reflection = await _read_reflection(target)
    sidecar_meta = tasks_storage.read_task_metadata(engine=engine, reflection_id=target)
    merged_meta = _read_task_metadata(reflection, sidecar_meta)
    task = _build_task(reflection, merged_meta)
    if task is None or not enforce_visibility_filter(caller, task):
        return {
            "status": "error",
            "error_code": "not_found",
            "message": f"No task with id {task_id}",
        }

    # Read the append-only history list from the MERGED document, not the
    # raw sidecar blob. The sidecar is the transition fallback; once it
    # is retired the history lives only in the reflection row's
    # ``metadata`` document, and reading the sidecar alone would return
    # an empty history for every task.
    history_list = merged_meta.get("history") or []

    # Offset-based pagination via T5's cursor helpers (same scheme as
    # ``tasks_list``). Garbage cursors decode to offset=0 — defensive
    # fallback so a malformed cursor never 500s.
    offset = _decode_cursor(cursor)
    end = offset + k
    page = history_list[offset:end]
    next_cursor = _encode_cursor(end) if end < len(history_list) else None

    # Map each dict entry to a TaskEvent. New-flow entries carry their
    # stored ``event_type`` (claimed / lease_renewed / lease_released /
    # commented / completed) and timestamp; legacy diff entries
    # (``{field, before, after, actor, at}``) keep mapping to ``updated``.
    valid_types = {
        "created",
        "updated",
        "completed",
        "cancelled",
        "handoff_started",
        "handoff_completed",
        "handoff_orphan",
        "claimed",
        "lease_renewed",
        "lease_released",
        "commented",
    }
    items: list[TaskEvent] = []
    for entry in page:
        if not isinstance(entry, dict):
            continue
        at_raw = entry.get("timestamp", entry.get("at"))
        try:
            timestamp = _parse_iso_optional(at_raw) or datetime.now(UTC)
        except TypeError, ValueError:
            timestamp = datetime.now(UTC)

        stored_type = entry.get("event_type")
        event_type = stored_type if stored_type in valid_types else "updated"
        diff: dict[str, tuple[Any, Any]] | None = None
        notes: str | None = None
        if isinstance(stored_type, str) and stored_type in valid_types:
            notes_raw = entry.get("notes")
            notes = str(notes_raw) if notes_raw is not None else None
            raw_diff = entry.get("diff")
            if isinstance(raw_diff, dict) and raw_diff:
                diff = {
                    str(key): (value[0], value[1])
                    if isinstance(value, (list, tuple)) and len(value) == 2
                    else (None, value)
                    for key, value in raw_diff.items()
                }
        else:
            field = entry.get("field")
            if isinstance(field, str) and field:
                diff = {field: (entry.get("before"), entry.get("after"))}

        items.append(
            TaskEvent(
                task_id=task_id,
                event_type=cast("Any", event_type),
                actor=str(entry.get("actor") or caller),
                timestamp=timestamp,
                diff=diff,
                notes=notes,
            )
        )

    return TaskHistoryResult(items=items, next_cursor=next_cursor)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
#
# T12 (final PR #1 wiring). T4-T9 deliberately wrote each ``tasks_*``
# function at module level (without ``@mcp.tool()``) so the central
# registration point could apply the decorator against the live
# FastMCP instance. This keeps the implementation in one place and
# makes it trivial to add / rename tools without re-touching FastMCP.
#
# FastMCP supports ``mcp.tool()(func)`` as a function-call form of the
# ``@mcp.tool()`` decorator; we use that form so the existing module-
# level definitions (and their tests) stay untouched. The decorator is
# idempotent within a single ``mcp`` instance per FastMCP docs.


def register_tasks_tools(mcp: Any) -> None:
    """Register task-system MCP tools. T4-T9 wrote the implementations; T12 wires them.

    Wires the eight ``tasks_*`` MCP tools onto the supplied FastMCP
    server using ``mcp.tool()(func)`` — the function-call form of
    FastMCP's ``@mcp.tool()`` decorator (FastMCP 3.x ``provider.tool``
    accepts both calling patterns per the ``ToolDecoratorMixin.tool``
    docstring). The eight tools are:

    * ``tasks_create`` (T4) — create a task; server-derived ``owner``;
      60/min rate limit; emits ``task.created``.
    * ``tasks_list`` (T5) — list tasks with pagination, visibility
      filter, optional ``include_legacy`` gate.
    * ``tasks_get`` (T6) — fetch one task by id; 404 on visibility.
    * ``tasks_update`` (T6) — apply partial update; 404 on visibility;
      reject owner mutation; 120/min rate limit; emits ``task.updated``.
    * ``tasks_complete`` (T7) — mark a task done; rejects missing
      ``result_notes``; emits ``task.completed``.
    * ``tasks_link_workflow`` — bind a task to the workflow it was
      dispatched to; the only writer of ``Task.workflow_id``; link-once;
      120/min rate limit; emits ``task.updated``.
    * ``tasks_search`` (T8) — semantic search with ``quick_search``
      parity (project, min_score, k); kind=task + visibility gated.
    * ``tasks_history`` (T9) — cursor-paginated change history; 404 on
      visibility; ``event_type="updated"`` for v1.

    Idempotent within a single ``mcp`` instance — calling this twice
    on the same server re-registers the same tools (FastMCP dedupes by
    ``func.__name__``). Calling on a fresh server is the normal path.
    """
    mcp.tool()(session_buddy_tasks_create)
    mcp.tool()(session_buddy_tasks_list)
    mcp.tool()(session_buddy_tasks_get)
    mcp.tool()(session_buddy_tasks_update)
    mcp.tool()(session_buddy_tasks_complete)
    mcp.tool()(session_buddy_tasks_link_workflow)
    mcp.tool()(session_buddy_tasks_search)
    mcp.tool()(session_buddy_tasks_history)
    mcp.tool()(session_buddy_tasks_claim)
    mcp.tool()(session_buddy_tasks_renew)
    mcp.tool()(session_buddy_tasks_release)
    mcp.tool()(session_buddy_tasks_next)
    mcp.tool()(session_buddy_tasks_comment)
    logger.info(
        "Registered task-system tools: tasks_create, tasks_list, tasks_get, "
        "tasks_update, tasks_complete, tasks_link_workflow, tasks_search, "
        "tasks_history, tasks_claim, tasks_renew, tasks_release, tasks_next, "
        "tasks_comment"
    )
