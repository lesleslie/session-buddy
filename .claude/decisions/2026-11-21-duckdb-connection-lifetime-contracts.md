---
status: active
role: canonical
date: 2026-11-21
last_reviewed: 2026-11-21
topic: duckdb-connection-lifetime-contracts
---

# DuckDB Connection Lifetime Contracts

One-line summary: a DuckDB connection is owned by the THREAD that opened
it, is tracked in a registry that every thread can see, and is closed by
a teardown that does not depend on which thread is asking.

## Context

Three failures in this repo shared one cause: a connection's lifetime was
tracked somewhere only one thread could see.

**A leaked connection.** `ReflectionDatabase` hands out one connection per
thread (`self.local` is a `threading.local`). The storage helpers run
their SQL on an executor thread, so the connection they opened landed in
*that* thread's slot — invisible from the event-loop thread where
`close()` runs. `close()` could not reach it, and the connection leaked
along with the DuckDB TaskScheduler threads it holds. A test run that
opened hundreds of them climbed into the per-user thread ceiling, and
every test that started a thread then failed with `RuntimeError: can't start new thread`.

**A shared connection.** The read paths resolved the connection on the
calling thread and used it from the executor. A DuckDB connection is not
thread-safe, so concurrent reads shared one connection and DuckDB
refused with `connection is busy with another call`.

**A pool closed under its holder.** The pool cache cap introduced in this
same change evicted the oldest cached pool by calling `close_all()`,
which marks the pool closed. A caller that had taken the pool but not
yet checked a connection out then hit
`RuntimeError("Connection pool is closed")`. (Main has no eviction at
all — the cap, and the bug that came with it, are both new here.)

The three fixes are one contract, stated here so the next change does
not undo one of them.

## Decision

**1. Ownership is per-thread; the registry is process-wide.**
`ReflectionDatabase._open_conn()` is the only way to open a connection.
It registers the connection in `_live_conns`, a dict keyed by `id()`
that every thread can read. `close()` and `aclose()` drain that
registry — they do NOT reach through `self.local`. A connection opened
on an executor thread is closed like any other.

**2. A connection is opened and used on the same thread — EXCEPT for
the shared in-memory connection.**
`_get_conn()` is called inside the worker closure, never before it, so
a file-backed database hands every thread its own connection and no
connection is shared. `session_buddy/reflection/storage.py` follows the
same rule in all seven of its paths.

The exception is the `:memory:` (temp) database: it has ONE shared
connection, `self._shared_conn`, handed to every thread under
`self.lock`. That is inherent to an in-memory database — each
connection to `:memory:` would be a different, private database — so
the "busy" contention is possible there and is NOT fixed by this
contract. Temp databases are the test path; the fix for them would be
to serialize access per database, which is a separate change.

**3. A closed connection is never handed back, and the check is
atomic with the close.**
`close()` bumps `_conn_generation`. A thread-local connection whose
recorded generation is stale was closed by an earlier `close()`, so
`_get_conn()` opens a fresh one instead of returning a dead handle.

Registering a connection, binding it to a thread, and draining the
registry all happen under `_live_conns_lock` (an RLock, because the
temp path holds it while opening). That is what makes the pair
atomic: a close cannot land between a connection being registered and
being bound, which would otherwise cache a closed connection under the
already-bumped generation. The DuckDB open itself happens outside the
lock — it is file I/O — so a close that lands during the open leaves
the new connection registered and bound under the bumped generation,
which is correct.

**4. Eviction releases a pool; it does not close it.**
`DatabaseConnectionPool.release_if_idle()` closes the pool's IDLE
connections under the same lock `get_connection()` takes — so a
connection cannot be checked out between the check and the close — and
leaves the pool usable. A caller holding an evicted pool keeps working.
A `WeakSet` of every pool ever created lets exit-time cleanup still
reach an evicted-but-still-held pool.

**5. The thread cap is a session setting, not a connect option.**
DuckDB refuses to open the same file twice in one process with a
different configuration, and `threads` IS such an option (measured: 4 vs
8 raises the same `ConnectionException` as 4 vs no config). It is set
with a literal `PRAGMA threads=4` after `connect()`, never in the
connect config.

**6. There is ONE process-wide executor, and `close_all_pools()` owns
its teardown.** `_shared_executor` is a single four-worker
`ThreadPoolExecutor` shared by every pool and every database path.
Before this change each `DatabaseConnectionPool` owned its own, so a
process that touched many database paths had a pool — and an executor —
for each of them, and the thread count grew with the number of paths.

Two consequences are contracts, not accidents:

- **Sharing means head-of-line blocking across paths.** Four workers
  serve every pool at once, so a slow query on one path can occupy a
  worker that another path needs. The cap is the point: a bounded,
  predictable thread count, traded against cross-path contention.
- **`close_all_pools()` shuts the executor down, which is beyond what
  its name suggests.** It drains the pool cache, closes every live
  pool, then shuts the shared executor down and resets it to `None` so
  a later call lazily creates a fresh one (a shut-down executor rejects
  new work). In production only the `atexit` hook calls it, so nothing
  is scheduled afterwards; a caller that captured the executor object
  before the shutdown would get "cannot schedule new futures after
  shutdown". `_get_shared_executor()` always returns the CURRENT
  executor rather than caching one, so no pool holds a stale reference.

## The alternative that was not taken

Bind the thread cap as a query parameter (`PRAGMA threads=?`). It works
— measured against the pinned DuckDB 2.0.0, it applies `threads=4` — but
building the statement from a Python constant trips semgrep's
`formatted-sql-query` and `sqlalchemy-execute-raw-query` rules, and a
literal is the statement this repo's base has been running in
production. The cap is therefore stated exactly once, in the SQL.

## Status

`active` — adopted 2026-11-21, on the `fix/mermaid-jsdom-guard-test`
branch.

## Related

- `session_buddy/reflection/database.py` — `_open_conn`, `_live_conns`,
  `_conn_generation`
- `session_buddy/reflection/storage.py` — connection resolved inside each
  worker closure
- `session_buddy/utils/database_pool.py` — `release_if_idle`,
  `_MAX_CACHED_POOLS`, `_all_pools`, `_shared_executor`
