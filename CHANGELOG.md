---
status: active
role: canonical
date: 2026-07-16
last_reviewed: 2026-07-16
superseded_by:
blocks_on: []
topic: lifecycle
---

# Changelog

All notable changes to this project will be documented in this file.

The format is based on Keep a Changelog,
and this project adheres to Semantic Versioning.

## [0.44.0] - 2027-01-01

### Added

- Accept explicit_files through the checkpoint tool

### Changed

- Feat/pax-capture-hooks-2026-12-28 -> main
- Feat/rank5-phase2-extraction-outcomes -> main
- Feat/rank5-phase4-delete-legacy-llm -> main
- Feat/rank8-task-leases-2026-12-29 -> main
- Feat/sb-akosha-sync-dry-run-2026-12-28 -> main
- Feat/session-buddy-annotations-health-2026-12-29 -> main
- Feat/tool-annotations-2026-12-28 -> main
- Fix/dead-claude-links-2026-12-28 -> main
- Fix/sb-embedding-oneiric-chain -> main

### Documentation

- schema: Add repo-local topic vocabulary supplement

### Internal

- hostint: Remove Claude merge adapter for Phase 5
- instructions: Remove repository-level CLAUDE.md/QWEN.md files
- logging: Raise structlog floor to 26.1.0

## [0.43.0] - 2026-12-27

### Added

- llm: Build the provider chain from the Oneiric routing catalogue
- mcp: Return structured conversation ids from search
- store: Accept explicit canonical conversation ids

### Changed

- adapters: Rename session-buddy wrapper modules and example (Plan 6 Phase 5.3/5.5)
- deps: Update Oneiric observability imports and adapter names
- Exec-index/plan16-task11-runtime-client -> main
- Feat/sb-pax-transcript-auto-trigger -> main
- llm: Remove legacy model and endpoint literals
- llm: Remove remaining Session-Buddy bifrost adapter lookups
- Rename session-buddy adapter modules to stores (Plan 6 Phase 5.2)
- Rename shell adapter module to component (Plan 6 Phase 4)

### Fixed

- Clear comprehensive hook findings (betterleaks, creosote)
- Make session_buddy_end idempotent per session

### Documentation

- Replace stale local ONNX embedding description with the Oneiric HTTP chain
- session: Mention Bodai-Kit handoff in the /end shortcut

### Testing

- embeddings: Assert both embedding width declarations share one source
- naming: Confirm adapter-named cache and reflection tests (Plan 6 §5.4)

### Build

- deps: Require Oneiric 0.42.2
- deps: Require Oneiric 0.42.3 and Crackerjack 0.97.1

### Internal

- Default LLM backend to DeepSeek-Flash
- deps: Raise oneiric floor to >=0.43.0

## [0.42.0] - 2026-12-26

### Added

- Accept workflow identity on conversation checkpoints

### Changed

- Use dict union for checkpoint metadata

### Fixed

- Expanduser the secrets.env path passed to the MCP launcher

## [0.41.0] - 2026-12-25

### Changed

- Chore/hostint-p4-followups-sb -> main
- Docs/sb-embedding-1024-migration -> main
- Feat/hostint-p1-sb-adapter -> main
- Feat/hostint-p3-roots-sb -> main
- Feat/hostint-p3-signer-sb -> main
- Feat/hostint-p3-skills-sb -> main
- Feat/hostint-p4-instructions-session-buddy -> main
- Feat/sb-embedding-gate-health -> main
- Feat/sb-pax-transcript-ingester -> main
- Fix/greenbase-doc-env-drift-sb -> main
- Fix/greenbase-wheel-data-sb -> main
- Fix/sb-akosha-push-client -> main
- Fix/sb-conversation-provenance -> main
- Fix/sb-migrate-fk-order -> main
- Refactor/sb-embedding-core-1024 -> main
- Ruff-ruf012-phase2 -> main

### Fixed

- lint: Clear remaining in-scope Ruff findings
- quality: Clear comprehensive hook findings
- quality: Drop redundant creosote exclusions

### Internal

- gitignore: Ignore project-local .mcp.json and untrack it

## [0.40.0] - 2026-12-19

### Changed

- docs: Land the merge gate's markdown formatting for the restored frontmatter
- Feature/r2-cloud-sync -> main

### Fixed

- JSON-encode nested payload fields before XADD so task.updated reaches bodai:events
- mcp: The code-graph tool carries the component prefix
- profiles: Keep pool and reflection-reset tools out of the minimal tier
- The lifecycle hooks call the tools the server serves

### Documentation

- Repair the collapsed ordered-list numbering
- Repair the corrupted text in the DI usage guide
- Restore the frontmatter that b36d2625 collapsed

### Testing

- memory-health: The tool reads the registered analyzer, and an unreadable store says so

## [0.39.3] - 2026-12-14

### Added

- code-analysis: Cache tree-sitter parses by file content
- quality-scoring: Measure the session-end score instead of guessing it

### Changed

- Feat/session-start-banner -> main
- Fix/loopback-http-default -> main

### Fixed

- cache: Invalidation must not rebuild a key it cannot match
- Drop the cbo.enabled key pyscn no longer reads
- memory: A poisoned WAL must not take the server down with it
- quality-probes: A scan target cannot smuggle a flag into a tool
- quality-scoring: Report what was measured, not what was missing
- The SessionEnd hook merges but does not push

### Documentation

- Correct stale Claude Code configuration found by prompt audit
- Correct what the Crackerjack hooks run

## [0.39.2] - 2026-11-29

### Changed

- auth: Wrap the secret lookup that the longer default pushed over
- Fix/lifespan-invalid-cwd-test -> main
- Fix/session-buddy-four-test-failures -> main
- tests: Use the builtin TimeoutError

### Fixed

- auth: Lengthen the default dev JWT secret above PyJWT's 32-byte floor
- checkpoint: An empty sibling repository is no work, not a failure
- checkpoint: Prove the e2e test captures sibling work, not just a row
- cross-repo: Let the accounting path write rows at all
- embeddings: The fleet standard model is text-embedding-3-large
- lint: Silence the S110 finding on the DuckDB finalizer
- lint: Use suppress() for the DuckDB finalizer instead of a noqa
- packaging: Ship session_buddy/data/intent_patterns.yaml in the wheel
- schema: Restore the multi-project coordination tables
- session-manager: Stop full-tree session scans blocking the event loop
- storage: Honour the GCS configuration the callers actually pass
- storage: Never treat a local directory as a GCS bucket name
- tests: Stop a sanitization test deleting PATH and HOME from the suite
- tests: Stop a sanitization test leaking HOME into the whole suite
- warnings: Move the asyncio mark onto the tests it applies to, drop the deprecated storage backends
- warnings: Retire the sqlite3 datetime adapters and the orphaned coroutines

### Documentation

- requirements: Stamp the markers the warning fixes already earned

### Testing

- cli: Call build_server while the patch is still in place
- Make the worktree-error docstring a raw string
- Supply the required signer to every SignerFeedState
- Use the non-deprecated asyncio and pytest-asyncio spellings

### Internal

- tests: Mark the environment guard with its requirement id

## [0.39.1] - 2026-11-21

### Changed

- docs: Format this repository's markdown for the first time
- Fix/mermaid-guard-policy -> main
- Fix/mermaid-guard-required -> main
- Fix/mermaid-jsdom-guard-test -> main
- Fix/mermaid-jsdom-lockfile-pin -> main
- Fix/untrack-testmon-cache -> main

### Fixed

- tests: Let the mock worker accept the backend argument
- Update the pool tool tests for the 2026-09 pool API change

### Documentation

- embeddings: Correct the fleet-width decision to 1024 / 3-large
- plans: Record the test drift audit as a follow-up

### Internal

- coverage: Replace the 2.45% no-op floor with a real one
- docs: Make the plan-index script a wrapper over the one renderer
- pytest: Name the async fixture loop scope
- session-buddy: Record why the token-overlap query is not injectable

## [0.39.0] - 2026-11-15

### Changed

- Docs/archive-prompting-quick-reference -> main
- Feat/component-prefix-sweep -> main
- Feat/mcp-tool-disambiguation -> main
- Feat/session-buddy-trace-tool -> main
- Feature/phase4-oneiric-llm-swap -> main
- Fix/task-store-write-order -> main
- session-buddy: Move the package-internal tests and scripts to the project root
- T-01a1b8726b0d-task-metadata-single-store -> main

### Fixed

- akosha-sync: Open the reflection databases with the process-wide configuration
- handoff: Resolve the reflection connection on the querying thread
- lint: Rename stale ty ignore rules and fix the nullable db type
- mcp: Give the published tool functions descriptions
- reflection: Initialise the registered adapter before handing it out
- session-buddy: Bound the quality assessment so a slow score cannot lose the handoff
- session-buddy: Clear the pyscn and refurb hook failures
- session-buddy: Convert blanket type-ignores to specific ty rules

### Documentation

- changelog: Correct the cross-repo-work wording

### Build

- deps: Add a 7-day dependency cooldown with CVE and tooling carve-outs

### Internal

- deps: Raise the mcp-common floor to 0.36.0
- Drop mypy configuration in favour of ty
- session-buddy: Re-tighten the ty ratchet test budget to 3279
- session-buddy: Remove bracketed mypy ignore directives
- session-buddy: Set measured ty ratchet budgets

## [Unreleased]

### Changed

- mcp: Prefix the component-specific tool names with `session_buddy_`.
  This is the component-prefix convention
  (`docs/decisions/2026-11-08-mcp-tool-component-prefix-convention.md` in
  the mahavishnu repo): every Bodai-maintained MCP server prefixes its own
  tools so a bare name can never mean two different things across the
  fleet. The shared contract names stay bare -- `discover_tools`,
  `get_channel_sessions`, `get_health`, `get_liveness`, `get_readiness`,
  `health_check_all`, `health_check_service`, `query_local_traces`,
  `track_channel_session`, `wait_for_dependencies` and
  `wait_for_dependency` -- because they are contracts *between* servers.
  **This is a breaking change**: every `session_buddy_*` tool has a new
  name, and callers that invoke them by name must be updated.

### Fixed

- reflection: Initialise the DI-registered adapter before handing it out.
  The DI container registers the adapter WITHOUT opening its DuckDB
  connection, but `init_reflection_adapter` treated "already registered" as
  "already connected" and returned early. Every consumer therefore received
  an unconnected adapter whose `_get_conn()` raises "called before
  initialize()". The session handoff's cross-repo-work query hit exactly
  that and failed instead of querying.
- handoff: Resolve the reflection database connection on the querying thread.
  `ReflectionDatabase.conn` is a thread-local property and the adapter is a
  singleton initialised on whichever thread first acquired it, so a handler
  running on another thread got `None` and the cross-repo-work query raised.
- akosha-sync: Open the reflection and knowledge-graph databases with the
  configuration the rest of the process uses, instead of read-only. DuckDB
  refuses a second connection to the same file whose configuration differs,
  so the sync was failing with "Can't open a connection to same database
  file with a different configuration" and silently returning nothing.

## [0.38.2] - 2026-11-07

### Fixed

- subscriber: Resolve the DuckDB connection on the querying thread

## [0.38.1] - 2026-11-06

### Fixed

- settings: Let operator cloud credentials reach the cloud_sync group

### Documentation

- Add the conversation transcript ingestion and fleet embedding width plans

### Testing

- settings: Assert the substrate-resolved embedding model default

### Internal

- gitignore: Ignore the Understand-Anything knowledge graph

## [0.38.0] - 2026-10-31

### Added

- Add tasks_link_workflow -- the one writer of Task.workflow_id
- embeddings: Add a width-aware provider chain and move to 768 dims
- health: Publish a liveness marker so the feed is populated at boot
- memory: Add a per-reflection delete tool
- tasks: Derive the caller identity from a real source

### Changed

- Drop the retired external KV integration
- Drop the ruff findings from the new tests
- examples: Revive the storage example against the Oneiric registry
- Finish the removal of the retired external KV integration
- paths: Point the settings layer at the XDG data and state roots
- paths: Resolve Session-Buddy's runtime data through XDG
- storage: Drop the retired service's older names from the skills store

### Fixed

- docs: Give the openai embedding plan a valid lifecycle status
- duckdb: Compose the index rebuild instead of executing catalog SQL
- duckdb: Flush a poisoned WAL instead of discarding its writes
- embeddings: Migrate every embedding path to the canonical width
- embeddings: Read the credential store's export convention
- embeddings: Serialise embedding requests so vectors stop being dropped
- embeddings: Take the vector width from the live schema
- Make the search surfaces reach the reflection store
- mcp: Apply the tool profile on the path that serves
- memory-health: Probe the table the queries actually read
- memory: Fail closed when the task sidecar cannot be read
- memory: Stop awaiting the synchronous DuckDB connection and adopt the live vector width
- Open the embedding gate in ReflectionDatabase
- Persist the task sidecar so tasks survive a restart
- reflection: Point the legacy module at the v2 tables
- scripts: Resolve the UTC constant on the datetime module
- search: Fall back to a lexical match when nothing clears min_score
- search: Restore the N/A score display and the test db stub
- sql: Justify the array-width literals DuckDB requires
- Supply the NOT NULL category when storing a reflection
- tasks: Align the handoff result's status default with the dispatch edge
- tasks: Await the context state read
- tasks: Close four authorization gaps in the workflow link channel
- tasks: Drop the stale ty suppressions from the metadata sidecar reads
- tasks: Enforce the principal's permission scope
- tasks: Make the link channel type-clean under ty
- tasks: Persist the fields the task tools compute
- tests: Build the attached schema with the schema helper
- tests: Derive every embedding width from DEFAULT_EMBEDDING_DIM
- tests: Derive the skills-embedding width pin from the canonical width
- tests: Mock the launcher that run_server actually calls
- tests: Restore the publisher slot the lifespan writes to
- tests: Write the V2 tables the code under test now reads

### Documentation

- changelog: Describe the retired storage service without naming it
- migrations: Drop the retired component name from the outbox marker
- plans: Localise the WAL poison to the server's startup
- plans: Make the XDG migration plan execution-ready
- plans: Record how the XDG migration actually went
- plans: Record the cross-repo audit for the XDG data directory move
- plans: Record the embedding-width defect the unit suite exposed
- plans: Record the test-row cleanup and the orphans it left
- plans: Record the unresolved WAL-poison trigger
- plans: Regenerate the plan index for the XDG migration
- Remove Dhara references from documentation
- tasks: Align the handoff envelopes and document the link channel

### Testing

- tasks: Re-pin the HandoffParams envelope to the repo-scoped contract

### Internal

- deps: Refresh uv.lock for mcp-common 0.34.0
- scripts: Drop the dead ACB vector-database migration
- security: Silence the SQL rules on the DuckDB calls I changed
- security: Silence the SQL rules on the remaining DuckDB call sites

## [0.37.0] - 2026-10-28

### Changed

- llm: Route the MCP config write through the shared atomic writer
- memory: Wrap two over-long lines from the embedding migration

### Fixed

- checkpoint: Write pending markers through a uniquely named temp file
- deps: Uv 0.13.3 -> 0.13.5 (PYSEC-2026-4321)
- Drop the obsolete match/case exclusion from .semgrepignore
- llm: Create the atomic-merge temp file with a unique name and 0600
- memory: Load the vector extension before checkpointing the database
- memory: Migrate embedding columns to FLOAT[4096] and guard vector writes
- memory: Recover the reflection database from a poisoned WAL sidecar
- signer: Never leave the private key world-readable, even briefly
- telemetry: The exporter was posting to the collector's root
- tests: Use the httpx2 import alias in the oneiric push test
- utils: Write runtime snapshots through a unique, owner-only temp file

### Performance

- memory: Probe each database path once per process

### Build

- deps: Take the OTel exporters from mcp-common, keep the imports

### Internal

- deps: Bump oneiric>= to 0.33 (plan_index library floor)
- deps: Re-resolve uv.lock
- memory: Finish the rename to duckdb_open

## [Unreleased]

### Changed

- session-buddy: the OpenTelemetry SDK and the OTLP exporters are no
  longer declared here. mcp-common imports them, and mcp-common 0.33.0
  made them runtime dependencies of its own, so they arrive transitively
  and this project does not repeat them — the producer API it calls is
  what needs them. The `mcp-common` floor moves to `>=0.33.0` accordingly.
- session-buddy: the OpenTelemetry API and SDK moved from the `telemetry`
  dependency group to `[project.dependencies]`. This project imports both
  by name — `mcp/telemetry.py` imports the API at runtime and the SDK for
  typing — and a direct import is a direct dependency. A dependency group
  is never installed for a consumer, so a published session-buddy wheel
  imported both without declaring either. The `telemetry` group is now
  empty; it is kept so that an existing `uv sync --group telemetry` in an
  operator's script does not fail on a group that no longer exists.

### Fixed

- session-buddy: the span exporter pointed at the collector's base URL
  instead of its traces path. The OTLP/HTTP exporter treats an explicit
  endpoint as the COMPLETE URL including the signal path, so
  `http://127.0.0.1:4318` posted to the port's root rather than to
  `/v1/traces`, and every batch came back `404 Not Found`. The receiver
  never saw the spans, and no metric showed it — a rejected request and a
  request that was never made look the same from the sender's side. The
  provider is now built by mcp-common's shared producer telemetry, which
  resolves the endpoint the way the exporter expects.
- session-buddy: the reported namespace is `bodai`, not `session-buddy`.
  The receiver's allowlist is a fixed set of NAMESPACES (`bodai`,
  `cli-tools`); `session-buddy` is a service NAME, and a span carrying it
  as its namespace would have been quarantined as namespace drift even
  once the endpoint was right.

### Build

- deps: Add a 7-day dependency cooldown with CVE and tooling carve-outs

## [0.36.0] - 2026-10-19

### Added

- session-buddy: Replace BifrostClient with oneiric BifrostLLMRouter (plan 6, phase 4)
- session-buddy: Wire AutoCheckpointLoop into session_lifecycle (plan 4b)
- session-buddy: Wire oneiric_report_runtime component-boot hook per oneiric-substrate umbrella Phase 3 (2026-10-18)

### Changed

- session-buddy: Delete \_lifespan_with_publisher_cleanup wrapper (oneiric-substrate cleanup)

### Fixed

- session-buddy/analytics: Drop dead links to gitignored docs

### Testing

- session-buddy: Migrate conftest fixture + akosha_config type hint from SessionMgmtSettings to SessionBuddySettings (oneiric-substrate umbrella Phase 2, 2026-10-18)

### Internal

- deps: Bump crackerjack pin to >=0.89.2
- deps: Bump fastmcp pin to >=4.0.0,\<5 (operator correction 2026-10-18)
- Session-buddy slice — B-list ollama cleanup (plan 5)

## [0.35.0] - 2026-10-17

### Added

- Add TrackedCacheAdapter shim, restore optimize_cache tool

### Changed

- session-buddy: Delete QueryCacheManager, use MemoryCacheAdapter directly

## [0.34.2] - 2026-10-16

### Changed

- session-buddy: Use mcp_common agents_tools factory

### Fixed

- /Users/les/Projects/session-buddy/docs: Remove stale archive reference
- /Users/les/Projects/session-buddy/docs: Remove stale archive reference
- session-buddy/docs: Point topic-vocabulary references at oneiric package source
- session-buddy: Bump cycles_total on init so /health reports HEALTHY
- session-buddy: Drop ollama from LLM stack

### Removed

- Revert "chore(mahavishnu): drop redundant topic-vocabulary-v1.md"
- Revert "chore(session-buddy): drop dead topic-vocabulary EXCLUDED_PATHS entry"

### Internal

- mahavishnu: Drop redundant topic-vocabulary-v1.md
- session-buddy: Drop dead topic-vocabulary EXCLUDED_PATHS entry
- session-buddy: Drop dead topic-vocabulary EXCLUDED_PATHS entry
- session-buddy: Drop redundant topic-vocabulary-v1.md
- session-buddy: Reconcile topic slugs against canonical seed
- session-buddy: Retopic cross-repo-work-vs-eventbridge decision
- session-buddy: Untrack docs/archive/, evict test-artifacts, keep historical on disk in docs/.archive/

## [0.34.1] - 2026-10-14

### Fixed

- session-buddy: Narrow SQLModel/pytest type annotations for ty
- session-buddy: Restore archived ULID-to-UUID7 migration runner + UDF
- session-buddy: Revert .scalars() — ty infers ScalarResult directly
- session-buddy: Unwrap SQLAlchemy Row with .scalars() in tasks_storage

### Documentation

- Fix 7 broken local links (files untracked in b69080ea)

### Internal

- session-buddy: Drop dead python-ulid dep + surgical uv.lock edit
- session-buddy: Move root utility scripts to scripts/ + drop unused pyright
- session-buddy: Tidy oneiric_runtime — httpx alias + refurb
- Untrack 226 historical archive files

## [0.34.0] - 2026-10-12

### Added

- migrations: PR-A 008 FK-doc memo + 007 site map annotation
- migrations: PR-B SQL cleanups (F1, F2, F7, F8)
- migrations: PR-C tests + observability (F3, F4, F5)
- migrations: PR-D runner + deterministic UUID7 UDF + 7 down-scripts
- session-buddy: Phase 3 — single-fact runtime push to Oneiric (Plan 1)
- session-buddy: Surface canonical 4-field shape on /health + integration test (Plan 2 Phase E2 Task 5)

### Changed

- Phase 0 UUID7 Migration Scripts [migration/2026-10-11-uuid7-phase-0]
- Phase 5 PR-A retire the substrate-compat shim [migration/2026-10-12-uuid7-phase5]
- Phase 5 PR-B retire ULID generator + tasks_legacy [migration/2026-10-12-uuid7-phase5]
- session-buddy: Adopt OneiricSettings.substrate for embedding/auth

### Internal

- session-buddy: Archive obsolete ULID-to-UUID7 migration UDFs

## [0.33.1] - 2026-10-10

### Added

