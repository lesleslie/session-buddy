# Task claim leases, comments, and commit-linked completion

Implements `REQ-TASKLEASE-001` … `REQ-TASKLEASE-004` from
`mahavishnu/docs/plans/2026-12-27-kata-inspired-task-leases.md` and
`mahavishnu/docs/specs/2026-12-27-task-claim-leases-design.md`.

The only store remains Session-Buddy's task representation: the `Task`
model plus the task metadata/history document in the DuckDB reflection
row (`reflections_v2.metadata`, authoritative) and the SQLite metadata
sidecar (transitioning mirror). No new table, daemon, or federation is
introduced.

## Claim leases

- New optional `Task` fields: `claimed_by`, `claimed_at`,
  `lease_expires_at`, `lease_ttl_seconds` (1..86400), `claimed_from_status`
  (`open` | `blocked`), `owner_set_by_claim`, `lease_token_hash`,
  `completion_commit`. `lease_expired` is a computed field (never
  persisted) evaluated lazily against the injected UTC clock — there is
  **no background expiry sweeper**.
- Claimable = the caller can see the task (`enforce_visibility_filter`:
  `public` and `queue` are visible to everyone; `private`/`team` require
  the owner or active claimant — an expired claimant loses visibility) AND
  status is `open` or `blocked` (or `in_progress` whose lease has expired,
  which is lazily reclaimable) AND no active lease AND owner is `None`,
  the caller, or the task is `public`/`queue`.
- `tasks_create(..., visibility="public"|"queue", unowned=True)` creates
  shared/unowned tasks that a second caller can see and claim. `unowned=True`
  with `visibility="private"` is promoted to `"queue"`: a private task with no
  owner is invisible to every caller.
- Claiming sets `claimed_by` / `claimed_at` / `lease_expires_at` /
  `lease_ttl_seconds`, records `claimed_from_status`, transitions
  `open → in_progress`, sets `owner = caller` only when the owner was
  `None` (with `owner_set_by_claim = True`), and appends a `claimed`
  history entry (displaced expired holder recorded in `notes` and the
  diff). The default TTL is 86400 s to match dispatch worktree TTL.
- Reclaiming an expired lease records the prior holder in history and
  restores/clears the claim-set owner before assigning the new claim.
- `tasks_renew` extends an active lease (`lease_renewed` history entry);
  an expired lease answers `lease_expired`.
- `tasks_release` clears the lease, restores `claimed_from_status` when
  the task is still `in_progress` (never overrides a user-set `blocked`),
  clears an owner set by the claim, and resets provenance (`lease_released`
  history entry).
- **Lease-holder identity:** under the default loopback deployment
  `derive_caller_identity` returns the same `user:<local>` for every
  caller, so caller equality cannot distinguish agents. `tasks_claim`
  therefore returns a one-time secret `lease_token`; only its SHA-256 hash
  is stored (`lease_token_hash`). Whenever that hash is present, holder
  proof is the matching token — `claimed_by == caller` is **not** accepted
  for `already_claimed` checks, idempotent reclaim, update/complete/comment,
  renew, or release. Identity equality is a fallback only for legacy
  lease records with no hash. `tasks_renew`, `tasks_release`,
  `tasks_comment`, and `tasks_complete` accept the token for non-owner
  identity. An authenticated `agent:<id>` principal is still preferred.
- The task's owner may release an **expired** lease (cleanup), but never a
  live lease held by someone else.

## Claimable queue: `tasks_next`

Read-only and event-free (`REQ-TASKLEASE-002`). Scans `kind=task` without
the forced-owner filter (including DuckDB-only tasks whose sidecar was lost
after a restart), filters to claimable tasks, and orders by priority
(`critical` < `high` < `normal` < `low`) then `created_at`. Accepts the
`tasks_list` filter set (`status`, `owner`, `tag`, `parent_task_id`, `k`,
`cursor`; `limit` is an alias for `k`, default 1).

The scan is cached per engine identity plus local-mutation generation for at
most `MIN_LEASE_TTL_SECONDS` (1 s): other processes' claims/renews never bump
this process's generation, and a lease can expire with no write at all.
Leased rows stay in the cached scan (only terminal `done`/`cancelled` rows
are skipped) so lease expiry is evaluated at read time and the
`expired_in_progress` gauge still counts them. Sidecar metadata is fetched
with a `json_extract` filter and reflection rows are listed/batched from the
canonical store. DuckDB-only task ids (sidecar lost) resolve through the
store on every by-id tool, and a claim writes the missing sidecar row back.

