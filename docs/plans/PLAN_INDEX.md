# Plan Index

_Regenerated 2026-12-28 by `crackerjack.tools.plan_index_sync` (phase)._

### Docs: adr

| Path | Date | Status | Role | Topic | Title |
|---|---|---|---|---|---|
| _no entries with valid frontmatter_ | | | | | |

### Docs: plans

| Path | Date | Status | Role | Topic | Title |
|---|---|---|---|---|---|
| [`docs/plans/2026-07-16-checkpoint-async-refactor.md`](2026-07-16-checkpoint-async-refactor.md) | 2026-07-16 | `shipped` | `implementation` | `persistence` | Checkpoint Async Refactor (Multi-Session MCP Contention Fix) |
| [`docs/plans/2026-07-16-p7-cross-repo-playbook.md`](2026-07-16-p7-cross-repo-playbook.md) | 2026-07-16 | `active` | `implementation` | `lifecycle` | P7 Cross-Repo Plan-Lifecycle-Unification Playbook |
| [`docs/plans/2026-09-15-release-audit-external-symbols.md`](2026-09-15-release-audit-external-symbols.md) | 2026-09-15 | `active` | `implementation` | `tooling` | Release Audit: Cross-Repo / Dependency Symbol Claims |
| [`docs/plans/2026-10-29-embedding-dimension-migration.md`](2026-10-29-embedding-dimension-migration.md) | 2026-10-29 | `shipped` | `implementation` | `embeddings` | Embedding Dimension Migration — 2026-10-29 |
| [`docs/plans/2026-10-29-openai-embedding-provider-chain.md`](2026-10-29-openai-embedding-provider-chain.md) | 2026-10-29 | `complete` | `implementation` | `embeddings` | OpenAI Embedding Provider Chain — 2026-10-29 |
| [`docs/plans/2026-10-29-reflection-delete-tool.md`](2026-10-29-reflection-delete-tool.md) | 2026-10-29 | `active` | `implementation` | `memory-architecture` | Per-Reflection Delete Tool |
| [`docs/plans/2026-10-30-xdg-data-directory-migration.md`](2026-10-30-xdg-data-directory-migration.md) | 2026-10-30 | `shipped` | `implementation` | `storage-consolidation` | XDG Data Directory Migration — 2026-10-30 |
| [`docs/plans/2026-11-06-conversation-transcript-ingestion.md`](2026-11-06-conversation-transcript-ingestion.md) | 2026-11-06 | `draft` | `implementation` | `memory-architecture` | Conversation Transcript Ingestion Implementation Plan |
| [`docs/plans/2026-11-06-fleet-embedding-width-768.md`](2026-11-06-fleet-embedding-width-768.md) | 2026-11-06 | `draft` | `implementation` | `embeddings` | Fleet Embedding Width 1024 Implementation Plan |
| [`docs/plans/2026-11-07-task-metadata-single-store.md`](2026-11-07-task-metadata-single-store.md) | 2026-11-07 | `active` | `implementation` | `memory-architecture` | Task Metadata Single-Store Implementation Plan |
| [`docs/plans/2026-11-16-session-buddy-test-drift-audit.md`](2026-11-16-session-buddy-test-drift-audit.md) | 2026-11-16 | `draft` | `implementation` | `testing-infrastructure` | Session-Buddy Test Drift Audit |
| [`docs/plans/2026-11-30-content-keyed-kg-parse-cache.md`](2026-11-30-content-keyed-kg-parse-cache.md) | 2026-11-30 | `active` | `implementation` | `code-analysis` | Content-Keyed Parse Cache for the Code Knowledge Graph |

### Docs: specs

| Path | Date | Status | Role | Topic | Title |
|---|---|---|---|---|---|
| [`docs/specs/2026-07-27-quality-scoring-field-audit-design.md`](../specs/2026-07-27-quality-scoring-field-audit-design.md) | 2026-07-27 | `draft` | `canonical` | `convergence-control-plane` | Quality-Scoring Field Audit — Design |
| [`docs/specs/2026-07-27-ruff16-source-remediation-design.md`](../specs/2026-07-27-ruff16-source-remediation-design.md) | 2026-07-27 | `draft` | `canonical` | `convergence-control-plane` | Ruff 0.16 Source Remediation — Design |
| [`docs/specs/2026-08-10-s-channel-durable-design.md`](../specs/2026-08-10-s-channel-durable-design.md) | 2026-08-10 | `draft` | `canonical` | `persistence` | S-CHANNEL-DURABLE Design Spec |
| [`docs/specs/2026-11-05-conversation-transcript-ingestion-design.md`](../specs/2026-11-05-conversation-transcript-ingestion-design.md) | 2026-11-05 | `draft` | `canonical` | `memory-architecture` | Conversation Transcript Ingestion — Design |

### .claude/decisions

| Path | Date | Status | Role | Topic | Title |
|---|---|---|---|---|---|
| [`.claude/decisions/2026-09-26-launcher-server-subcommand.md`](../../.claude/decisions/2026-09-26-launcher-server-subcommand.md) | 2026-09-26 | `active` | `implementation` | `mcp-design` | Session-Buddy `server start` Launcher Migration Discovery |
| [`.claude/decisions/2026-11-21-duckdb-connection-lifetime-contracts.md`](../../.claude/decisions/2026-11-21-duckdb-connection-lifetime-contracts.md) | 2026-11-21 | `active` | `canonical` | `architecture` | DuckDB Connection Lifetime Contracts |
| [`.claude/decisions/2026-11-21-fastmcp-import-guard-governed-symbols.md`](../../.claude/decisions/2026-11-21-fastmcp-import-guard-governed-symbols.md) | 2026-11-21 | `active` | `canonical` | `mcp-design` | FastMCP Import Guard — Governed Symbols Only |
| [`.claude/decisions/README.md`](../../.claude/decisions/README.md) | 2026-08-24 | `active` | `canonical` | `decision-index` | Decisions Index |
| [`.claude/decisions/cross-repo-work-vs-eventbridge.md`](../../.claude/decisions/cross-repo-work-vs-eventbridge.md) | 2026-08-10 | `active` | `canonical` | `observability` | Cross-Repo Work (`cross_repo_work_v2`) vs EventBridge |
| [`.claude/decisions/deployability-discipline.md`](../../.claude/decisions/deployability-discipline.md) | 2026-09-26 | `active` | `canonical` | `deployability-discipline` | deployability discipline |

### Docs: followups

| Path | Date | Status | Role | Topic | Title |
|---|---|---|---|---|---|
| _no entries with valid frontmatter_ | | | | | |

## Lifecycle × Role Distribution

| Role \\ Lifecycle | draft | active | partial | shipped | complete | Total |
|---|---|---|---|---|---|---|
| `canonical` | 4 | 5 | · | · | · | **9** |
| `implementation` | 3 | 6 | · | 3 | 1 | **13** |
| `umbrella` | · | · | · | · | · | **0** |
| `historical` | · | · | · | · | · | **0** |
| `superseded` | · | · | · | · | · | **0** |
| **Total** | **7** | **11** | **·** | **3** | **1** | **22** |
