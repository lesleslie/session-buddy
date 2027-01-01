# Repository Guidelines

Canonical instructions for this repository. Claude Code reads this file
directly as `AGENTS.md`; edit this file.

## Project Overview

Session Buddy is a Claude Session Management MCP (Model Context Protocol) server
providing comprehensive session management for Claude Code across any project. It
operates as a standalone MCP server with an isolated environment to avoid
dependency conflicts.

## Project Structure & Module Organization

- `session_buddy/` hosts the runtime server (`server.py`), CLI entrypoint (`cli.py`), and integration adapters such as `crackerjack_integration.py`.
- Feature logic belongs in `session_buddy/core/`, `session_buddy/tools/`, and `session_buddy/utils/`; keep new modules narrow, protocol-driven, and well-typed.
- Tests reside in `tests/` with fixtures under `tests/fixtures/` and strategy notes in `tests/README.md`; mirror package paths when adding cases.
- Documentation lives in `docs/`; generated assets (`dist/`, `htmlcov/`, coverage outputs) should remain untouched.

## Task System

The session-buddy task system is the typed, persistent replacement for the built-in `TodoWrite`/`TaskCreate` tool family that Anthropic's upstream API does not advertise for `MiniMax-M*` models served through `https://api.minimax.io/anthropic` (server-side `tengu_vellum_ash` gate; verified 2026-09-29 against the issue trackers linked from the spec). All thirteen tools live under the `mcp__session-buddy__*` namespace.

Claim leases, comments, and commit-linked completion are documented in [`docs/task-claim-leases.md`](docs/task-claim-leases.md).

### Tools

| Tool | Purpose |
|------|---------|
| `tasks_create(content, tags, owner=None, due=None, priority='normal', effort=None, parent_task_id=None, metadata=None)` | Mint a new task. `owner` and `created_by` are **server-derived** from caller identity (caller-supplied values are silently overwritten). Tags MUST include `"task"` (Pydantic-validated). Returns a `Task` whose `id` matches `^t-[0-9a-f]{32}$`. |
| `tasks_list(status=None, owner=None, tag=None, parent_task_id=None, include_legacy=False, k=20, cursor=None)` | Filter by status/owner/tag with cursor pagination. Server-side: `owner` is **forced** to `caller_identity` regardless of caller input. `include_legacy=False` by default; legacy `tags=["todo"]` rows are excluded unless the caller opts in. |
| `tasks_get(task_id)` | Fetch by id; 404 (not 403) on missing or invisible — no info leak. |
| `tasks_update(task_id, request: UpdateTaskRequest)` | Mutate mutable fields. Caller-supplied `owner` / `created_by` / `completed_by` are **rejected** with `owner_mutation_forbidden`. `workflow_id` is server-set ONLY by the handoff tool. |
| `tasks_complete(task_id, result_notes=None, commit=None)` | Mark as done; owner-only (active lease holder on public/queue tasks may also complete). Optional `commit` must match `^[0-9a-fA-F]{7,64}$` and is stored as `completion_commit` (invalid → `invalid_commit`). Clears lease fields. **No implicit dispatch** — even if `result_notes` starts with `"HANDOFF: "` or a commit is supplied, no workflow is triggered. Use the mahavishnu handoff tool for that. |
| `tasks_link_workflow(task_id, workflow_id)` | Bind a task to its dispatched workflow (link-once, owner/service-principal only). |
| `tasks_search(query, project=None, min_score=None, k=10)` | Semantic search with `quick_search` parity (kind=task gate → visibility → min_score). |
| `tasks_history(task_id, k=50, cursor=None)` | Cursor-paginated change log; returns `{items: list[TaskEvent], next_cursor: str \| None}` with stored event types (`claimed`, `lease_renewed`, `lease_released`, `commented`, `completed`) and legacy `updated` entries. |
| `tasks_claim(task_id, ttl_seconds=86400)` | Claim with a bounded TTL lease (1..86400 s). Sets `claimed_by` / lease fields, transitions `open → in_progress`, records `claimed_from_status`, sets owner only when unset, and returns a one-time `lease_token` (only its hash is stored). Conflict → `already_claimed`. |
| `tasks_renew(task_id, ttl_seconds=86400, lease_token=None)` | Extend the caller's active lease. Expired → `lease_expired`; non-holder → `not_owner`. |
| `tasks_release(task_id, lease_token=None)` | Clear the lease, restore `claimed_from_status` when still `in_progress`, clear a claim-set owner, reset claim provenance. |
| `tasks_next(k=1, cursor=None, status=None, owner=None, tag=None, parent_task_id=None)` | Read-only: visible claimable (`open`/`blocked`, no active lease, unowned or owned-by-caller or public/queue) tasks ordered by priority then `created_at`. No event published. |
| `tasks_comment(task_id, body, lease_token=None)` | Append a 1..2000-char screened comment (`commented` history entry). Owner or active claimant only; comment bodies are never published on the task event bus. |