- **BREAKING:** session-buddy: Rename BodaiCLIBase to OneiricCLIBase
- Add 10 Priority 1 security tests and fix subprocess helper bugs
- Add CheckpointOrchestrator with retry, lock, narrow exceptions
- Add CheckpointPolicy + WorkingTreeInspector
- Add code_call_chain and code_impact_analysis MCP tools
- Add the channel publisher for Phase 2 time-series publishing
- Add health check tools using mcp-common
- Add JWT authentication to Session-Buddy WebSocket
- Add MCP tool input validation for crackerjack integration
- Add OpenAI-compat BifrostClient for LLM gateway
- Add PendingCheckpoint marker + CheckpointMetrics
- Add pre_compact_sync tool for PreCompactHook integration
- Add PyCharm IDE tools for Session-Buddy
- Add session-buddy plugin manifest + namespaced commands (additive)
- Adopt coverage-ratchet at current coverage
- akosha: Include source_type in sync payload (Item 1)
- architecture: Phase 2.1 - create server decomposition skeletons
- architecture: Phase 2.2 - extract 40 utility functions to server_helpers.py
- architecture: Phase 2.3 - extract quality engine (52 functions, 1,220 LOC)
- architecture: Phase 2.4 - extract advanced features (17 MCP tools, 621 LOC)
- architecture: Phase 2.5 - extract core infrastructure (17 functions, 2 classes, 614 LOC)
- architecture: Phase 2.6 - final cleanup (215 lines saved, 35.4% reduction)
- AutoCheckpointLoop with pending-marker drain + opt-in mid-task commits
- Bodai-session-buddy-task-system skill catalog entry
- Channel_session_get_state MCP tool — read-back via from_dict
- Channel_session_get_state MCP tool — read-back via from_dict
- checkpoint: Add SnapshotCleanupTask (7-day TTL)
- checkpoint: Add stash-free SnapshotMechanism with hardened restore
- checkpoint: Add SubagentDetector with per-tree lockfile signal source
- checkpoint: Add SubagentDetector.write() + lifecycle hook + CLI + MCP tool
- checkpoint: Module re-exports + cleanup-snapshots CLI
- checkpoint: Promote PII-scrubbing helpers + migrate 5 log sites Extracts \_safe_transient_info and \_safe_error_message from orchestrator.py
- Complete Phase 1 ACB config migration
- complexity-score: Line-weighted cyclomatic average
- conscious-agent: Multi-worker lock + unconditional access log
- coverage-wave1: Regenerated backlog + end-of-wave delta (10 modules lifted)
- coverage: Batch 1a gate — 5 modules lifted, 0 new failures
- coverage: Batch 1a gate — 5 modules lifted, 0 wave-1 regressions (3 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (7 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (F13 sys.modules fix applied; 2 pre-existing flakies documented)
- coverage: Wave-1 baseline manifest + first backlog doc
- crackerjack-tools: Harden \_format_metrics_section and add unavailable banner
- crackerjack: Producer retry invokes CLI fallback on timeout
- Delegate MCP auth to mcp_common.auth, keep full backward-compat API
- fallback: \_finalize() single observability-emit point
- fallback: Helper skeleton with lock and disabled check
- fallback: Parse output, post-filter empty sections, success return
- fallback: Subprocess invocation with split timeout/cancel handlers
- fallback: Wire \_finalize and OTel span across all outcomes
- feature-flags: Add enable_crackerjack_fallback with full wiring
- Implement category evolution enhancements with temporal decay
- Implement Session-Buddy Category Evolution TODOs
- Implement V2 quality scoring algorithm
- ingesters: Claude_code_transcript ingester for LLM conversation capture
- Integrate mcp-common adapters and complete DuckPGQ knowledge graph (Week 2 Days 1-3)
- Integrate Phase 3 semantic relationship enhancement
- lint-score: Severity-tier weighting replaces issue count
- llm: Add llama_server tier; update default fallback chain to minimax→llama_server→ollama
- mcp: Add distilled_skill_health tool (Item 4 cross-component)
- mcp: Add list_worktrees, create_worktree, remove_worktree tools
- mcp: Phase 1 server-published skills (session_buddy_list_skills + session_buddy_get_skill)
- mcp: Phase 3 server-published agents (list_agents + get_agent + AgentMetadata schema)
- mcp: Phase 5 installer_cache substrate (atomic + locked marketplace cache)
- mcp: Pool_execute threads context to backend, surface backend name in envelope
- mcp: Return structured dicts from pool tool wrappers
- mcp: Thread backend, model, reflect_tasks through create_pool wrapper
- memory: Add migration --rollback and --verify-only safety nets
- memory: Add redaction library for transcript/PII scrubbing
- memory: Add v2 rewire columns, source_type CHECK, cross-tool index
- memory: Cross-tool search_by_source with source_type + project filter
- Memory_provenance table + memory_lineage MCP tool
- metrics: Expose Conscious Agent stats as Prometheus counters (Item 6)
- metrics: Register CRACKERJACK_FALLBACK\_\* counters and histogram
- Migrate launcher to mcp_common.server.launcher.launch() (Phase 4d)
- Migrate to ACB-backed cache adapters
- Oneiric secrets adapter for BifrostClient credentials
- Phase 1 Day 1 - Storage adapter foundation (ACB migration)
- Phase 2 Days 4-5 - Serverless backend consolidation (ACB migration)
- Phase 2 Priority 1 completion - add core module tests
- Phase 2 Priority 2 - comprehensive integration tests
- pools: Add backend, model, reflect_tasks params to WorkerPool
- pools: Emit channel_session_start/end events on pool lifecycle
- pools: Opt-in per-task reflection storage via reflect_tasks flag
- pools: Thread source_session_id + source_artifact_uri into task reflections
- precommit: Add Prometheus counter to channel_session_state_writer (task 145)
- profiles: Wire new register\_\*\_tools into REGISTRATION_MAP
- quality-scoring: Synthesis emits None + unavailable: True
- quality-scoring: Wire try_crackerjack_cli into consumer chain
- reflections: Add source_session_id + source_artifact_uri columns
- reflections: Idempotent backfill script for provenance columns
- reflections: Search_by_source_session MCP tool
- reflections: Store_reflection extracts provenance from provenance: tags
- Register pool tools + subagent_marker in optimized server
- Register_multi_project_tools over MultiProjectCoordinator
- Register_natural_scheduling_tools over ReminderScheduler
- Restore channel_session_get_state under canonical MCP path
- Rewire reflection adapter to v2 with redaction hook
- scripts: Coverage audit script with --self-test mode
- scripts: Deterministic backlog validator
- scripts: Wave-1 module selector + anti-target detection
- security-score: Bandit severity tiers drive the score
- security: Add OWASP Agent Memory Guard at store_reflection write path
- session-buddy: Add ecosystem_run_history MCP tool (Phase 1)
- session-buddy: Add GCSStorageOneiric to in-process storage wrapper
- session-buddy: Adopt BodaiCLIBase + real doctor/health (Phase 3 Task 4.3)
- session-buddy: Adopt MemoryCacheAdapter for query cache
- session-buddy: Bodai.apps entry-point (Phase 5.1)
- session-buddy: BodaiEventsPublisher owns Redis Streams + OTel
- session-buddy: Emit health-aggregator metrics from /health probe
- session-buddy: Expand canonical ecosystem diagram with the storage service + Oneiric
- session-buddy: Hook single-flight gate + thin-shell plugin manifest
- session-buddy: Introduce SessionBuddySettings Oneiric-shaped schema alongside legacy
- session-buddy: Migrate to mcp-common CommonMCPClient (Phase 3 REQ-004)
- session-buddy: Mirror wave-11 mermaid CI guard from crackerjack
- session-buddy: Plan 3 Tier 1 — export_markdown + lint_memory MCP tools
- session-buddy: Plan 3 Tier 1 — wire export_markdown + lint_memory into server + profiles
- session-buddy: Plan 7 Phase 2 — FastMCP 3.4 consumer bump
- session-buddy: Publish_task_event_raw + envelope-by-type lookup
- session-buddy: Register discover_tools + deprecate ping alias
- session-buddy: Register tasks_tools in REGISTRATION_MAP (final PR #1 wiring)
- session-buddy: Search_code_graph MCP tool (read-through facade over code_graphs)
- session-buddy: Single-source-of-truth version stamps via importlib.metadata
- session-buddy: Swap loader to Oneiric + reshape YAML to nested
- session-buddy: Task legacy coercion path (extracted to tasks_legacy.py with content validation)
- session-buddy: Task-event payload schemas + serializer
- session-buddy: Task-system identity derivation + rate limiter + visibility filter
- session-buddy: Task-system integration tests (authz isolation + lifecycle + legacy + size caps) + resolve pools.py merge conflict
- session-buddy: Task-system Pydantic model layer
- session-buddy: Tasks_complete (no implicit dispatch — T17 handoff is the only dispatch edge)
- session-buddy: Tasks_create tool with server-derived identity + rate limit + event emission
- session-buddy: Tasks_get + tasks_update with authz (404 on visibility, reject owner mutation) + rate limit
- session-buddy: Tasks_history with cursor pagination
- session-buddy: Tasks_list with pagination, visibility filter, include_legacy gate
- session-buddy: Tasks_search with quick_search parity (project, min_score, k)
- session-buddy: Unify /health aggregator to mcp-common contract
- session-buddy: Wire /health + get_health() through mcp_common aggregator (Phase 1.3)
- session-buddy: Wire BodaiEventsPublisher into FastMCP lifespan + /health
- session-buddy: Wire shell CLI command (Plan Task 3.1.1)
- skills-signer: Phase 1.5 ed25519 signing infrastructure
- State_writer — validate-on-write at channel event boundaries
- State_writer — validate-on-write at channel event boundaries
- storage: Default backend → gcs; add bucket-name mapping
- storage: Fake-gcs-server lifecycle scripts + 4-bucket layout
- substrate-compat: Extract stamp/calltime pattern into shared helper (task 144)
- testing: Phase 2 - expand test coverage from 5.70% to 13.86% (111 new tests)
- treesitter: Add tree-sitter integration for code analysis
- w3: Adopt security.signature action kit + add direct oneiric dep
- Week 4 Day 3 - Knowledge Graph tests + Resource cleanup fixes
- Week 4 Days 1-2 - Health checks & server_core tests complete
- Week 4 Days 3-4 - Knowledge graph + LLM provider tests complete
- Week 5 Day 2 - Session Tools & Advanced Features Testing (51 tests, 100% pass rate)
- Week 5 Day 4 complete - Multi-project and app monitoring tests
- Week 8 Day 1 - Fix test isolation with before/after cleanup pattern
- Wire CheckpointOrchestrator into session_manager with lite-mode bypass
- Wire cross-repo work accounting into checkpoint pipeline (wave-1)
- Wire the channel publisher in server startup via SESSION_BUDDY_PUBLISHER_URL
- Wire track_channel_session to record_channel_session_state
- Wire track_channel_session to record_channel_session_state
- worker: Backend protocol with PlaceholderBackend + LLMBackend

### Changed

- **BREAKING:** Rename project from session-mgmt-mcp to session-buddy
- adapter: Drop dead v1 SQL branches in conversation search
- Complete all remaining complexity refactorings (11/11 done)
- Consolidate LLMManager to delegate directly to mcp_common FallbackChain
- crackerjack: Make pure calculation helpers @staticmethod
- DI pattern refinement and resource cleanup improvements
- Increase refurb timeout in crackerjack settings
- Initial commit - Claude Session Management MCP Server
- mcp: H-6 rename list_skills → list_workflow_patterns
- Migrate serverless_mode.py to use aiocache instead of custom backends
- Modern Python style improvements (refurb FURB138, FURB107, FURB145, FURB168)
- Modernize SessionLifecycleManager DI pattern with Inject[] support
- Phase 1 quick wins - remove unused code, simplify patterns
- Phase 2 - context manager simplification across codebase
- Phase 3 Day 1 - Create reusable utility modules for code deduplication
- Phase 3 Day 2 - Refactor memory_tools.py using utility modules
- Phase 3 Day 2 - Refactor search_tools.py using utility modules
- Phase 3 Day 3 - Refactor knowledge_graph_tools.py using utility modules
- Phase 3 Day 3 - Refactor monitoring_tools.py using utility modules
- Phase 3 Day 3 - Refactor serverless_tools.py using utility modules
- Phase 3 Day 3 - Refactor validated_memory_tools.py using utility modules
- Phase 3 Day 4 - Refactor llm_tools.py using utility modules
- Phase 3 Day 4 - Refactor session_tools.py using utility modules
- Phase 3 Day 4 - Refactor team_tools.py using utility modules
- Phase 4 Day 1 - Extract crackerjack utilities for modularity
- Phase 4 Day 2 - Extract quality analysis utilities
- Phase 4 Day 3 - Extract serverless storage backends
- Phase 4 Day 4 - Extract session lifecycle utilities
- Phase 4 Day 5 - Extract LLM provider modules
- Phase 5 Category Evolution complete + Fast Hook Fixes
- Phase 5 Day 1 - Extract advanced search utilities
- Phase 5 Day 2 - Extract scheduler utilities
- Phase 5 Day 3 - Extract server core modules
- quality_utils_v2: Fix refurb and complexipy violations
- Reduce cognitive complexity in OllamaProvider and knowledge graph tools
- Reduce complexity in cleanup and search functions (17→\<15)
- Reduce complexity of highest complexity functions (26, 28 → 10-12)
- Revert "merge: batch1a module5"
- Scrub PII from error paths + bounded outer run timeout
- search: Extract category-specific tool registration helpers (Item B)
- Session Checkpoint - 2026-01-23
- Session checkpoint test
- Session-buddy (quality: 0/100) - 2026-08-04 23:02:05
- Session-buddy (quality: 0/100) - 2026-08-05 00:18:26
- Session-buddy (quality: 47/100) - 2026-08-04 01:58:34
- Session-buddy (quality: 58/100) - 2025-12-26 23:18:32
- Session-buddy (quality: 60/100) - 2026-04-21 05:11:16
- Session-buddy (quality: 60/100) - 2026-04-21 21:25:27
- Session-buddy (quality: 60/100) - 2026-06-08 09:16:30
- Session-buddy (quality: 60/100) - 2026-06-08 11:59:08
- Session-buddy (quality: 60/100) - 2026-06-08 19:04:06
- Session-buddy (quality: 61/100) - 2025-12-20 14:20:48
- Session-buddy (quality: 61/100) - 2025-12-20 14:26:34
- Session-buddy (quality: 61/100) - 2026-04-24 13:09:06
- Session-buddy (quality: 61/100) - 2026-04-24 13:17:04
- Session-buddy (quality: 61/100) - 2026-04-24 15:36:12
- Session-buddy (quality: 61/100) - 2026-04-24 15:46:45
- Session-buddy (quality: 61/100) - 2026-04-26 21:17:07
- Session-buddy (quality: 61/100) - 2026-05-22 07:57:08
- Session-buddy (quality: 61/100) - 2026-06-05 18:46:10
- Session-buddy (quality: 61/100) - 2026-06-05 18:52:49
- Session-buddy (quality: 61/100) - 2026-06-05 19:11:31
- Session-buddy (quality: 61/100) - 2026-06-05 19:22:23
- Session-buddy (quality: 61/100) - 2026-06-05 19:28:42
- Session-buddy (quality: 62/100) - 2026-04-21 06:50:45
- Session-buddy (quality: 62/100) - 2026-04-21 20:36:13
- Session-buddy (quality: 62/100) - 2026-04-21 21:01:47
- Session-buddy (quality: 62/100) - 2026-04-21 21:18:01
- Session-buddy (quality: 62/100) - 2026-04-21 21:24:17
- Session-buddy (quality: 62/100) - 2026-06-01 16:57:09
- Session-buddy (quality: 62/100) - 2026-06-01 17:08:42
- Session-buddy (quality: 62/100) - 2026-06-01 17:14:46
- Session-buddy (quality: 62/100) - 2026-06-05 12:44:47
- Session-buddy (quality: 62/100) - 2026-06-05 18:30:24
- Session-buddy (quality: 62/100) - 2026-06-08 04:19:43
- Session-buddy (quality: 62/100) - 2026-06-08 06:23:30
- Session-buddy (quality: 62/100) - 2026-06-08 08:25:02
- Session-buddy (quality: 63/100) - 2026-02-17 08:34:17
- Session-buddy (quality: 63/100) - 2026-02-17 08:52:43
- Session-buddy (quality: 63/100) - 2026-02-17 08:55:08
- Session-buddy (quality: 63/100) - 2026-02-17 08:58:00
- Session-buddy (quality: 63/100) - 2026-02-18 00:42:35
- Session-buddy (quality: 63/100) - 2026-05-22 03:51:39
- Session-buddy (quality: 63/100) - 2026-05-23 02:18:51
- Session-buddy (quality: 63/100) - 2026-05-29 03:26:56
- Session-buddy (quality: 63/100) - 2026-05-30 15:27:46
- Session-buddy (quality: 63/100) - 2026-06-01 18:49:23
- Session-buddy (quality: 63/100) - 2026-06-01 21:27:00
- Session-buddy (quality: 63/100) - 2026-06-02 04:10:50
- Session-buddy (quality: 63/100) - 2026-06-02 10:05:42
- Session-buddy (quality: 63/100) - 2026-06-08 06:35:48
- Session-buddy (quality: 64/100) - 2026-01-01 05:02:26
- Session-buddy (quality: 64/100) - 2026-01-02 05:49:47
- Session-buddy (quality: 64/100) - 2026-01-03 09:18:41
- Session-buddy (quality: 64/100) - 2026-01-04 02:02:49
- Session-buddy (quality: 64/100) - 2026-01-05 08:54:44
- Session-buddy (quality: 64/100) - 2026-03-20 08:39:33
- Session-buddy (quality: 64/100) - 2026-06-02 15:18:05
- Session-buddy (quality: 64/100) - 2026-06-06 22:19:42
- Session-buddy (quality: 64/100) - 2026-06-07 00:24:56
- Session-buddy (quality: 64/100) - 2026-06-29 13:54:09
- Session-buddy (quality: 65/100) - 2026-05-31 06:58:06
- Session-buddy (quality: 65/100) - 2026-07-13 05:42:38
- Session-buddy (quality: 66/100) - 2025-12-19 13:11:49
- Session-buddy (quality: 66/100) - 2026-01-08 03:25:05
- Session-buddy (quality: 66/100) - 2026-07-27 02:35:44
- Session-buddy (quality: 66/100) - 2026-08-03 03:08:46
- Session-buddy (quality: 67/100) - 2026-07-10 06:13:17
- Session-buddy (quality: 67/100) - 2026-07-11 01:43:47
- Session-buddy (quality: 67/100) - 2026-07-29 21:37:40
- Session-buddy (quality: 68/100) - 2026-01-11 15:59:11
- Session-buddy (quality: 68/100) - 2026-01-12 02:32:02
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100) - 2026-01-15 20:30:12
- Session-buddy (quality: 73/100) - 2026-01-16 09:04:50
- Session-buddy (quality: 73/100) - 2026-01-18 17:09:44
- Session-buddy (quality: 73/100) - 2026-01-18 21:09:16
- Session-buddy (quality: 73/100) - 2026-01-19 13:32:16
- Session-buddy (quality: 73/100) - 2026-01-20 00:41:33
- Session-buddy (quality: 75/100) - 2026-02-17 06:25:18
- Session-buddy (quality: 75/100) - 2026-02-17 07:39:00
- Session-buddy (quality: 75/100) - 2026-02-17 08:18:08
- Session-buddy (quality: 75/100) - 2026-02-17 11:27:34
- Session-buddy (quality: 75/100) - 2026-02-22 06:07:44
- Session-buddy (quality: 77/100) - 2026-07-11 01:58:29
- Session-buddy (quality: 77/100) - 2026-07-11 02:05:33
- session-buddy: Apply refurb mechanical fixes (FURB123/124/138/143/173)
- session-buddy: Bump oneiric floor to >=0.20 for OneiricCLIBase
- session-buddy: Coverage-improvement wave-1 design (v1)
- session-buddy: Coverage-improvement wave-1 design (v2)
- session-buddy: Coverage-improvement wave-1 implementation plan
- session-buddy: Cross-repo work accounting in checkpoint
- session-buddy: Cross-repo work accounting in checkpoint (v1)
- session-buddy: Cross-repo work accounting v2 (post-7-agent-review)
- session-buddy: Cross-repo work accounting v2 (post-power-trio)
- session-buddy: Cross-repo work accounting v3 (post-power-trio)
- session-buddy: Delete duplicate query_cache_l2 CREATE TABLE block
- session-buddy: Migrate production consumers to nested settings shape
- session-buddy: Phase 6 — delete SessionMgmtSettings + LLMProvidersConfig + docs cleanup
- session-buddy: Pre-existing test fix — drop stale perf test
- session-buddy: Promote schema v2, retire v1, align LLM chain, rename env vars
- session-buddy: Re-export canonical AgentMetadata/SkillMetadata aliases (Phase 10 task 4)
- session-buddy: Remove dead-on-arrival settings fields + add wiring audit script
- session-buddy: Rename CLI-side SessionBuddySettings → CLILaunchSettings
- session-buddy: Ruff-format auto-fixes from crackerjack run
- session-buddy: Use apply_tool_profile() from mcp-common 0.18.0
- session-buddy: Use bootstrap_baseline_tools from mcp-common
- session-buddy: Use path= instead of project_root= in load_settings()
- session-buddy: Use project_root= instead of path= in load_settings()
- session-buddy: Vendor ChannelSessionState locally, drop the storage fallback chain
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 01:16:15
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 03:04:03
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 22:29:21
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 23:46:29
- Session-mgmt-mcp (quality: 68/100) - 2025-11-17 00:49:01
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 10:20:15
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 21:35:03
- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 01:42:50
- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 02:50:35
- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 01:27:41
- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 12:39:57
- Session-mgmt-mcp (quality: 70/100) - 2025-10-26 22:05:19
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 04:09:46
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 19:36:53
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 04:13:30
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 06:23:49
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 08:28:52
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 12:27:17
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 13:55:51
- Session-mgmt-mcp (quality: 71/100) - 2025-10-10 05:26:31
- Session-mgmt-mcp (quality: 71/100) - 2025-10-11 07:53:57
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 02:47:23
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 12:47:38
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 13:02:12
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 16:41:30
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 21:29:16
- Session-mgmt-mcp (quality: 73/100) - 2025-09-28 14:24:52
- Session-mgmt-mcp (quality: 73/100) - 2025-09-29 03:43:29
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 00:02:01
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 23:18:55
- Session-mgmt-mcp (quality: 75/100) - 2025-11-05 19:31:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-18 16:08:50
- Session-mgmt-mcp (quality: 76/100) - 2025-09-19 10:25:31
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 21:25:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 22:48:31
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 03:05:33
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 08:48:16
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 11:58:34
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 13:33:33
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 20:47:44
- Session-mgmt-mcp (quality: 80/100) - 2025-09-08 12:47:14
- Session-mgmt-mcp (quality: 80/100) - 2025-09-09 03:39:45
- Session-mgmt-mcp (quality: 80/100) - 2025-09-10 01:53:57
- Session-mgmt-mcp (quality: 80/100) - 2025-09-10 19:47:49
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 00:17:11
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 00:48:52
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 01:07:54
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 01:14:24
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 14:46:25
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 13:31:45
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:25:53
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:38:52
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:49:58
- Session-mgmt-mcp (quality: 80/100) - 2025-09-14 22:34:27
- Session-mgmt-mcp (quality: 80/100) - 2025-09-15 19:18:59
- Session-mgmt-mcp (quality: 82/100) - 2025-09-03 19:23:19
- Session-mgmt-mcp (quality: 82/100) - 2025-09-03 23:05:32
- Session-mgmt-mcp (quality: 82/100) - 2025-09-04 07:12:20
- Session-mgmt-mcp (quality: 85/100) - 2025-09-03 13:25:47
- settings: Migrate session-buddy to OneiricMCPConfig
- Switch v2 row IDs from UUID v4 to ULID
- tier 15: allow dots in branch names; reject .. for path traversal
- Unknown (quality: 73/100) - 2025-09-25 05:20:04
- Unknown (quality: 76/100) - 2025-09-17 13:45:47
- Update config, core, deps
- Update config, core, deps
- Update config, deps
- Update config, deps
- Update config, deps
- Update core, deps
- Update dependencies
- Update dependencies
- Update dependencies
- Update dependencies
- Update dependencies
- Update depends.get() to depends.get_sync() for synchronous context

### Fixed

- adapter+schema: Repair store_reflection + fingerprint_tools for v2 rewire
- adapter: Honor project filter in search_conversations + add plan
- Add ACB_LIBRARY_MODE environment variable to crackerjack subprocess calls
- Add input length validation to multi_project_tools
- Add input validation + ownership check to natural_scheduling_tools
- Add safe JSON serialization for non-serializable objects in logging context
- Address multi-agent review findings in LLMManager consolidation
- bugfixes
- channel: Close parallel-package hazard by deleting orphan mcp_tools
- checkpoint: Add module-level 'import asyncio' to 7 files with antipattern
- checkpoint: Align narrow-exception tuple + remove catch-all + pin backoff
- checkpoint: Atomic pending-marker writes + malformed-state handling
- checkpoint: Close 2 additional C-5 str(exc) PII routes
- checkpoint: Close durability + TOCTOU + budget gaps surfaced by final review
- checkpoint: Import asyncio at module level in session_manager.py
- checkpoint: Partial — remove dead lock + thread sync subprocess in scoring
- checkpoint: Rename to advisory wrapper + validate working_dir
- checkpoint: Restore missing PII-scrubbing helpers module
- checkpoint: Validate os.getcwd() in lifespan + strengthen lite-mode test
- cleanup: Collapse MergePrimitive.merge() + break intelligence_tools.py circular import
- cli: Debug and resolve MCP server start/stop messaging issues
- Code quality improvements - type hints and style fixes
- Code_graph tool wireup + typer 0.27.1 regression + checkpoint cycle
- complexity-score: Drop complexity_weighted_avg orphan
- Correct 3 bugs blocking scripts/backfill_reflection_project.py
- Correct publisher_url docstring priority, close publisher on shutdown
- Correct import paths for auto-compaction and reflection database
- Correct test fixtures and imports for IDE tools
- Coverage parser decimals + asyncio import (checkpoint bugfix batch)
- crackerjack-fallback: Address 14 final-review issues in single consolidated patch
- Channel publisher aclose, named task, stable tests, declare httpx dep
- Dispatch git checkpoint ops via to_thread (partial)
- docs: Resolve two broken local links in PLAN_INDEX + decisions index
- Env-var gate + call-time substrate compat (S-CHANNEL-DURABLE v1.1)
- fallback: Route get_feature_flags through module attribute and cover enabled path
- Fix critical type checking errors exposed by crackerjack
- fixup! chore(discovery): audit and fill ALL_TOOLS_REGISTRY (Item 5)
- fixup! feat(akosha): include source_type in sync payload (Item 1)
- fixup! feat(metrics): expose Conscious Agent stats as Prometheus counters (Item 6)
- Hoist the publisher out of loop, settings integration, robust test task drain
- Import typing as t to resolve NameError in SessionLifecycleManager
- Improve type safety - reduce pyright errors by 77%
- Initialize reflection database before storing checkpoint
- lifespan: Credit publisher init as one cycle (HNSW hardening)
- mcp: Align Session-Buddy with streamable-http transport
- mcp: Drop spurious await on get_activity_summary
- mcp: Guard redundant signer init in lifespan wrapper
- mcp: Install bodai_events publisher before lifespan yield
- mcp: Restore blanket suppression for \_publisher.aclose()
- memory: Thread project through store_reflection + render real dates in quick_search
- Move TYPE_CHECKING-only imports to runtime scope
- multi-project: Add context column to session_links table
- multi-project: Resolve reflection_db.conn on calling thread before executor dispatch
- natural-scheduler: Align SQL queries with schema column names
- natural-scheduler: Resolve context_triggers KeyError + update stale unit test mocks
- PEP8 N806 - rename class variables from Logger/Requests to logger_class/requests_class
- quality-scorer: Read .coverage SQLite file when coverage.json absent
- quality: Add explicit float cast for type coverage
- quality: Default-missing instead of default-perfect
- quality: First-wins semantic for all four metric slots
- quality: Resolve V2 linting issues
- reflection: Use settings pattern instead of deprecated db_path kwarg
- reflection_utils: Read nested SessionBuddySettings.reflection_auto_store
- refurb: Collapse consecutive params.append into params.extend (FURB113)
- Register MCP prompts for slash command support
- Register SessionLogger in DI container to prevent checkpoint errors
- Replace all Any with t.Any and fix Logger DI reference
- Resolve Anthropic API thinking block errors and code quality issues
- Resolve critical type annotation and missing function issues
- Resolve hook failures and add coverage.json fallback
- Resolve remaining 7 unit test failures (Phase 2 Priority 2 completion)
- Resolve test infrastructure crisis - 14→0 collection errors
- Resolve two MCP tool bugs
- scheduling: Make ownership deferral explicit in cancel/execute envelope
- session-buddy: Adapters/settings.py reads paths.data_dir (nested)
- session-buddy: Add \_coerce_sidecar_meta helper for narrowing read_task_metadata
- session-buddy: Add ty ignore for optional-dep imports
- session-buddy: Advanced_features + advanced_features_v2 — 2 tests
- session-buddy: Align v2/legacy reflections schema + cache read paths
- session-buddy: Anchor load_settings() project_root at package install location
- session-buddy: App_monitor + conscious_agent — 3 tests
- session-buddy: App_monitor get_active_files naive/aware subtraction
- session-buddy: App_monitor tz-aware compare against system local time
- session-buddy: Append /mcp to the publisher default URL (Phase 2 REQ-005)
- session-buddy: Bump mcp-common floor to >=0.19.0
- session-buddy: Catch duckdb.CatalogException in advanced_search
- session-buddy: Category_evolution + context_manager — 5 tests
- session-buddy: Code_indexing + health_check integration — 5 tests
- session-buddy: Conftest-sysmodules-pollution — 9 tests + suite unblock
- session-buddy: Correct creosote exclude-deps for coredis + rich
- session-buddy: Correct relative path to mahavishnu spec in CLAUDE.md
- session-buddy: Crackerjack mocks, datetime normalization, insights trim, HttpSync non-dict result
- session-buddy: Database_pool + entity_extraction — 3 tests
- session-buddy: Datetime-tz-awareness — 6 test_parse_time_expression tests
- session-buddy: Defensive ResourceWarning + otel/test patches + logging
- session-buddy: Defensive subprocess except + recommendation tz awareness
- session-buddy: Deprecation-safe loop + symbol mapping in code-graph SQL fallback
- session-buddy: Drop aspirational tables from MEMORY_ARCHITECTURE ER diagram
- session-buddy: Drop dead QueryCacheManager.initialize call (Phase A L2-deletion residue)
- session-buddy: Drop Redis L2 from cache-tier diagram (no redis client)
- session-buddy: Duckdb-schema-missing — 1 test (duckpgq env-dependent skip)
- session-buddy: Extraction + entity + runtime_snapshots — 3 tests
- session-buddy: Fix table names in developer ARCHITECTURE ER diagram
- session-buddy: FURB123 use r.metadata.copy() instead of dict()
- session-buddy: Health_checks + llm_providers — 6 tests
- session-buddy: Import GCSStorageOneiric + if-else narrow sidecar_meta
- session-buddy: Knowledge_graph close resets conn + session_manager DI/template RuntimeError handling
- session-buddy: Mcp_server_core + server_core git session — 6 tests
- session-buddy: Metrics + optimized_examples + progressive_search — 3 tests
- session-buddy: Move sidecar_meta None-handling into \_build_task
- session-buddy: Narrow union-typed adapter dispatch + use if-expr for sidecar_meta
- session-buddy: None-coverage defence + workflow patterns outer-exception envelope
- session-buddy: Phase6 + token_optimization + edge_cases — 3 tests
- session-buddy: Point task-system spec link at canonical docs/specs path
- session-buddy: Propagate union to session adapter + use rebinding for sidecar_meta
- session-buddy: QueryCacheManager async API replaces sync bridge
- session-buddy: Raise mcp-common floor + drop local source override (PyPI 0.17.0 ships submodule)
- session-buddy: Recommendation_helpers + resource_cleanup + server — 3 tests
- session-buddy: Refine canonical diagram per wave-11 review
- session-buddy: Refresh ARCHITECTURE.md Last Updated stamp (2026-08-19)
- session-buddy: Register baseline tools in optimized server
- session-buddy: Register baseline tools via register_baseline_tools
- session-buddy: Register ReflectionDatabaseAdapterOneiric in DI container
- session-buddy: Remove duplicate session lifecycle flowchart from README
- session-buddy: Remove obsolete publisher_url field, fix nested-dict merge drift
- session-buddy: Remove orphan tool + sync profile docstring
- session-buddy: Remove unused register_baseline_tools import
- session-buddy: Remove unused ty ignore directives
- session-buddy: Rename \_\_code_ingest_file_impl to public code_ingest_file
- session-buddy: Replace 'return None' with bare 'return' in fallback stubs
- session-buddy: Replace pie chart in QUALITY_SCORING_V2 with table
- session-buddy: Replace try/except stubs with direct local definitions
- session-buddy: Resolve 11 post-ty-migration issues
- session-buddy: Resolve 7 ty type-check errors
- session-buddy: Resolve datetime-tz-awareness + advanced_search DuckDB issues
- session-buddy: Resolve session_tools, server, state_writer test failures
- session-buddy: Resolve ty comprehensive-hook failures
- session-buddy: Resolve ty errors + clean suppressions from comprehensive hook sweep
- session-buddy: Resolve ty errors across 6 batches
- session-buddy: Runtime_snapshots OneiricMCPConfig/MCPServerSettings - 1 test
- session-buddy: Server_tools + serverless + session_manager — 9 tests
- session-buddy: Shell_adapter + token_optimizer + cli — 6 tests
- session-buddy: Silence ty pre-existing errors + refurb FURB143
- session-buddy: Suppress DTZ005/BLE001 with justification comments
- session-buddy: Sync port defaults (2026-08-19)
- session-buddy: T10 review NITs — trailing newlines + ruff format cleanup
- session-buddy: T11 NIT — fix 'akgosha' typo to 'akosha' in skill body
- session-buddy: T12 visibility_public reads from sidecar metadata
- session-buddy: T2 review fixes — restore pattern-check test, correct cancelled-event docstring
- session-buddy: T4 fix round 2 — SQLModel migration for task metadata persistence
- session-buddy: T4 review — extend store_reflection metadata, fix ctx.request_state misuse
- session-buddy: T5 fix round 1 — persist full task_id in metadata for create/list round-trip
- session-buddy: T5 fix round 2 — crackerjack ty directive + trivial polish
- session-buddy: T6 fix round 1 — wire \_update_reflection to persist content + tags
- session-buddy: Test_akosha_sync_integration.py — 13 tests
- session-buddy: Test_cache_tools.py — 2 tests
- session-buddy: Test_fastmcp_migration.py — 1 test
- session-buddy: Test_git_operations.py — 2 tests
- session-buddy: Test_mcp_crackerjack_tools.py integration — 12 tests
- session-buddy: Test_quality_scoring_helpers.py — 8 tests (cache TTL tz-naive, coverage precision fallback, git RuntimeError catch, CRACKERJACK_AVAILABLE=False contract, coverage-only synthesis)
- session-buddy: Test_search_tools_extras.py — 5 tests (KeyError in \_extract_mentioned_files)
- session-buddy: Test_serverless_storage_adapter.py — 9 tests (tz-aware compare)
- session-buddy: Test_session_tools.py FastMCP 3.4 — 18 tests
- session-buddy: Test_session_workflows.py — 1 test
- session-buddy: Test_skills_tracker.py — 8 tests (sqlite3.Row.get + missing schema columns)
- session-buddy: Test_worktree_manager_v2.py — 2 tests
- session-buddy: Thread min_score/project through quick_search + search_by_concept (Phase 3)
- session-buddy: Use real mcp_common imports (no local stubs)
- session-buddy: Widen storage adapter return types + annotate sidecar_meta
- session-buddy: Wire last_error_at tracking in SignerFeedState
- session-buddy: Wire register_baseline_tools into registration system
- session: Allow external workspace paths in \_setup_working_directory
- settings: Remove dead `server_port: 3000` override
- Simplify checkpoint git commit logic - remove pre-commit hooks interference
- Single-flight coalescing on tools/call "checkpoint"
- Sync session_buddy.__version__ to installed release (0.7.4 → 0.25.7)
- test: Update 36 files
- tests: Rename shim test files to resolve pytest import collision
- tier 10: add conftest-level db_path isolation fixture
- tier 11: fix hardcoded dates and event loop staleness in tests
- tier 12: refine isolated_test_db_path fixture
- tier 13: fix broken DI fixture + worker hang/fail tests
- tier 14: route 4 DuckDB modules through get_settings() + fix telemetry test
- tier 16: fix 14 errors across 6 test files (logging, server_optimized, worktree_v2, instance_managers, query_rewriter, session_manager_high_impact, reflection_db)
- tier 17: fix get_stats key in health_checks + SSRF loopback allow
- tier 18: fix 3 more batch-isolated failures
- tier 19: fix 11 batch-isolated failures (git_operations + coverage_gaps)
- tier 20: doctor command + conftest pollution hardening + reflection shim
- tools: Add asyncio.Lock to lazy singletons + structured ImportError envelope
- ty: Widen \_build_task and \_persist_task_update to accept optional dicts
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, tests
- Update config, core, deps, tests
- Update config, core, deps, tests
- Update config, core, tests
- Update config, deps, docs, tests
- Use depends.get_sync() for synchronous DI container access in server.py
- utils: 2 worktree MCP bugs (sanitization, timeout)
- WebSocket integration tests - V4 migration foreign key bug
- Week 4 regression fixes + technical debt documentation
- Week 6 Day 1 - DI environment handling and placeholder assertion
- worktree: Harden against argument injection, resource exhaustion, info disclosure

### Removed

- Remove redundant Claude memory integration documentation

### Documentation

- Add ACB config migration summary and update README
- Add complete Session Buddy database improvements summary
- Add comprehensive ACB migration plan
- Add comprehensive ACB migration plan
- Add comprehensive code review for Week 2 Days 3-5 mcp-common integration
- Add comprehensive complexity refactoring progress tracker
- Add comprehensive crackerjack integration guide
- Add comprehensive rename summary documentation
- Add docs/assets/images/ + .scratch/ convention
- Add Phase 1 refactoring summary
- Add Phase 4 completion summary
- Add Phase 4 production monitoring and API documentation
- Add session checkpoint summary
- architectural: Fix cross-component stale path references in CLAUDE.md
- architectural: Replace phantom CLI commands in QUICKSTART.md
- architecture: Add comprehensive server.py decomposition plan
- archive: Add redirect stub at docs/CLAUDE_QWEN_CONFIG_SYNC.md
- channel-durable: Flip status to built per multi-agent review
- checkpoint: Clarify LockfileSignalSource.write() docstring
- CLAUDE.md: Cross-reference MCP backend wiring discipline (Bodai-wide)
- Cleanup and reorganize documentation structure
- Complete Phase 2.5 - ACB Graph Adapter Investigation
- Complete Phase 3 - Testing & Validation (Production Ready)
- Comprehensive test coverage analysis and improvement plan
- config: Update 4 files
- config: Update 4 files
- config: Update CHANGELOG, pyproject
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- Consolidate documentation - Phase 2.1 file migration
- core: Update 12 files
- coverage-wave1: Completion report
- Create core documentation - Phase 2.2/2.3 complete
- design: Mark SKILL_METRICS_AGGREGATION as historical; record proposed layout was not built
- design: Mark SKILL_METRICS_IMPLEMENTATION as historical; record proposed layout was not built
- docs: Update 6 files
- Drop 'publisher' qualifier from CLAUDE.md (Phase 8 T16)
- feature-tracking: Correct TOOL_REGISTRATION_GAPS (2026-09-09)
- Fix broken badge images in README + Mahavishnu typos in ARCHITECTURE
- fix: Correct cwd for uv run session-buddy server start
- frontmatter: Migrate adapter-architecture/\* docs
- frontmatter: Migrate architecture/\* docs
- frontmatter: Migrate auth/\* docs
- frontmatter: Migrate convergence-control-plane/UNIFIED_ROADMAP
- frontmatter: Migrate docs/api/ + docs/initialization/ (2 files)
- frontmatter: Migrate docs/design/ (3 files)
- frontmatter: Migrate docs/developer/ (6 files)
- frontmatter: Migrate docs/features/ (6 files)
- frontmatter: Migrate docs/integration/ (1 file)
- frontmatter: Migrate docs/migrations/ (4 files)
- frontmatter: Migrate docs/performance/ (3 files)
- frontmatter: Migrate docs/plans/ (3 files)
- frontmatter: Migrate docs/realtime/ (2 files)
- frontmatter: Migrate docs/reference/ (4 files)
- frontmatter: Migrate docs/schemas/ (2 files)
- frontmatter: Migrate docs/security/SECURITY_ARCHITECTURE.md
- frontmatter: Migrate docs/user/ (4 files)
- frontmatter: Migrate learning-pipeline/\* docs
- frontmatter: Migrate lifecycle/\* docs (incl. README)
- frontmatter: Migrate mcp-design/\* docs
- frontmatter: Migrate observability/\* docs
- frontmatter: Migrate oneiric-config/\* docs
- frontmatter: Migrate storage-consolidation/SYNC_IMPLEMENTATION
- Mark refactor plans shipped and update PLAN_INDEX
- Mark SKILL_METRICS_ARCHITECTURE as historical; sibling of unimplemented design
- mechanical: Normalize CLI form in docs/api/WEBSOCKET_API.md
- mechanical: Normalize CLI form in docs/guides/operational-modes.md
- mechanical: Normalize CLI form in docs/initialization/TAXONOMY_INITIALIZATION.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_COMPLETE.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_PLAN.md
- mechanical: Normalize CLI form in docs/reference/service-dependencies.md
- mechanical: Normalize CLI form in docs/user/CONFIGURATION.md
- mechanical: Normalize CLI form in docs/user/DEPLOYMENT.md
- mechanical: Normalize CLI form in QUALITY_TRACKING_PROPOSAL
- mechanical: Normalize CLI form to `uv run session-buddy`
- Move CLAUDE_QWEN_CONFIG_SYNC to docs/archive (rename detection)
- observability: Add Crackerjack fallback alert rules and dashboard panel
- Phase 2 Priority 1 completion summary and analysis
- Phase 3 Refactoring Complete - Summary Document
- Phase 4 Day 13 - User Documentation Complete
- Phase 4 Refactoring Complete - Summary Document
- Phase 4 Refactoring Plan - Large File Modularization
- Phase 5 Refactoring Complete - Summary Document
- Phase 5 Refactoring Plan - Advanced Feature Modularization
- phase1: Complete Phase 1 ACB foundation summary
- phase2: Add comprehensive Phase 2 progress summary
- plan: Phase 0 — session-buddy third-party notices
- plan: Quality-scoring crackerjack fallback v2 - applies 5-agent review
- plan: Quality-scoring crackerjack fallback v3 - applies 10 new Criticals from v2 review
- plan: Restructure Tasks 9/11 to remove cross-task forward reference
- plan: S-CHANNEL-DURABLE — wire channel_session_state into session-buddy (4 tasks)
- plan: V5 - record 4 brief defects fixed in Task 5 implementer commit 49af617e
- plans: Async refactor plan for checkpoint contention
- plans: Mark 2026-07-16-checkpoint-async-refactor as shipped
- plans: Tick Phase 2-4 items shipped under refactor lineage
- preflight: Record crackerjack CLI flag-to-metric mapping
- Quality-scoring crackerjack CLI fallback implementation plan
- Quality-scoring field audit implementation plan
- readme: Add Bodai Ecosystem Role section
- readme: Bump Python badge from 3.13+ to 3.14+
- Reconcile auto-checkpoint review findings
- refactor: Extract tool-registration gap acknowledgment to feature-tracking
- Refresh content of archived CLAUDE_QWEN_CONFIG_SYNC
- refresh: Bump stale Last Updated dates to 2026-09-09
- S-CHANNEL-DURABLE substrate key shape + thread_id collapse rationale
- S-CHANNEL-DURABLE wire-up spec
- session-buddy: Add .claude/decisions/deployability-discipline.md pointer
- session-buddy: Add lite-schema frontmatter to deployability-discipline.md pointer
- session-buddy: Add tool-profile rationale + CLAUDE.md subsection (W1.2 backfill)
- session-buddy: Align launcher-discovery frontmatter role with peers
- session-buddy: Apply 10 P0 doc drift fixes from 2026-08-12 audit
- session-buddy: CLAUDE.md cross-link for task system
- session-buddy: Copy validator + regenerator + schemas (P7.A seed)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix MCP-tool-hallucination audit findings (2026-08-19)
- session-buddy: Fix removed-but-referenced audit findings (2026-08-19)
- session-buddy: Mark service-dependencies ecosystem diagram as canonical
- session-buddy: Normalize loose docs/ + sub-store directories to unified frontmatter (P7.A sweep, batch 1/3)
- session-buddy: Normalize root-level + commands/ + templates/ + plugin pkg files (P7.A sweep, batch 2/3)
- session-buddy: Phase 4b launcher server-subcommand discovery (REQ-013)
- session-buddy: Refresh stale tool/line counts (2026-08-19)
- session-buddy: Skill catalog reflects T12 fix + BodaiEventsPublisher + TaskOrphanSweeper
- spec: Quality-scoring crackerjack CLI fallback design
- spec: Quality-scoring crackerjack CLI fallback design v2
- spec: Quality-scoring field audit design
- task-13: Regenerate verification numerics per reviewer (ruff/tests/orphan/coverage)
- Update comprehensive improvement plan with Phase 2 completion
- Update config, core, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update core, deps, docs
- Update core, deps, docs
- Update core, docs
- Update documentation
- Update documentation
- Update migration plan - Phase 1 complete
- Update migration plan - Phase 2 complete
- Update migration plan - Phase 4 Day 13 complete
- Update references from session-mgmt to session-buddy
- V4 - fix 4 plan-vs-reality discrepancies from Task 0 preflight
- Week 3 checkpoint report - test infrastructure restoration complete
- Week 5 testing phase complete - comprehensive summary

### Testing

- adapter: Cover vector-search project filter via VSS-enabled fixture
- Add comprehensive context manager tests (71 tests, 94.58% coverage)
- Add comprehensive health_tools tests and fix slow compaction test
- Add comprehensive tests for llm_providers.py helper functions
- Add comprehensive tests for memory_tools helper functions
- Add comprehensive tests for server.py helper functions
- Add comprehensive tests for Week 5 Day 3 modules (39 tests, 100% pass rate)
- Add comprehensive validated memory tools tests (38 tests, 80.86% coverage)
- Add knowledge graph adapter tests (27 tests, 17 passing, 52.16% coverage)
- Add knowledge_graph helper function tests (26 tests)
- Add Phase 4 analytics and integration tests
- Add WebSocket server load testing script
- channel: Rewrite durable_restart to producer-half only after consumer deletion
- checkpoint: End-to-end loop coverage + tautology fix
- checkpoint: Harden stash-spy against subcommand-position false positives
- checkpoint: Property-based keystone + stash-clobber regression + coverage gate
- Complete Week 5 Day 1 - Quality Engine & Crackerjack Tools coverage
- config: Update 4 files
- config: Update 4 files
- config: Update 5 files
- config: Update 6 files
- config: Update 6 files
- config: Update CHANGELOG, coverage, pyproject
- core: Update 9 files
- coverage: Add cli_with_modes to pytest_runtest_setup re-attach list (F13)
- coverage: Fix shared-state race in test_resolve_default_db_returns_required_database
- coverage: Fix sys.modules pollution in TestModuleSysPathBranch (F13)
- coverage: Lift admin_shell_tracking_tools to 100% line / 100% branch
- coverage: Lift akosha_tools to ≥95% line / ≥90% branch
- coverage: Lift cli_with_modes to 100% line / 100% branch
- coverage: Lift history_cache to 100% line / 100% branch
- coverage: Lift prompt_tools to ≥95% line / ≥90% branch
- coverage: Lift session_buddy.cli to 100% line / 100% branch
- coverage: Lift session_buddy.utils.scheduler.time_parser to 99% line / 95% branch
- coverage: Replace pragma-hidden helpers with explicit call-counter assertions
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- docs: Update 6 files
- docs: Update 9 files
- fallback: 7 error-path tests covering all 10 outcomes
- fallback: Concurrency test asserts module-level lock serializes
- fallback: Real-subprocess integration test (gated, importorskip)
- Fan-out coverage push to 5 modules (~10% -> 77% peak)
- Implement comprehensive logging_utils tests
- Improve test infrastructure and fix pytest 9.0+ compatibility
- integration: E2e tests for multi_project and natural_scheduling tools
- integration: Pin concurrent-checkpoint contention (RED)
- Lift causal chains to full coverage
- Lift code graph to full coverage
- Lift conversation storage coverage
- Mark DuckDB 1.5.3 bug as xfail in cascade tests
- multi-project: Round-trip e2e for 5 tools with real MultiProjectCoordinator
- Optimize test suite for speed and efficiency
- Pin SessionBuddySettings.cache_root for both classes
- pools: End-to-end integration test for pool lifecycle observability
- pools: Integration smoke for LLM-backed pool (skips if Bifrost down)
- pools: Migrate stale wrapper-format assertions to structured-dict shape
- quality-scoring: Add metrics-registry regression net
- quality: Update fixtures for default-missing semantics
- registry: Whitelist build_status as diagnostic
- Remove pre-commit hooks - crackerjack manages code quality
- scheduling: Round-trip e2e for create/list/list_due/execute with real ReminderScheduler
- session-buddy: Add __init__.py for tests/cache test package
- session-buddy: Add doc-drift CI guard (2026-08-19)
- session-buddy: Add tests for 3 uncovered adapters
- session-buddy: BodaiEventsPublisher e2e Redis round-trip
- session-buddy: Cross-namespace ACL denies sb.\* reads from akosha.\* by default
- session-buddy: Fix 2 integration test files to new nested shape
- session-buddy: Fix 6 test files with flat-shape SimpleNamespace fixtures
- session-buddy: Fix akosha_sync_integration mock to nested cloud_sync
- session-buddy: Fix akosha_tools test fixtures to nested cloud_sync shape
- session-buddy: Fix phase6 integration test to new nested shape
- session-buddy: Fix second akosha_sync_integration mock to nested cloud_sync
- session-buddy: GCSStorageOneiric round-trip via fake-gcs-server
- session-buddy: Partial Phase 5 rewrite — settings tests + conftest
- session-buddy: Per-repo baseline surface gate
- session-buddy: Phase 5 follow-up — rewrite settings tests on SessionBuddySettings
- session-buddy: Task 4 — align test fixtures to new schema contracts
- session-buddy: Update 3 test fixtures to new nested shape
- session-buddy: Update 4 test files to match Phase 3b new contract
- session-buddy: Update conversation_storage fixture to nested shape
- session_mgmt_mcp: Update 7 files
- storage: Integration smoke for fake-gcs-server backend
- test: Update 12 files
- test: Update 14 files

### Build

- deps: Drop the storage dep from runtime dependencies (Phase 8 T11)
- session-buddy: Declare coredis dep for BodaiEventsPublisher

### Internal

- Add archive/backup directories to gitignore
- Apply auto-formatting fixes from crackerjack hooks
- auth: Drop unused hashlib import
- Bump requires-python to >=3.14
- Bump version to 0.10.0
- Bump version to 0.10.1
- Bump version to 0.10.10
- Bump version to 0.10.11
- Bump version to 0.10.12
- Bump version to 0.10.2
- Bump version to 0.10.3
- Bump version to 0.10.4
- Bump version to 0.10.5
- Bump version to 0.10.6
- Bump version to 0.10.7
- Bump version to 0.10.8
- Bump version to 0.10.9
- Bump version to 0.11.0
- Bump version to 0.11.1
- Bump version to 0.12.0
- Bump version to 0.13.0
- Bump version to 0.14.0
- Bump version to 0.14.1
- Bump version to 0.14.2
- Bump version to 0.14.3
- Bump version to 0.14.4
- Bump version to 0.14.5
- Bump version to 0.14.6
- Bump version to 0.14.7
- Bump version to 0.14.8
- Bump version to 0.15.0
- Bump version to 0.16.0
- Bump version to 0.16.1
- Bump version to 0.16.2
- Bump version to 0.16.3
- Bump version to 0.16.4
- Bump version to 0.16.5
- Bump version to 0.16.6
- Bump version to 0.17.0
- Bump version to 0.18.0
- Bump version to 0.19.0
- Bump version to 0.19.1
- Bump version to 0.19.10
- Bump version to 0.19.11
- Bump version to 0.19.12
- Bump version to 0.19.13
- Bump version to 0.19.14
- Bump version to 0.19.15
- Bump version to 0.19.16
- Bump version to 0.19.17
- Bump version to 0.19.18
- Bump version to 0.19.19
- Bump version to 0.19.2
- Bump version to 0.19.20
- Bump version to 0.19.21
- Bump version to 0.19.3
- Bump version to 0.19.4
- Bump version to 0.19.5
- Bump version to 0.19.6
- Bump version to 0.19.7
- Bump version to 0.19.8
- Bump version to 0.19.9
- Bump version to 0.20.0
- Bump version to 0.21.0
- Bump version to 0.22.0
- Bump version to 0.22.1
- Bump version to 0.23.0
- Bump version to 0.24.0
- Bump version to 0.24.1
- Bump version to 0.25.0
- Bump version to 0.25.1
- Bump version to 0.25.2
- Bump version to 0.25.3
- Bump version to 0.25.4
- Bump version to 0.25.5
- Bump version to 0.25.6
- Bump version to 0.25.7
- Bump version to 0.26.0
- Bump version to 0.26.1
- Bump version to 0.26.2
- Bump version to 0.26.3
- Bump version to 0.26.4
- Bump version to 0.27.0
- Bump version to 0.27.1
- Bump version to 0.28.0
- Bump version to 0.29.0
- Bump version to 0.29.1
- Bump version to 0.29.2
- Bump version to 0.30.0
- Bump version to 0.31.0
- Bump version to 0.31.1
- Bump version to 0.31.2
- Bump version to 0.32.0
- Bump version to 0.33.0
- Bump version to 0.8.0
- Bump version to 0.9.0
- Bump version to 0.9.1
- Bump version to 0.9.2
- Bump version to 0.9.3
- Bump version to 0.9.4
- Bump version to 0.9.5
- Bump version to 0.9.6
- Bump version to 0.9.7
- Bump version to 0.9.8
- Bump version to 0.9.9
- channel: Backfill <NEW> placeholder + drop defensive hasattr guard
- coverage-wave1: Close Phase 0 — observability stack ready
- coverage-wave1: Fix F3 — restore --ignore flag in test_invocation field
- coverage-wave1: Preflight baseline failure manifest
- deps: Bump crackerjack>=0.70.0; remove duplicated validator script; fix spec frontmatter
- deps: Bump mcp-common floor to >=0.26.0,\<0.27.0 (Phase 2.5)
- deps: Bump mcp-common floor to >=0.28.0 for launcher migration (Phase 4)
- deps: Bump oneiric floor to >=0.19.1
- discovery: Audit and fill ALL_TOOLS_REGISTRY (Item 5)
- gitignore: Add .coverage\* + untrack .coverage-ratchet.json (bodai 2026-08-17)
- gitignore: Add backup file patterns to silence checkpoint tool artifacts
- gitignore: Also match .lycheecache/ directory form
- gitignore: Apply Bodai canonical snippet
- gitignore: Fix .lycheecache trailing slash; ignore .superpowers/
- gitignore: Track .worktrees/ to silence worktree add artifacts
- gitignore: Untrack .lycheecache (lychee link-checker cache)
- lint: Apply formatting fixes from ruff
- Normalize LICENSE attribution to Robert Leslie and Wedgwood Web Works
- Organize and clean up working documentation
- Organize root directory scripts and tests
- pyproject: Add [project.scripts] entry for session-buddy CLI
- reflections: Drop 4 dead insight columns + add project backfill script
- Remove .idea from git tracking, update dependencies
- Remove .superprofits/ scratch typo, add to .gitignore
- Remove dead insights pipeline (1,830 LOC) + clean up doc drift
- Remove session-buddy 1:1 wrapper slash commands
- Remove tracked .gitignore.bak.\* backups
- Remove unused ty: ignore directives from mcp/telemetry.py
- repo: Ignore coverage artifacts
- Session checkpoint - Phase 4 complete, production-ready
- Session checkpoint after Phase 4 WebSocket deployment
- session-buddy: Bump tool-config pins from 3.13 to 3.14
- session-buddy: Extend .claude/ allowlist with decisions/agents/workflows/skills
- session-buddy: Gitignore .superpowers/; archive exceptions for plans/specs
- session-buddy: Migrate [project.optional-dependencies] → [dependency-groups]
- session-buddy: Post-Task-1 review follow-ups
- session-buddy: Raise fastmcp ceiling to \<5 (Bodai Phase 3)
- session-buddy: Relocate plans to docs/plans/, specs to docs/specs/
- session-buddy: Remove 6 archived duplicate diagram blocks
- session-buddy: Remove 6 trivially-low-info diagram blocks from active docs
- session-buddy: Remove LICENSE (consolidated to root-level LICENSE)
- session-buddy: Remove stale editor backups and analysis artifacts
- session-buddy: Remove tracked CHECKPOINT file + pyscn report + extend gitignore
- session-buddy: SessionEnd hook wire-up + push governance cross-link
- session-buddy: Strip PostgreSQL + Ollama from canonical diagram
- session-buddy: Sync uv.lock to pyproject.toml (0.19.21)
- session-buddy: Ty ignore for 11 optional adapter imports
- session-buddy: Uv python pin 3.14
- session-buddy: Widen DEFAULT_SKIP_DIRS to include .crackerjack + uv
- stderr-parsing: Deprecate \_parse_stderr_metrics
- test-pass-rate: Drop orphan metric from quality_metrics
- tests: Clean up F401/F841 in test_akosha_sync_integration.py (Item C)
- Untrack and delete 55 historical *.backup/*.bak files
- Update coverage metrics to 32.6%
- Update coverage metrics to 32.7%
- Update LICENSE copyright to 2026
- Update uv.lock with ACB GitHub source

## [0.33.0] - 2026-10-09

### Added

- **BREAKING:** session-buddy: Rename BodaiCLIBase to OneiricCLIBase
- Add 10 Priority 1 security tests and fix subprocess helper bugs
- Add CheckpointOrchestrator with retry, lock, narrow exceptions
- Add CheckpointPolicy + WorkingTreeInspector
- Add code_call_chain and code_impact_analysis MCP tools
- Add the channel publisher for Phase 2 time-series publishing
- Add health check tools using mcp-common
- Add JWT authentication to Session-Buddy WebSocket
- Add MCP tool input validation for crackerjack integration
- Add OpenAI-compat BifrostClient for LLM gateway
- Add PendingCheckpoint marker + CheckpointMetrics
- Add pre_compact_sync tool for PreCompactHook integration
- Add PyCharm IDE tools for Session-Buddy
- Add session-buddy plugin manifest + namespaced commands (additive)
- Adopt coverage-ratchet at current coverage
- akosha: Include source_type in sync payload (Item 1)
- architecture: Phase 2.1 - create server decomposition skeletons
- architecture: Phase 2.2 - extract 40 utility functions to server_helpers.py
- architecture: Phase 2.3 - extract quality engine (52 functions, 1,220 LOC)
- architecture: Phase 2.4 - extract advanced features (17 MCP tools, 621 LOC)
- architecture: Phase 2.5 - extract core infrastructure (17 functions, 2 classes, 614 LOC)
- architecture: Phase 2.6 - final cleanup (215 lines saved, 35.4% reduction)
- AutoCheckpointLoop with pending-marker drain + opt-in mid-task commits
- Bodai-session-buddy-task-system skill catalog entry
- Channel_session_get_state MCP tool — read-back via from_dict
- Channel_session_get_state MCP tool — read-back via from_dict
- checkpoint: Add SnapshotCleanupTask (7-day TTL)
- checkpoint: Add stash-free SnapshotMechanism with hardened restore
- checkpoint: Add SubagentDetector with per-tree lockfile signal source
- checkpoint: Add SubagentDetector.write() + lifecycle hook + CLI + MCP tool
- checkpoint: Module re-exports + cleanup-snapshots CLI
- checkpoint: Promote PII-scrubbing helpers + migrate 5 log sites Extracts \_safe_transient_info and \_safe_error_message from orchestrator.py
- Complete Phase 1 ACB config migration
- complexity-score: Line-weighted cyclomatic average
- conscious-agent: Multi-worker lock + unconditional access log
- coverage-wave1: Regenerated backlog + end-of-wave delta (10 modules lifted)
- coverage: Batch 1a gate — 5 modules lifted, 0 new failures
- coverage: Batch 1a gate — 5 modules lifted, 0 wave-1 regressions (3 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (7 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (F13 sys.modules fix applied; 2 pre-existing flakies documented)
- coverage: Wave-1 baseline manifest + first backlog doc
- crackerjack-tools: Harden \_format_metrics_section and add unavailable banner
- crackerjack: Producer retry invokes CLI fallback on timeout
- Delegate MCP auth to mcp_common.auth, keep full backward-compat API
- fallback: \_finalize() single observability-emit point
- fallback: Helper skeleton with lock and disabled check
- fallback: Parse output, post-filter empty sections, success return
- fallback: Subprocess invocation with split timeout/cancel handlers
- fallback: Wire \_finalize and OTel span across all outcomes
- feature-flags: Add enable_crackerjack_fallback with full wiring
- Implement category evolution enhancements with temporal decay
- Implement Session-Buddy Category Evolution TODOs
- Implement V2 quality scoring algorithm
- ingesters: Claude_code_transcript ingester for LLM conversation capture
- Integrate mcp-common adapters and complete DuckPGQ knowledge graph (Week 2 Days 1-3)
- Integrate Phase 3 semantic relationship enhancement
- lint-score: Severity-tier weighting replaces issue count
- llm: Add llama_server tier; update default fallback chain to minimax→llama_server→ollama
- mcp: Add distilled_skill_health tool (Item 4 cross-component)
- mcp: Add list_worktrees, create_worktree, remove_worktree tools
- mcp: Phase 1 server-published skills (session_buddy_list_skills + session_buddy_get_skill)
- mcp: Phase 3 server-published agents (list_agents + get_agent + AgentMetadata schema)
- mcp: Phase 5 installer_cache substrate (atomic + locked marketplace cache)
- mcp: Pool_execute threads context to backend, surface backend name in envelope
- mcp: Return structured dicts from pool tool wrappers
- mcp: Thread backend, model, reflect_tasks through create_pool wrapper
- memory: Add migration --rollback and --verify-only safety nets
- memory: Add redaction library for transcript/PII scrubbing
- memory: Add v2 rewire columns, source_type CHECK, cross-tool index
- memory: Cross-tool search_by_source with source_type + project filter
- Memory_provenance table + memory_lineage MCP tool
- metrics: Expose Conscious Agent stats as Prometheus counters (Item 6)
- metrics: Register CRACKERJACK_FALLBACK\_\* counters and histogram
- Migrate launcher to mcp_common.server.launcher.launch() (Phase 4d)
- Migrate to ACB-backed cache adapters
- Oneiric secrets adapter for BifrostClient credentials
- Phase 1 Day 1 - Storage adapter foundation (ACB migration)
- Phase 2 Days 4-5 - Serverless backend consolidation (ACB migration)
- Phase 2 Priority 1 completion - add core module tests
- Phase 2 Priority 2 - comprehensive integration tests
- pools: Add backend, model, reflect_tasks params to WorkerPool
- pools: Emit channel_session_start/end events on pool lifecycle
- pools: Opt-in per-task reflection storage via reflect_tasks flag
- pools: Thread source_session_id + source_artifact_uri into task reflections
- precommit: Add Prometheus counter to channel_session_state_writer (task 145)
- profiles: Wire new register\_\*\_tools into REGISTRATION_MAP
- quality-scoring: Synthesis emits None + unavailable: True
- quality-scoring: Wire try_crackerjack_cli into consumer chain
- reflections: Add source_session_id + source_artifact_uri columns
- reflections: Idempotent backfill script for provenance columns
- reflections: Search_by_source_session MCP tool
- reflections: Store_reflection extracts provenance from provenance: tags
- Register pool tools + subagent_marker in optimized server
- Register_multi_project_tools over MultiProjectCoordinator
- Register_natural_scheduling_tools over ReminderScheduler
- Restore channel_session_get_state under canonical MCP path
- Rewire reflection adapter to v2 with redaction hook
- scripts: Coverage audit script with --self-test mode
- scripts: Deterministic backlog validator
- scripts: Wave-1 module selector + anti-target detection
- security-score: Bandit severity tiers drive the score
- security: Add OWASP Agent Memory Guard at store_reflection write path
- session-buddy: Add ecosystem_run_history MCP tool (Phase 1)
- session-buddy: Add GCSStorageOneiric to in-process storage wrapper
- session-buddy: Adopt BodaiCLIBase + real doctor/health (Phase 3 Task 4.3)
- session-buddy: Adopt MemoryCacheAdapter for query cache
- session-buddy: Bodai.apps entry-point (Phase 5.1)
- session-buddy: BodaiEventsPublisher owns Redis Streams + OTel
- session-buddy: Emit health-aggregator metrics from /health probe
- session-buddy: Expand canonical ecosystem diagram with the storage service + Oneiric
- session-buddy: Hook single-flight gate + thin-shell plugin manifest
- session-buddy: Introduce SessionBuddySettings Oneiric-shaped schema alongside legacy
- session-buddy: Migrate to mcp-common CommonMCPClient (Phase 3 REQ-004)
- session-buddy: Mirror wave-11 mermaid CI guard from crackerjack
- session-buddy: Plan 3 Tier 1 — export_markdown + lint_memory MCP tools
- session-buddy: Plan 3 Tier 1 — wire export_markdown + lint_memory into server + profiles
- session-buddy: Plan 7 Phase 2 — FastMCP 3.4 consumer bump
- session-buddy: Publish_task_event_raw + envelope-by-type lookup
- session-buddy: Register discover_tools + deprecate ping alias
- session-buddy: Register tasks_tools in REGISTRATION_MAP (final PR #1 wiring)
- session-buddy: Search_code_graph MCP tool (read-through facade over code_graphs)
- session-buddy: Single-source-of-truth version stamps via importlib.metadata
- session-buddy: Swap loader to Oneiric + reshape YAML to nested
- session-buddy: Task legacy coercion path (extracted to tasks_legacy.py with content validation)
- session-buddy: Task-event payload schemas + serializer
- session-buddy: Task-system identity derivation + rate limiter + visibility filter
- session-buddy: Task-system integration tests (authz isolation + lifecycle + legacy + size caps) + resolve pools.py merge conflict
- session-buddy: Task-system Pydantic model layer
- session-buddy: Tasks_complete (no implicit dispatch — T17 handoff is the only dispatch edge)
- session-buddy: Tasks_create tool with server-derived identity + rate limit + event emission
- session-buddy: Tasks_get + tasks_update with authz (404 on visibility, reject owner mutation) + rate limit
- session-buddy: Tasks_history with cursor pagination
- session-buddy: Tasks_list with pagination, visibility filter, include_legacy gate
- session-buddy: Tasks_search with quick_search parity (project, min_score, k)
- session-buddy: Unify /health aggregator to mcp-common contract
- session-buddy: Wire /health + get_health() through mcp_common aggregator (Phase 1.3)
- session-buddy: Wire BodaiEventsPublisher into FastMCP lifespan + /health
- session-buddy: Wire shell CLI command (Plan Task 3.1.1)
- skills-signer: Phase 1.5 ed25519 signing infrastructure
- State_writer — validate-on-write at channel event boundaries
- State_writer — validate-on-write at channel event boundaries
- storage: Default backend → gcs; add bucket-name mapping
- storage: Fake-gcs-server lifecycle scripts + 4-bucket layout
- substrate-compat: Extract stamp/calltime pattern into shared helper (task 144)
- testing: Phase 2 - expand test coverage from 5.70% to 13.86% (111 new tests)
- treesitter: Add tree-sitter integration for code analysis
- w3: Adopt security.signature action kit + add direct oneiric dep
- Week 4 Day 3 - Knowledge Graph tests + Resource cleanup fixes
- Week 4 Days 1-2 - Health checks & server_core tests complete
- Week 4 Days 3-4 - Knowledge graph + LLM provider tests complete
- Week 5 Day 2 - Session Tools & Advanced Features Testing (51 tests, 100% pass rate)
- Week 5 Day 4 complete - Multi-project and app monitoring tests
- Week 8 Day 1 - Fix test isolation with before/after cleanup pattern
- Wire CheckpointOrchestrator into session_manager with lite-mode bypass
- Wire cross-repo work accounting into checkpoint pipeline (wave-1)
- Wire the channel publisher in server startup via SESSION_BUDDY_PUBLISHER_URL
- Wire track_channel_session to record_channel_session_state
- Wire track_channel_session to record_channel_session_state
- worker: Backend protocol with PlaceholderBackend + LLMBackend

### Changed

- **BREAKING:** Rename project from session-mgmt-mcp to session-buddy
- adapter: Drop dead v1 SQL branches in conversation search
- Complete all remaining complexity refactorings (11/11 done)
- Consolidate LLMManager to delegate directly to mcp_common FallbackChain
- crackerjack: Make pure calculation helpers @staticmethod
- DI pattern refinement and resource cleanup improvements
- Increase refurb timeout in crackerjack settings
- Initial commit - Claude Session Management MCP Server
- mcp: H-6 rename list_skills → list_workflow_patterns
- Migrate serverless_mode.py to use aiocache instead of custom backends
- Modern Python style improvements (refurb FURB138, FURB107, FURB145, FURB168)
- Modernize SessionLifecycleManager DI pattern with Inject[] support
- Phase 1 quick wins - remove unused code, simplify patterns
- Phase 2 - context manager simplification across codebase
- Phase 3 Day 1 - Create reusable utility modules for code deduplication
- Phase 3 Day 2 - Refactor memory_tools.py using utility modules
- Phase 3 Day 2 - Refactor search_tools.py using utility modules
- Phase 3 Day 3 - Refactor knowledge_graph_tools.py using utility modules
- Phase 3 Day 3 - Refactor monitoring_tools.py using utility modules
- Phase 3 Day 3 - Refactor serverless_tools.py using utility modules
- Phase 3 Day 3 - Refactor validated_memory_tools.py using utility modules
- Phase 3 Day 4 - Refactor llm_tools.py using utility modules
- Phase 3 Day 4 - Refactor session_tools.py using utility modules
- Phase 3 Day 4 - Refactor team_tools.py using utility modules
- Phase 4 Day 1 - Extract crackerjack utilities for modularity
- Phase 4 Day 2 - Extract quality analysis utilities
- Phase 4 Day 3 - Extract serverless storage backends
- Phase 4 Day 4 - Extract session lifecycle utilities
- Phase 4 Day 5 - Extract LLM provider modules
- Phase 5 Category Evolution complete + Fast Hook Fixes
- Phase 5 Day 1 - Extract advanced search utilities
- Phase 5 Day 2 - Extract scheduler utilities
- Phase 5 Day 3 - Extract server core modules
- quality_utils_v2: Fix refurb and complexipy violations
- Reduce cognitive complexity in OllamaProvider and knowledge graph tools
- Reduce complexity in cleanup and search functions (17→\<15)
- Reduce complexity of highest complexity functions (26, 28 → 10-12)
- Revert "merge: batch1a module5"
- Scrub PII from error paths + bounded outer run timeout
- search: Extract category-specific tool registration helpers (Item B)
- Session Checkpoint - 2026-01-23
- Session checkpoint test
- Session-buddy (quality: 0/100) - 2026-08-04 23:02:05
- Session-buddy (quality: 0/100) - 2026-08-05 00:18:26
- Session-buddy (quality: 47/100) - 2026-08-04 01:58:34
- Session-buddy (quality: 58/100) - 2025-12-26 23:18:32
- Session-buddy (quality: 60/100) - 2026-04-21 05:11:16
- Session-buddy (quality: 60/100) - 2026-04-21 21:25:27
- Session-buddy (quality: 60/100) - 2026-06-08 09:16:30
- Session-buddy (quality: 60/100) - 2026-06-08 11:59:08
- Session-buddy (quality: 60/100) - 2026-06-08 19:04:06
- Session-buddy (quality: 61/100) - 2025-12-20 14:20:48
- Session-buddy (quality: 61/100) - 2025-12-20 14:26:34
- Session-buddy (quality: 61/100) - 2026-04-24 13:09:06
- Session-buddy (quality: 61/100) - 2026-04-24 13:17:04
- Session-buddy (quality: 61/100) - 2026-04-24 15:36:12
- Session-buddy (quality: 61/100) - 2026-04-24 15:46:45
- Session-buddy (quality: 61/100) - 2026-04-26 21:17:07
- Session-buddy (quality: 61/100) - 2026-05-22 07:57:08
- Session-buddy (quality: 61/100) - 2026-06-05 18:46:10
- Session-buddy (quality: 61/100) - 2026-06-05 18:52:49
- Session-buddy (quality: 61/100) - 2026-06-05 19:11:31
- Session-buddy (quality: 61/100) - 2026-06-05 19:22:23
- Session-buddy (quality: 61/100) - 2026-06-05 19:28:42
- Session-buddy (quality: 62/100) - 2026-04-21 06:50:45
- Session-buddy (quality: 62/100) - 2026-04-21 20:36:13
- Session-buddy (quality: 62/100) - 2026-04-21 21:01:47
- Session-buddy (quality: 62/100) - 2026-04-21 21:18:01
- Session-buddy (quality: 62/100) - 2026-04-21 21:24:17
- Session-buddy (quality: 62/100) - 2026-06-01 16:57:09
- Session-buddy (quality: 62/100) - 2026-06-01 17:08:42
- Session-buddy (quality: 62/100) - 2026-06-01 17:14:46
- Session-buddy (quality: 62/100) - 2026-06-05 12:44:47
- Session-buddy (quality: 62/100) - 2026-06-05 18:30:24
- Session-buddy (quality: 62/100) - 2026-06-08 04:19:43
- Session-buddy (quality: 62/100) - 2026-06-08 06:23:30
- Session-buddy (quality: 62/100) - 2026-06-08 08:25:02
- Session-buddy (quality: 63/100) - 2026-02-17 08:34:17
- Session-buddy (quality: 63/100) - 2026-02-17 08:52:43
- Session-buddy (quality: 63/100) - 2026-02-17 08:55:08
- Session-buddy (quality: 63/100) - 2026-02-17 08:58:00
- Session-buddy (quality: 63/100) - 2026-02-18 00:42:35
- Session-buddy (quality: 63/100) - 2026-05-22 03:51:39
- Session-buddy (quality: 63/100) - 2026-05-23 02:18:51
- Session-buddy (quality: 63/100) - 2026-05-29 03:26:56
- Session-buddy (quality: 63/100) - 2026-05-30 15:27:46
- Session-buddy (quality: 63/100) - 2026-06-01 18:49:23
- Session-buddy (quality: 63/100) - 2026-06-01 21:27:00
- Session-buddy (quality: 63/100) - 2026-06-02 04:10:50
- Session-buddy (quality: 63/100) - 2026-06-02 10:05:42
- Session-buddy (quality: 63/100) - 2026-06-08 06:35:48
- Session-buddy (quality: 64/100) - 2026-01-01 05:02:26
- Session-buddy (quality: 64/100) - 2026-01-02 05:49:47
- Session-buddy (quality: 64/100) - 2026-01-03 09:18:41
- Session-buddy (quality: 64/100) - 2026-01-04 02:02:49
- Session-buddy (quality: 64/100) - 2026-01-05 08:54:44
- Session-buddy (quality: 64/100) - 2026-03-20 08:39:33
- Session-buddy (quality: 64/100) - 2026-06-02 15:18:05
- Session-buddy (quality: 64/100) - 2026-06-06 22:19:42
- Session-buddy (quality: 64/100) - 2026-06-07 00:24:56
- Session-buddy (quality: 64/100) - 2026-06-29 13:54:09
- Session-buddy (quality: 65/100) - 2026-05-31 06:58:06
- Session-buddy (quality: 65/100) - 2026-07-13 05:42:38
- Session-buddy (quality: 66/100) - 2025-12-19 13:11:49
- Session-buddy (quality: 66/100) - 2026-01-08 03:25:05
- Session-buddy (quality: 66/100) - 2026-07-27 02:35:44
- Session-buddy (quality: 66/100) - 2026-08-03 03:08:46
- Session-buddy (quality: 67/100) - 2026-07-10 06:13:17
- Session-buddy (quality: 67/100) - 2026-07-11 01:43:47
- Session-buddy (quality: 67/100) - 2026-07-29 21:37:40
- Session-buddy (quality: 68/100) - 2026-01-11 15:59:11
- Session-buddy (quality: 68/100) - 2026-01-12 02:32:02
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100) - 2026-01-15 20:30:12
- Session-buddy (quality: 73/100) - 2026-01-16 09:04:50
- Session-buddy (quality: 73/100) - 2026-01-18 17:09:44
- Session-buddy (quality: 73/100) - 2026-01-18 21:09:16
- Session-buddy (quality: 73/100) - 2026-01-19 13:32:16
- Session-buddy (quality: 73/100) - 2026-01-20 00:41:33
- Session-buddy (quality: 75/100) - 2026-02-17 06:25:18
- Session-buddy (quality: 75/100) - 2026-02-17 07:39:00
- Session-buddy (quality: 75/100) - 2026-02-17 08:18:08
- Session-buddy (quality: 75/100) - 2026-02-17 11:27:34
- Session-buddy (quality: 75/100) - 2026-02-22 06:07:44
- Session-buddy (quality: 77/100) - 2026-07-11 01:58:29
- Session-buddy (quality: 77/100) - 2026-07-11 02:05:33
- session-buddy: Apply refurb mechanical fixes (FURB123/124/138/143/173)
- session-buddy: Bump oneiric floor to >=0.20 for OneiricCLIBase
- session-buddy: Coverage-improvement wave-1 design (v1)
- session-buddy: Coverage-improvement wave-1 design (v2)
- session-buddy: Coverage-improvement wave-1 implementation plan
- session-buddy: Cross-repo work accounting in checkpoint
- session-buddy: Cross-repo work accounting in checkpoint (v1)
- session-buddy: Cross-repo work accounting v2 (post-7-agent-review)
- session-buddy: Cross-repo work accounting v2 (post-power-trio)
- session-buddy: Cross-repo work accounting v3 (post-power-trio)
- session-buddy: Delete duplicate query_cache_l2 CREATE TABLE block
- session-buddy: Migrate production consumers to nested settings shape
- session-buddy: Phase 6 — delete SessionMgmtSettings + LLMProvidersConfig + docs cleanup
- session-buddy: Pre-existing test fix — drop stale perf test
- session-buddy: Promote schema v2, retire v1, align LLM chain, rename env vars
- session-buddy: Re-export canonical AgentMetadata/SkillMetadata aliases (Phase 10 task 4)
- session-buddy: Remove dead-on-arrival settings fields + add wiring audit script
- session-buddy: Rename CLI-side SessionBuddySettings → CLILaunchSettings
- session-buddy: Ruff-format auto-fixes from crackerjack run
- session-buddy: Use apply_tool_profile() from mcp-common 0.18.0
- session-buddy: Use bootstrap_baseline_tools from mcp-common
- session-buddy: Use path= instead of project_root= in load_settings()
- session-buddy: Use project_root= instead of path= in load_settings()
- session-buddy: Vendor ChannelSessionState locally, drop the storage fallback chain
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 01:16:15
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 03:04:03
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 22:29:21
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 23:46:29
- Session-mgmt-mcp (quality: 68/100) - 2025-11-17 00:49:01
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 10:20:15
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 21:35:03
- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 01:42:50
- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 02:50:35
- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 01:27:41
- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 12:39:57
- Session-mgmt-mcp (quality: 70/100) - 2025-10-26 22:05:19
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 04:09:46
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 19:36:53
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 04:13:30
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 06:23:49
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 08:28:52
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 12:27:17
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 13:55:51
- Session-mgmt-mcp (quality: 71/100) - 2025-10-10 05:26:31
- Session-mgmt-mcp (quality: 71/100) - 2025-10-11 07:53:57
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 02:47:23
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 12:47:38
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 13:02:12
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 16:41:30
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 21:29:16
- Session-mgmt-mcp (quality: 73/100) - 2025-09-28 14:24:52
- Session-mgmt-mcp (quality: 73/100) - 2025-09-29 03:43:29
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 00:02:01
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 23:18:55
- Session-mgmt-mcp (quality: 75/100) - 2025-11-05 19:31:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-18 16:08:50
- Session-mgmt-mcp (quality: 76/100) - 2025-09-19 10:25:31
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 21:25:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 22:48:31
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 03:05:33
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 08:48:16
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 11:58:34
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 13:33:33
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 20:47:44
- Session-mgmt-mcp (quality: 80/100) - 2025-09-08 12:47:14
- Session-mgmt-mcp (quality: 80/100) - 2025-09-09 03:39:45
- Session-mgmt-mcp (quality: 80/100) - 2025-09-10 01:53:57
- Session-mgmt-mcp (quality: 80/100) - 2025-09-10 19:47:49
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 00:17:11
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 00:48:52
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 01:07:54
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 01:14:24
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 14:46:25
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 13:31:45
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:25:53
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:38:52
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:49:58
- Session-mgmt-mcp (quality: 80/100) - 2025-09-14 22:34:27
- Session-mgmt-mcp (quality: 80/100) - 2025-09-15 19:18:59
- Session-mgmt-mcp (quality: 82/100) - 2025-09-03 19:23:19
- Session-mgmt-mcp (quality: 82/100) - 2025-09-03 23:05:32
- Session-mgmt-mcp (quality: 82/100) - 2025-09-04 07:12:20
- Session-mgmt-mcp (quality: 85/100) - 2025-09-03 13:25:47
- settings: Migrate session-buddy to OneiricMCPConfig
- Switch v2 row IDs from UUID v4 to ULID
- tier 15: allow dots in branch names; reject .. for path traversal
- Unknown (quality: 73/100) - 2025-09-25 05:20:04
- Unknown (quality: 76/100) - 2025-09-17 13:45:47
- Update config, core, deps
- Update config, core, deps
- Update config, deps
- Update config, deps
- Update config, deps
- Update core, deps
- Update dependencies
- Update dependencies
- Update dependencies
- Update dependencies
- Update dependencies
- Update depends.get() to depends.get_sync() for synchronous context

### Fixed

- adapter+schema: Repair store_reflection + fingerprint_tools for v2 rewire
- adapter: Honor project filter in search_conversations + add plan
- Add ACB_LIBRARY_MODE environment variable to crackerjack subprocess calls
- Add input length validation to multi_project_tools
- Add input validation + ownership check to natural_scheduling_tools
- Add safe JSON serialization for non-serializable objects in logging context
- Address multi-agent review findings in LLMManager consolidation
- bugfixes
- channel: Close parallel-package hazard by deleting orphan mcp_tools
- checkpoint: Add module-level 'import asyncio' to 7 files with antipattern
- checkpoint: Align narrow-exception tuple + remove catch-all + pin backoff
- checkpoint: Atomic pending-marker writes + malformed-state handling
- checkpoint: Close 2 additional C-5 str(exc) PII routes
- checkpoint: Close durability + TOCTOU + budget gaps surfaced by final review
- checkpoint: Import asyncio at module level in session_manager.py
- checkpoint: Partial — remove dead lock + thread sync subprocess in scoring
- checkpoint: Rename to advisory wrapper + validate working_dir
- checkpoint: Restore missing PII-scrubbing helpers module
- checkpoint: Validate os.getcwd() in lifespan + strengthen lite-mode test
- cleanup: Collapse MergePrimitive.merge() + break intelligence_tools.py circular import
- cli: Debug and resolve MCP server start/stop messaging issues
- Code quality improvements - type hints and style fixes
- Code_graph tool wireup + typer 0.27.1 regression + checkpoint cycle
- complexity-score: Drop complexity_weighted_avg orphan
- Correct 3 bugs blocking scripts/backfill_reflection_project.py
- Correct publisher_url docstring priority, close publisher on shutdown
- Correct import paths for auto-compaction and reflection database
- Correct test fixtures and imports for IDE tools
- Coverage parser decimals + asyncio import (checkpoint bugfix batch)
- crackerjack-fallback: Address 14 final-review issues in single consolidated patch
- Channel publisher aclose, named task, stable tests, declare httpx dep
- Dispatch git checkpoint ops via to_thread (partial)
- docs: Resolve two broken local links in PLAN_INDEX + decisions index
- Env-var gate + call-time substrate compat (S-CHANNEL-DURABLE v1.1)
- fallback: Route get_feature_flags through module attribute and cover enabled path
- Fix critical type checking errors exposed by crackerjack
- fixup! chore(discovery): audit and fill ALL_TOOLS_REGISTRY (Item 5)
- fixup! feat(akosha): include source_type in sync payload (Item 1)
- fixup! feat(metrics): expose Conscious Agent stats as Prometheus counters (Item 6)
- Hoist the publisher out of loop, settings integration, robust test task drain
- Import typing as t to resolve NameError in SessionLifecycleManager
- Improve type safety - reduce pyright errors by 77%
- Initialize reflection database before storing checkpoint
- mcp: Align Session-Buddy with streamable-http transport
- mcp: Drop spurious await on get_activity_summary
- mcp: Guard redundant signer init in lifespan wrapper
- mcp: Restore blanket suppression for \_publisher.aclose()
- memory: Thread project through store_reflection + render real dates in quick_search
- Move TYPE_CHECKING-only imports to runtime scope
- multi-project: Add context column to session_links table
- multi-project: Resolve reflection_db.conn on calling thread before executor dispatch
- natural-scheduler: Align SQL queries with schema column names
- natural-scheduler: Resolve context_triggers KeyError + update stale unit test mocks
- PEP8 N806 - rename class variables from Logger/Requests to logger_class/requests_class
- quality-scorer: Read .coverage SQLite file when coverage.json absent
- quality: Add explicit float cast for type coverage
- quality: Default-missing instead of default-perfect
- quality: First-wins semantic for all four metric slots
- quality: Resolve V2 linting issues
- reflection: Use settings pattern instead of deprecated db_path kwarg
- Register MCP prompts for slash command support
- Register SessionLogger in DI container to prevent checkpoint errors
- Replace all Any with t.Any and fix Logger DI reference
- Resolve Anthropic API thinking block errors and code quality issues
- Resolve critical type annotation and missing function issues
- Resolve hook failures and add coverage.json fallback
- Resolve remaining 7 unit test failures (Phase 2 Priority 2 completion)
- Resolve test infrastructure crisis - 14→0 collection errors
- Resolve two MCP tool bugs
- scheduling: Make ownership deferral explicit in cancel/execute envelope
- session-buddy: Adapters/settings.py reads paths.data_dir (nested)
- session-buddy: Add \_coerce_sidecar_meta helper for narrowing read_task_metadata
- session-buddy: Add ty ignore for optional-dep imports
- session-buddy: Advanced_features + advanced_features_v2 — 2 tests
- session-buddy: Align v2/legacy reflections schema + cache read paths
- session-buddy: Anchor load_settings() project_root at package install location
- session-buddy: App_monitor + conscious_agent — 3 tests
- session-buddy: App_monitor get_active_files naive/aware subtraction
- session-buddy: App_monitor tz-aware compare against system local time
- session-buddy: Append /mcp to the publisher default URL (Phase 2 REQ-005)
- session-buddy: Bump mcp-common floor to >=0.19.0
- session-buddy: Catch duckdb.CatalogException in advanced_search
- session-buddy: Category_evolution + context_manager — 5 tests
- session-buddy: Code_indexing + health_check integration — 5 tests
- session-buddy: Conftest-sysmodules-pollution — 9 tests + suite unblock
- session-buddy: Correct creosote exclude-deps for coredis + rich
- session-buddy: Correct relative path to mahavishnu spec in CLAUDE.md
- session-buddy: Crackerjack mocks, datetime normalization, insights trim, HttpSync non-dict result
- session-buddy: Database_pool + entity_extraction — 3 tests
- session-buddy: Datetime-tz-awareness — 6 test_parse_time_expression tests
- session-buddy: Defensive ResourceWarning + otel/test patches + logging
- session-buddy: Defensive subprocess except + recommendation tz awareness
- session-buddy: Deprecation-safe loop + symbol mapping in code-graph SQL fallback
- session-buddy: Drop aspirational tables from MEMORY_ARCHITECTURE ER diagram
- session-buddy: Drop dead QueryCacheManager.initialize call (Phase A L2-deletion residue)
- session-buddy: Drop Redis L2 from cache-tier diagram (no redis client)
- session-buddy: Duckdb-schema-missing — 1 test (duckpgq env-dependent skip)
- session-buddy: Extraction + entity + runtime_snapshots — 3 tests
- session-buddy: Fix table names in developer ARCHITECTURE ER diagram
- session-buddy: FURB123 use r.metadata.copy() instead of dict()
- session-buddy: Health_checks + llm_providers — 6 tests
- session-buddy: Import GCSStorageOneiric + if-else narrow sidecar_meta
- session-buddy: Knowledge_graph close resets conn + session_manager DI/template RuntimeError handling
- session-buddy: Mcp_server_core + server_core git session — 6 tests
- session-buddy: Metrics + optimized_examples + progressive_search — 3 tests
- session-buddy: Move sidecar_meta None-handling into \_build_task
- session-buddy: Narrow union-typed adapter dispatch + use if-expr for sidecar_meta
- session-buddy: None-coverage defence + workflow patterns outer-exception envelope
- session-buddy: Phase6 + token_optimization + edge_cases — 3 tests
- session-buddy: Point task-system spec link at canonical docs/specs path
- session-buddy: Propagate union to session adapter + use rebinding for sidecar_meta
- session-buddy: QueryCacheManager async API replaces sync bridge
- session-buddy: Raise mcp-common floor + drop local source override (PyPI 0.17.0 ships submodule)
- session-buddy: Recommendation_helpers + resource_cleanup + server — 3 tests
- session-buddy: Refine canonical diagram per wave-11 review
- session-buddy: Refresh ARCHITECTURE.md Last Updated stamp (2026-08-19)
- session-buddy: Register baseline tools in optimized server
- session-buddy: Register baseline tools via register_baseline_tools
- session-buddy: Register ReflectionDatabaseAdapterOneiric in DI container
- session-buddy: Remove duplicate session lifecycle flowchart from README
- session-buddy: Remove obsolete publisher_url field, fix nested-dict merge drift
- session-buddy: Remove orphan tool + sync profile docstring
- session-buddy: Remove unused register_baseline_tools import
- session-buddy: Remove unused ty ignore directives
- session-buddy: Rename \_\_code_ingest_file_impl to public code_ingest_file
- session-buddy: Replace 'return None' with bare 'return' in fallback stubs
- session-buddy: Replace pie chart in QUALITY_SCORING_V2 with table
- session-buddy: Replace try/except stubs with direct local definitions
- session-buddy: Resolve 11 post-ty-migration issues
- session-buddy: Resolve 7 ty type-check errors
- session-buddy: Resolve datetime-tz-awareness + advanced_search DuckDB issues
- session-buddy: Resolve session_tools, server, state_writer test failures
- session-buddy: Resolve ty comprehensive-hook failures
- session-buddy: Resolve ty errors + clean suppressions from comprehensive hook sweep
- session-buddy: Resolve ty errors across 6 batches
- session-buddy: Runtime_snapshots OneiricMCPConfig/MCPServerSettings - 1 test
- session-buddy: Server_tools + serverless + session_manager — 9 tests
- session-buddy: Shell_adapter + token_optimizer + cli — 6 tests
- session-buddy: Silence ty pre-existing errors + refurb FURB143
- session-buddy: Suppress DTZ005/BLE001 with justification comments
- session-buddy: Sync port defaults (2026-08-19)
- session-buddy: T10 review NITs — trailing newlines + ruff format cleanup
- session-buddy: T11 NIT — fix 'akgosha' typo to 'akosha' in skill body
- session-buddy: T12 visibility_public reads from sidecar metadata
- session-buddy: T2 review fixes — restore pattern-check test, correct cancelled-event docstring
- session-buddy: T4 fix round 2 — SQLModel migration for task metadata persistence
- session-buddy: T4 review — extend store_reflection metadata, fix ctx.request_state misuse
- session-buddy: T5 fix round 1 — persist full task_id in metadata for create/list round-trip
- session-buddy: T5 fix round 2 — crackerjack ty directive + trivial polish
- session-buddy: T6 fix round 1 — wire \_update_reflection to persist content + tags
- session-buddy: Test_akosha_sync_integration.py — 13 tests
- session-buddy: Test_cache_tools.py — 2 tests
- session-buddy: Test_fastmcp_migration.py — 1 test
- session-buddy: Test_git_operations.py — 2 tests
- session-buddy: Test_mcp_crackerjack_tools.py integration — 12 tests
- session-buddy: Test_quality_scoring_helpers.py — 8 tests (cache TTL tz-naive, coverage precision fallback, git RuntimeError catch, CRACKERJACK_AVAILABLE=False contract, coverage-only synthesis)
- session-buddy: Test_search_tools_extras.py — 5 tests (KeyError in \_extract_mentioned_files)
- session-buddy: Test_serverless_storage_adapter.py — 9 tests (tz-aware compare)
- session-buddy: Test_session_tools.py FastMCP 3.4 — 18 tests
- session-buddy: Test_session_workflows.py — 1 test
- session-buddy: Test_skills_tracker.py — 8 tests (sqlite3.Row.get + missing schema columns)
- session-buddy: Test_worktree_manager_v2.py — 2 tests
- session-buddy: Thread min_score/project through quick_search + search_by_concept (Phase 3)
- session-buddy: Use real mcp_common imports (no local stubs)
- session-buddy: Widen storage adapter return types + annotate sidecar_meta
- session-buddy: Wire last_error_at tracking in SignerFeedState
- session-buddy: Wire register_baseline_tools into registration system
- session: Allow external workspace paths in \_setup_working_directory
- settings: Remove dead `server_port: 3000` override
- Simplify checkpoint git commit logic - remove pre-commit hooks interference
- Single-flight coalescing on tools/call "checkpoint"
- Sync session_buddy.__version__ to installed release (0.7.4 → 0.25.7)
- test: Update 36 files
- tests: Rename shim test files to resolve pytest import collision
- tier 10: add conftest-level db_path isolation fixture
- tier 11: fix hardcoded dates and event loop staleness in tests
- tier 12: refine isolated_test_db_path fixture
- tier 13: fix broken DI fixture + worker hang/fail tests
- tier 14: route 4 DuckDB modules through get_settings() + fix telemetry test
- tier 16: fix 14 errors across 6 test files (logging, server_optimized, worktree_v2, instance_managers, query_rewriter, session_manager_high_impact, reflection_db)
- tier 17: fix get_stats key in health_checks + SSRF loopback allow
- tier 18: fix 3 more batch-isolated failures
- tier 19: fix 11 batch-isolated failures (git_operations + coverage_gaps)
- tier 20: doctor command + conftest pollution hardening + reflection shim
- tools: Add asyncio.Lock to lazy singletons + structured ImportError envelope
- ty: Widen \_build_task and \_persist_task_update to accept optional dicts
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, tests
- Update config, core, deps, tests
- Update config, core, deps, tests
- Update config, core, tests
- Update config, deps, docs, tests
- Use depends.get_sync() for synchronous DI container access in server.py
- utils: 2 worktree MCP bugs (sanitization, timeout)
- WebSocket integration tests - V4 migration foreign key bug
- Week 4 regression fixes + technical debt documentation
- Week 6 Day 1 - DI environment handling and placeholder assertion
- worktree: Harden against argument injection, resource exhaustion, info disclosure

### Removed

- Remove redundant Claude memory integration documentation

### Documentation

- Add ACB config migration summary and update README
- Add complete Session Buddy database improvements summary
- Add comprehensive ACB migration plan
- Add comprehensive ACB migration plan
- Add comprehensive code review for Week 2 Days 3-5 mcp-common integration
- Add comprehensive complexity refactoring progress tracker
- Add comprehensive crackerjack integration guide
- Add comprehensive rename summary documentation
- Add docs/assets/images/ + .scratch/ convention
- Add Phase 1 refactoring summary
- Add Phase 4 completion summary
- Add Phase 4 production monitoring and API documentation
- Add session checkpoint summary
- architectural: Fix cross-component stale path references in CLAUDE.md
- architectural: Replace phantom CLI commands in QUICKSTART.md
- architecture: Add comprehensive server.py decomposition plan
- archive: Add redirect stub at docs/CLAUDE_QWEN_CONFIG_SYNC.md
- channel-durable: Flip status to built per multi-agent review
- checkpoint: Clarify LockfileSignalSource.write() docstring
- CLAUDE.md: Cross-reference MCP backend wiring discipline (Bodai-wide)
- Cleanup and reorganize documentation structure
- Complete Phase 2.5 - ACB Graph Adapter Investigation
- Complete Phase 3 - Testing & Validation (Production Ready)
- Comprehensive test coverage analysis and improvement plan
- config: Update 4 files
- config: Update 4 files
- config: Update CHANGELOG, pyproject
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- Consolidate documentation - Phase 2.1 file migration
- core: Update 12 files
- coverage-wave1: Completion report
- Create core documentation - Phase 2.2/2.3 complete
- design: Mark SKILL_METRICS_AGGREGATION as historical; record proposed layout was not built
- design: Mark SKILL_METRICS_IMPLEMENTATION as historical; record proposed layout was not built
- docs: Update 6 files
- Drop 'publisher' qualifier from CLAUDE.md (Phase 8 T16)
- feature-tracking: Correct TOOL_REGISTRATION_GAPS (2026-09-09)
- Fix broken badge images in README + Mahavishnu typos in ARCHITECTURE
- fix: Correct cwd for uv run session-buddy server start
- frontmatter: Migrate adapter-architecture/\* docs
- frontmatter: Migrate architecture/\* docs
- frontmatter: Migrate auth/\* docs
- frontmatter: Migrate convergence-control-plane/UNIFIED_ROADMAP
- frontmatter: Migrate docs/api/ + docs/initialization/ (2 files)
- frontmatter: Migrate docs/design/ (3 files)
- frontmatter: Migrate docs/developer/ (6 files)
- frontmatter: Migrate docs/features/ (6 files)
- frontmatter: Migrate docs/integration/ (1 file)
- frontmatter: Migrate docs/migrations/ (4 files)
- frontmatter: Migrate docs/performance/ (3 files)
- frontmatter: Migrate docs/plans/ (3 files)
- frontmatter: Migrate docs/realtime/ (2 files)
- frontmatter: Migrate docs/reference/ (4 files)
- frontmatter: Migrate docs/schemas/ (2 files)
- frontmatter: Migrate docs/security/SECURITY_ARCHITECTURE.md
- frontmatter: Migrate docs/user/ (4 files)
- frontmatter: Migrate learning-pipeline/\* docs
- frontmatter: Migrate lifecycle/\* docs (incl. README)
- frontmatter: Migrate mcp-design/\* docs
- frontmatter: Migrate observability/\* docs
- frontmatter: Migrate oneiric-config/\* docs
- frontmatter: Migrate storage-consolidation/SYNC_IMPLEMENTATION
- Mark refactor plans shipped and update PLAN_INDEX
- Mark SKILL_METRICS_ARCHITECTURE as historical; sibling of unimplemented design
- mechanical: Normalize CLI form in docs/api/WEBSOCKET_API.md
- mechanical: Normalize CLI form in docs/guides/operational-modes.md
- mechanical: Normalize CLI form in docs/initialization/TAXONOMY_INITIALIZATION.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_COMPLETE.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_PLAN.md
- mechanical: Normalize CLI form in docs/reference/service-dependencies.md
- mechanical: Normalize CLI form in docs/user/CONFIGURATION.md
- mechanical: Normalize CLI form in docs/user/DEPLOYMENT.md
- mechanical: Normalize CLI form in QUALITY_TRACKING_PROPOSAL
- mechanical: Normalize CLI form to `uv run session-buddy`
- Move CLAUDE_QWEN_CONFIG_SYNC to docs/archive (rename detection)
- observability: Add Crackerjack fallback alert rules and dashboard panel
- Phase 2 Priority 1 completion summary and analysis
- Phase 3 Refactoring Complete - Summary Document
- Phase 4 Day 13 - User Documentation Complete
- Phase 4 Refactoring Complete - Summary Document
- Phase 4 Refactoring Plan - Large File Modularization
- Phase 5 Refactoring Complete - Summary Document
- Phase 5 Refactoring Plan - Advanced Feature Modularization
- phase1: Complete Phase 1 ACB foundation summary
- phase2: Add comprehensive Phase 2 progress summary
- plan: Phase 0 — session-buddy third-party notices
- plan: Quality-scoring crackerjack fallback v2 - applies 5-agent review
- plan: Quality-scoring crackerjack fallback v3 - applies 10 new Criticals from v2 review
- plan: Restructure Tasks 9/11 to remove cross-task forward reference
- plan: S-CHANNEL-DURABLE — wire channel_session_state into session-buddy (4 tasks)
- plan: V5 - record 4 brief defects fixed in Task 5 implementer commit 49af617e
- plans: Async refactor plan for checkpoint contention
- plans: Mark 2026-07-16-checkpoint-async-refactor as shipped
- plans: Tick Phase 2-4 items shipped under refactor lineage
- preflight: Record crackerjack CLI flag-to-metric mapping
- Quality-scoring crackerjack CLI fallback implementation plan
- Quality-scoring field audit implementation plan
- readme: Add Bodai Ecosystem Role section
- readme: Bump Python badge from 3.13+ to 3.14+
- Reconcile auto-checkpoint review findings
- refactor: Extract tool-registration gap acknowledgment to feature-tracking
- Refresh content of archived CLAUDE_QWEN_CONFIG_SYNC
- refresh: Bump stale Last Updated dates to 2026-09-09
- S-CHANNEL-DURABLE substrate key shape + thread_id collapse rationale
- S-CHANNEL-DURABLE wire-up spec
- session-buddy: Add .claude/decisions/deployability-discipline.md pointer
- session-buddy: Add lite-schema frontmatter to deployability-discipline.md pointer
- session-buddy: Add tool-profile rationale + CLAUDE.md subsection (W1.2 backfill)
- session-buddy: Align launcher-discovery frontmatter role with peers
- session-buddy: Apply 10 P0 doc drift fixes from 2026-08-12 audit
- session-buddy: CLAUDE.md cross-link for task system
- session-buddy: Copy validator + regenerator + schemas (P7.A seed)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix MCP-tool-hallucination audit findings (2026-08-19)
- session-buddy: Fix removed-but-referenced audit findings (2026-08-19)
- session-buddy: Mark service-dependencies ecosystem diagram as canonical
- session-buddy: Normalize loose docs/ + sub-store directories to unified frontmatter (P7.A sweep, batch 1/3)
- session-buddy: Normalize root-level + commands/ + templates/ + plugin pkg files (P7.A sweep, batch 2/3)
- session-buddy: Phase 4b launcher server-subcommand discovery (REQ-013)
- session-buddy: Refresh stale tool/line counts (2026-08-19)
- session-buddy: Skill catalog reflects T12 fix + BodaiEventsPublisher + TaskOrphanSweeper
- spec: Quality-scoring crackerjack CLI fallback design
- spec: Quality-scoring crackerjack CLI fallback design v2
- spec: Quality-scoring field audit design
- task-13: Regenerate verification numerics per reviewer (ruff/tests/orphan/coverage)
- Update comprehensive improvement plan with Phase 2 completion
- Update config, core, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update core, deps, docs
- Update core, deps, docs
- Update core, docs
- Update documentation
- Update documentation
- Update migration plan - Phase 1 complete
- Update migration plan - Phase 2 complete
- Update migration plan - Phase 4 Day 13 complete
- Update references from session-mgmt to session-buddy
- V4 - fix 4 plan-vs-reality discrepancies from Task 0 preflight
- Week 3 checkpoint report - test infrastructure restoration complete
- Week 5 testing phase complete - comprehensive summary

### Testing

- adapter: Cover vector-search project filter via VSS-enabled fixture
- Add comprehensive context manager tests (71 tests, 94.58% coverage)
- Add comprehensive health_tools tests and fix slow compaction test
- Add comprehensive tests for llm_providers.py helper functions
- Add comprehensive tests for memory_tools helper functions
- Add comprehensive tests for server.py helper functions
- Add comprehensive tests for Week 5 Day 3 modules (39 tests, 100% pass rate)
- Add comprehensive validated memory tools tests (38 tests, 80.86% coverage)
- Add knowledge graph adapter tests (27 tests, 17 passing, 52.16% coverage)
- Add knowledge_graph helper function tests (26 tests)
- Add Phase 4 analytics and integration tests
- Add WebSocket server load testing script
- channel: Rewrite durable_restart to producer-half only after consumer deletion
- checkpoint: End-to-end loop coverage + tautology fix
- checkpoint: Harden stash-spy against subcommand-position false positives
- checkpoint: Property-based keystone + stash-clobber regression + coverage gate
- Complete Week 5 Day 1 - Quality Engine & Crackerjack Tools coverage
- config: Update 4 files
- config: Update 4 files
- config: Update 5 files
- config: Update 6 files
- config: Update 6 files
- config: Update CHANGELOG, coverage, pyproject
- core: Update 9 files
- coverage: Add cli_with_modes to pytest_runtest_setup re-attach list (F13)
- coverage: Fix shared-state race in test_resolve_default_db_returns_required_database
- coverage: Fix sys.modules pollution in TestModuleSysPathBranch (F13)
- coverage: Lift admin_shell_tracking_tools to 100% line / 100% branch
- coverage: Lift akosha_tools to ≥95% line / ≥90% branch
- coverage: Lift cli_with_modes to 100% line / 100% branch
- coverage: Lift history_cache to 100% line / 100% branch
- coverage: Lift prompt_tools to ≥95% line / ≥90% branch
- coverage: Lift session_buddy.cli to 100% line / 100% branch
- coverage: Lift session_buddy.utils.scheduler.time_parser to 99% line / 95% branch
- coverage: Replace pragma-hidden helpers with explicit call-counter assertions
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- docs: Update 6 files
- docs: Update 9 files
- fallback: 7 error-path tests covering all 10 outcomes
- fallback: Concurrency test asserts module-level lock serializes
- fallback: Real-subprocess integration test (gated, importorskip)
- Fan-out coverage push to 5 modules (~10% -> 77% peak)
- Implement comprehensive logging_utils tests
- Improve test infrastructure and fix pytest 9.0+ compatibility
- integration: E2e tests for multi_project and natural_scheduling tools
- integration: Pin concurrent-checkpoint contention (RED)
- Lift causal chains to full coverage
- Lift code graph to full coverage
- Lift conversation storage coverage
- Mark DuckDB 1.5.3 bug as xfail in cascade tests
- multi-project: Round-trip e2e for 5 tools with real MultiProjectCoordinator
- Optimize test suite for speed and efficiency
- Pin SessionBuddySettings.cache_root for both classes
- pools: End-to-end integration test for pool lifecycle observability
- pools: Integration smoke for LLM-backed pool (skips if Bifrost down)
- pools: Migrate stale wrapper-format assertions to structured-dict shape
- quality-scoring: Add metrics-registry regression net
- quality: Update fixtures for default-missing semantics
- registry: Whitelist build_status as diagnostic
- Remove pre-commit hooks - crackerjack manages code quality
- scheduling: Round-trip e2e for create/list/list_due/execute with real ReminderScheduler
- session-buddy: Add __init__.py for tests/cache test package
- session-buddy: Add doc-drift CI guard (2026-08-19)
- session-buddy: Add tests for 3 uncovered adapters
- session-buddy: BodaiEventsPublisher e2e Redis round-trip
- session-buddy: Cross-namespace ACL denies sb.\* reads from akosha.\* by default
- session-buddy: Fix 2 integration test files to new nested shape
- session-buddy: Fix 6 test files with flat-shape SimpleNamespace fixtures
- session-buddy: Fix akosha_sync_integration mock to nested cloud_sync
- session-buddy: Fix akosha_tools test fixtures to nested cloud_sync shape
- session-buddy: Fix phase6 integration test to new nested shape
- session-buddy: Fix second akosha_sync_integration mock to nested cloud_sync
- session-buddy: GCSStorageOneiric round-trip via fake-gcs-server
- session-buddy: Partial Phase 5 rewrite — settings tests + conftest
- session-buddy: Per-repo baseline surface gate
- session-buddy: Phase 5 follow-up — rewrite settings tests on SessionBuddySettings
- session-buddy: Task 4 — align test fixtures to new schema contracts
- session-buddy: Update 3 test fixtures to new nested shape
- session-buddy: Update 4 test files to match Phase 3b new contract
- session-buddy: Update conversation_storage fixture to nested shape
- session_mgmt_mcp: Update 7 files
- storage: Integration smoke for fake-gcs-server backend
- test: Update 12 files
- test: Update 14 files

### Build

- deps: Drop the storage dep from runtime dependencies (Phase 8 T11)
- session-buddy: Declare coredis dep for BodaiEventsPublisher

### Internal

- Add archive/backup directories to gitignore
- Apply auto-formatting fixes from crackerjack hooks
- auth: Drop unused hashlib import
- Bump requires-python to >=3.14
- Bump version to 0.10.0
- Bump version to 0.10.1
- Bump version to 0.10.10
- Bump version to 0.10.11
- Bump version to 0.10.12
- Bump version to 0.10.2
- Bump version to 0.10.3
- Bump version to 0.10.4
- Bump version to 0.10.5
- Bump version to 0.10.6
- Bump version to 0.10.7
- Bump version to 0.10.8
- Bump version to 0.10.9
- Bump version to 0.11.0
- Bump version to 0.11.1
- Bump version to 0.12.0
- Bump version to 0.13.0
- Bump version to 0.14.0
- Bump version to 0.14.1
- Bump version to 0.14.2
- Bump version to 0.14.3
- Bump version to 0.14.4
- Bump version to 0.14.5
- Bump version to 0.14.6
- Bump version to 0.14.7
- Bump version to 0.14.8
- Bump version to 0.15.0
- Bump version to 0.16.0
- Bump version to 0.16.1
- Bump version to 0.16.2
- Bump version to 0.16.3
- Bump version to 0.16.4
- Bump version to 0.16.5
- Bump version to 0.16.6
- Bump version to 0.17.0
- Bump version to 0.18.0
- Bump version to 0.19.0
- Bump version to 0.19.1
- Bump version to 0.19.10
- Bump version to 0.19.11
- Bump version to 0.19.12
- Bump version to 0.19.13
- Bump version to 0.19.14
- Bump version to 0.19.15
- Bump version to 0.19.16
- Bump version to 0.19.17
- Bump version to 0.19.18
- Bump version to 0.19.19
- Bump version to 0.19.2
- Bump version to 0.19.20
- Bump version to 0.19.21
- Bump version to 0.19.3
- Bump version to 0.19.4
- Bump version to 0.19.5
- Bump version to 0.19.6
- Bump version to 0.19.7
- Bump version to 0.19.8
- Bump version to 0.19.9
- Bump version to 0.20.0
- Bump version to 0.21.0
- Bump version to 0.22.0
- Bump version to 0.22.1
- Bump version to 0.23.0
- Bump version to 0.24.0
- Bump version to 0.24.1
- Bump version to 0.25.0
- Bump version to 0.25.1
- Bump version to 0.25.2
- Bump version to 0.25.3
- Bump version to 0.25.4
- Bump version to 0.25.5
- Bump version to 0.25.6
- Bump version to 0.25.7
- Bump version to 0.26.0
- Bump version to 0.26.1
- Bump version to 0.26.2
- Bump version to 0.26.3
- Bump version to 0.26.4
- Bump version to 0.27.0
- Bump version to 0.27.1
- Bump version to 0.28.0
- Bump version to 0.29.0
- Bump version to 0.29.1
- Bump version to 0.29.2
- Bump version to 0.30.0
- Bump version to 0.31.0
- Bump version to 0.31.1
- Bump version to 0.31.2
- Bump version to 0.32.0
- Bump version to 0.8.0
- Bump version to 0.9.0
- Bump version to 0.9.1
- Bump version to 0.9.2
- Bump version to 0.9.3
- Bump version to 0.9.4
- Bump version to 0.9.5
- Bump version to 0.9.6
- Bump version to 0.9.7
- Bump version to 0.9.8
- Bump version to 0.9.9
- channel: Backfill <NEW> placeholder + drop defensive hasattr guard
- coverage-wave1: Close Phase 0 — observability stack ready
- coverage-wave1: Fix F3 — restore --ignore flag in test_invocation field
- coverage-wave1: Preflight baseline failure manifest
- deps: Bump crackerjack>=0.70.0; remove duplicated validator script; fix spec frontmatter
- deps: Bump mcp-common floor to >=0.26.0,\<0.27.0 (Phase 2.5)
- deps: Bump mcp-common floor to >=0.28.0 for launcher migration (Phase 4)
- deps: Bump oneiric floor to >=0.19.1
- discovery: Audit and fill ALL_TOOLS_REGISTRY (Item 5)
- gitignore: Add .coverage\* + untrack .coverage-ratchet.json (bodai 2026-08-17)
- gitignore: Add backup file patterns to silence checkpoint tool artifacts
- gitignore: Also match .lycheecache/ directory form
- gitignore: Apply Bodai canonical snippet
- gitignore: Fix .lycheecache trailing slash; ignore .superpowers/
- gitignore: Track .worktrees/ to silence worktree add artifacts
- gitignore: Untrack .lycheecache (lychee link-checker cache)
- lint: Apply formatting fixes from ruff
- Normalize LICENSE attribution to Robert Leslie and Wedgwood Web Works
- Organize and clean up working documentation
- Organize root directory scripts and tests
- pyproject: Add [project.scripts] entry for session-buddy CLI
- reflections: Drop 4 dead insight columns + add project backfill script
- Remove .idea from git tracking, update dependencies
- Remove .superprofits/ scratch typo, add to .gitignore
- Remove dead insights pipeline (1,830 LOC) + clean up doc drift
- Remove tracked .gitignore.bak.\* backups
- Remove unused ty: ignore directives from mcp/telemetry.py
- repo: Ignore coverage artifacts
- Session checkpoint - Phase 4 complete, production-ready
- Session checkpoint after Phase 4 WebSocket deployment
- session-buddy: Bump tool-config pins from 3.13 to 3.14
- session-buddy: Extend .claude/ allowlist with decisions/agents/workflows/skills
- session-buddy: Gitignore .superpowers/; archive exceptions for plans/specs
- session-buddy: Migrate [project.optional-dependencies] → [dependency-groups]
- session-buddy: Post-Task-1 review follow-ups
- session-buddy: Raise fastmcp ceiling to \<5 (Bodai Phase 3)
- session-buddy: Relocate plans to docs/plans/, specs to docs/specs/
- session-buddy: Remove 6 archived duplicate diagram blocks
- session-buddy: Remove 6 trivially-low-info diagram blocks from active docs
- session-buddy: Remove LICENSE (consolidated to root-level LICENSE)
- session-buddy: Remove stale editor backups and analysis artifacts
- session-buddy: Remove tracked CHECKPOINT file + pyscn report + extend gitignore
- session-buddy: SessionEnd hook wire-up + push governance cross-link
- session-buddy: Strip PostgreSQL + Ollama from canonical diagram
- session-buddy: Sync uv.lock to pyproject.toml (0.19.21)
- session-buddy: Ty ignore for 11 optional adapter imports
- session-buddy: Uv python pin 3.14
- session-buddy: Widen DEFAULT_SKIP_DIRS to include .crackerjack + uv
- stderr-parsing: Deprecate \_parse_stderr_metrics
- test-pass-rate: Drop orphan metric from quality_metrics
- tests: Clean up F401/F841 in test_akosha_sync_integration.py (Item C)
- Untrack and delete 55 historical *.backup/*.bak files
- Update coverage metrics to 32.6%
- Update coverage metrics to 32.7%
- Update LICENSE copyright to 2026
- Update uv.lock with ACB GitHub source

## [0.32.0] - 2026-10-05

### Added

- session-buddy: Introduce SessionBuddySettings Oneiric-shaped schema alongside legacy
- session-buddy: Swap loader to Oneiric + reshape YAML to nested

### Changed

- session-buddy: Migrate production consumers to nested settings shape
- session-buddy: Phase 6 — delete SessionMgmtSettings + LLMProvidersConfig + docs cleanup
- session-buddy: Pre-existing test fix — drop stale perf test
- session-buddy: Promote schema v2, retire v1, align LLM chain, rename env vars
- session-buddy: Rename CLI-side SessionBuddySettings → CLILaunchSettings

### Fixed

- session-buddy: Adapters/settings.py reads paths.data_dir (nested)
- session-buddy: Point task-system spec link at canonical docs/specs path
- session-buddy: Remove obsolete publisher_url field, fix nested-dict merge drift

### Testing

- session-buddy: Fix 2 integration test files to new nested shape
- session-buddy: Fix 6 test files with flat-shape SimpleNamespace fixtures
- session-buddy: Fix akosha_sync_integration mock to nested cloud_sync
- session-buddy: Fix akosha_tools test fixtures to nested cloud_sync shape
- session-buddy: Fix phase6 integration test to new nested shape
- session-buddy: Fix second akosha_sync_integration mock to nested cloud_sync
- session-buddy: Partial Phase 5 rewrite — settings tests + conftest
- session-buddy: Phase 5 follow-up — rewrite settings tests on SessionBuddySettings
- session-buddy: Update 3 test fixtures to new nested shape
- session-buddy: Update 4 test files to match Phase 3b new contract
- session-buddy: Update conversation_storage fixture to nested shape

## [0.31.1] - 2026-10-03

### Added

- **BREAKING:** session-buddy: Rename BodaiCLIBase to OneiricCLIBase
- Add 10 Priority 1 security tests and fix subprocess helper bugs
- Add CheckpointOrchestrator with retry, lock, narrow exceptions
- Add CheckpointPolicy + WorkingTreeInspector
- Add code_call_chain and code_impact_analysis MCP tools
- Add the channel publisher for Phase 2 time-series publishing
- Add health check tools using mcp-common
- Add JWT authentication to Session-Buddy WebSocket
- Add MCP tool input validation for crackerjack integration
- Add OpenAI-compat BifrostClient for LLM gateway
- Add PendingCheckpoint marker + CheckpointMetrics
- Add pre_compact_sync tool for PreCompactHook integration
- Add PyCharm IDE tools for Session-Buddy
- Add session-buddy plugin manifest + namespaced commands (additive)
- Adopt coverage-ratchet at current coverage
- akosha: Include source_type in sync payload (Item 1)
- architecture: Phase 2.1 - create server decomposition skeletons
- architecture: Phase 2.2 - extract 40 utility functions to server_helpers.py
- architecture: Phase 2.3 - extract quality engine (52 functions, 1,220 LOC)
- architecture: Phase 2.4 - extract advanced features (17 MCP tools, 621 LOC)
- architecture: Phase 2.5 - extract core infrastructure (17 functions, 2 classes, 614 LOC)
- architecture: Phase 2.6 - final cleanup (215 lines saved, 35.4% reduction)
- AutoCheckpointLoop with pending-marker drain + opt-in mid-task commits
- Bodai-session-buddy-task-system skill catalog entry
- Channel_session_get_state MCP tool — read-back via from_dict
- Channel_session_get_state MCP tool — read-back via from_dict
- checkpoint: Add SnapshotCleanupTask (7-day TTL)
- checkpoint: Add stash-free SnapshotMechanism with hardened restore
- checkpoint: Add SubagentDetector with per-tree lockfile signal source
- checkpoint: Add SubagentDetector.write() + lifecycle hook + CLI + MCP tool
- checkpoint: Module re-exports + cleanup-snapshots CLI
- checkpoint: Promote PII-scrubbing helpers + migrate 5 log sites Extracts \_safe_transient_info and \_safe_error_message from orchestrator.py
- Complete Phase 1 ACB config migration
- complexity-score: Line-weighted cyclomatic average
- conscious-agent: Multi-worker lock + unconditional access log
- coverage-wave1: Regenerated backlog + end-of-wave delta (10 modules lifted)
- coverage: Batch 1a gate — 5 modules lifted, 0 new failures
- coverage: Batch 1a gate — 5 modules lifted, 0 wave-1 regressions (3 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (7 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (F13 sys.modules fix applied; 2 pre-existing flakies documented)
- coverage: Wave-1 baseline manifest + first backlog doc
- crackerjack-tools: Harden \_format_metrics_section and add unavailable banner
- crackerjack: Producer retry invokes CLI fallback on timeout
- Delegate MCP auth to mcp_common.auth, keep full backward-compat API
- fallback: \_finalize() single observability-emit point
- fallback: Helper skeleton with lock and disabled check
- fallback: Parse output, post-filter empty sections, success return
- fallback: Subprocess invocation with split timeout/cancel handlers
- fallback: Wire \_finalize and OTel span across all outcomes
- feature-flags: Add enable_crackerjack_fallback with full wiring
- Implement category evolution enhancements with temporal decay
- Implement Session-Buddy Category Evolution TODOs
- Implement V2 quality scoring algorithm
- ingesters: Claude_code_transcript ingester for LLM conversation capture
- Integrate mcp-common adapters and complete DuckPGQ knowledge graph (Week 2 Days 1-3)
- Integrate Phase 3 semantic relationship enhancement
- lint-score: Severity-tier weighting replaces issue count
- llm: Add llama_server tier; update default fallback chain to minimax→llama_server→ollama
- mcp: Add distilled_skill_health tool (Item 4 cross-component)
- mcp: Add list_worktrees, create_worktree, remove_worktree tools
- mcp: Phase 1 server-published skills (session_buddy_list_skills + session_buddy_get_skill)
- mcp: Phase 3 server-published agents (list_agents + get_agent + AgentMetadata schema)
- mcp: Phase 5 installer_cache substrate (atomic + locked marketplace cache)
- mcp: Pool_execute threads context to backend, surface backend name in envelope
- mcp: Return structured dicts from pool tool wrappers
- mcp: Thread backend, model, reflect_tasks through create_pool wrapper
- memory: Add migration --rollback and --verify-only safety nets
- memory: Add redaction library for transcript/PII scrubbing
- memory: Add v2 rewire columns, source_type CHECK, cross-tool index
- memory: Cross-tool search_by_source with source_type + project filter
- Memory_provenance table + memory_lineage MCP tool
- metrics: Expose Conscious Agent stats as Prometheus counters (Item 6)
- metrics: Register CRACKERJACK_FALLBACK\_\* counters and histogram
- Migrate launcher to mcp_common.server.launcher.launch() (Phase 4d)
- Migrate to ACB-backed cache adapters
- Oneiric secrets adapter for BifrostClient credentials
- Phase 1 Day 1 - Storage adapter foundation (ACB migration)
- Phase 2 Days 4-5 - Serverless backend consolidation (ACB migration)
- Phase 2 Priority 1 completion - add core module tests
- Phase 2 Priority 2 - comprehensive integration tests
- pools: Add backend, model, reflect_tasks params to WorkerPool
- pools: Emit channel_session_start/end events on pool lifecycle
- pools: Opt-in per-task reflection storage via reflect_tasks flag
- pools: Thread source_session_id + source_artifact_uri into task reflections
- precommit: Add Prometheus counter to channel_session_state_writer (task 145)
- profiles: Wire new register\_\*\_tools into REGISTRATION_MAP
- quality-scoring: Synthesis emits None + unavailable: True
- quality-scoring: Wire try_crackerjack_cli into consumer chain
- reflections: Add source_session_id + source_artifact_uri columns
- reflections: Idempotent backfill script for provenance columns
- reflections: Search_by_source_session MCP tool
- reflections: Store_reflection extracts provenance from provenance: tags
- Register pool tools + subagent_marker in optimized server
- Register_multi_project_tools over MultiProjectCoordinator
- Register_natural_scheduling_tools over ReminderScheduler
- Restore channel_session_get_state under canonical MCP path
- Rewire reflection adapter to v2 with redaction hook
- scripts: Coverage audit script with --self-test mode
- scripts: Deterministic backlog validator
- scripts: Wave-1 module selector + anti-target detection
- security-score: Bandit severity tiers drive the score
- security: Add OWASP Agent Memory Guard at store_reflection write path
- session-buddy: Add ecosystem_run_history MCP tool (Phase 1)
- session-buddy: Add GCSStorageOneiric to in-process storage wrapper
- session-buddy: Adopt BodaiCLIBase + real doctor/health (Phase 3 Task 4.3)
- session-buddy: Adopt MemoryCacheAdapter for query cache
- session-buddy: Bodai.apps entry-point (Phase 5.1)
- session-buddy: BodaiEventsPublisher owns Redis Streams + OTel
- session-buddy: Emit health-aggregator metrics from /health probe
- session-buddy: Expand canonical ecosystem diagram with the storage service + Oneiric
- session-buddy: Hook single-flight gate + thin-shell plugin manifest
- session-buddy: Migrate to mcp-common CommonMCPClient (Phase 3 REQ-004)
- session-buddy: Mirror wave-11 mermaid CI guard from crackerjack
- session-buddy: Plan 3 Tier 1 — export_markdown + lint_memory MCP tools
- session-buddy: Plan 3 Tier 1 — wire export_markdown + lint_memory into server + profiles
- session-buddy: Plan 7 Phase 2 — FastMCP 3.4 consumer bump
- session-buddy: Publish_task_event_raw + envelope-by-type lookup
- session-buddy: Register discover_tools + deprecate ping alias
- session-buddy: Register tasks_tools in REGISTRATION_MAP (final PR #1 wiring)
- session-buddy: Search_code_graph MCP tool (read-through facade over code_graphs)
- session-buddy: Single-source-of-truth version stamps via importlib.metadata
- session-buddy: Task legacy coercion path (extracted to tasks_legacy.py with content validation)
- session-buddy: Task-event payload schemas + serializer
- session-buddy: Task-system identity derivation + rate limiter + visibility filter
- session-buddy: Task-system integration tests (authz isolation + lifecycle + legacy + size caps) + resolve pools.py merge conflict
- session-buddy: Task-system Pydantic model layer
- session-buddy: Tasks_complete (no implicit dispatch — T17 handoff is the only dispatch edge)
- session-buddy: Tasks_create tool with server-derived identity + rate limit + event emission
- session-buddy: Tasks_get + tasks_update with authz (404 on visibility, reject owner mutation) + rate limit
- session-buddy: Tasks_history with cursor pagination
- session-buddy: Tasks_list with pagination, visibility filter, include_legacy gate
- session-buddy: Tasks_search with quick_search parity (project, min_score, k)
- session-buddy: Unify /health aggregator to mcp-common contract
- session-buddy: Wire BodaiEventsPublisher into FastMCP lifespan + /health
- session-buddy: Wire shell CLI command (Plan Task 3.1.1)
- skills-signer: Phase 1.5 ed25519 signing infrastructure
- State_writer — validate-on-write at channel event boundaries
- State_writer — validate-on-write at channel event boundaries
- storage: Default backend → gcs; add bucket-name mapping
- storage: Fake-gcs-server lifecycle scripts + 4-bucket layout
- substrate-compat: Extract stamp/calltime pattern into shared helper (task 144)
- testing: Phase 2 - expand test coverage from 5.70% to 13.86% (111 new tests)
- treesitter: Add tree-sitter integration for code analysis
- w3: Adopt security.signature action kit + add direct oneiric dep
- Week 4 Day 3 - Knowledge Graph tests + Resource cleanup fixes
- Week 4 Days 1-2 - Health checks & server_core tests complete
- Week 4 Days 3-4 - Knowledge graph + LLM provider tests complete
- Week 5 Day 2 - Session Tools & Advanced Features Testing (51 tests, 100% pass rate)
- Week 5 Day 4 complete - Multi-project and app monitoring tests
- Week 8 Day 1 - Fix test isolation with before/after cleanup pattern
- Wire CheckpointOrchestrator into session_manager with lite-mode bypass
- Wire cross-repo work accounting into checkpoint pipeline (wave-1)
- Wire the channel publisher in server startup via SESSION_BUDDY_PUBLISHER_URL
- Wire track_channel_session to record_channel_session_state
- Wire track_channel_session to record_channel_session_state
- worker: Backend protocol with PlaceholderBackend + LLMBackend

### Changed

- **BREAKING:** Rename project from session-mgmt-mcp to session-buddy
- adapter: Drop dead v1 SQL branches in conversation search
- Complete all remaining complexity refactorings (11/11 done)
- Consolidate LLMManager to delegate directly to mcp_common FallbackChain
- crackerjack: Make pure calculation helpers @staticmethod
- DI pattern refinement and resource cleanup improvements
- Increase refurb timeout in crackerjack settings
- Initial commit - Claude Session Management MCP Server
- mcp: H-6 rename list_skills → list_workflow_patterns
- Migrate serverless_mode.py to use aiocache instead of custom backends
- Modern Python style improvements (refurb FURB138, FURB107, FURB145, FURB168)
- Modernize SessionLifecycleManager DI pattern with Inject[] support
- Phase 1 quick wins - remove unused code, simplify patterns
- Phase 2 - context manager simplification across codebase
- Phase 3 Day 1 - Create reusable utility modules for code deduplication
- Phase 3 Day 2 - Refactor memory_tools.py using utility modules
- Phase 3 Day 2 - Refactor search_tools.py using utility modules
- Phase 3 Day 3 - Refactor knowledge_graph_tools.py using utility modules
- Phase 3 Day 3 - Refactor monitoring_tools.py using utility modules
- Phase 3 Day 3 - Refactor serverless_tools.py using utility modules
- Phase 3 Day 3 - Refactor validated_memory_tools.py using utility modules
- Phase 3 Day 4 - Refactor llm_tools.py using utility modules
- Phase 3 Day 4 - Refactor session_tools.py using utility modules
- Phase 3 Day 4 - Refactor team_tools.py using utility modules
- Phase 4 Day 1 - Extract crackerjack utilities for modularity
- Phase 4 Day 2 - Extract quality analysis utilities
- Phase 4 Day 3 - Extract serverless storage backends
- Phase 4 Day 4 - Extract session lifecycle utilities
- Phase 4 Day 5 - Extract LLM provider modules
- Phase 5 Category Evolution complete + Fast Hook Fixes
- Phase 5 Day 1 - Extract advanced search utilities
- Phase 5 Day 2 - Extract scheduler utilities
- Phase 5 Day 3 - Extract server core modules
- quality_utils_v2: Fix refurb and complexipy violations
- Reduce cognitive complexity in OllamaProvider and knowledge graph tools
- Reduce complexity in cleanup and search functions (17→\<15)
- Reduce complexity of highest complexity functions (26, 28 → 10-12)
- Revert "merge: batch1a module5"
- Scrub PII from error paths + bounded outer run timeout
- search: Extract category-specific tool registration helpers (Item B)
- Session checkpoint - 2025-09-01 00:56:39
- Session checkpoint - 2025-09-01 03:38:21
- Session checkpoint - 2025-09-01 04:11:39
- Session checkpoint - 2025-09-01 04:31:48
- Session checkpoint - 2025-09-01 04:50:50
- Session checkpoint - 2025-09-01 04:56:38
- Session checkpoint - 2025-09-01 11:59:24
- Session Checkpoint - 2026-01-23
- Session checkpoint test
- Session-buddy (quality: 0/100) - 2026-08-04 23:02:05
- Session-buddy (quality: 0/100) - 2026-08-05 00:18:26
- Session-buddy (quality: 47/100) - 2026-08-04 01:58:34
- Session-buddy (quality: 58/100) - 2025-12-26 23:18:32
- Session-buddy (quality: 60/100) - 2026-04-21 05:11:16
- Session-buddy (quality: 60/100) - 2026-04-21 21:25:27
- Session-buddy (quality: 60/100) - 2026-06-08 09:16:30
- Session-buddy (quality: 60/100) - 2026-06-08 11:59:08
- Session-buddy (quality: 60/100) - 2026-06-08 19:04:06
- Session-buddy (quality: 61/100) - 2025-12-20 14:20:48
- Session-buddy (quality: 61/100) - 2025-12-20 14:26:34
- Session-buddy (quality: 61/100) - 2026-04-24 13:09:06
- Session-buddy (quality: 61/100) - 2026-04-24 13:17:04
- Session-buddy (quality: 61/100) - 2026-04-24 15:36:12
- Session-buddy (quality: 61/100) - 2026-04-24 15:46:45
- Session-buddy (quality: 61/100) - 2026-04-26 21:17:07
- Session-buddy (quality: 61/100) - 2026-05-22 07:57:08
- Session-buddy (quality: 61/100) - 2026-06-05 18:46:10
- Session-buddy (quality: 61/100) - 2026-06-05 18:52:49
- Session-buddy (quality: 61/100) - 2026-06-05 19:11:31
- Session-buddy (quality: 61/100) - 2026-06-05 19:22:23
- Session-buddy (quality: 61/100) - 2026-06-05 19:28:42
- Session-buddy (quality: 62/100) - 2026-04-21 06:50:45
- Session-buddy (quality: 62/100) - 2026-04-21 20:36:13
- Session-buddy (quality: 62/100) - 2026-04-21 21:01:47
- Session-buddy (quality: 62/100) - 2026-04-21 21:18:01
- Session-buddy (quality: 62/100) - 2026-04-21 21:24:17
- Session-buddy (quality: 62/100) - 2026-06-01 16:57:09
- Session-buddy (quality: 62/100) - 2026-06-01 17:08:42
- Session-buddy (quality: 62/100) - 2026-06-01 17:14:46
- Session-buddy (quality: 62/100) - 2026-06-05 12:44:47
- Session-buddy (quality: 62/100) - 2026-06-05 18:30:24
- Session-buddy (quality: 62/100) - 2026-06-08 04:19:43
- Session-buddy (quality: 62/100) - 2026-06-08 06:23:30
- Session-buddy (quality: 62/100) - 2026-06-08 08:25:02
- Session-buddy (quality: 63/100) - 2026-02-17 08:34:17
- Session-buddy (quality: 63/100) - 2026-02-17 08:52:43
- Session-buddy (quality: 63/100) - 2026-02-17 08:55:08
- Session-buddy (quality: 63/100) - 2026-02-17 08:58:00
- Session-buddy (quality: 63/100) - 2026-02-18 00:42:35
- Session-buddy (quality: 63/100) - 2026-05-22 03:51:39
- Session-buddy (quality: 63/100) - 2026-05-23 02:18:51
- Session-buddy (quality: 63/100) - 2026-05-29 03:26:56
- Session-buddy (quality: 63/100) - 2026-05-30 15:27:46
- Session-buddy (quality: 63/100) - 2026-06-01 18:49:23
- Session-buddy (quality: 63/100) - 2026-06-01 21:27:00
- Session-buddy (quality: 63/100) - 2026-06-02 04:10:50
- Session-buddy (quality: 63/100) - 2026-06-02 10:05:42
- Session-buddy (quality: 63/100) - 2026-06-08 06:35:48
- Session-buddy (quality: 64/100) - 2026-01-01 05:02:26
- Session-buddy (quality: 64/100) - 2026-01-02 05:49:47
- Session-buddy (quality: 64/100) - 2026-01-03 09:18:41
- Session-buddy (quality: 64/100) - 2026-01-04 02:02:49
- Session-buddy (quality: 64/100) - 2026-01-05 08:54:44
- Session-buddy (quality: 64/100) - 2026-03-20 08:39:33
- Session-buddy (quality: 64/100) - 2026-06-02 15:18:05
- Session-buddy (quality: 64/100) - 2026-06-06 22:19:42
- Session-buddy (quality: 64/100) - 2026-06-07 00:24:56
- Session-buddy (quality: 64/100) - 2026-06-29 13:54:09
- Session-buddy (quality: 65/100) - 2026-05-31 06:58:06
- Session-buddy (quality: 65/100) - 2026-07-13 05:42:38
- Session-buddy (quality: 66/100) - 2025-12-19 13:11:49
- Session-buddy (quality: 66/100) - 2026-01-08 03:25:05
- Session-buddy (quality: 66/100) - 2026-07-27 02:35:44
- Session-buddy (quality: 66/100) - 2026-08-03 03:08:46
- Session-buddy (quality: 67/100) - 2026-07-10 06:13:17
- Session-buddy (quality: 67/100) - 2026-07-11 01:43:47
- Session-buddy (quality: 67/100) - 2026-07-29 21:37:40
- Session-buddy (quality: 68/100) - 2026-01-11 15:59:11
- Session-buddy (quality: 68/100) - 2026-01-12 02:32:02
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100) - 2026-01-15 20:30:12
- Session-buddy (quality: 73/100) - 2026-01-16 09:04:50
- Session-buddy (quality: 73/100) - 2026-01-18 17:09:44
- Session-buddy (quality: 73/100) - 2026-01-18 21:09:16
- Session-buddy (quality: 73/100) - 2026-01-19 13:32:16
- Session-buddy (quality: 73/100) - 2026-01-20 00:41:33
- Session-buddy (quality: 75/100) - 2026-02-17 06:25:18
- Session-buddy (quality: 75/100) - 2026-02-17 07:39:00
- Session-buddy (quality: 75/100) - 2026-02-17 08:18:08
- Session-buddy (quality: 75/100) - 2026-02-17 11:27:34
- Session-buddy (quality: 75/100) - 2026-02-22 06:07:44
- Session-buddy (quality: 77/100) - 2026-07-11 01:58:29
- Session-buddy (quality: 77/100) - 2026-07-11 02:05:33
- session-buddy: Apply refurb mechanical fixes (FURB123/124/138/143/173)
- session-buddy: Bump oneiric floor to >=0.20 for OneiricCLIBase
- session-buddy: Coverage-improvement wave-1 design (v1)
- session-buddy: Coverage-improvement wave-1 design (v2)
- session-buddy: Coverage-improvement wave-1 implementation plan
- session-buddy: Cross-repo work accounting in checkpoint
- session-buddy: Cross-repo work accounting in checkpoint (v1)
- session-buddy: Cross-repo work accounting v2 (post-7-agent-review)
- session-buddy: Cross-repo work accounting v2 (post-power-trio)
- session-buddy: Cross-repo work accounting v3 (post-power-trio)
- session-buddy: Delete duplicate query_cache_l2 CREATE TABLE block
- session-buddy: Re-export canonical AgentMetadata/SkillMetadata aliases (Phase 10 task 4)
- session-buddy: Remove dead-on-arrival settings fields + add wiring audit script
- session-buddy: Ruff-format auto-fixes from crackerjack run
- session-buddy: Use apply_tool_profile() from mcp-common 0.18.0
- session-buddy: Use bootstrap_baseline_tools from mcp-common
- session-buddy: Use path= instead of project_root= in load_settings()
- session-buddy: Use project_root= instead of path= in load_settings()
- session-buddy: Vendor ChannelSessionState locally, drop the storage fallback chain
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 01:16:15
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 03:04:03
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 22:29:21
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 23:46:29
- Session-mgmt-mcp (quality: 68/100) - 2025-11-17 00:49:01
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 10:20:15
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 21:35:03
- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 01:42:50
- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 02:50:35
- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 01:27:41
- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 12:39:57
- Session-mgmt-mcp (quality: 70/100) - 2025-10-26 22:05:19
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 04:09:46
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 19:36:53
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 04:13:30
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 06:23:49
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 08:28:52
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 12:27:17
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 13:55:51
- Session-mgmt-mcp (quality: 71/100) - 2025-10-10 05:26:31
- Session-mgmt-mcp (quality: 71/100) - 2025-10-11 07:53:57
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 02:47:23
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 12:47:38
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 13:02:12
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 16:41:30
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 21:29:16
- Session-mgmt-mcp (quality: 73/100) - 2025-09-28 14:24:52
- Session-mgmt-mcp (quality: 73/100) - 2025-09-29 03:43:29
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 00:02:01
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 23:18:55
- Session-mgmt-mcp (quality: 75/100) - 2025-11-05 19:31:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-18 16:08:50
- Session-mgmt-mcp (quality: 76/100) - 2025-09-19 10:25:31
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 21:25:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 22:48:31
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 03:05:33
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 08:48:16
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 11:58:34
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 13:33:33
- Session-mgmt-mcp (quality: 80/100) - 2025-09-06 20:47:44
- Session-mgmt-mcp (quality: 80/100) - 2025-09-08 12:47:14
- Session-mgmt-mcp (quality: 80/100) - 2025-09-09 03:39:45
- Session-mgmt-mcp (quality: 80/100) - 2025-09-10 01:53:57
- Session-mgmt-mcp (quality: 80/100) - 2025-09-10 19:47:49
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 00:17:11
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 00:48:52
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 01:07:54
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 01:14:24
- Session-mgmt-mcp (quality: 80/100) - 2025-09-11 14:46:25
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 13:31:45
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:25:53
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:38:52
- Session-mgmt-mcp (quality: 80/100) - 2025-09-12 18:49:58
- Session-mgmt-mcp (quality: 80/100) - 2025-09-14 22:34:27
- Session-mgmt-mcp (quality: 80/100) - 2025-09-15 19:18:59
- Session-mgmt-mcp (quality: 82/100) - 2025-09-03 19:23:19
- Session-mgmt-mcp (quality: 82/100) - 2025-09-03 23:05:32
- Session-mgmt-mcp (quality: 82/100) - 2025-09-04 07:12:20
- Session-mgmt-mcp (quality: 85/100) - 2025-09-03 13:25:47
- settings: Migrate session-buddy to OneiricMCPConfig
- Switch v2 row IDs from UUID v4 to ULID
- tier 15: allow dots in branch names; reject .. for path traversal
- Unknown (quality: 73/100) - 2025-09-25 05:20:04
- Unknown (quality: 76/100) - 2025-09-17 13:45:47
- Update config, core, deps
- Update config, core, deps
- Update config, core, deps
- Update config, deps
- Update config, deps
- Update config, deps
- Update configuration
- Update core, deps
- Update dependencies
- Update dependencies
- Update dependencies
- Update dependencies
- Update dependencies
- Update depends.get() to depends.get_sync() for synchronous context

### Fixed

- adapter+schema: Repair store_reflection + fingerprint_tools for v2 rewire
- adapter: Honor project filter in search_conversations + add plan
- Add ACB_LIBRARY_MODE environment variable to crackerjack subprocess calls
- Add input length validation to multi_project_tools
- Add input validation + ownership check to natural_scheduling_tools
- Add safe JSON serialization for non-serializable objects in logging context
- Address multi-agent review findings in LLMManager consolidation
- bugfixes
- channel: Close parallel-package hazard by deleting orphan mcp_tools
- checkpoint: Add module-level 'import asyncio' to 7 files with antipattern
- checkpoint: Align narrow-exception tuple + remove catch-all + pin backoff
- checkpoint: Atomic pending-marker writes + malformed-state handling
- checkpoint: Close 2 additional C-5 str(exc) PII routes
- checkpoint: Close durability + TOCTOU + budget gaps surfaced by final review
- checkpoint: Import asyncio at module level in session_manager.py
- checkpoint: Partial — remove dead lock + thread sync subprocess in scoring
- checkpoint: Rename to advisory wrapper + validate working_dir
- checkpoint: Restore missing PII-scrubbing helpers module
- checkpoint: Validate os.getcwd() in lifespan + strengthen lite-mode test
- cleanup: Collapse MergePrimitive.merge() + break intelligence_tools.py circular import
- cli: Debug and resolve MCP server start/stop messaging issues
- Code quality improvements - type hints and style fixes
- code-cleaner: Fix all file corruption sources
- Code_graph tool wireup + typer 0.27.1 regression + checkpoint cycle
- complexity-score: Drop complexity_weighted_avg orphan
- Correct 3 bugs blocking scripts/backfill_reflection_project.py
- Correct publisher_url docstring priority, close publisher on shutdown
- Correct import paths for auto-compaction and reflection database
- Correct test fixtures and imports for IDE tools
- Coverage parser decimals + asyncio import (checkpoint bugfix batch)
- crackerjack-fallback: Address 14 final-review issues in single consolidated patch
- Channel publisher aclose, named task, stable tests, declare httpx dep
- Dispatch git checkpoint ops via to_thread (partial)
- docs: Resolve two broken local links in PLAN_INDEX + decisions index
- Env-var gate + call-time substrate compat (S-CHANNEL-DURABLE v1.1)
- fallback: Route get_feature_flags through module attribute and cover enabled path
- Fix critical type checking errors exposed by crackerjack
- fixup! chore(discovery): audit and fill ALL_TOOLS_REGISTRY (Item 5)
- fixup! feat(akosha): include source_type in sync payload (Item 1)
- fixup! feat(metrics): expose Conscious Agent stats as Prometheus counters (Item 6)
- Hoist the publisher out of loop, settings integration, robust test task drain
- Import typing as t to resolve NameError in SessionLifecycleManager
- Improve type safety - reduce pyright errors by 77%
- Initialize reflection database before storing checkpoint
- mcp: Align Session-Buddy with streamable-http transport
- mcp: Drop spurious await on get_activity_summary
- mcp: Guard redundant signer init in lifespan wrapper
- mcp: Restore blanket suppression for \_publisher.aclose()
- memory: Thread project through store_reflection + render real dates in quick_search
- Move TYPE_CHECKING-only imports to runtime scope
- multi-project: Add context column to session_links table
- multi-project: Resolve reflection_db.conn on calling thread before executor dispatch
- natural-scheduler: Align SQL queries with schema column names
- natural-scheduler: Resolve context_triggers KeyError + update stale unit test mocks
- PEP8 N806 - rename class variables from Logger/Requests to logger_class/requests_class
- quality-scorer: Read .coverage SQLite file when coverage.json absent
- quality: Add explicit float cast for type coverage
- quality: Default-missing instead of default-perfect
- quality: First-wins semantic for all four metric slots
- quality: Resolve V2 linting issues
- reflection: Use settings pattern instead of deprecated db_path kwarg
- Register MCP prompts for slash command support
- Register SessionLogger in DI container to prevent checkpoint errors
- Replace all Any with t.Any and fix Logger DI reference
- Resolve Anthropic API thinking block errors and code quality issues
- Resolve critical type annotation and missing function issues
- Resolve hook failures and add coverage.json fallback
- Resolve remaining 7 unit test failures (Phase 2 Priority 2 completion)
- Resolve test infrastructure crisis - 14→0 collection errors
- Resolve two MCP tool bugs
- scheduling: Make ownership deferral explicit in cancel/execute envelope
- session-buddy: Add \_coerce_sidecar_meta helper for narrowing read_task_metadata
- session-buddy: Add ty ignore for optional-dep imports
- session-buddy: Advanced_features + advanced_features_v2 — 2 tests
- session-buddy: Align v2/legacy reflections schema + cache read paths
- session-buddy: Anchor load_settings() project_root at package install location
- session-buddy: App_monitor + conscious_agent — 3 tests
- session-buddy: App_monitor get_active_files naive/aware subtraction
- session-buddy: App_monitor tz-aware compare against system local time
- session-buddy: Append /mcp to the publisher default URL (Phase 2 REQ-005)
- session-buddy: Bump mcp-common floor to >=0.19.0
- session-buddy: Catch duckdb.CatalogException in advanced_search
- session-buddy: Category_evolution + context_manager — 5 tests
- session-buddy: Code_indexing + health_check integration — 5 tests
- session-buddy: Conftest-sysmodules-pollution — 9 tests + suite unblock
- session-buddy: Correct creosote exclude-deps for coredis + rich
- session-buddy: Correct relative path to mahavishnu spec in CLAUDE.md
- session-buddy: Crackerjack mocks, datetime normalization, insights trim, HttpSync non-dict result
- session-buddy: Database_pool + entity_extraction — 3 tests
- session-buddy: Datetime-tz-awareness — 6 test_parse_time_expression tests
- session-buddy: Defensive ResourceWarning + otel/test patches + logging
- session-buddy: Defensive subprocess except + recommendation tz awareness
- session-buddy: Deprecation-safe loop + symbol mapping in code-graph SQL fallback
- session-buddy: Drop aspirational tables from MEMORY_ARCHITECTURE ER diagram
- session-buddy: Drop dead QueryCacheManager.initialize call (Phase A L2-deletion residue)
- session-buddy: Drop Redis L2 from cache-tier diagram (no redis client)
- session-buddy: Duckdb-schema-missing — 1 test (duckpgq env-dependent skip)
- session-buddy: Extraction + entity + runtime_snapshots — 3 tests
- session-buddy: Fix table names in developer ARCHITECTURE ER diagram
- session-buddy: FURB123 use r.metadata.copy() instead of dict()
- session-buddy: Health_checks + llm_providers — 6 tests
- session-buddy: Import GCSStorageOneiric + if-else narrow sidecar_meta
- session-buddy: Knowledge_graph close resets conn + session_manager DI/template RuntimeError handling
- session-buddy: Mcp_server_core + server_core git session — 6 tests
- session-buddy: Metrics + optimized_examples + progressive_search — 3 tests
- session-buddy: Move sidecar_meta None-handling into \_build_task
- session-buddy: Narrow union-typed adapter dispatch + use if-expr for sidecar_meta
- session-buddy: None-coverage defence + workflow patterns outer-exception envelope
- session-buddy: Phase6 + token_optimization + edge_cases — 3 tests
- session-buddy: Propagate union to session adapter + use rebinding for sidecar_meta
- session-buddy: QueryCacheManager async API replaces sync bridge
- session-buddy: Raise mcp-common floor + drop local source override (PyPI 0.17.0 ships submodule)
- session-buddy: Recommendation_helpers + resource_cleanup + server — 3 tests
- session-buddy: Refine canonical diagram per wave-11 review
- session-buddy: Refresh ARCHITECTURE.md Last Updated stamp (2026-08-19)
- session-buddy: Register baseline tools in optimized server
- session-buddy: Register baseline tools via register_baseline_tools
- session-buddy: Register ReflectionDatabaseAdapterOneiric in DI container
- session-buddy: Remove duplicate session lifecycle flowchart from README
- session-buddy: Remove orphan tool + sync profile docstring
- session-buddy: Remove unused register_baseline_tools import
- session-buddy: Remove unused ty ignore directives
- session-buddy: Rename \_\_code_ingest_file_impl to public code_ingest_file
- session-buddy: Replace 'return None' with bare 'return' in fallback stubs
- session-buddy: Replace pie chart in QUALITY_SCORING_V2 with table
- session-buddy: Replace try/except stubs with direct local definitions
- session-buddy: Resolve 11 post-ty-migration issues
- session-buddy: Resolve 7 ty type-check errors
- session-buddy: Resolve datetime-tz-awareness + advanced_search DuckDB issues
- session-buddy: Resolve session_tools, server, state_writer test failures
- session-buddy: Resolve ty comprehensive-hook failures
- session-buddy: Resolve ty errors + clean suppressions from comprehensive hook sweep
- session-buddy: Resolve ty errors across 6 batches
- session-buddy: Runtime_snapshots OneiricMCPConfig/MCPServerSettings - 1 test
- session-buddy: Server_tools + serverless + session_manager — 9 tests
- session-buddy: Shell_adapter + token_optimizer + cli — 6 tests
- session-buddy: Silence ty pre-existing errors + refurb FURB143
- session-buddy: Suppress DTZ005/BLE001 with justification comments
- session-buddy: Sync port defaults (2026-08-19)
- session-buddy: T10 review NITs — trailing newlines + ruff format cleanup
- session-buddy: T11 NIT — fix 'akgosha' typo to 'akosha' in skill body
- session-buddy: T12 visibility_public reads from sidecar metadata
- session-buddy: T2 review fixes — restore pattern-check test, correct cancelled-event docstring
- session-buddy: T4 fix round 2 — SQLModel migration for task metadata persistence
- session-buddy: T4 review — extend store_reflection metadata, fix ctx.request_state misuse
- session-buddy: T5 fix round 1 — persist full task_id in metadata for create/list round-trip
- session-buddy: T5 fix round 2 — crackerjack ty directive + trivial polish
- session-buddy: T6 fix round 1 — wire \_update_reflection to persist content + tags
- session-buddy: Test_akosha_sync_integration.py — 13 tests
- session-buddy: Test_cache_tools.py — 2 tests
- session-buddy: Test_fastmcp_migration.py — 1 test
- session-buddy: Test_git_operations.py — 2 tests
- session-buddy: Test_mcp_crackerjack_tools.py integration — 12 tests
- session-buddy: Test_quality_scoring_helpers.py — 8 tests (cache TTL tz-naive, coverage precision fallback, git RuntimeError catch, CRACKERJACK_AVAILABLE=False contract, coverage-only synthesis)
- session-buddy: Test_search_tools_extras.py — 5 tests (KeyError in \_extract_mentioned_files)
- session-buddy: Test_serverless_storage_adapter.py — 9 tests (tz-aware compare)
- session-buddy: Test_session_tools.py FastMCP 3.4 — 18 tests
- session-buddy: Test_session_workflows.py — 1 test
- session-buddy: Test_skills_tracker.py — 8 tests (sqlite3.Row.get + missing schema columns)
- session-buddy: Test_worktree_manager_v2.py — 2 tests
- session-buddy: Use real mcp_common imports (no local stubs)
- session-buddy: Widen storage adapter return types + annotate sidecar_meta
- session-buddy: Wire last_error_at tracking in SignerFeedState
- session-buddy: Wire register_baseline_tools into registration system
- session: Allow external workspace paths in \_setup_working_directory
- settings: Remove dead `server_port: 3000` override
- Simplify checkpoint git commit logic - remove pre-commit hooks interference
- Single-flight coalescing on tools/call "checkpoint"
- Sync session_buddy.__version__ to installed release (0.7.4 → 0.25.7)
- test: Update 36 files
- tests: Rename shim test files to resolve pytest import collision
- tier 10: add conftest-level db_path isolation fixture
- tier 11: fix hardcoded dates and event loop staleness in tests
- tier 12: refine isolated_test_db_path fixture
- tier 13: fix broken DI fixture + worker hang/fail tests
- tier 14: route 4 DuckDB modules through get_settings() + fix telemetry test
- tier 16: fix 14 errors across 6 test files (logging, server_optimized, worktree_v2, instance_managers, query_rewriter, session_manager_high_impact, reflection_db)
- tier 17: fix get_stats key in health_checks + SSRF loopback allow
- tier 18: fix 3 more batch-isolated failures
- tier 19: fix 11 batch-isolated failures (git_operations + coverage_gaps)
- tier 20: doctor command + conftest pollution hardening + reflection shim
- tools: Add asyncio.Lock to lazy singletons + structured ImportError envelope
- ty: Widen \_build_task and \_persist_task_update to accept optional dicts
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests
- Update config, core, deps, tests
- Update config, core, deps, tests
- Update config, core, deps, tests
- Update config, core, docs, tests
- Update config, core, tests
- Update config, deps, docs, tests
- Use depends.get_sync() for synchronous DI container access in server.py
- utils: 2 worktree MCP bugs (sanitization, timeout)
- WebSocket integration tests - V4 migration foreign key bug
- Week 4 regression fixes + technical debt documentation
- Week 6 Day 1 - DI environment handling and placeholder assertion
- worktree: Harden against argument injection, resource exhaustion, info disclosure

### Removed

- Remove redundant Claude memory integration documentation

### Documentation

- Add ACB config migration summary and update README
- Add complete Session Buddy database improvements summary
- Add comprehensive ACB migration plan
- Add comprehensive ACB migration plan
- Add comprehensive code review for Week 2 Days 3-5 mcp-common integration
- Add comprehensive complexity refactoring progress tracker
- Add comprehensive crackerjack integration guide
- Add comprehensive rename summary documentation
- Add docs/assets/images/ + .scratch/ convention
- Add Phase 1 refactoring summary
- Add Phase 4 completion summary
- Add Phase 4 production monitoring and API documentation
- Add session checkpoint summary
- architectural: Fix cross-component stale path references in CLAUDE.md
- architectural: Replace phantom CLI commands in QUICKSTART.md
- architecture: Add comprehensive server.py decomposition plan
- archive: Add redirect stub at docs/CLAUDE_QWEN_CONFIG_SYNC.md
- channel-durable: Flip status to built per multi-agent review
- checkpoint: Clarify LockfileSignalSource.write() docstring
- CLAUDE.md: Cross-reference MCP backend wiring discipline (Bodai-wide)
- Cleanup and reorganize documentation structure
- Complete Phase 2.5 - ACB Graph Adapter Investigation
- Complete Phase 3 - Testing & Validation (Production Ready)
- Comprehensive test coverage analysis and improvement plan
- config: Update 4 files
- config: Update 4 files
- config: Update CHANGELOG, pyproject
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- config: Update CHANGELOG, pyproject, uv
- Consolidate documentation - Phase 2.1 file migration
- core: Update 12 files
- coverage-wave1: Completion report
- Create core documentation - Phase 2.2/2.3 complete
- design: Mark SKILL_METRICS_AGGREGATION as historical; record proposed layout was not built
- design: Mark SKILL_METRICS_IMPLEMENTATION as historical; record proposed layout was not built
- docs: Update 6 files
- Drop 'publisher' qualifier from CLAUDE.md (Phase 8 T16)
- feature-tracking: Correct TOOL_REGISTRATION_GAPS (2026-09-09)
- Fix broken badge images in README + Mahavishnu typos in ARCHITECTURE
- fix: Correct cwd for uv run session-buddy server start
- frontmatter: Migrate adapter-architecture/\* docs
- frontmatter: Migrate architecture/\* docs
- frontmatter: Migrate auth/\* docs
- frontmatter: Migrate convergence-control-plane/UNIFIED_ROADMAP
- frontmatter: Migrate docs/api/ + docs/initialization/ (2 files)
- frontmatter: Migrate docs/design/ (3 files)
- frontmatter: Migrate docs/developer/ (6 files)
- frontmatter: Migrate docs/features/ (6 files)
- frontmatter: Migrate docs/integration/ (1 file)
- frontmatter: Migrate docs/migrations/ (4 files)
- frontmatter: Migrate docs/performance/ (3 files)
- frontmatter: Migrate docs/plans/ (3 files)
- frontmatter: Migrate docs/realtime/ (2 files)
- frontmatter: Migrate docs/reference/ (4 files)
- frontmatter: Migrate docs/schemas/ (2 files)
- frontmatter: Migrate docs/security/SECURITY_ARCHITECTURE.md
- frontmatter: Migrate docs/user/ (4 files)
- frontmatter: Migrate learning-pipeline/\* docs
- frontmatter: Migrate lifecycle/\* docs (incl. README)
- frontmatter: Migrate mcp-design/\* docs
- frontmatter: Migrate observability/\* docs
- frontmatter: Migrate oneiric-config/\* docs
- frontmatter: Migrate storage-consolidation/SYNC_IMPLEMENTATION
- Mark refactor plans shipped and update PLAN_INDEX
- Mark SKILL_METRICS_ARCHITECTURE as historical; sibling of unimplemented design
- mechanical: Normalize CLI form in docs/api/WEBSOCKET_API.md
- mechanical: Normalize CLI form in docs/guides/operational-modes.md
- mechanical: Normalize CLI form in docs/initialization/TAXONOMY_INITIALIZATION.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_COMPLETE.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_PLAN.md
- mechanical: Normalize CLI form in docs/reference/service-dependencies.md
- mechanical: Normalize CLI form in docs/user/CONFIGURATION.md
- mechanical: Normalize CLI form in docs/user/DEPLOYMENT.md
- mechanical: Normalize CLI form in QUALITY_TRACKING_PROPOSAL
- mechanical: Normalize CLI form to `uv run session-buddy`
- Move CLAUDE_QWEN_CONFIG_SYNC to docs/archive (rename detection)
- observability: Add Crackerjack fallback alert rules and dashboard panel
- Phase 2 Priority 1 completion summary and analysis
- Phase 3 Refactoring Complete - Summary Document
- Phase 4 Day 13 - User Documentation Complete
- Phase 4 Refactoring Complete - Summary Document
- Phase 4 Refactoring Plan - Large File Modularization
- Phase 5 Refactoring Complete - Summary Document
- Phase 5 Refactoring Plan - Advanced Feature Modularization
- phase1: Complete Phase 1 ACB foundation summary
- phase2: Add comprehensive Phase 2 progress summary
- plan: Phase 0 — session-buddy third-party notices
- plan: Quality-scoring crackerjack fallback v2 - applies 5-agent review
- plan: Quality-scoring crackerjack fallback v3 - applies 10 new Criticals from v2 review
- plan: Restructure Tasks 9/11 to remove cross-task forward reference
- plan: S-CHANNEL-DURABLE — wire channel_session_state into session-buddy (4 tasks)
- plan: V5 - record 4 brief defects fixed in Task 5 implementer commit 49af617e
- plans: Async refactor plan for checkpoint contention
- plans: Mark 2026-07-16-checkpoint-async-refactor as shipped
- plans: Tick Phase 2-4 items shipped under refactor lineage
- preflight: Record crackerjack CLI flag-to-metric mapping
- Quality-scoring crackerjack CLI fallback implementation plan
- Quality-scoring field audit implementation plan
- readme: Add Bodai Ecosystem Role section
- readme: Bump Python badge from 3.13+ to 3.14+
- Reconcile auto-checkpoint review findings
- refactor: Extract tool-registration gap acknowledgment to feature-tracking
- Refresh content of archived CLAUDE_QWEN_CONFIG_SYNC
- refresh: Bump stale Last Updated dates to 2026-09-09
- S-CHANNEL-DURABLE substrate key shape + thread_id collapse rationale
- S-CHANNEL-DURABLE wire-up spec
- session-buddy: Add .claude/decisions/deployability-discipline.md pointer
- session-buddy: Add lite-schema frontmatter to deployability-discipline.md pointer
- session-buddy: Add tool-profile rationale + CLAUDE.md subsection (W1.2 backfill)
- session-buddy: Align launcher-discovery frontmatter role with peers
- session-buddy: Apply 10 P0 doc drift fixes from 2026-08-12 audit
- session-buddy: CLAUDE.md cross-link for task system
- session-buddy: Copy validator + regenerator + schemas (P7.A seed)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix MCP-tool-hallucination audit findings (2026-08-19)
- session-buddy: Fix removed-but-referenced audit findings (2026-08-19)
- session-buddy: Mark service-dependencies ecosystem diagram as canonical
- session-buddy: Normalize loose docs/ + sub-store directories to unified frontmatter (P7.A sweep, batch 1/3)
- session-buddy: Normalize root-level + commands/ + templates/ + plugin pkg files (P7.A sweep, batch 2/3)
- session-buddy: Phase 4b launcher server-subcommand discovery (REQ-013)
- session-buddy: Refresh stale tool/line counts (2026-08-19)
- session-buddy: Skill catalog reflects T12 fix + BodaiEventsPublisher + TaskOrphanSweeper
- spec: Quality-scoring crackerjack CLI fallback design
- spec: Quality-scoring crackerjack CLI fallback design v2
- spec: Quality-scoring field audit design
- task-13: Regenerate verification numerics per reviewer (ruff/tests/orphan/coverage)
- Update comprehensive improvement plan with Phase 2 completion
- Update config, core, deps, docs
- Update config, core, deps, docs
- Update config, core, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update config, deps, docs
- Update core, deps, docs
- Update core, deps, docs
- Update core, docs
- Update documentation
- Update documentation
- Update migration plan - Phase 1 complete
- Update migration plan - Phase 2 complete
- Update migration plan - Phase 4 Day 13 complete
- Update references from session-mgmt to session-buddy
- V4 - fix 4 plan-vs-reality discrepancies from Task 0 preflight
- Week 3 checkpoint report - test infrastructure restoration complete
- Week 5 testing phase complete - comprehensive summary

### Testing

- adapter: Cover vector-search project filter via VSS-enabled fixture
- Add comprehensive context manager tests (71 tests, 94.58% coverage)
- Add comprehensive health_tools tests and fix slow compaction test
- Add comprehensive tests for llm_providers.py helper functions
- Add comprehensive tests for memory_tools helper functions
- Add comprehensive tests for server.py helper functions
- Add comprehensive tests for Week 5 Day 3 modules (39 tests, 100% pass rate)
- Add comprehensive validated memory tools tests (38 tests, 80.86% coverage)
- Add knowledge graph adapter tests (27 tests, 17 passing, 52.16% coverage)
- Add knowledge_graph helper function tests (26 tests)
- Add Phase 4 analytics and integration tests
- Add WebSocket server load testing script
- channel: Rewrite durable_restart to producer-half only after consumer deletion
- checkpoint: End-to-end loop coverage + tautology fix
- checkpoint: Harden stash-spy against subcommand-position false positives
- checkpoint: Property-based keystone + stash-clobber regression + coverage gate
- Complete Week 5 Day 1 - Quality Engine & Crackerjack Tools coverage
- config: Update 4 files
- config: Update 4 files
- config: Update 5 files
- config: Update 6 files
- config: Update 6 files
- config: Update CHANGELOG, coverage, pyproject
- core: Update 9 files
- coverage: Add cli_with_modes to pytest_runtest_setup re-attach list (F13)
- coverage: Fix shared-state race in test_resolve_default_db_returns_required_database
- coverage: Fix sys.modules pollution in TestModuleSysPathBranch (F13)
- coverage: Lift admin_shell_tracking_tools to 100% line / 100% branch
- coverage: Lift akosha_tools to ≥95% line / ≥90% branch
- coverage: Lift cli_with_modes to 100% line / 100% branch
- coverage: Lift history_cache to 100% line / 100% branch
- coverage: Lift prompt_tools to ≥95% line / ≥90% branch
- coverage: Lift session_buddy.cli to 100% line / 100% branch
- coverage: Lift session_buddy.utils.scheduler.time_parser to 99% line / 95% branch
- coverage: Replace pragma-hidden helpers with explicit call-counter assertions
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- docs: Update 6 files
- docs: Update 9 files
- fallback: 7 error-path tests covering all 10 outcomes
- fallback: Concurrency test asserts module-level lock serializes
- fallback: Real-subprocess integration test (gated, importorskip)
- Fan-out coverage push to 5 modules (~10% -> 77% peak)
- Implement comprehensive logging_utils tests
- Improve test infrastructure and fix pytest 9.0+ compatibility
- integration: E2e tests for multi_project and natural_scheduling tools
- integration: Pin concurrent-checkpoint contention (RED)
- Lift causal chains to full coverage
- Lift code graph to full coverage
- Lift conversation storage coverage
- Mark DuckDB 1.5.3 bug as xfail in cascade tests
- multi-project: Round-trip e2e for 5 tools with real MultiProjectCoordinator
- Optimize test suite for speed and efficiency
- Pin SessionBuddySettings.cache_root for both classes
- pools: End-to-end integration test for pool lifecycle observability
- pools: Integration smoke for LLM-backed pool (skips if Bifrost down)
- pools: Migrate stale wrapper-format assertions to structured-dict shape
- quality-scoring: Add metrics-registry regression net
- quality: Update fixtures for default-missing semantics
- registry: Whitelist build_status as diagnostic
- Remove pre-commit hooks - crackerjack manages code quality
- scheduling: Round-trip e2e for create/list/list_due/execute with real ReminderScheduler
- session-buddy: Add __init__.py for tests/cache test package
- session-buddy: Add doc-drift CI guard (2026-08-19)
- session-buddy: Add tests for 3 uncovered adapters
- session-buddy: BodaiEventsPublisher e2e Redis round-trip
- session-buddy: Cross-namespace ACL denies sb.\* reads from akosha.\* by default
- session-buddy: GCSStorageOneiric round-trip via fake-gcs-server
- session-buddy: Per-repo baseline surface gate
- session-buddy: Task 4 — align test fixtures to new schema contracts
- session_mgmt_mcp: Update 7 files
- storage: Integration smoke for fake-gcs-server backend
- test: Update 12 files
- test: Update 14 files

### Build

- deps: Drop the storage dep from runtime dependencies (Phase 8 T11)
- session-buddy: Declare coredis dep for BodaiEventsPublisher

### Internal

- Add archive/backup directories to gitignore
- Apply auto-formatting fixes from crackerjack hooks
- auth: Drop unused hashlib import
- Bump requires-python to >=3.14
- Bump version to 0.10.0
- Bump version to 0.10.1
- Bump version to 0.10.10
- Bump version to 0.10.11
- Bump version to 0.10.12
- Bump version to 0.10.2
- Bump version to 0.10.3
- Bump version to 0.10.4
- Bump version to 0.10.5
- Bump version to 0.10.6
- Bump version to 0.10.7
- Bump version to 0.10.8
- Bump version to 0.10.9
- Bump version to 0.11.0
- Bump version to 0.11.1
- Bump version to 0.12.0
- Bump version to 0.13.0
- Bump version to 0.14.0
- Bump version to 0.14.1
- Bump version to 0.14.2
- Bump version to 0.14.3
- Bump version to 0.14.4
- Bump version to 0.14.5
- Bump version to 0.14.6
- Bump version to 0.14.7
- Bump version to 0.14.8
- Bump version to 0.15.0
- Bump version to 0.16.0
- Bump version to 0.16.1
- Bump version to 0.16.2
- Bump version to 0.16.3
- Bump version to 0.16.4
- Bump version to 0.16.5
- Bump version to 0.16.6
- Bump version to 0.17.0
- Bump version to 0.18.0
- Bump version to 0.19.0
- Bump version to 0.19.1
- Bump version to 0.19.10
- Bump version to 0.19.11
- Bump version to 0.19.12
- Bump version to 0.19.13
- Bump version to 0.19.14
- Bump version to 0.19.15
- Bump version to 0.19.16
- Bump version to 0.19.17
- Bump version to 0.19.18
- Bump version to 0.19.19
- Bump version to 0.19.2
- Bump version to 0.19.20
- Bump version to 0.19.21
- Bump version to 0.19.3
- Bump version to 0.19.4
- Bump version to 0.19.5
- Bump version to 0.19.6
- Bump version to 0.19.7
- Bump version to 0.19.8
- Bump version to 0.19.9
- Bump version to 0.20.0
- Bump version to 0.21.0
- Bump version to 0.22.0
- Bump version to 0.22.1
- Bump version to 0.23.0
- Bump version to 0.24.0
- Bump version to 0.24.1
- Bump version to 0.25.0
- Bump version to 0.25.1
- Bump version to 0.25.2
- Bump version to 0.25.3
- Bump version to 0.25.4
- Bump version to 0.25.5
- Bump version to 0.25.6
- Bump version to 0.25.7
- Bump version to 0.26.0
- Bump version to 0.26.1
- Bump version to 0.26.2
- Bump version to 0.26.3
- Bump version to 0.26.4
- Bump version to 0.27.0
- Bump version to 0.27.1
- Bump version to 0.28.0
- Bump version to 0.29.0
- Bump version to 0.29.1
- Bump version to 0.29.2
- Bump version to 0.30.0
- Bump version to 0.31.0
- Bump version to 0.8.0
- Bump version to 0.9.0
- Bump version to 0.9.1
- Bump version to 0.9.2
- Bump version to 0.9.3
- Bump version to 0.9.4
- Bump version to 0.9.5
- Bump version to 0.9.6
- Bump version to 0.9.7
- Bump version to 0.9.8
- Bump version to 0.9.9
- channel: Backfill <NEW> placeholder + drop defensive hasattr guard
- coverage-wave1: Close Phase 0 — observability stack ready
- coverage-wave1: Fix F3 — restore --ignore flag in test_invocation field
- coverage-wave1: Preflight baseline failure manifest
- deps: Bump crackerjack>=0.70.0; remove duplicated validator script; fix spec frontmatter
- deps: Bump mcp-common floor to >=0.26.0,\<0.27.0 (Phase 2.5)
- deps: Bump mcp-common floor to >=0.28.0 for launcher migration (Phase 4)
- deps: Bump oneiric floor to >=0.19.1
- discovery: Audit and fill ALL_TOOLS_REGISTRY (Item 5)
- gitignore: Add .coverage\* + untrack .coverage-ratchet.json (bodai 2026-08-17)
- gitignore: Add backup file patterns to silence checkpoint tool artifacts
- gitignore: Also match .lycheecache/ directory form
- gitignore: Apply Bodai canonical snippet
- gitignore: Fix .lycheecache trailing slash; ignore .superpowers/
- gitignore: Track .worktrees/ to silence worktree add artifacts
- gitignore: Untrack .lycheecache (lychee link-checker cache)
- lint: Apply formatting fixes from ruff
- Normalize LICENSE attribution to Robert Leslie and Wedgwood Web Works
- Organize and clean up working documentation
- Organize root directory scripts and tests
- pyproject: Add [project.scripts] entry for session-buddy CLI
- reflections: Drop 4 dead insight columns + add project backfill script
- Remove .idea from git tracking, update dependencies
- Remove .superprofits/ scratch typo, add to .gitignore
- Remove dead insights pipeline (1,830 LOC) + clean up doc drift
- Remove unused ty: ignore directives from mcp/telemetry.py
- repo: Ignore coverage artifacts
- Session checkpoint - Phase 4 complete, production-ready
- Session checkpoint after Phase 4 WebSocket deployment
- session-buddy: Bump tool-config pins from 3.13 to 3.14
- session-buddy: Extend .claude/ allowlist with decisions/agents/workflows/skills
- session-buddy: Gitignore .superpowers/; archive exceptions for plans/specs
- session-buddy: Migrate [project.optional-dependencies] → [dependency-groups]
- session-buddy: Post-Task-1 review follow-ups
- session-buddy: Raise fastmcp ceiling to \<5 (Bodai Phase 3)
- session-buddy: Relocate plans to docs/plans/, specs to docs/specs/
- session-buddy: Remove 6 archived duplicate diagram blocks
- session-buddy: Remove 6 trivially-low-info diagram blocks from active docs
- session-buddy: Remove LICENSE (consolidated to root-level LICENSE)
- session-buddy: Remove stale editor backups and analysis artifacts
- session-buddy: Remove tracked CHECKPOINT file + pyscn report + extend gitignore
- session-buddy: Strip PostgreSQL + Ollama from canonical diagram
- session-buddy: Sync uv.lock to pyproject.toml (0.19.21)
- session-buddy: Ty ignore for 11 optional adapter imports
- session-buddy: Uv python pin 3.14
- session-buddy: Widen DEFAULT_SKIP_DIRS to include .crackerjack + uv
- stderr-parsing: Deprecate \_parse_stderr_metrics
- test-pass-rate: Drop orphan metric from quality_metrics
- tests: Clean up F401/F841 in test_akosha_sync_integration.py (Item C)
- Untrack and delete 55 historical *.backup/*.bak files
- Update coverage metrics to 32.6%
- Update coverage metrics to 32.7%
- Update LICENSE copyright to 2026
- Update uv.lock with ACB GitHub source

## [0.31.0] - 2026-10-03

### Added

- session-buddy: BodaiEventsPublisher owns Redis Streams + OTel
- session-buddy: Publish_task_event_raw + envelope-by-type lookup
- session-buddy: Wire BodaiEventsPublisher into FastMCP lifespan + /health

### Changed

- session-buddy: Apply refurb mechanical fixes (FURB123/124/138/143/173)

### Fixed

- session-buddy: Add \_coerce_sidecar_meta helper for narrowing read_task_metadata
- session-buddy: Correct creosote exclude-deps for coredis + rich
- session-buddy: Correct relative path to mahavishnu spec in CLAUDE.md
- session-buddy: Import GCSStorageOneiric + if-else narrow sidecar_meta
- session-buddy: Move sidecar_meta None-handling into \_build_task
- session-buddy: Narrow union-typed adapter dispatch + use if-expr for sidecar_meta
- session-buddy: Propagate union to session adapter + use rebinding for sidecar_meta
- session-buddy: Resolve ty errors + clean suppressions from comprehensive hook sweep
- session-buddy: T12 visibility_public reads from sidecar metadata
- session-buddy: Widen storage adapter return types + annotate sidecar_meta
- ty: Widen \_build_task and \_persist_task_update to accept optional dicts

### Documentation

- session-buddy: Skill catalog reflects T12 fix + BodaiEventsPublisher + TaskOrphanSweeper

### Testing

- session-buddy: BodaiEventsPublisher e2e Redis round-trip

### Build

- session-buddy: Declare coredis dep for BodaiEventsPublisher

## [0.30.0] - 2026-10-01

### Added

- Bodai-session-buddy-task-system skill catalog entry
- session-buddy: Register tasks_tools in REGISTRATION_MAP (final PR #1 wiring)
- session-buddy: Task legacy coercion path (extracted to tasks_legacy.py with content validation)
- session-buddy: Task-event payload schemas + serializer
- session-buddy: Task-system identity derivation + rate limiter + visibility filter
- session-buddy: Task-system integration tests (authz isolation + lifecycle + legacy + size caps) + resolve pools.py merge conflict
- session-buddy: Task-system Pydantic model layer
- session-buddy: Tasks_complete (no implicit dispatch — T17 handoff is the only dispatch edge)
- session-buddy: Tasks_create tool with server-derived identity + rate limit + event emission
- session-buddy: Tasks_get + tasks_update with authz (404 on visibility, reject owner mutation) + rate limit
- session-buddy: Tasks_history with cursor pagination
- session-buddy: Tasks_list with pagination, visibility filter, include_legacy gate
- session-buddy: Tasks_search with quick_search parity (project, min_score, k)

### Fixed

- session-buddy: Drop dead QueryCacheManager.initialize call (Phase A L2-deletion residue)
- session-buddy: QueryCacheManager async API replaces sync bridge
- session-buddy: T10 review NITs — trailing newlines + ruff format cleanup
- session-buddy: T11 NIT — fix 'akgosha' typo to 'akosha' in skill body
- session-buddy: T2 review fixes — restore pattern-check test, correct cancelled-event docstring
- session-buddy: T4 fix round 2 — SQLModel migration for task metadata persistence
- session-buddy: T4 review — extend store_reflection metadata, fix ctx.request_state misuse
- session-buddy: T5 fix round 1 — persist full task_id in metadata for create/list round-trip
- session-buddy: T5 fix round 2 — crackerjack ty directive + trivial polish
- session-buddy: T6 fix round 1 — wire \_update_reflection to persist content + tags

### Documentation

- session-buddy: CLAUDE.md cross-link for task system

## [0.29.2] - 2026-09-28

### Added

- session-buddy: Add GCSStorageOneiric to in-process storage wrapper
- session-buddy: Adopt MemoryCacheAdapter for query cache
- session-buddy: Single-source-of-truth version stamps via importlib.metadata

### Changed

- session-buddy: Delete duplicate query_cache_l2 CREATE TABLE block
- session-buddy: Remove dead-on-arrival settings fields + add wiring audit script

### Testing

- session-buddy: Add __init__.py for tests/cache test package
- session-buddy: Cross-namespace ACL denies sb.\* reads from akosha.\* by default
- session-buddy: GCSStorageOneiric round-trip via fake-gcs-server

### Internal

- session-buddy: Post-Task-1 review follow-ups

## [0.29.1] - 2026-09-27

### Documentation

- session-buddy: Add .claude/decisions/deployability-discipline.md pointer
- session-buddy: Add lite-schema frontmatter to deployability-discipline.md pointer

### Internal

- session-buddy: Extend .claude/ allowlist with decisions/agents/workflows/skills
- session-buddy: Remove tracked CHECKPOINT file + pyscn report + extend gitignore

## [0.29.0] - 2026-09-26

### Added

- Migrate launcher to mcp_common.server.launcher.launch() (Phase 4d)

### Changed

- session-buddy: Ruff-format auto-fixes from crackerjack run

### Documentation

- session-buddy: Align launcher-discovery frontmatter role with peers
- session-buddy: Phase 4b launcher server-subcommand discovery (REQ-013)

### Internal

- deps: Bump mcp-common floor to >=0.28.0 for launcher migration (Phase 4)
- session-buddy: Ty ignore for 11 optional adapter imports

## [0.28.0] - 2026-09-26

### Added

- Add OpenAI-compat BifrostClient for LLM gateway
- mcp: Pool_execute threads context to backend, surface backend name in envelope
- mcp: Return structured dicts from pool tool wrappers
- mcp: Thread backend, model, reflect_tasks through create_pool wrapper
- Oneiric secrets adapter for BifrostClient credentials
- pools: Add backend, model, reflect_tasks params to WorkerPool
- pools: Emit channel_session_start/end events on pool lifecycle
- pools: Opt-in per-task reflection storage via reflect_tasks flag
- pools: Thread source_session_id + source_artifact_uri into task reflections
- reflections: Add source_session_id + source_artifact_uri columns
- reflections: Idempotent backfill script for provenance columns
- reflections: Search_by_source_session MCP tool
- reflections: Store_reflection extracts provenance from provenance: tags
- Register pool tools + subagent_marker in optimized server
- storage: Default backend → gcs; add bucket-name mapping
- storage: Fake-gcs-server lifecycle scripts + 4-bucket layout
- worker: Backend protocol with PlaceholderBackend + LLMBackend

### Fixed

- Correct 3 bugs blocking scripts/backfill_reflection_project.py
- memory: Thread project through store_reflection + render real dates in quick_search

### Testing

- pools: End-to-end integration test for pool lifecycle observability
- pools: Integration smoke for LLM-backed pool (skips if Bifrost down)
- pools: Migrate stale wrapper-format assertions to structured-dict shape
- storage: Integration smoke for fake-gcs-server backend

### Internal

- reflections: Drop 4 dead insight columns + add project backfill script
- Remove dead insights pipeline (1,830 LOC) + clean up doc drift

## [0.27.1] - 2026-09-21

### Fixed

- settings: Remove dead `server_port: 3000` override

## [0.27.0] - 2026-09-19

### Added

- checkpoint: Add SubagentDetector.write() + lifecycle hook + CLI + MCP tool

### Changed

- session-buddy: Re-export canonical AgentMetadata/SkillMetadata aliases (Phase 10 task 4)
- session-buddy: Vendor ChannelSessionState locally, drop the storage fallback chain

### Documentation

- Drop 'publisher' qualifier from CLAUDE.md (Phase 8 T16)

### Build

- deps: Drop the storage dep from runtime dependencies (Phase 8 T11)

## [0.26.4] - 2026-09-15

### Added

- session-buddy: Emit health-aggregator metrics from /health probe

### Fixed

- session-buddy: Wire last_error_at tracking in SignerFeedState

## [0.26.3] - 2026-09-15

### Added

- session-buddy: Unify /health aggregator to mcp-common contract

### Internal

- session-buddy: Remove stale editor backups and analysis artifacts

## [Unreleased]

### Added

- session-buddy: Wire update_health_metrics (from mcp_common.health.metrics) into the `/health` probe body. The aggregator's `HealthSnapshot` is now published to the existing prometheus_client CollectorRegistry (the one the `/metrics` endpoint already exposes) so the four canonical health metrics fire live: `health_feed_status{repo, feed, status}`, `health_feed_errors_within_window{repo, feed}`, `mcp_common_health_halflife_seconds{repo}`, `mcp_common_health_aggregate_duration_ms{repo}` (histogram). These are exactly the names referenced by the PromQL alert rules at `mahavishnu/config/prometheus/health_aggregator_alerts.yml`. Phase 4 Observability + §11.4. Forward-compat: missing mcp_common.metrics module is silently no-op'd via `ImportError` catch.

### Fixed

- session-buddy: Wire `last_error_at` tracking in `SignerFeedState.record_error()` (plan §5 Phase 4 task 3 followup). Previously the signer feed never recorded per-error timestamps, so the aggregator's `is_healthy` predicate couldn't escalate DEGRADED via the time-bounded decay branch for signer-side failures (e.g., disk-permission errors during manifest reload). The probe body now passes `last_error_at=state.last_error_at` so fresh errors surface as `error_within_halflife` in `/health` JSON.

### Changed

- session-buddy: Replace `/health` handler's hand-rolled probe body with `mcp_common.health.aggregator.aggregate_feed_states` (plan §5 Phase 4 task 2). The body now mirrors the aggregator's verdict enum (`healthy` / `warming_up` / `degraded` / `failed`) instead of the legacy binary `ok` / `degraded`. HTTP code stays 200 for healthy + warming_up; 503 for degraded + failed. Per-feed dict carries `status` + `reason_codes` + the four mandatory wire fields; legacy `key_count` / `pubkeys` / `generation` preserved for the Phase 2/6 installer tooling.

### Added

- session-buddy: tests/integration/test_health_aggregator_endpoint.py — end-to-end pin of the aggregator contract via the `/health` route (plan §5 Phase 4 task 1). Covers the healthy / warming_up / failed surfaces, the four mandatory wire fields, and reason_codes population for each non-healthy verdict.

## [0.26.1] - 2026-09-14

### Added

- session-buddy: Migrate to mcp-common CommonMCPClient (Phase 3 REQ-004)

### Fixed

- session-buddy: Append /mcp to the publisher default URL (Phase 2 REQ-005)

### Internal

- deps: Bump mcp-common floor to >=0.26.0,\<0.27.0 (Phase 2.5)

## [0.26.0] - 2026-09-13

### Added

- mcp: Phase 1 server-published skills (session_buddy_list_skills + session_buddy_get_skill)
- mcp: Phase 3 server-published agents (list_agents + get_agent + AgentMetadata schema)
- mcp: Phase 5 installer_cache substrate (atomic + locked marketplace cache)
- profiles: Wire new register\_\*\_tools into REGISTRATION_MAP
- Register_multi_project_tools over MultiProjectCoordinator
- Register_natural_scheduling_tools over ReminderScheduler
- skills-signer: Phase 1.5 ed25519 signing infrastructure

### Changed

- mcp: H-6 rename list_skills → list_workflow_patterns

### Fixed

- Add input length validation to multi_project_tools
- Add input validation + ownership check to natural_scheduling_tools
- mcp: Guard redundant signer init in lifespan wrapper
- multi-project: Add context column to session_links table
- multi-project: Resolve reflection_db.conn on calling thread before executor dispatch
- natural-scheduler: Align SQL queries with schema column names
- natural-scheduler: Resolve context_triggers KeyError + update stale unit test mocks
- scheduling: Make ownership deferral explicit in cancel/execute envelope
- Sync session_buddy.__version__ to installed release (0.7.4 → 0.25.7)
- tools: Add asyncio.Lock to lazy singletons + structured ImportError envelope

### Documentation

- Add docs/assets/images/ + .scratch/ convention
- architectural: Fix cross-component stale path references in CLAUDE.md
- architectural: Replace phantom CLI commands in QUICKSTART.md
- archive: Add redirect stub at docs/CLAUDE_QWEN_CONFIG_SYNC.md
- design: Mark SKILL_METRICS_AGGREGATION as historical; record proposed layout was not built
- design: Mark SKILL_METRICS_IMPLEMENTATION as historical; record proposed layout was not built
- feature-tracking: Correct TOOL_REGISTRATION_GAPS (2026-09-09)
- fix: Correct cwd for uv run session-buddy server start
- frontmatter: Migrate adapter-architecture/\* docs
- frontmatter: Migrate architecture/\* docs
- frontmatter: Migrate auth/\* docs
- frontmatter: Migrate convergence-control-plane/UNIFIED_ROADMAP
- frontmatter: Migrate docs/api/ + docs/initialization/ (2 files)
- frontmatter: Migrate docs/design/ (3 files)
- frontmatter: Migrate docs/developer/ (6 files)
- frontmatter: Migrate docs/features/ (6 files)
- frontmatter: Migrate docs/integration/ (1 file)
- frontmatter: Migrate docs/migrations/ (4 files)
- frontmatter: Migrate docs/performance/ (3 files)
- frontmatter: Migrate docs/plans/ (3 files)
- frontmatter: Migrate docs/realtime/ (2 files)
- frontmatter: Migrate docs/reference/ (4 files)
- frontmatter: Migrate docs/schemas/ (2 files)
- frontmatter: Migrate docs/security/SECURITY_ARCHITECTURE.md
- frontmatter: Migrate docs/user/ (4 files)
- frontmatter: Migrate learning-pipeline/\* docs
- frontmatter: Migrate lifecycle/\* docs (incl. README)
- frontmatter: Migrate mcp-design/\* docs
- frontmatter: Migrate observability/\* docs
- frontmatter: Migrate oneiric-config/\* docs
- frontmatter: Migrate storage-consolidation/SYNC_IMPLEMENTATION
- Mark SKILL_METRICS_ARCHITECTURE as historical; sibling of unimplemented design
- mechanical: Normalize CLI form in docs/api/WEBSOCKET_API.md
- mechanical: Normalize CLI form in docs/guides/operational-modes.md
- mechanical: Normalize CLI form in docs/initialization/TAXONOMY_INITIALIZATION.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_COMPLETE.md
- mechanical: Normalize CLI form in docs/migrations/ONEIRIC_MIGRATION_PLAN.md
- mechanical: Normalize CLI form in docs/reference/service-dependencies.md
- mechanical: Normalize CLI form in docs/user/CONFIGURATION.md
- mechanical: Normalize CLI form in docs/user/DEPLOYMENT.md
- mechanical: Normalize CLI form in QUALITY_TRACKING_PROPOSAL
- mechanical: Normalize CLI form to `uv run session-buddy`
- Move CLAUDE_QWEN_CONFIG_SYNC to docs/archive (rename detection)
- refactor: Extract tool-registration gap acknowledgment to feature-tracking
- Refresh content of archived CLAUDE_QWEN_CONFIG_SYNC
- refresh: Bump stale Last Updated dates to 2026-09-09

### Testing

- integration: E2e tests for multi_project and natural_scheduling tools
- multi-project: Round-trip e2e for 5 tools with real MultiProjectCoordinator
- scheduling: Round-trip e2e for create/list/list_due/execute with real ReminderScheduler

### Internal

- gitignore: Apply Bodai canonical snippet

## [0.25.7] - 2026-09-06

### Fixed

- tests: Rename shim test files to resolve pytest import collision

### Documentation

- CLAUDE.md: Cross-reference MCP backend wiring discipline (Bodai-wide)

### Internal

- session-buddy: Raise fastmcp ceiling to \<5 (Bodai Phase 3)

## [0.25.3] - 2026-09-04

### Fixed

- Move TYPE_CHECKING-only imports to runtime scope

## [0.25.1] - 2026-08-30

### Added

- session-buddy: Add ecosystem_run_history MCP tool (Phase 1)

## [0.25.0] - 2026-08-29

### Added

- **BREAKING:** session-buddy: Rename BodaiCLIBase to OneiricCLIBase
- session-buddy: Wire shell CLI command (Plan Task 3.1.1)

### Changed

- session-buddy: Bump oneiric floor to >=0.20 for OneiricCLIBase
- session-buddy: Use path= instead of project_root= in load_settings()
- session-buddy: Use project_root= instead of path= in load_settings()

### Fixed

- session-buddy: Resolve ty comprehensive-hook failures

## [0.24.1] - 2026-08-28

### Added

- session-buddy: Adopt BodaiCLIBase + real doctor/health (Phase 3 Task 4.3)
- session-buddy: Bodai.apps entry-point (Phase 5.1)

### Fixed

- session-buddy: Anchor load_settings() project_root at package install location
- session-buddy: FURB123 use r.metadata.copy() instead of dict()
- session-buddy: Register ReflectionDatabaseAdapterOneiric in DI container
- session-buddy: Silence ty pre-existing errors + refurb FURB143

### Documentation

- readme: Bump Python badge from 3.13+ to 3.14+

### Internal

- deps: Bump oneiric floor to >=0.19.1

## [0.24.0] - 2026-08-24

### Added

- w3: Adopt security.signature action kit + add direct oneiric dep

### Fixed

- docs: Resolve two broken local links in PLAN_INDEX + decisions index

### Internal

- auth: Drop unused hashlib import
- Bump requires-python to >=3.14
- session-buddy: Bump tool-config pins from 3.13 to 3.14
- session-buddy: Uv python pin 3.14

## [0.23.0] - 2026-08-21

### Added

- session-buddy: Register discover_tools + deprecate ping alias

### Changed

- session-buddy: Use apply_tool_profile() from mcp-common 0.18.0
- session-buddy: Use bootstrap_baseline_tools from mcp-common

### Fixed

- session-buddy: Advanced_features + advanced_features_v2 — 2 tests
- session-buddy: App_monitor + conscious_agent — 3 tests
- session-buddy: App_monitor get_active_files naive/aware subtraction
- session-buddy: App_monitor tz-aware compare against system local time
- session-buddy: Bump mcp-common floor to >=0.19.0
- session-buddy: Catch duckdb.CatalogException in advanced_search
- session-buddy: Category_evolution + context_manager — 5 tests
- session-buddy: Code_indexing + health_check integration — 5 tests
- session-buddy: Conftest-sysmodules-pollution — 9 tests + suite unblock
- session-buddy: Crackerjack mocks, datetime normalization, insights trim, HttpSync non-dict result
- session-buddy: Database_pool + entity_extraction — 3 tests
- session-buddy: Datetime-tz-awareness — 6 test_parse_time_expression tests
- session-buddy: Defensive ResourceWarning + otel/test patches + logging
- session-buddy: Defensive subprocess except + recommendation tz awareness
- session-buddy: Duckdb-schema-missing — 1 test (duckpgq env-dependent skip)
- session-buddy: Extraction + entity + runtime_snapshots — 3 tests
- session-buddy: Health_checks + llm_providers — 6 tests
- session-buddy: Knowledge_graph close resets conn + session_manager DI/template RuntimeError handling
- session-buddy: Mcp_server_core + server_core git session — 6 tests
- session-buddy: Metrics + optimized_examples + progressive_search — 3 tests
- session-buddy: None-coverage defence + workflow patterns outer-exception envelope
- session-buddy: Phase6 + token_optimization + edge_cases — 3 tests
- session-buddy: Recommendation_helpers + resource_cleanup + server — 3 tests
- session-buddy: Refresh ARCHITECTURE.md Last Updated stamp (2026-08-19)
- session-buddy: Register baseline tools in optimized server
- session-buddy: Register baseline tools via register_baseline_tools
- session-buddy: Remove unused register_baseline_tools import
- session-buddy: Replace 'return None' with bare 'return' in fallback stubs
- session-buddy: Replace try/except stubs with direct local definitions
- session-buddy: Resolve 7 ty type-check errors
- session-buddy: Resolve datetime-tz-awareness + advanced_search DuckDB issues
- session-buddy: Resolve session_tools, server, state_writer test failures
- session-buddy: Runtime_snapshots OneiricMCPConfig/MCPServerSettings - 1 test
- session-buddy: Server_tools + serverless + session_manager — 9 tests
- session-buddy: Shell_adapter + token_optimizer + cli — 6 tests
- session-buddy: Suppress DTZ005/BLE001 with justification comments
- session-buddy: Sync port defaults (2026-08-19)
- session-buddy: Test_akosha_sync_integration.py — 13 tests
- session-buddy: Test_cache_tools.py — 2 tests
- session-buddy: Test_fastmcp_migration.py — 1 test
- session-buddy: Test_git_operations.py — 2 tests
- session-buddy: Test_mcp_crackerjack_tools.py integration — 12 tests
- session-buddy: Test_quality_scoring_helpers.py — 8 tests (cache TTL tz-naive, coverage precision fallback, git RuntimeError catch, CRACKERJACK_AVAILABLE=False contract, coverage-only synthesis)
- session-buddy: Test_search_tools_extras.py — 5 tests (KeyError in \_extract_mentioned_files)
- session-buddy: Test_serverless_storage_adapter.py — 9 tests (tz-aware compare)
- session-buddy: Test_session_tools.py FastMCP 3.4 — 18 tests
- session-buddy: Test_session_workflows.py — 1 test
- session-buddy: Test_skills_tracker.py — 8 tests (sqlite3.Row.get + missing schema columns)
- session-buddy: Test_worktree_manager_v2.py — 2 tests
- session-buddy: Use real mcp_common imports (no local stubs)
- session-buddy: Wire register_baseline_tools into registration system

### Documentation

- session-buddy: Add tool-profile rationale + CLAUDE.md subsection (W1.2 backfill)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix documented-but-not-wired audit findings (2026-08-19)
- session-buddy: Fix MCP-tool-hallucination audit findings (2026-08-19)
- session-buddy: Fix removed-but-referenced audit findings (2026-08-19)
- session-buddy: Refresh stale tool/line counts (2026-08-19)

### Testing

- session-buddy: Add doc-drift CI guard (2026-08-19)
- session-buddy: Per-repo baseline surface gate

## [Unreleased]

### Changed

- **feat!: rename `BodaiCLIBase` → `OneiricCLIBase`** in `session_buddy.cli.base`. Update local subclass to match the foundation rename.
- session-buddy: Conform to Bodai core MCP baseline (`discover_tools`, `get_liveness`, `get_readiness`, `health_check_all`). All four tools are registered on every `SESSION_BUDDY_TOOL_PROFILE`; `get_liveness`/`get_readiness`/`health_check_all` come from `mcp_common.health.register_health_tools`, `discover_tools` from the in-house `register_discovery_tools` meta-tool.

### Deprecated

- session-buddy: Deprecated the `ping` MCP tool. It now returns the canonical `{status, service, version, uptime_seconds}` envelope (same as `get_liveness`) and logs a WARN-level `DeprecationWarning` on every invocation. **Removed in 0.24.0** — consumers (Akosha's `run_fitness_analysis`, Mahavishnu's `session_buddy_tools.py`, Crackerjack's `otel_ingester.py`) should migrate to `get_liveness`.

## [0.22.1] - 2026-08-17

### Added

- session-buddy: Expand canonical ecosystem diagram with the storage service + Oneiric
- session-buddy: Mirror wave-11 mermaid CI guard from crackerjack

### Fixed

- session-buddy: Drop aspirational tables from MEMORY_ARCHITECTURE ER diagram
- session-buddy: Drop Redis L2 from cache-tier diagram (no redis client)
- session-buddy: Fix table names in developer ARCHITECTURE ER diagram
- session-buddy: Refine canonical diagram per wave-11 review
- session-buddy: Remove duplicate session lifecycle flowchart from README
- session-buddy: Rename \_\_code_ingest_file_impl to public code_ingest_file
- session-buddy: Replace pie chart in QUALITY_SCORING_V2 with table

### Documentation

- Fix broken badge images in README + Mahavishnu typos in ARCHITECTURE
- session-buddy: Apply 10 P0 doc drift fixes from 2026-08-12 audit
- session-buddy: Mark service-dependencies ecosystem diagram as canonical

### Internal

- gitignore: Add .coverage\* + untrack .coverage-ratchet.json (bodai 2026-08-17)
- session-buddy: Remove 6 archived duplicate diagram blocks
- session-buddy: Remove 6 trivially-low-info diagram blocks from active docs
- session-buddy: Strip PostgreSQL + Ollama from canonical diagram
- session-buddy: Widen DEFAULT_SKIP_DIRS to include .crackerjack + uv

## [0.22.0] - 2026-08-12

### Added

- Add CheckpointOrchestrator with retry, lock, narrow exceptions
- Add CheckpointPolicy + WorkingTreeInspector
- Add PendingCheckpoint marker + CheckpointMetrics
- Adopt coverage-ratchet at current coverage
- AutoCheckpointLoop with pending-marker drain + opt-in mid-task commits
- Channel_session_get_state MCP tool — read-back via from_dict
- Channel_session_get_state MCP tool — read-back via from_dict
- checkpoint: Add SnapshotCleanupTask (7-day TTL)
- checkpoint: Add stash-free SnapshotMechanism with hardened restore
- checkpoint: Add SubagentDetector with per-tree lockfile signal source
- checkpoint: Module re-exports + cleanup-snapshots CLI
- checkpoint: Promote PII-scrubbing helpers + migrate 5 log sites Extracts \_safe_transient_info and \_safe_error_message from orchestrator.py
- coverage-wave1: Regenerated backlog + end-of-wave delta (10 modules lifted)
- coverage: Batch 1a gate — 5 modules lifted, 0 new failures
- coverage: Batch 1a gate — 5 modules lifted, 0 wave-1 regressions (3 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (7 pre-existing flakies documented)
- coverage: Batch 1b gate — 5 modules lifted, 0 wave-1 regressions (F13 sys.modules fix applied; 2 pre-existing flakies documented)
- coverage: Wave-1 baseline manifest + first backlog doc
- crackerjack-tools: Harden \_format_metrics_section and add unavailable banner
- crackerjack: Producer retry invokes CLI fallback on timeout
- fallback: \_finalize() single observability-emit point
- fallback: Helper skeleton with lock and disabled check
- fallback: Parse output, post-filter empty sections, success return
- fallback: Subprocess invocation with split timeout/cancel handlers
- fallback: Wire \_finalize and OTel span across all outcomes
- feature-flags: Add enable_crackerjack_fallback with full wiring
- metrics: Register CRACKERJACK_FALLBACK\_\* counters and histogram
- precommit: Add Prometheus counter to channel_session_state_writer (task 145)
- quality-scoring: Synthesis emits None + unavailable: True
- quality-scoring: Wire try_crackerjack_cli into consumer chain
- Restore channel_session_get_state under canonical MCP path
- scripts: Coverage audit script with --self-test mode
- scripts: Deterministic backlog validator
- scripts: Wave-1 module selector + anti-target detection
- session-buddy: Hook single-flight gate + thin-shell plugin manifest
- session-buddy: Search_code_graph MCP tool (read-through facade over code_graphs)
- State_writer — validate-on-write at channel event boundaries
- State_writer — validate-on-write at channel event boundaries
- substrate-compat: Extract stamp/calltime pattern into shared helper (task 144)
- Wire CheckpointOrchestrator into session_manager with lite-mode bypass
- Wire cross-repo work accounting into checkpoint pipeline (wave-1)
- Wire track_channel_session to record_channel_session_state
- Wire track_channel_session to record_channel_session_state

### Changed

- adapter: Drop dead v1 SQL branches in conversation search
- crackerjack: Make pure calculation helpers @staticmethod
- Revert "merge: batch1a module5"
- Scrub PII from error paths + bounded outer run timeout
- Session-buddy (quality: 0/100) - 2026-08-04 23:02:05
- Session-buddy (quality: 0/100) - 2026-08-05 00:18:26
- Session-buddy (quality: 47/100) - 2026-08-04 01:58:34
- Session-buddy (quality: 66/100) - 2026-08-03 03:08:46
- Session-buddy (quality: 67/100) - 2026-07-29 21:37:40
- session-buddy: Coverage-improvement wave-1 design (v1)
- session-buddy: Coverage-improvement wave-1 design (v2)
- session-buddy: Coverage-improvement wave-1 implementation plan
- session-buddy: Cross-repo work accounting in checkpoint
- session-buddy: Cross-repo work accounting in checkpoint (v1)
- session-buddy: Cross-repo work accounting v2 (post-7-agent-review)
- session-buddy: Cross-repo work accounting v2 (post-power-trio)
- session-buddy: Cross-repo work accounting v3 (post-power-trio)

### Fixed

- adapter: Honor project filter in search_conversations + add plan
- channel: Close parallel-package hazard by deleting orphan mcp_tools
- checkpoint: Align narrow-exception tuple + remove catch-all + pin backoff
- checkpoint: Atomic pending-marker writes + malformed-state handling
- checkpoint: Close 2 additional C-5 str(exc) PII routes
- checkpoint: Close durability + TOCTOU + budget gaps surfaced by final review
- checkpoint: Rename to advisory wrapper + validate working_dir
- checkpoint: Restore missing PII-scrubbing helpers module
- checkpoint: Validate os.getcwd() in lifespan + strengthen lite-mode test
- cleanup: Collapse MergePrimitive.merge() + break intelligence_tools.py circular import
- Code_graph tool wireup + typer 0.27.1 regression + checkpoint cycle
- crackerjack-fallback: Address 14 final-review issues in single consolidated patch
- Env-var gate + call-time substrate compat (S-CHANNEL-DURABLE v1.1)
- fallback: Route get_feature_flags through module attribute and cover enabled path
- mcp: Restore blanket suppression for \_publisher.aclose()
- session-buddy: Deprecation-safe loop + symbol mapping in code-graph SQL fallback
- session-buddy: Remove orphan tool + sync profile docstring
- utils: 2 worktree MCP bugs (sanitization, timeout)

### Documentation

- channel-durable: Flip status to built per multi-agent review
- checkpoint: Clarify LockfileSignalSource.write() docstring
- coverage-wave1: Completion report
- observability: Add Crackerjack fallback alert rules and dashboard panel
- plan: Quality-scoring crackerjack fallback v2 - applies 5-agent review
- plan: Quality-scoring crackerjack fallback v3 - applies 10 new Criticals from v2 review
- plan: Restructure Tasks 9/11 to remove cross-task forward reference
- plan: S-CHANNEL-DURABLE — wire channel_session_state into session-buddy (4 tasks)
- plan: V5 - record 4 brief defects fixed in Task 5 implementer commit 49af617e
- preflight: Record crackerjack CLI flag-to-metric mapping
- Quality-scoring crackerjack CLI fallback implementation plan
- Reconcile auto-checkpoint review findings
- S-CHANNEL-DURABLE substrate key shape + thread_id collapse rationale
- S-CHANNEL-DURABLE wire-up spec
- spec: Quality-scoring crackerjack CLI fallback design
- spec: Quality-scoring crackerjack CLI fallback design v2
- task-13: Regenerate verification numerics per reviewer (ruff/tests/orphan/coverage)
- V4 - fix 4 plan-vs-reality discrepancies from Task 0 preflight

### Testing

- adapter: Cover vector-search project filter via VSS-enabled fixture
- channel: Rewrite durable_restart to producer-half only after consumer deletion
- checkpoint: End-to-end loop coverage + tautology fix
- checkpoint: Harden stash-spy against subcommand-position false positives
- checkpoint: Property-based keystone + stash-clobber regression + coverage gate
- coverage: Add cli_with_modes to pytest_runtest_setup re-attach list (F13)
- coverage: Fix shared-state race in test_resolve_default_db_returns_required_database
- coverage: Fix sys.modules pollution in TestModuleSysPathBranch (F13)
- coverage: Lift admin_shell_tracking_tools to 100% line / 100% branch
- coverage: Lift akosha_tools to ≥95% line / ≥90% branch
- coverage: Lift cli_with_modes to 100% line / 100% branch
- coverage: Lift history_cache to 100% line / 100% branch
- coverage: Lift prompt_tools to ≥95% line / ≥90% branch
- coverage: Lift session_buddy.cli to 100% line / 100% branch
- coverage: Lift session_buddy.utils.scheduler.time_parser to 99% line / 95% branch
- coverage: Replace pragma-hidden helpers with explicit call-counter assertions
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- Cross-process durability + completion report for S-CHANNEL-DURABLE
- fallback: 7 error-path tests covering all 10 outcomes
- fallback: Concurrency test asserts module-level lock serializes
- fallback: Real-subprocess integration test (gated, importorskip)
- Lift causal chains to full coverage
- Lift code graph to full coverage
- Lift conversation storage coverage

### Internal

- channel: Backfill <NEW> placeholder + drop defensive hasattr guard
- coverage-wave1: Close Phase 0 — observability stack ready
- coverage-wave1: Fix F3 — restore --ignore flag in test_invocation field
- coverage-wave1: Preflight baseline failure manifest
- gitignore: Also match .lycheecache/ directory form
- gitignore: Fix .lycheecache trailing slash; ignore .superpowers/
- Remove .superprofits/ scratch typo, add to .gitignore

## [0.21.0] - 2026-07-29

### Added

- complexity-score: Line-weighted cyclomatic average
- lint-score: Severity-tier weighting replaces issue count
- mcp: Add list_worktrees, create_worktree, remove_worktree tools
- security-score: Bandit severity tiers drive the score

### Changed

- Session-buddy (quality: 66/100) - 2026-07-27 02:35:44

### Fixed

- complexity-score: Drop complexity_weighted_avg orphan
- quality: Default-missing instead of default-perfect
- quality: First-wins semantic for all four metric slots
- worktree: Harden against argument injection, resource exhaustion, info disclosure

### Documentation

- Quality-scoring field audit implementation plan
- readme: Add Bodai Ecosystem Role section
- spec: Quality-scoring field audit design

### Testing

- Pin SessionBuddySettings.cache_root for both classes
- quality-scoring: Add metrics-registry regression net
- quality: Update fixtures for default-missing semantics
- registry: Whitelist build_status as diagnostic

### Internal

- deps: Bump crackerjack>=0.70.0; remove duplicated validator script; fix spec frontmatter
- Normalize LICENSE attribution to Robert Leslie and Wedgwood Web Works
- pyproject: Add [project.scripts] entry for session-buddy CLI
- stderr-parsing: Deprecate \_parse_stderr_metrics
- test-pass-rate: Drop orphan metric from quality_metrics

## [0.20.0] - 2026-07-21

### Added

- Add session-buddy plugin manifest + namespaced commands (additive)

### Fixed

- checkpoint: Add module-level 'import asyncio' to 7 files with antipattern
- checkpoint: Import asyncio at module level in session_manager.py
- checkpoint: Partial — remove dead lock + thread sync subprocess in scoring
- Coverage parser decimals + asyncio import (checkpoint bugfix batch)
- Dispatch git checkpoint ops via to_thread (partial)
- Single-flight coalescing on tools/call "checkpoint"

### Documentation

- Mark refactor plans shipped and update PLAN_INDEX
- plans: Async refactor plan for checkpoint contention
- plans: Mark 2026-07-16-checkpoint-async-refactor as shipped
- plans: Tick Phase 2-4 items shipped under refactor lineage
- session-buddy: Copy validator + regenerator + schemas (P7.A seed)
- session-buddy: Normalize loose docs/ + sub-store directories to unified frontmatter (P7.A sweep, batch 1/3)
- session-buddy: Normalize root-level + commands/ + templates/ + plugin pkg files (P7.A sweep, batch 2/3)

### Testing

- integration: Pin concurrent-checkpoint contention (RED)

### Internal

- session-buddy: Remove LICENSE (consolidated to root-level LICENSE)
- session-buddy: Sync uv.lock to pyproject.toml (0.19.21)

## [0.19.20] - 2026-07-13

### Changed

- Session-buddy (quality: 65/100) - 2026-07-13 05:42:38
- Session-buddy (quality: 67/100) - 2026-07-10 06:13:17
- Session-buddy (quality: 67/100) - 2026-07-11 01:43:47
- Session-buddy (quality: 77/100) - 2026-07-11 01:58:29
- Session-buddy (quality: 77/100) - 2026-07-11 02:05:33
- settings: Migrate session-buddy to OneiricMCPConfig

### Fixed

- session-buddy: Resolve 11 post-ty-migration issues

## [0.19.19] - 2026-07-04

### Added

- security: Add OWASP Agent Memory Guard at store_reflection write path
- session-buddy: Plan 3 Tier 1 — export_markdown + lint_memory MCP tools
- session-buddy: Plan 3 Tier 1 — wire export_markdown + lint_memory into server + profiles
- session-buddy: Plan 7 Phase 2 — FastMCP 3.4 consumer bump

### Changed

- Session-buddy (quality: 64/100) - 2026-06-29 13:54:09

### Fixed

- mcp: Drop spurious await on get_activity_summary
- session-buddy: Add ty ignore for optional-dep imports
- session-buddy: Align v2/legacy reflections schema + cache read paths
- session-buddy: Raise mcp-common floor + drop local source override (PyPI 0.17.0 ships submodule)
- session-buddy: Remove unused ty ignore directives
- session-buddy: Resolve ty errors across 6 batches

### Documentation

- plan: Phase 0 — session-buddy third-party notices

### Testing

- session-buddy: Task 4 — align test fixtures to new schema contracts

### Internal

- gitignore: Track .worktrees/ to silence worktree add artifacts
- gitignore: Untrack .lycheecache (lychee link-checker cache)
- Remove unused ty: ignore directives from mcp/telemetry.py
- session-buddy: Migrate [project.optional-dependencies] → [dependency-groups]

## [0.19.13] - 2026-06-15

### Testing

- Fan-out coverage push to 5 modules (~10% -> 77% peak)

## [0.19.12] - 2026-06-12

### Added

- akosha: Include source_type in sync payload (Item 1)
- conscious-agent: Multi-worker lock + unconditional access log
- ingesters: Claude_code_transcript ingester for LLM conversation capture
- mcp: Add distilled_skill_health tool (Item 4 cross-component)
- memory: Add migration --rollback and --verify-only safety nets
- memory: Add redaction library for transcript/PII scrubbing
- memory: Add v2 rewire columns, source_type CHECK, cross-tool index
- memory: Cross-tool search_by_source with source_type + project filter
- Memory_provenance table + memory_lineage MCP tool
- metrics: Expose Conscious Agent stats as Prometheus counters (Item 6)
- Rewire reflection adapter to v2 with redaction hook
- tier 10: add conftest-level db_path isolation fixture

### Changed

- search: Extract category-specific tool registration helpers (Item B)
- Session-buddy (quality: 60/100) - 2026-06-08 09:16:30
- Session-buddy (quality: 60/100) - 2026-06-08 11:59:08
- Session-buddy (quality: 60/100) - 2026-06-08 19:04:06
- Session-buddy (quality: 61/100) - 2026-06-05 18:46:10
- Session-buddy (quality: 61/100) - 2026-06-05 18:52:49
- Session-buddy (quality: 61/100) - 2026-06-05 19:11:31
- Session-buddy (quality: 61/100) - 2026-06-05 19:22:23
- Session-buddy (quality: 61/100) - 2026-06-05 19:28:42
- Session-buddy (quality: 62/100) - 2026-06-05 12:44:47
- Session-buddy (quality: 62/100) - 2026-06-05 18:30:24
- Session-buddy (quality: 62/100) - 2026-06-08 04:19:43
- Session-buddy (quality: 62/100) - 2026-06-08 06:23:30
- Session-buddy (quality: 62/100) - 2026-06-08 08:25:02
- Session-buddy (quality: 63/100) - 2026-06-08 06:35:48
- Session-buddy (quality: 64/100) - 2026-06-06 22:19:42
- Session-buddy (quality: 64/100) - 2026-06-07 00:24:56
- Switch v2 row IDs from UUID v4 to ULID
- tier 15: allow dots in branch names; reject .. for path traversal

### Fixed

- adapter+schema: Repair store_reflection + fingerprint_tools for v2 rewire
- fixup! chore(discovery): audit and fill ALL_TOOLS_REGISTRY (Item 5)
- fixup! feat(akosha): include source_type in sync payload (Item 1)
- fixup! feat(metrics): expose Conscious Agent stats as Prometheus counters (Item 6)
- tier 11: fix hardcoded dates and event loop staleness in tests
- tier 12: refine isolated_test_db_path fixture
- tier 13: fix broken DI fixture + worker hang/fail tests
- tier 14: route 4 DuckDB modules through get_settings() + fix telemetry test
- tier 16: fix 14 errors across 6 test files (logging, server_optimized, worktree_v2, instance_managers, query_rewriter, session_manager_high_impact, reflection_db)
- tier 17: fix get_stats key in health_checks + SSRF loopback allow
- tier 18: fix 3 more batch-isolated failures
- tier 19: fix 11 batch-isolated failures (git_operations + coverage_gaps)

### Documentation

- tier 20: doctor command + conftest pollution hardening + reflection shim

### Testing

- Mark DuckDB 1.5.3 bug as xfail in cascade tests

### Internal

- discovery: Audit and fill ALL_TOOLS_REGISTRY (Item 5)
- gitignore: Add backup file patterns to silence checkpoint tool artifacts
- tests: Clean up F401/F841 in test_akosha_sync_integration.py (Item C)
- Untrack and delete 55 historical *.backup/*.bak files

## [0.19.9] - 2026-06-02

### Changed

- Session-buddy (quality: 64/100) - 2026-06-02 15:18:05

## [0.19.8] - 2026-06-02

### Changed

- Session-buddy (quality: 62/100) - 2026-06-01 16:57:09
- Session-buddy (quality: 62/100) - 2026-06-01 17:08:42
- Session-buddy (quality: 62/100) - 2026-06-01 17:14:46
- Session-buddy (quality: 63/100) - 2026-06-01 18:49:23
- Session-buddy (quality: 63/100) - 2026-06-01 21:27:00
- Session-buddy (quality: 63/100) - 2026-06-02 04:10:50
- Session-buddy (quality: 63/100) - 2026-06-02 10:05:42

## [0.19.7] - 2026-05-31

### Changed

- Session-buddy (quality: 65/100) - 2026-05-31 06:58:06

## [0.19.5] - 2026-05-30

### Changed

- Session-buddy (quality: 63/100) - 2026-05-30 15:27:46

## [0.19.3] - 2026-05-30

### Changed

- Session-buddy (quality: 61/100) - 2026-05-22 07:57:08
- Session-buddy (quality: 63/100) - 2026-05-22 03:51:39
- Session-buddy (quality: 63/100) - 2026-05-23 02:18:51
- Session-buddy (quality: 63/100) - 2026-05-29 03:26:56

### Fixed

- reflection: Use settings pattern instead of deprecated db_path kwarg

### Testing

- session-buddy: Add tests for 3 uncovered adapters

## [0.19.0] - 2026-05-17

### Added

- llm: Add llama_server tier; update default fallback chain to minimax→llama_server→ollama

### Changed

- Consolidate LLMManager to delegate directly to mcp_common FallbackChain

### Fixed

- Address multi-agent review findings in LLMManager consolidation

## [0.18.0] - 2026-05-15

### Added

- Add the channel publisher for Phase 2 time-series publishing
- Wire the channel publisher in server startup via SESSION_BUDDY_PUBLISHER_URL

### Fixed

- Correct publisher_url docstring priority, close publisher on shutdown
- Channel publisher aclose, named task, stable tests, declare httpx dep
- Hoist the publisher out of loop, settings integration, robust test task drain

## [0.17.0] - 2026-05-10

### Fixed

- quality-scorer: Read .coverage SQLite file when coverage.json absent

## [0.16.4] - 2026-05-01

### Added

- Add code_call_chain and code_impact_analysis MCP tools
- Delegate MCP auth to mcp_common.auth, keep full backward-compat API

### Changed

- Session-buddy (quality: 60/100) - 2026-04-21 05:11:16
- Session-buddy (quality: 60/100) - 2026-04-21 21:25:27
- Session-buddy (quality: 61/100) - 2026-04-24 13:09:06
- Session-buddy (quality: 61/100) - 2026-04-24 13:17:04
- Session-buddy (quality: 61/100) - 2026-04-24 15:36:12
- Session-buddy (quality: 61/100) - 2026-04-24 15:46:45
- Session-buddy (quality: 61/100) - 2026-04-26 21:17:07
- Session-buddy (quality: 62/100) - 2026-04-21 06:50:45
- Session-buddy (quality: 62/100) - 2026-04-21 20:36:13
- Session-buddy (quality: 62/100) - 2026-04-21 21:01:47
- Session-buddy (quality: 62/100) - 2026-04-21 21:18:01
- Session-buddy (quality: 62/100) - 2026-04-21 21:24:17

## [0.16.0] - 2026-04-13

### Changed

- Update config, core, deps, docs, tests

## [0.15.0] - 2026-04-07

### Changed

- Update dependencies

### Fixed

- session: Allow external workspace paths in \_setup_working_directory

## [0.14.8] - 2026-04-05

### Changed

- Update core, deps

### Internal

- repo: Ignore coverage artifacts

## [0.14.7] - 2026-04-03

### Changed

- Update config, core, deps, docs, tests

## [0.14.6] - 2026-03-20

### Changed

- Session-buddy (quality: 64/100) - 2026-03-20 08:39:33
- Update dependencies

## [0.14.5] - 2026-03-20

### Changed

- Update dependencies

## [0.14.4] - 2026-03-20

### Added

- Add health check tools using mcp-common
- Add pre_compact_sync tool for PreCompactHook integration
- Add PyCharm IDE tools for Session-Buddy
- treesitter: Add tree-sitter integration for code analysis

### Changed

- Session-buddy (quality: 75/100) - 2026-02-22 06:07:44
- Update dependencies

### Fixed

- Correct import paths for auto-compaction and reflection database
- Correct test fixtures and imports for IDE tools
- Initialize reflection database before storing checkpoint
- Register MCP prompts for slash command support

### Internal

- Add archive/backup directories to gitignore
- Remove .idea from git tracking, update dependencies
- Update LICENSE copyright to 2026

## [0.14.3] - 2026-02-20

### Fixed

- Resolve two MCP tool bugs

## [0.14.2] - 2026-02-18

### Changed

- Session-buddy (quality: 63/100) - 2026-02-18 00:42:35
- Session-buddy (quality: 75/100) - 2026-02-17 11:27:34

## [0.14.1] - 2026-02-17

### Added

- Add JWT authentication to Session-Buddy WebSocket

### Changed

- Session-buddy (quality: 63/100) - 2026-02-17 08:34:17
- Session-buddy (quality: 63/100) - 2026-02-17 08:52:43
- Session-buddy (quality: 63/100) - 2026-02-17 08:55:08
- Session-buddy (quality: 63/100) - 2026-02-17 08:58:00
- Session-buddy (quality: 75/100) - 2026-02-17 06:25:18
- Session-buddy (quality: 75/100) - 2026-02-17 07:39:00
- Session-buddy (quality: 75/100) - 2026-02-17 08:18:08
- Update core, docs

### Fixed

- WebSocket integration tests - V4 migration foreign key bug

### Documentation

- Add Phase 4 completion summary
- Add Phase 4 production monitoring and API documentation
- Add session checkpoint summary

### Testing

- Add Phase 4 analytics and integration tests
- Add WebSocket server load testing script

### Internal

- Session checkpoint - Phase 4 complete, production-ready
- Session checkpoint after Phase 4 WebSocket deployment

## [0.14.0] - 2026-02-10

### Added

- Add 10 Priority 1 security tests and fix subprocess helper bugs
- Implement category evolution enhancements with temporal decay
- Implement Session-Buddy Category Evolution TODOs
- Integrate Phase 3 semantic relationship enhancement

### Changed

- Update config, core, deps, docs, tests
- Update config, core, deps, docs, tests

### Fixed

- mcp: Align Session-Buddy with streamable-http transport

### Documentation

- Add complete Session Buddy database improvements summary
- Consolidate documentation - Phase 2.1 file migration
- Create core documentation - Phase 2.2/2.3 complete

## [0.13.0] - 2026-01-24

### Changed

- Update config, core, deps, tests

## [0.12.0] - 2026-01-24

### Changed

- Increase refurb timeout in crackerjack settings
- Session Checkpoint - 2026-01-23
- Update config, core, deps, docs, tests

## [0.11.1] - 2026-01-21

### Changed

- Phase 5 Category Evolution complete + Fast Hook Fixes
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100)
- Session-buddy (quality: 73/100) - 2026-01-19 13:32:16
- Session-buddy (quality: 73/100) - 2026-01-20 00:41:33
- Update config, core, deps, docs, tests

### Documentation

- Update references from session-mgmt to session-buddy

## [0.11.0] - 2026-01-18

### Changed

- Session-buddy (quality: 68/100) - 2026-01-11 15:59:11
- Session-buddy (quality: 68/100) - 2026-01-12 02:32:02
- Session-buddy (quality: 73/100) - 2026-01-15 20:30:12
- Session-buddy (quality: 73/100) - 2026-01-16 09:04:50
- Session-buddy (quality: 73/100) - 2026-01-18 17:09:44
- Session-buddy (quality: 73/100) - 2026-01-18 21:09:16

### Internal

- Organize and clean up working documentation
- Organize root directory scripts and tests

## [0.10.12] - 2026-01-08

### Changed

- Session-buddy (quality: 66/100) - 2026-01-08 03:25:05
- Update config, deps, docs

## [0.10.9] - 2026-01-05

### Changed

- Session-buddy (quality: 64/100) - 2026-01-05 08:54:44

## [0.10.8] - 2026-01-04

### Changed

- Session-buddy (quality: 64/100) - 2026-01-04 02:02:49

## [0.10.6] - 2026-01-03

### Changed

- Session-buddy (quality: 64/100) - 2026-01-03 09:18:41

## [0.10.4] - 2025-12-26

### Changed

- Session-buddy (quality: 58/100) - 2025-12-26 23:18:32
- Session-buddy (quality: 61/100) - 2025-12-20 14:20:48
- Session-buddy (quality: 61/100) - 2025-12-20 14:26:34
- Update config, deps, docs

## [0.10.3] - 2025-12-19

### Changed

- Session-buddy (quality: 66/100) - 2025-12-19 13:11:49
- Update config, deps, docs

## [0.10.2] - 2025-12-19

### Changed

- Update core, deps, docs

## [0.10.1] - 2025-12-11

### Changed

- Update dependencies

## [0.10.0] - 2025-12-11

### Changed

- **BREAKING:** Rename project from session-mgmt-mcp to session-buddy
- Update config, core, deps, docs, tests

### Documentation

- Add comprehensive rename summary documentation

## [0.9.9] - 2025-12-09

### Changed

- Update config, core, deps

## [0.9.8] - 2025-12-03

### Changed

- Update config, core, deps, tests

## [0.9.7] - 2025-11-27

### Changed

- Update config, deps

## [0.9.6] - 2025-11-26

### Changed

- Update config, deps, docs

## [0.9.5] - 2025-11-26

### Changed

- Update config, core, deps, docs, tests

## [0.9.4] - 2025-11-19

### Changed

- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 10:20:15
- Session-mgmt-mcp (quality: 68/100) - 2025-11-19 21:35:03
- Update documentation

## [0.9.3] - 2025-11-17

### Added

- Phase 1 Day 1 - Storage adapter foundation (ACB migration)
- Phase 2 Days 4-5 - Serverless backend consolidation (ACB migration)

### Changed

- Phase 1 quick wins - remove unused code, simplify patterns
- Phase 2 - context manager simplification across codebase
- Phase 3 Day 1 - Create reusable utility modules for code deduplication
- Phase 3 Day 2 - Refactor memory_tools.py using utility modules
- Phase 3 Day 2 - Refactor search_tools.py using utility modules
- Phase 3 Day 3 - Refactor knowledge_graph_tools.py using utility modules
- Phase 3 Day 3 - Refactor monitoring_tools.py using utility modules
- Phase 3 Day 3 - Refactor serverless_tools.py using utility modules
- Phase 3 Day 3 - Refactor validated_memory_tools.py using utility modules
- Phase 3 Day 4 - Refactor llm_tools.py using utility modules
- Phase 3 Day 4 - Refactor session_tools.py using utility modules
- Phase 3 Day 4 - Refactor team_tools.py using utility modules
- Phase 4 Day 1 - Extract crackerjack utilities for modularity
- Phase 4 Day 2 - Extract quality analysis utilities
- Phase 4 Day 3 - Extract serverless storage backends
- Phase 4 Day 4 - Extract session lifecycle utilities
- Phase 4 Day 5 - Extract LLM provider modules
- Phase 5 Day 1 - Extract advanced search utilities
- Phase 5 Day 2 - Extract scheduler utilities
- Phase 5 Day 3 - Extract server core modules
- Session-mgmt-mcp (quality: 68/100) - 2025-11-17 00:49:01
- Update config, core, deps
- Update config, deps
- Update documentation

### Fixed

- Add ACB_LIBRARY_MODE environment variable to crackerjack subprocess calls
- bugfixes
- Fix critical type checking errors exposed by crackerjack

### Documentation

- Add comprehensive ACB migration plan
- Add comprehensive ACB migration plan
- Add Phase 1 refactoring summary
- Cleanup and reorganize documentation structure
- Complete Phase 2.5 - ACB Graph Adapter Investigation
- Complete Phase 3 - Testing & Validation (Production Ready)
- Phase 3 Refactoring Complete - Summary Document
- Phase 4 Day 13 - User Documentation Complete
- Phase 4 Refactoring Complete - Summary Document
- Phase 4 Refactoring Plan - Large File Modularization
- Phase 5 Refactoring Complete - Summary Document
- Phase 5 Refactoring Plan - Advanced Feature Modularization
- Update migration plan - Phase 1 complete
- Update migration plan - Phase 2 complete
- Update migration plan - Phase 4 Day 13 complete

### Testing

- Improve test infrastructure and fix pytest 9.0+ compatibility
- Optimize test suite for speed and efficiency

### Internal

- Apply auto-formatting fixes from crackerjack hooks
- Update uv.lock with ACB GitHub source

## [0.9.2] - 2025-11-12

### Changed

- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 01:16:15
- Session-mgmt-mcp (quality: 66/100) - 2025-11-09 03:04:03
- Update config, core, deps, docs, tests

## [0.9.1] - 2025-11-08

### Changed

- Update config, deps

## [0.8.0] - 2025-11-08

### Added

- architecture: Phase 2.1 - create server decomposition skeletons
- architecture: Phase 2.2 - extract 40 utility functions to server_helpers.py
- architecture: Phase 2.3 - extract quality engine (52 functions, 1,220 LOC)
- architecture: Phase 2.4 - extract advanced features (17 MCP tools, 621 LOC)
- architecture: Phase 2.5 - extract core infrastructure (17 functions, 2 classes, 614 LOC)
- architecture: Phase 2.6 - final cleanup (215 lines saved, 35.4% reduction)
- Complete Phase 1 ACB config migration
- Integrate mcp-common adapters and complete DuckPGQ knowledge graph (Week 2 Days 1-3)
- Migrate to ACB-backed cache adapters
- Phase 2 Priority 1 completion - add core module tests
- Phase 2 Priority 2 - comprehensive integration tests
- testing: Phase 2 - expand test coverage from 5.70% to 13.86% (111 new tests)
- Week 4 Day 3 - Knowledge Graph tests + Resource cleanup fixes
- Week 4 Days 1-2 - Health checks & server_core tests complete
- Week 4 Days 3-4 - Knowledge graph + LLM provider tests complete
- Week 5 Day 2 - Session Tools & Advanced Features Testing (51 tests, 100% pass rate)
- Week 5 Day 4 complete - Multi-project and app monitoring tests
- Week 8 Day 1 - Fix test isolation with before/after cleanup pattern

### Changed

- Complete all remaining complexity refactorings (11/11 done)
- DI pattern refinement and resource cleanup improvements
- Migrate serverless_mode.py to use aiocache instead of custom backends
- Modern Python style improvements (refurb FURB138, FURB107, FURB145, FURB168)
- Modernize SessionLifecycleManager DI pattern with Inject[] support
- Reduce cognitive complexity in OllamaProvider and knowledge graph tools
- Reduce complexity in cleanup and search functions (17→\<15)
- Reduce complexity of highest complexity functions (26, 28 → 10-12)
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 22:29:21
- Session-mgmt-mcp (quality: 68/100) - 2025-11-07 23:46:29
- Session-mgmt-mcp (quality: 70/100) - 2025-10-26 22:05:19
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 04:09:46
- Session-mgmt-mcp (quality: 70/100) - 2025-10-28 19:36:53
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 04:13:30
- Session-mgmt-mcp (quality: 70/100) - 2025-10-29 06:23:49
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 08:28:52
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 12:27:17
- Session-mgmt-mcp (quality: 70/100) - 2025-11-05 13:55:51
- Session-mgmt-mcp (quality: 71/100) - 2025-10-10 05:26:31
- Session-mgmt-mcp (quality: 71/100) - 2025-10-11 07:53:57
- Session-mgmt-mcp (quality: 75/100) - 2025-11-05 19:31:38
- Update config, core, deps, docs, tests
- Update depends.get() to depends.get_sync() for synchronous context

### Fixed

- Add safe JSON serialization for non-serializable objects in logging context
- Code quality improvements - type hints and style fixes
- Import typing as t to resolve NameError in SessionLifecycleManager
- PEP8 N806 - rename class variables from Logger/Requests to logger_class/requests_class
- Register SessionLogger in DI container to prevent checkpoint errors
- Replace all Any with t.Any and fix Logger DI reference
- Resolve remaining 7 unit test failures (Phase 2 Priority 2 completion)
- Resolve test infrastructure crisis - 14→0 collection errors
- Use depends.get_sync() for synchronous DI container access in server.py
- Week 4 regression fixes + technical debt documentation
- Week 6 Day 1 - DI environment handling and placeholder assertion

### Documentation

- Add ACB config migration summary and update README
- Add comprehensive code review for Week 2 Days 3-5 mcp-common integration
- Add comprehensive complexity refactoring progress tracker
- architecture: Add comprehensive server.py decomposition plan
- Comprehensive test coverage analysis and improvement plan
- Phase 2 Priority 1 completion summary and analysis
- phase1: Complete Phase 1 ACB foundation summary
- phase2: Add comprehensive Phase 2 progress summary
- Update comprehensive improvement plan with Phase 2 completion
- Week 3 checkpoint report - test infrastructure restoration complete
- Week 5 testing phase complete - comprehensive summary

### Testing

- Add comprehensive context manager tests (71 tests, 94.58% coverage)
- Add comprehensive health_tools tests and fix slow compaction test
- Add comprehensive tests for llm_providers.py helper functions
- Add comprehensive tests for memory_tools helper functions
- Add comprehensive tests for server.py helper functions
- Add comprehensive tests for Week 5 Day 3 modules (39 tests, 100% pass rate)
- Add comprehensive validated memory tools tests (38 tests, 80.86% coverage)
- Add knowledge graph adapter tests (27 tests, 17 passing, 52.16% coverage)
- Add knowledge_graph helper function tests (26 tests)
- Complete Week 5 Day 1 - Quality Engine & Crackerjack Tools coverage
- core: Update 9 files
- Implement comprehensive logging_utils tests

## [0.7.4] - 2025-10-08

### Documentation

- config: Update CHANGELOG, pyproject

## [0.7.3] - 2025-10-04

### Changed

- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 12:39:57

### Documentation

- config: Update CHANGELOG, pyproject, uv

## [0.7.2] - 2025-10-04

### Testing

- config: Update 4 files

## [0.7.1] - 2025-10-04

### Testing

- test: Update 14 files

## [0.7.0] - 2025-10-04

### Added

- Add MCP tool input validation for crackerjack integration

### Changed

- Session-mgmt-mcp (quality: 69/100) - 2025-10-04 01:27:41

### Documentation

- Add comprehensive crackerjack integration guide
- config: Update CHANGELOG, pyproject, uv

## [0.6.5] - 2025-10-03

### Testing

- config: Update 4 files

## [0.6.4] - 2025-10-03

### Testing

- docs: Update 6 files

## [0.6.3] - 2025-10-03

### Testing

- docs: Update 9 files

## [0.6.2] - 2025-10-03

### Changed

- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 02:50:35

### Testing

- config: Update 6 files

## [0.6.1] - 2025-10-03

### Testing

- config: Update 5 files

## [0.6.0] - 2025-10-03

### Changed

- Session-mgmt-mcp (quality: 69/100) - 2025-10-03 01:42:50

### Fixed

- Resolve hook failures and add coverage.json fallback

### Testing

- config: Update CHANGELOG, coverage, pyproject

## [0.5.3] - 2025-10-02

### Added

- Implement V2 quality scoring algorithm

### Changed

- quality_utils_v2: Fix refurb and complexipy violations
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 23:18:55

### Fixed

- quality: Add explicit float cast for type coverage
- quality: Resolve V2 linting issues

### Testing

- session_buddy: Update 7 files

### Internal

- Update coverage metrics to 32.6%
- Update coverage metrics to 32.7%

## [0.5.2] - 2025-10-01

### Documentation

- config: Update CHANGELOG, pyproject, uv

## [0.5.1] - 2025-10-01

### Documentation

- docs: Update 6 files

## [0.5.0] - 2025-10-01

### Changed

- Session-mgmt-mcp (quality: 73/100) - 2025-09-28 14:24:52
- Session-mgmt-mcp (quality: 73/100) - 2025-09-29 03:43:29
- Session-mgmt-mcp (quality: 73/100) - 2025-10-01 00:02:01

### Fixed

- test: Update 36 files

## [0.4.0] - 2025-09-28

### Changed

- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 02:47:23
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 12:47:38
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 13:02:12
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 16:41:30
- Session-mgmt-mcp (quality: 73/100) - 2025-09-22 21:29:16
- Session-mgmt-mcp (quality: 76/100) - 2025-09-19 10:25:31
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 21:25:38
- Session-mgmt-mcp (quality: 76/100) - 2025-09-20 22:48:31
- Unknown (quality: 73/100) - 2025-09-25 05:20:04

### Fixed

- Resolve critical type annotation and missing function issues

### Removed

- Remove redundant Claude memory integration documentation

### Documentation

- config: Update CHANGELOG, pyproject, uv

## [0.3.13] - 2025-09-18

### Testing

- config: Update 6 files

## [0.3.12] - 2025-09-18

### Changed

- Session-mgmt-mcp (quality: 76/100) - 2025-09-18 16:08:50

### Documentation

- core: Update 12 files

## [0.3.11] - 2025-09-18

### Changed

- Unknown (quality: 76/100) - 2025-09-17 13:45:47

### Documentation

- config: Update 4 files

## [0.3.10] - 2025-09-16

### Testing

- test: Update 12 files

## [0.3.8] - 2025-09-15

### Documentation

- config: Update 4 files

## [0.3.7] - 2025-09-15

### Changed

- Session-mgmt-mcp (quality: 80/100) - 2025-09-15 19:18:59
- Update config, deps, docs

## [0.3.6] - 2025-09-15

### Changed

- Update config, core, deps, docs

## [0.3.5] - 2025-09-15

### Changed

- Update config, deps, docs

## [0.3.4] - 2025-09-14

### Changed

- Update config, deps, docs

## [0.3.3] - 2025-09-14

### Changed

- Update config, deps, docs

## [0.3.2] - 2025-09-14

### Changed

- Initial commit - Claude Session Management MCP Server
- Session-mgmt-mcp (quality: 80/100) - 2025-09-14 22:34:27
- Update config, deps, docs, tests