## Comments

`tasks_comment(task_id, body, lease_token=None)` (`REQ-TASKLEASE-003`):
`body` is 1..2000 chars stripped; no `visibility` parameter (inherited from
the task). Requires `Permission.WRITE`, the task visibility filter, and
owner or active-claimant (or matching lease token) authorization; others
get `not_found`. Appends a `commented` history entry with `notes=body`
under the per-task lock, returns the updated task, and never publishes
comment bodies on the task event bus. Comment/history text is screened by
MemoryGuard before both store writes. To erase a task (and its comment
history) use the existing `session_buddy_delete_reflection`, which deletes
the reflection row and the sidecar metadata row per ADR 020.

## Commit-linked completion

`tasks_complete(task_id, result_notes=None, commit=None, lease_token=None)`
(`REQ-TASKLEASE-004`): `commit` must match `^[0-9a-fA-F]{7,64}$` and is
stored as `completion_commit` and in the `completed` history entry; invalid
format returns `invalid_commit` before any mutation. Completion clears the
lease fields (recording them in history) and restores a claim-set owner.
It remains strictly **non-dispatching** (T17 invariant): only
`tasks_handoff_to_workflow` dispatches workflows. The owner may complete;
an active lease holder (verified by the lease token whenever one is stored)
may complete a `public`/`queue` task. While a live lease is held by another
caller, `tasks_complete` (owner included) and `tasks_update` refuse with
`already_claimed` rather than wiping the lease.

## Concurrency and storage bounds

- Every metadata mutator (`tasks_update`, `tasks_complete`,
  `tasks_link_workflow`, `tasks_claim`, `tasks_renew`, `tasks_release`,
  `tasks_comment`) runs under a per-task `asyncio.Lock` keyed by
  `reflection_id` and persists through a conditional dual-store CAS keyed
  on a monotonic `revision` in the metadata document (DuckDB
  `update_reflection(..., expected_revision=...)` + sidecar conditional
  UPDATE). The expectation is the revision of the snapshot the mutation
  was computed from; a store whose stored revision is ahead rejects the
  write. A stale writer answers `write_conflict` (claims re-read and
  re-check claimability, so the loser of a concurrent claim gets
  `already_claimed`; concurrent claims produce exactly one winner).
- File-backed sidecar engines enable SQLite WAL and `busy_timeout=5000`.
- History is bounded to the newest 200 entries or 200 KiB, trimming the
  oldest entries first so the metadata document stays under
  `MAX_METADATA_BYTES = 262_144`. Caller-supplied `metadata` keeps its
  1 KiB cap; server-managed claim fields/history are not subject to it.
- New history entries use `{"event_type", "actor", "timestamp", "notes", "diff"}`; legacy `{"field", "before", "after", "actor", "at"}` entries
  still map to `updated` in `tasks_history`.

## Error envelopes

`{"status": "error", "error_code": ..., "message": ..., "details": ...}`.
New codes: `already_claimed` (details carry `claimed_by` — redacted for
`public`/`team` — and `lease_expires_at`), `not_owner`, `invalid_state`,
`invalid_claim` (`invalid_commit`, `invalid_ttl`, `invalid_body`),
`lease_expired`, `write_conflict`. `not_owner` / `already_claimed` are
returned only after the visibility check; invisible tasks stay
`not_found`.

## Metrics and alert thresholds

- `session_buddy_task_claim_total{outcome}` — `tasks_claim` outcomes.
- `session_buddy_task_lease_renew_total{outcome}` — `tasks_renew` outcomes.
- `session_buddy_task_expired_in_progress` — read-time gauge of
  `in_progress` tasks whose lease has expired (set by `tasks_next`).

Suggested alerts:

- `session_buddy_task_expired_in_progress > 0` for 10 minutes — work is
  being abandoned without release.
- `increase(session_buddy_task_claim_total{outcome="already_claimed"}[15m]) > 10`
  — agents are colliding on the same tasks.
- `increase(session_buddy_task_claim_total{outcome="write_conflict"}[15m]) > 0`
  — concurrent cross-process writers are contending.