### Spec and skill

- **Spec**: [`docs/specs/2026-10-02-bodai-task-system-v1.1.md`](https://github.com/lesleslie/mahavishnu/blob/main/docs/specs/2026-10-02-bodai-task-system-v1.1.md) (lives in the mahavishnu repo; cross-references the goals, non-goals, and authz model).
- **Skill**: [`session_buddy/mcp/skills_catalog/bodai-session-buddy-task-system.md`](session_buddy/mcp/skills_catalog/bodai-session-buddy-task-system.md) — auto-discoverable via `mcp__akosha__list_ecosystem_skills`; consult it for the decision tree (ephemeral checklist vs persistent task vs mahavishnu handoff).

### Tasks vs `TodoWrite`

The `TodoWrite`/`TaskCreate` tools Anthropic ships to native Claude models are NOT available to `MiniMax-M*` models served through the upstream proxy. The `tasks_*` tools above are the Bodai-native replacement — strictly more capable than the defaults (cross-session persistence, git-branch linking via `auto-coordinate`, semantic read via akosha, explicit workflow dispatch via mahavishnu, server-side caller-identity authz).

## Build, Test, and Development Commands

### Installation & Setup

```bash
# Install all dependencies (development + production)
uv sync --group dev

# Install minimal dependencies (production)
uv sync

# Run server
python -m session_buddy.server

# Run server locally via the CLI; status confirms port 8678
uv run session-buddy start
uv run session-buddy status

# Run with debug logging
PYTHONPATH=. python -m session_buddy.server --debug

# Verify installation
python -c "from session_buddy.server import mcp; print('✅ MCP server ready')"
python -c "from session_buddy.reflection import ReflectionDatabase; print('✅ Memory system ready')"
```

### Quick Start

```bash
# Complete development setup
uv sync --group dev && pytest -m "not slow" && python -m crackerjack run -f
```

### Code Quality

```bash
# Quality checks only (fast hooks: Ruff check and format, codespell,
# mdformat, file and config checks, uv-lock, osv-scanner; comprehensive
# hooks: ty, semgrep, pyscn, betterleaks, refurb, creosote), applying safe fixes.
# Does not run Pyright, Bandit or Complexipy.
uv run python -m crackerjack run

# Quality checks plus the test suite
python -m crackerjack run -t

# Fast hooks only
python -m crackerjack run -f

# Comprehensive hooks only
python -m crackerjack run -c
```

Use Crackerjack as the canonical repo-wide quality and CI/CD gate when validating larger changes or matching CI locally.

### Testing

```bash
pytest                               # Run all tests
pytest -m "not slow"                 # Quick smoke tests (dev recommended)
pytest tests/unit/                   # Unit tests only
pytest tests/integration/            # Integration tests only
pytest -m performance                # Performance tests
pytest -m security                   # Security tests
pytest -n auto                       # Parallel execution (faster)
uv run pytest --cov=session_buddy --cov-report=term-missing  # Coverage
pytest --cov=session_buddy --cov-fail-under=41        # Enforce the 41% floor
```

Append `--maxfail=1` during rapid iteration.

### Workflows

```bash
# Pre-commit workflow
uv sync --group dev && python -m crackerjack run && pytest -m "not slow"

# Full quality gate (before PR)
pytest --cov=session_buddy --cov-fail-under=41 && python -m crackerjack run
```

## Coding Style & Naming Conventions

- Target Python 3.13 with explicit type hints; import typing as `import typing as t` and reference annotations via `t.` prefixes.
- Prefer `pathlib.Path`, f-strings, dataclasses, and protocol interfaces; avoid docstrings unless an API contract demands them.
- Keep functions short (cognitive complexity ≤13), adopt descriptive snake_case, and consolidate shared helpers within `utils/`.
- Keep the code async-first for I/O-heavy paths.
- Prefer graceful degradation over hard failure when optional components are unavailable.
- Maintain comprehensive type hints and structured responses for MCP tools.
- Follow the test progression: unit, integration, then functional coverage where needed.
- Use Crackerjack before landing non-trivial changes.

## Testing Guidelines

- Pair every module with pytest cases that mirror its path (e.g., `session_buddy/foo.py` → `tests/unit/test_foo.py`).
- Reuse the async fixtures provided; mark temporary failures with `@pytest.mark.xfail` and link the tracking issue.
- Maintain the march toward 85% coverage; regenerate HTML via `uv run pytest --cov ... --cov-report=html` and review `htmlcov/index.html` before submitting.

### Testing Architecture

**Structure**:

- **Unit** (`tests/unit/`): Core functionality, session permissions, reflection DB operations, async/await patterns, mock fixtures
- **Integration** (`tests/integration/`): End-to-end MCP workflows, tool registration/execution, concurrent database operations
- **Functional** (`tests/functional/`): Cross-component integration, user workflows, performance/reliability

**Features**: Async/await support, temporary database fixtures, data factories, performance metrics, mock MCP server

## Commit & Pull Request Guidelines

- Adopt conventional commits with scope, e.g., `fix(core): tighten session cleanup`; avoid bundling unrelated fixes.
- Provide PR descriptions that state intent, list executed checks, include coverage deltas, and link issues or MCP transcripts.
- Attach redacted logs or screenshots when altering CLI output or websocket telemetry; request review after pre-commit, pytest, and server smoke tests pass.

## Security & Configuration Tips

- Store MCP client configs as `example.mcp.json` derivatives and keep secrets out of version control.
- Audit runtime settings with `uv run python -c "from session_buddy.settings import SessionBuddySettings; print(SessionBuddySettings().model_dump_json())"`; rely on `tempfile` utilities for ephemeral paths.
- Review permission updates through the `permissions` MCP tool to uphold least-privilege defaults.

## Architecture Overview

### Oneiric Adapter Migration (COMPLETE)

Both database layers migrated to native DuckDB adapters (Oneiric):

**Phase 2-3**: Created `ReflectionDatabaseAdapter` and `KnowledgeGraphDatabaseAdapter` with hybrid sync/async pattern
**Phase 5**: Replaced external framework with direct DuckDB operations

```python
async def create_entity(self, name: str, ...) -> dict:
    """Async signature for API consistency, sync operation internally."""
    conn = self._get_conn()  # Sync DuckDB connection
    conn.execute("INSERT INTO kg_entities ...")  # Fast (<1ms)
    return {"id": entity_id, ...}
```

**Benefits**: Native DuckDB, improved connection pooling, better testability, zero breaking changes
**Details**: `docs/migrations/ONEIRIC_MIGRATION_PLAN.md`

### Layer Separation and Dependency Injection

**Details**: `docs/PHASE3_README.md`, `docs/PHASE3_ARCHITECTURE.md`

#### Layer Separation

```
MCP Layer (server.py)
    - FastMCP integration, Tool registration
    - Concrete implementations (MCPQualityScorer, MCPCodeFormatter)
         implements
    Core Layer Interfaces
    - QualityScorer (ABC), CodeFormatter (ABC)
         injected via DI
    Core Layer Components
    - SessionLifecycleManager, HooksManager
         uses
    Infrastructure Layer
    - Reflection database, Git operations, File system utilities
```

**Dependency Rules**:

1. **MCP Layer**: Implements Core interfaces, CAN import Core + Infrastructure
2. **Core Layer**: Contains interfaces/business logic, CAN import Infrastructure + ABC, CANNOT import MCP
3. **Infrastructure Layer**: Storage/utilities, CAN import stdlib + external deps, CANNOT import MCP/Core

#### Dependency Injection

```python
# Configure DI container (server startup)
from session_buddy.di import configure, get_sync_typed, reset

configure()  # Registers all singletons

# Get typed instance
manager = get_sync_typed(SessionLifecycleManager)

# Reset (testing)
reset()
```

**Registration Order** (critical):

1. SessionPaths → 2. SessionLogger → 3. SessionPermissionsManager →
2. QualityScorer (MCPQualityScorer/DefaultQualityScorer) →
3. CodeFormatter (MCPCodeFormatter/DefaultCodeFormatter) →
4. SessionLifecycleManager → 7. HooksManager

**Usage Patterns**:

```python
# Pattern 1: Constructor injection (preferred)
class SessionLifecycleManager:
    def __init__(self, quality_scorer: QualityScorer | None = None):
        self.quality_scorer = quality_scorer or get_sync_typed(QualityScorer)


# Pattern 2: Direct DI lookup (utilities)
def some_function():
    manager = get_sync_typed(SessionLifecycleManager)


# Pattern 3: Testing with mocks
manager = SessionLifecycleManager(quality_scorer=Mock(spec=QualityScorer))
```

#### Interface-Based Design

**Core layer defines interface**:

```python
class QualityScorer(ABC):
    @abstractmethod
    async def calculate_quality_score(
        self, project_dir: Path | None = None
    ) -> dict[str, Any]:
        pass
```

**MCP layer provides concrete implementation**:

```python
class MCPQualityScorer(QualityScorer):
    async def calculate_quality_score(
        self, project_dir: Path | None = None
    ) -> dict[str, Any]:
        from session_buddy.mcp.server import calculate_quality_score

        return await calculate_quality_score(project_dir=project_dir)
```

**Core layer provides fallback**:

```python
class DefaultQualityScorer(QualityScorer):
    async def calculate_quality_score(
        self, project_dir: Path | None = None
    ) -> dict[str, Any]:
        return {"overall": 75, "metrics": {}, "recommendations": []}
```

#### Reflection System Modularization

**Before**: `reflection_tools.py` - Compatibility wrapper around modular structure
**After**: Modular structure under `session_buddy/reflection/`

```
session_buddy/reflection/
|-- __init__.py - Public API
|-- database.py - Database class
|-- embeddings.py - Vector generation
|-- schema.py - Database structure
|-- search.py - Semantic/text search
|-- storage.py - CRUD operations
reflection_tools.py - Compatibility wrapper
```

**Benefits**: Clear separation, better testability, 100% backward compatibility

#### Architectural Benefits

- **Testability**: Core layer tested without MCP dependencies, DI supports test doubles
- **Maintainability**: Layer separation prevents circular dependencies, modular structure isolates changes
- **Extensibility**: Multiple implementations via DI, graceful degradation with fallbacks
- **Performance**: DI adds \<1ms overhead, singleton pattern prevents duplicates

### Core Components

**server.py** (~336 lines): Thin entrypoint that re-exports the FastMCP instance from `server_optimized.py` and runs `python -m session_buddy.server`. Bulk of the MCP wiring lives in `server_optimized.py`; profile-driven registrations live in `session_buddy/mcp/tools/profiles.py`.

**reflection_tools.py**: DuckDB database with FLOAT[1024] vector embeddings from the HTTP provider chain in `session_buddy/reflection/embeddings.py`, async architecture with executor threads, text search fallback

**crackerjack_integration.py**: Real-time parsing of Crackerjack output, quality metrics aggregation, test result analysis, command history learning

**tools/**: Organized MCP tool implementations (session, memory, search, crackerjack, LLM, team)

**core/**: Session state and lifecycle coordination

**di/**: Dependency injection configuration (`configure()`, `get_sync_typed()`, benefits: testability, reduced coupling)

**utils/**: Git operations, logging, quality scoring (V1 + V2 filesystem-based)

### Advanced Components

**multi_project_coordinator.py**: Cross-project coordination with `ProjectGroup`/`ProjectDependency` dataclasses, relationship types (related/continuation/reference), dependency-aware result ranking

**token_optimizer.py**: tiktoken-based token counting, auto-split responses >4000 tokens with `ChunkResult` pagination

**search_enhanced.py**: Faceted search (project, time, author, content type), aggregations, FTS5 full-text indexing

**interruption_manager.py**: File system monitoring, automatic context snapshots, session restoration

**serverless_mode.py**: Oneiric storage adapters (File, S3, Azure, GCS, Memory), session serialization, multi-instance support

**app_monitor.py**: IDE activity tracking, development behavior insights, workflow efficiency metrics

**natural_scheduler.py**: Natural language time parsing, background reminder service

**worktree_manager.py**: Git worktree operations, session coordination, branch management

### Key Design Patterns

#### 1. Async-First Architecture

```python
# ✅ Correct: Use executor for blocking operations
async def generate_embedding(text: str) -> np.ndarray:
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, _sync_embedding_generation, text)


# ❌ Avoid: Blocking the event loop
async def bad_embedding(text: str) -> np.ndarray:
    return _sync_http_client.post(embeddings_url, json={"input": text})  # Blocks!
```

#### 2. Graceful Degradation

- Optional dependencies fall back gracefully (embedding provider chain → text search)
- Memory constraints trigger automatic chunking/compression
- Error recovery continues despite component failures

#### 3. Local-First Privacy

- Embeddings come from the configured HTTP provider chain; the width is pinned by `session_buddy/memory/embedding_dim.py`
- Local DuckDB storage in `~/.claude/`
- Core session features stay local; semantic embeddings require the configured HTTP provider
- Complete user data control

#### 4. Selective Auto-Store (High Signal-to-Noise)

**Triggers**: Manual checkpoints (always), session end (always), quality delta ≥10, exceptional ≥90
**Skips**: Routine auto-checkpoints with minimal changes

**Configuration**:

```python
enable_auto_store_reflections: bool = True
auto_store_quality_delta_threshold: int = 10
auto_store_exceptional_quality_threshold: int = 90
auto_store_manual_checkpoints: bool = True
auto_store_session_end: bool = True
```

**Tags**: `manual_checkpoint`, `session_end`, `quality_improvement`, `quality_degradation`, `high-quality`, `good-quality`, `needs-improvement`, `user-initiated`, `quality-change`, `session-summary`

#### 5. Type-Safe Data Modeling

```python
@dataclass
class ProjectDependency:
    source_project: str
    target_project: str
    dependency_type: Literal["related", "continuation", "reference"]
    description: str | None = None
```

- Dataclass architecture, modern Python 3.13+ type hints, Pydantic runtime validation

#### 6. Performance-Optimized Vector Search

```sql
SELECT content, array_cosine_similarity(embedding, $1) as similarity
FROM conversations
WHERE similarity > 0.7
ORDER BY similarity DESC, timestamp DESC
LIMIT 20;
```

- FLOAT[1024] vectors, cosine similarity, hybrid semantic + temporal ranking

### Session Management Workflow

**Git Repositories (Automatic)**:

1. Start Claude Code - Session auto-initializes
2. Work normally - Automatic quality tracking
3. Run `/checkpoint` - Manual checkpoints with auto-compaction
4. Exit any way - Session auto-cleanup

**Non-Git Projects (Manual)**:

1. Start with `/start` (if you want session management)
2. Checkpoint with `/checkpoint` as needed
3. End with `/end` before quitting

**Automatic Initialization** (Git repos): Sets up `~/.claude` directory, syncs UV dependencies, analyzes project context, calculates maturity score, sets up permissions, crash resilient

**Enhanced Quality Monitoring** (`checkpoint`): Multi-factor quality score, automatic context compaction, Git commits with metadata, workflow recommendations

**Automatic Session Cleanup** (Git repos): Any disconnect/quit/crash, generates handoff docs, final quality assessment, cleanup artifacts, zero manual intervention

### Memory System Architecture

**DuckDB Schema**:

```sql
CREATE TABLE conversations (
    id TEXT PRIMARY KEY,
    content TEXT,
    embedding FLOAT[1024],  -- session_buddy.memory.embedding_dim.DEFAULT_EMBEDDING_DIM
    project TEXT,
    timestamp TIMESTAMP
);

CREATE TABLE reflections (
    id TEXT PRIMARY KEY,
    content TEXT,
    embedding FLOAT[1024],
    tags TEXT[]
);
```

**Vector Search**: HTTP embedding via the direct OpenAI leg in `session_buddy/reflection/embeddings.py` (`text-embedding-3-large` shortened with `dimensions=1024` via `OPENAI_API_KEY`), admitting only a leg whose width equals `DEFAULT_EMBEDDING_DIM`; the local chat `llama_server` leg is skipped because its width differs, and there is no `llama_embed` server or Bifrost gateway in the chain. A startup gate that fails when no eligible provider is reachable is planned in the wave-2 `sb-embedding-gate-health` slice (wired into the server lifespan); until it lands, query-time fallback is text search when no leg qualifies.

**Multi-Project**: `ProjectGroup`/`ProjectDependency` tables, cross-project search with dependency-aware ranking, typed relationships (continuation/reference/related)

## Configuration & Integration

### MCP Configuration

Uses global `~/.claude/.mcp.json` (recommended). Project-level `.mcp.json` removed as redundant.

```json
{
  "mcpServers": {
    "session-buddy": {
      "command": "python",
      "args": ["-m", "session_buddy.server"],
      "cwd": "/path/to/session-buddy",
      "env": {"PYTHONPATH": "/path/to/session-buddy"}
    }
  }
}
```

### Bodai Baseline MCP Surface

Session-Buddy conforms to the Bodai core MCP baseline — see `mahavishnu/docs/decisions/mcp-backend-wiring-discipline.md` (lives in the mahavishnu repo, applies Bodai-wide):

- `discover_tools(query)` — list registered tools, optionally filtered by name substring
- `get_liveness()` — `{status, service, version, uptime_seconds}` envelope
- `get_readiness()` — readiness probe over configured dependencies
- `health_check_all()` — dependency health summary

`ping` is preserved as a deprecated alias delegating to `get_liveness` (logs a WARN on every call). Removed in the next release — callers (Akosha, Mahavishnu, Crackerjack) should migrate to `get_liveness`.

### Directory Structure

- **~/.claude/logs/**: Session management logging
- **~/.claude/data/**: Reflection database storage

### Environment Variables

- `PWD`: Current working directory detection

### Oneiric Storage Adapters

**Backends**: `file` (default, dev), `s3` (AWS/MinIO), `azure`, `gcs`, `memory` (testing only)

**Configuration** (`settings/session-buddy.yaml`):

```yaml
storage:
  default_backend: "file"
  file:
    local_path: "${SESSION_STORAGE_PATH:~/.claude/data/sessions}"
    auto_mkdir: true
  s3:
    bucket_name: "${S3_BUCKET:session-buddy}"
    endpoint_url: "${S3_ENDPOINT:}"
    region: "${S3_REGION:us-east-1}"
```

**Benefits**: Multi-cloud support, environment variable support, native DuckDB, better connection pooling

**Migration**: `docs/migrations/ONEIRIC_MIGRATION_PLAN.md`

## Development Notes

### Dependencies

- **Core**: `fastmcp>=4.0.0,<5`, `duckdb>=1.5.3`, `pydantic>=2.13.4`, `crackerjack>=0.89.2`
- **Optional**: `tiktoken>=0.7.0` (the `llm` group) for token counting
- **Dev**: `pytest>=7`, `pytest-asyncio>=0.21`, `hypothesis>=6.70`, `coverage>=7`
- Isolated virtual environment prevents conflicts

## Available MCP Tools

**Total: 232 MCP tools** across 32 tool groups when `SESSION_BUDDY_TOOL_PROFILE=full` (verified 2026-12-29, measured against the live surface via `session_buddy.server_optimized.build_live_server()`). The profile is applied by the launcher when the server starts; see [README.md](README.md#available-mcp-tools) for complete list.

### Tool Profile System

Tools are gated by the `SESSION_BUDDY_TOOL_PROFILE` environment variable:

- `full` (default): Every register fn in `REGISTRATION_MAP` (`session_buddy/mcp/tools/profiles.py`)
- `standard`: Session lifecycle + search + hooks + conversation + extraction + knowledge_graph + cache + intent + crackerjack + monitoring + access_log + channel_session_state + channel_tracking + cross_repo_work (~15 tools)
- `minimal`: Session lifecycle + search + hooks (~3 tools)

Health tools are always-on at every profile via `SESSION_BUDDY_MANDATORY_GROUPS`.
For detailed rationale (group choices, publisher build pattern, subagent
recovery history): see
[docs/architecture/tool-profile-rationale.md](docs/architecture/tool-profile-rationale.md).

### Core Session Management (8 tools)

`start`, `checkpoint`, `end`, `status`, `permissions`, `auto_compact`, `quality_monitor`, `session_welcome`

### Memory & Search (14 tools)

**Search**: `search_reflections`/`reflect_on_past`, `quick_search`, `search_summary`, `get_more_results`, `search_by_file`, `search_by_concept`, `search_code`, `search_errors`, `search_temporal`
**Storage**: `store_reflection`, `reflection_stats`, `reset_reflection_database`

### Advanced Categories

- **Crackerjack integration**: `crackerjack_integration.py` parses real-time Crackerjack output; the `register_crackerjack_tools` group ships in the default profile.
- **LLM Management** (6): `list_llm_providers`, `test_llm_providers`, `generate_with_llm`, `chat_with_llm`, `configure_llm_provider`, `sync_claude_qwen_config`
- **Git Worktree** (3): Registered by `register_worktree_tools` in the default profile.

> **Note:** Two tool categories (App Monitoring, Interruption Management) are
> documented as available but have no `register_*` function in
> `session_buddy/mcp/tools/profiles.py`. See
> [docs/feature-tracking/TOOL_REGISTRATION_GAPS.md](./docs/feature-tracking/TOOL_REGISTRATION_GAPS.md)
> for the gap analysis and follow-up plan.

## Operational Notes

### LLM Provider Configuration

Session-Buddy uses MiniMax as the primary cloud LLM provider:

- **Primary provider**: `minimax` (OpenAI-compatible API at `https://api.minimax.io/v1`)
- **Fallback provider**: `ollama` (local at

# lychee: ignore

`http://localhost:11434`)

- **Default model (ecosystem-wide)**: `DeepSeek-Flash` (general and quick/background tasks).
- **Local override (this repo)**: `MiniMax-M2.7` — `minimax_default_model` in `settings/session-buddy.yaml` pins the older model for backward compatibility. Align with the ecosystem default by changing that key.
- **Provider chain**: `minimax -> ollama`

**Configuration** (in `settings/session-buddy.yaml` or environment variables):

- `minimax_api_key` / `MINIMAX_API_KEY` — MiniMax API key
- `minimax_base_url` — API endpoint (default: `https://api.minimax.io/v1`)
- `minimax_default_model` — Default model. Ecosystem default `DeepSeek-Flash`; this repo's `settings/session-buddy.yaml` overrides to `MiniMax-M2.7`.
- `zai_api_key` / `ZAI_API_KEY` — optional ZAI compatibility key
- `zai_base_url` — optional compatibility endpoint (default: `https://api.z.ai/api/coding/paas/v4`)
- `zai_default_model` — optional compatibility model (default: `glm-4.7`)
- `default_llm_provider` — Primary provider (default: `minimax`)
- `llm_fallback_chain` — Fallback order (default: `["minimax", "ollama"]`)

**Key files**:

- `session_buddy/llm_providers.py` — LLMManager with multi-provider support; API key validation and masking (`get_masked_api_key`, `validate_llm_api_keys_at_startup`)
- `session_buddy/settings.py` — MiniMax and ZAI settings fields in SessionBuddySettings
- `tests/integration/test_zai_fallback_chain.py` — Integration tests for provider fallback chain

### Token Optimization

Large MCP responses are chunked through `TokenOptimizer`; if a tool reports chunked output, retrieve subsequent chunks rather than expanding the tool response shape ad hoc.

### Crackerjack Integration

Session Buddy uses Crackerjack for linting, type checks, security, and test execution, and includes `crackerjack_integration.py` for parsing and reporting quality results.

Recommended workflow:

```bash
python -m crackerjack run
pytest -m "not slow"
pytest --cov=session_buddy --cov-fail-under=41
```

### Extending the System

For new MCP tools:

1. Add the tool in the appropriate `tools/` module.
2. Register it through the server wiring.
3. Add unit and integration coverage.
4. Update any relevant status or statistics surfaces.

For memory-system changes:

1. Update schema and storage behavior together.
2. Cover both embedding and fallback modes.
3. Verify local performance before expanding the feature surface.

### Troubleshooting

Use focused smoke checks before deeper debugging:

```bash
python -c "import session_buddy; print('ok')"
python -c "from session_buddy.server import mcp; print('mcp ok')"
python -c "import duckdb; print(duckdb.__version__)"
PYTHONPATH=. python -m session_buddy.server --debug
```

If search or embeddings fail, confirm the fallback path still works and avoid blocking core session features on optional semantic components.

## MCP Backend Wiring Discipline (Bodai-wide)

Every Bodai MCP server's `/health` endpoint must aggregate per-feed state
(`healthy | degraded | dead`) and return 503 when any feed is not healthy.
Every registered tool must have a working data feed exposing
`feed.entities_count`, `feed.last_updated_timestamp`, `feed.errors_total`,
`feed.cycles_total`. Every tool registration requires
`tests/integration/test_<tool>_e2e.py` asserting non-empty results.
End-to-end smoke tests in CI must spin up the server and assert non-empty
responses per tool. Monthly Bodai-wide audit cadence.

Canonical rule: `docs/decisions/mcp-backend-wiring-discipline.md` in the mahavishnu repo
(lives in the mahavishnu repo and is cross-referenced for the ecosystem).

When adding any new MCP tool to this repo:

- [ ] Tool registration includes `tests/integration/test_<tool>_e2e.py`.
- [ ] Data feed exposes the four mandatory metrics.
- [ ] `/health` aggregator includes this feed's state.
- [ ] CI smoke test calls this tool and asserts non-empty response.

## Merge workflow

The shared merge entry point is `python -m mahavishnu.core.merge_hook`
(invoked by Pax's `session_end` hook in mahavishnu); the per-repository
Claude Code `agent-merge-on-end.py` SessionEnd adapter was removed in
host-integration Phase 5. When the active worktree is on a feature branch
and the merge workflow contract is satisfied, the trigger squashes the
branch into local `main` and clears the worktree. The orchestration module
(`mahavishnu.core.merge_to_main`) and the `mahavishnu_merge_to_main` MCP tool
live in the mahavishnu repo. See
`docs/decisions/2026-10-03-trunk-based-agent-review.md` in the mahavishnu
repo for the full contract and the rationale.

**Push governance:** This repo retains user-controlled push. `git push origin main`
is governed by the user; see
`mahavishnu/docs/decisions/2026-10-03-mainautopush.md`
for the auto-push pattern that mahavishnu adopted (mahavishnu is the only
Bodai repo with auto-push; this repo does not). Until the user replicates
the decision locally, no `git push` is to be performed by automation.
