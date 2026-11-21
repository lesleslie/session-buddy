---
status: draft
role: implementation
date: 2026-11-16
last_reviewed: 2026-11-16
superseded_by:
blocks_on: []
topic: testing-infrastructure
---

# Session-Buddy Test Drift Audit

**Goal:** Find and fix the remaining stale test clusters in Session-Buddy —
tests left behind by production API changes whose test counterpart was never
updated — and land a cheap way to notice the next one.

## Why this exists

On 2026-11-16, fixing one stale test (`test_pool_execution_wrappers_format_success_and_failure`)
surfaced **10 stale tests across 3 files**, all from a single production
change in September 2026. The full-suite verification run that would have
caught them was abandoned at ~90% after 1h30m, because the run was
answering a question inspection could answer more cheaply.

The cluster that was fixed:

| Production change | Commit | What broke |
|---|---|---|
| `create_pool` started forwarding `backend`, `model`, `reflect_tasks` | `58f75c24` (2026-09-25) | assertions pinned the exact call arguments |
| `pool_execute` moved from `manager.execute_on_pool` to `pool.execute` | `1361b23d`, `af9bdca5` | the fake pool had no `execute`, so `await pool.execute(...)` raised `TypeError: 'MagicMock' object can't be awaited`; assertions still pointed at the manager method no longer called |

Files fixed: `tests/unit/test_pool_tools.py`,
`tests/unit/mcp/tools/infrastructure/test_pools.py`,
`tests/unit/test_pools.py`.

**What is NOT covered:** a full-suite run was never completed, so other
clusters from other months' production changes may exist. This plan is
about finding them, not about assuming there are none.

## Why drift goes unnoticed here

Three things compound:

1. **Nothing runs the suite before a release.** The pool cluster sat for
   ~7 weeks with 9 red tests in the tree.
2. **The failure mode is legible as a production bug.** A `TypeError` from
   `unittest.mock` deep inside production code reads like the production
   code is broken. It is the *test* that is behind.
3. **Stub signatures rot silently.** A stub that mirrors production exactly
   breaks on the next added parameter — which is correct — but it breaks
   months later, in a file nobody opened. A stub that takes `**kwargs`
   never breaks, which is also correct, but only if the test was not
   supposed to assert on the arguments.

## Tasks

### Task 1: One bounded full-suite run, triaged by mechanism

Run the suite once and triage every failure into two buckets:

- **Stale test** — the failure's mechanism is a signature or call-shape
  mismatch between a test's stub/assertion and the production function it
  stands in for. Typical signals: `TypeError: got an unexpected keyword argument`, `AssertionError: expected await not found`, `object can't be awaited`.
- **Real defect** — anything else. These are production bugs and go to the
  normal defect path, not to this plan.

Use the testmon state that is already in the tree (`.testmondata`) to keep
the run fast where it can. **Budget: one run.** If it cannot finish inside
the budget, stop it and use Task 2 instead — do not re-arm an unbounded
wait.

### Task 2: mtime heuristic to find the likely clusters

Cheap and bounded; no full suite required.

For each test file, find the production module it exercises and compare
mtimes. A test file older than the production file it covers is a
candidate for drift — the production file moved and the test did not.

This is a heuristic, not proof: it over-reports (a production file can
change for unrelated reasons) and it under-reports (a test can be edited
without the production file changing). Use it to *rank* where to look, not
to decide what to change.

### Task 3: Fix each cluster at its root

For every stale stub or assertion:

- If the stub's job is to **accept** a call without asserting on its
  arguments (the test covers the envelope, a sibling test covers the
  threading), give it `**kwargs` and say in a comment which sibling test
  owns the argument assertions.
- If the stub's job **is** the assertion, mirror the production signature
  exactly — keyword-only included — so the next parameter addition breaks
  it loudly.
- Point every assertion at the call the production code actually makes.
  When the call *target* moved (manager method → pool object), that is a
  different fix from a new keyword, and the fixture is usually where the
  gap is: a method production now `await`s must be an `AsyncMock`.

### Task 4: Make the next one cheap to see

Two candidate mechanisms; pick by what fits the repo:

- A **conftest guard** that fails collection when a test module patches a
  production symbol with a stub whose signature does not match the
  production function's. High signal, but it needs a signature-introspection
  helper and it will flag intentional stubs.
- A **drift check** that compares the mtimes of each test module against
  the production module it covers and reports the deltas. Cheap, advisory,
  never blocks.

Start with the advisory one. A guard that cries wolf gets ignored, and an
ignored guard is worse than no guard.

## Verification

- Every failure from the triage run is in exactly one bucket, with the
  bucket recorded.
- Each stale cluster has a commit that fixes it at the root, with the
  production change it drifted from cited in the message.
- The pool clusters stay green: `pytest tests/unit/test_pools.py tests/unit/test_pool_tools.py tests/unit/test_pools_hybrid_d.py tests/unit/mcp/tools/infrastructure/test_pools.py`.
- No file committed by this plan introduces new lint. The repo's own ruff
  config is aspirational for `tests/` — sibling test files already carry
  `S110`/`BLE001` — so compare against the file's pre-change lint count
  rather than against zero.

## Integration Contract

- **Triggered from:** a release-preparation pass, or an operator asking
  whether Session-Buddy's tests are trustworthy.
- **Returns to / updates:** this plan's frontmatter `status` moves to
  `complete` when the triage is recorded and each cluster is either fixed
  or explicitly deferred with a reason.
- **Demonstrable by:** a recorded triage table — every failure from the
  run, its bucket, and (for stale clusters) the commit that fixed it.
- **Rollback signal:** a cluster fix that makes a *production* test fail
  — i.e. the stale test was the only thing asserting the old behaviour and
  the new behaviour is wrong. That is a production defect, not a test
  defect, and it stops the plan.
- **Observability added:** the triage table itself, plus the drift-check
  output if Task 4 lands.

## Out of Scope

- Fixing production defects found by the triage — those go to the normal
  defect path.
- Making the repo's ruff config gate `tests/` to zero violations. Sibling
  test files already carry `S110`/`BLE001`; that is a separate cleanup.
- The Mahavishnu MCP `working_directory` exposure (client-supplied root
  runs the whole publish flow against it). Unrelated to test drift, and
  larger.
