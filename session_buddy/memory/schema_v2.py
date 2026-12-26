"""
Enhanced Memory Schema v2 - Memori-inspired categorization with DuckDB.

Combines Memori's superior categorization with session-mgmt's vector search.
"""

import logging
import re
import typing as t
from collections import defaultdict
from enum import StrEnum

from session_buddy.memory.embedding_dim import (
    DEFAULT_EMBEDDING_DIM,
    read_live_embedding_width,
)

logger = logging.getLogger(__name__)


class MemoryCategory(StrEnum):
    """
    Memory categories inspired by Memori's structured categorization.

    These categories enable intelligent memory organization and retrieval.
    """

    FACTS = "facts"  # Factual information (project names, tech stack)
    PREFERENCES = "preferences"  # User preferences (coding style, tools)
    SKILLS = "skills"  # User knowledge/expertise (languages, frameworks)
    RULES = "rules"  # Learned patterns/rules (workflows, best practices)
    CONTEXT = "context"  # Contextual information (current tasks, environment)
    CLAUDE_TURN = (
        "claude_turn"  # A single Claude conversation turn (transcript ingester)
    )


class MemoryTier(StrEnum):
    """
    Memory storage tiers for optimized retrieval.

    Inspired by Memori's short-term/long-term memory architecture.
    """

    WORKING = "working"  # Active context for current session (highest priority)
    SHORT_TERM = "short_term"  # Recently accessed or promoted memories
    LONG_TERM = "long_term"  # All historical memories


# DuckDB schema migration SQL
#
# ``__EMBEDDING_DIM__`` is substituted by ``schema_v2_sql()``. It is a
# literal placeholder rather than a ``str.format`` field because the DDL
# contains braces that are not format fields.
_SCHEMA_V2_TEMPLATE = """
-- Enhanced conversations table with Memori-inspired categorization
CREATE TABLE IF NOT EXISTS conversations_v2 (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    embedding FLOAT[__EMBEDDING_DIM__],  -- provider vector width

    -- Memori-inspired categorization
    category TEXT NOT NULL,  -- facts, preferences, skills, rules, context
    subcategory TEXT,
    importance_score REAL DEFAULT 0.5,  -- 0.0-1.0

    -- Memory tier management
    memory_tier TEXT DEFAULT 'long_term',  -- working, short_term, long_term
    access_count INTEGER DEFAULT 0,
    last_accessed TIMESTAMP,

    -- Metadata
    project TEXT,
    namespace TEXT DEFAULT 'default',
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    session_id TEXT,
    user_id TEXT DEFAULT 'default',

    -- Search optimization
    searchable_content TEXT,  -- For full-text fallback
    reasoning TEXT,  -- Why this memory is important

    -- Provenance + lineage (added Phase 0 v2 rewire)
    metadata VARCHAR,  -- JSON-encoded metadata (allowlist-filtered)
    source_type TEXT CHECK (
        source_type IS NULL OR source_type IN (
            'claude_code', 'crackerjack', 'mahavishnu_workflow', 'manual', 'migration', 'pax_session'
        )
    ),  -- claude_code | crackerjack | mahavishnu_workflow | manual | migration | pax_session
    turn_parent_id TEXT,  -- Parent turn in a transcript chain
    causal_parent_id TEXT  -- Parent that caused this memory to be written
);

-- Enhanced reflections table
CREATE TABLE IF NOT EXISTS reflections_v2 (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    embedding FLOAT[__EMBEDDING_DIM__],

    -- Memori-inspired structure
    category TEXT NOT NULL,
    importance_score REAL DEFAULT 0.5,
    memory_tier TEXT DEFAULT 'long_term',

    -- Tags and relationships
    tags TEXT[],
    related_entities TEXT[],

    -- Metadata
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    project TEXT,
    namespace TEXT DEFAULT 'default',

    -- Access tracking
    access_count INTEGER DEFAULT 0,
    last_accessed TIMESTAMP,

    -- Legacy compatibility columns (used by store_reflection)
    -- These are written alongside the v2 columns so the v2 table can
    -- serve as a drop-in replacement for the legacy reflections table.
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP,
    fingerprint BLOB,
    subcategory TEXT,
    -- v2 rewire missed this on initial rewire; legacy reflections has it.
    metadata JSON,

    -- Provenance columns (Track C of serverless-tiering plan, 2026-09-25).
    -- Populated by store_reflection when callers pass ``source_session_id`` /
    -- ``source_artifact_uri`` (or when the caller has previously encoded
    -- provenance as a ``provenance:<json>`` tag, which the impl auto-extracts).
    -- Both columns are NULLABLE: legacy reflections predate the encoding.
    source_session_id TEXT,
    source_artifact_uri TEXT
);

-- Entity extraction table (Memori pattern)
CREATE TABLE IF NOT EXISTS memory_entities (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,  -- person, technology, file, concept
    entity_value TEXT NOT NULL,
    confidence REAL DEFAULT 1.0,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (memory_id) REFERENCES conversations_v2(id)
);

-- Entity relationships (Memori pattern)
CREATE TABLE IF NOT EXISTS memory_relationships (
    id TEXT PRIMARY KEY,
    from_entity_id TEXT NOT NULL,
    to_entity_id TEXT NOT NULL,
    relationship_type TEXT NOT NULL,  -- uses, extends, references, related_to
    strength REAL DEFAULT 1.0,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (from_entity_id) REFERENCES memory_entities(id),
    FOREIGN KEY (to_entity_id) REFERENCES memory_entities(id)
);

-- Short-term memory promotion tracking
CREATE TABLE IF NOT EXISTS memory_promotions (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL,
    from_tier TEXT NOT NULL,
    to_tier TEXT NOT NULL,
    reason TEXT,
    priority_score REAL,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (memory_id) REFERENCES conversations_v2(id)
);

-- Access patterns tracking (for Conscious Agent)
-- ``memory_id`` is nullable: a search that hits nothing has no row in
-- ``conversations_v2`` to point at. ``query_text`` captures the raw
-- search string so the analysis loop can group by query pattern.
CREATE TABLE IF NOT EXISTS memory_access_log (
    id TEXT PRIMARY KEY,
    memory_id TEXT,  -- nullable: search hits often have no memory_id
    access_type TEXT,  -- search, retrieve, promote, demote
    query_text TEXT,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (memory_id) REFERENCES conversations_v2(id)
);

-- Column patches: idempotent ALTER TABLE guards for columns added after initial deployment.
-- DuckDB's CREATE TABLE IF NOT EXISTS does not add new columns to existing tables, so
-- any column added to a CREATE TABLE block above also needs an ADD COLUMN IF NOT EXISTS here.
-- These run BEFORE indexes so that indexes referencing new columns (e.g. source_type) succeed
-- even on databases that predate those columns.

-- conversations_v2: provenance + lineage columns (added Phase 0 v2 rewire)
ALTER TABLE conversations_v2 ADD COLUMN IF NOT EXISTS metadata VARCHAR;
ALTER TABLE conversations_v2 ADD COLUMN IF NOT EXISTS source_type TEXT;
ALTER TABLE conversations_v2 ADD COLUMN IF NOT EXISTS turn_parent_id TEXT;
ALTER TABLE conversations_v2 ADD COLUMN IF NOT EXISTS causal_parent_id TEXT;

-- reflections_v2: legacy compatibility columns (used by store_reflection)
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP;
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS fingerprint BLOB;
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS subcategory TEXT;
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS metadata JSON;

-- reflections_v2: provenance columns (Track C, 2026-09-25). Both nullable so
-- existing rows remain valid; the backfill script
-- (scripts/backfill_reflection_provenance.py) populates them from any
-- ``provenance:<json>`` tag entries that A-ext2 has already encoded.
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS source_session_id TEXT;
ALTER TABLE reflections_v2 ADD COLUMN IF NOT EXISTS source_artifact_uri TEXT;

-- Multi-project coordination tables.
--
-- These three back the MultiProjectCoordinator: the groups that bundle
-- repositories, the dependencies between them, and the links between
-- sessions in different projects. They lived in the retired V1 reflection
-- schema and were dropped along with it on 2026-10-04, which left every
-- coordinator write failing with a DuckDB CatalogException ("Table with
-- name project_groups does not exist"). They are restored here against
-- the same database the coordinator already writes to.
CREATE TABLE IF NOT EXISTS project_groups (
    id VARCHAR PRIMARY KEY,
    name VARCHAR NOT NULL,
    description TEXT,
    projects VARCHAR[] NOT NULL,
    created_at TIMESTAMP DEFAULT NOW(),
    metadata JSON
);

CREATE TABLE IF NOT EXISTS project_dependencies (
    id VARCHAR PRIMARY KEY,
    source_project VARCHAR NOT NULL,
    target_project VARCHAR NOT NULL,
    dependency_type VARCHAR NOT NULL,
    description TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    metadata JSON,
    UNIQUE(source_project, target_project, dependency_type)
);

CREATE TABLE IF NOT EXISTS session_links (
    id VARCHAR PRIMARY KEY,
    source_session_id VARCHAR NOT NULL,
    target_session_id VARCHAR NOT NULL,
    link_type VARCHAR NOT NULL,
    context TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT NOW(),
    metadata JSON
);

-- ``context`` was added after the initial deployment, so databases that
-- predate the column need an idempotent ADD COLUMN. DuckDB's CREATE TABLE
-- IF NOT EXISTS does not retrofit new columns onto existing tables.
ALTER TABLE session_links ADD COLUMN IF NOT EXISTS context TEXT DEFAULT '';

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_conversations_category ON conversations_v2(category, namespace);
CREATE INDEX IF NOT EXISTS idx_conversations_tier ON conversations_v2(memory_tier, importance_score DESC);
CREATE INDEX IF NOT EXISTS idx_conversations_namespace ON conversations_v2(namespace, project);
CREATE INDEX IF NOT EXISTS idx_conversations_timestamp ON conversations_v2(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_conversations_access ON conversations_v2(last_accessed DESC);

CREATE INDEX IF NOT EXISTS idx_reflections_category ON reflections_v2(category, namespace);
CREATE INDEX IF NOT EXISTS idx_reflections_tier ON reflections_v2(memory_tier);
-- Index for the new search_by_source_session MCP tool (Track C, 2026-09-25).
-- The column is NULLABLE so this index covers only non-NULL rows, which is
-- exactly what ``WHERE source_session_id = ?`` filters on.
CREATE INDEX IF NOT EXISTS idx_reflections_source_session
    ON reflections_v2(source_session_id);

CREATE INDEX IF NOT EXISTS idx_entities_type ON memory_entities(entity_type, entity_value);
CREATE INDEX IF NOT EXISTS idx_entities_memory ON memory_entities(memory_id);

CREATE INDEX IF NOT EXISTS idx_relationships_from ON memory_relationships(from_entity_id);
CREATE INDEX IF NOT EXISTS idx_relationships_to ON memory_relationships(to_entity_id);

CREATE INDEX IF NOT EXISTS idx_access_log_memory ON memory_access_log(memory_id, timestamp DESC);

-- Full-text search (fallback when embeddings are unavailable)
CREATE INDEX IF NOT EXISTS idx_conversations_fts ON conversations_v2(searchable_content);

-- Index for source_type lookups (most reads filter by project + recency).
-- Note: source_type CHECK constraint is defined inline in the CREATE TABLE
-- above (DuckDB does not support ALTER TABLE ... ADD CONSTRAINT).
CREATE INDEX IF NOT EXISTS idx_v2_source_type_project
    ON conversations_v2(source_type, project, timestamp DESC);

-- Memory provenance / lineage (Phase 1 Feature #4).
-- One row per memory write that declares a source_type. Records WHERE
-- each memory came from (source_ref, e.g. session id), WHEN it was
-- extracted, and WHICH model produced it.
--
-- Note: no FOREIGN KEY constraint here. DuckDB does NOT support
-- ``ON DELETE CASCADE`` on FOREIGN KEY constraints (Parser Error:
-- FOREIGN KEY constraints cannot use CASCADE, SET NULL or SET
-- DEFAULT). Cascading is application-level: callers that delete from
-- ``conversations_v2`` must also delete matching
-- ``memory_provenance`` rows in the same transaction (same pattern
-- as ``memory_entities`` and ``memory_promotions``).
CREATE TABLE IF NOT EXISTS memory_provenance (
    id TEXT PRIMARY KEY,
    memory_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_ref TEXT,
    extracted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    model TEXT
);
CREATE INDEX IF NOT EXISTS idx_provenance_memory ON memory_provenance(memory_id);
CREATE INDEX IF NOT EXISTS idx_provenance_extracted ON memory_provenance(extracted_at);

-- Per-project peer model (Honcho-style theory of mind, Phase 1.5 #2).
-- ``peer_id`` is the user/agent identifier, ``project_id`` scopes the
-- representation so cross-project leakage is impossible at the schema
-- level (composite primary key). ``representation_text`` is the
-- short, evolving user summary — initially heuristic, optionally
-- LLM-derived when the Conscious Agent runs.
--
-- Concurrency: writes use ``INSERT ... ON CONFLICT (peer_id, project_id)
-- DO UPDATE`` so two workers updating the same peer race harmlessly
-- (last-writer-wins on the row). The Conscious Agent's evidence
-- count lets us decide when re-derivation is worth the LLM cost
-- (plan §LLM Cost Ceiling: 50 calls/day/peer).
--
-- ACL note: this table is NOT consumed by any read path by default.
-- Cross-component consumers (Mahavishnu routing, Akosha analytics)
-- must check the ``peer_models:read`` permission before reading
-- (plan §Honcho: ``peer_models:read``/``peer_models:write`` ACL).
-- Session-Buddy exposes peer_context() but the ACL gate lives in
-- the calling tool, not in the adapter — adapters are infrastructure,
-- not policy.
CREATE TABLE IF NOT EXISTS user_models (
    peer_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    representation_text TEXT NOT NULL,
    last_updated TIMESTAMP NOT NULL DEFAULT now(),
    evidence_count INTEGER NOT NULL DEFAULT 0,
    model TEXT NOT NULL,
    PRIMARY KEY (peer_id, project_id)
);
CREATE INDEX IF NOT EXISTS idx_user_models_project ON user_models(project_id, last_updated DESC);

-- Causal Memory Chains (Phase 1.5 #3).
-- A directed graph over ``conversations_v2`` rows: ``from_id`` was
-- (probably) the cause of ``to_id``. The graph is walked in
-- :func:`walk_causal_chain` with a depth cap of 3 (per the plan's
-- cap-at-3 decision, cycle-safe via visited-set).
--
-- ``link_type`` is a free-form label (e.g. ``led_to``, ``elaborated``,
-- ``superseded``). The application decides the vocabulary. ``evidence``
-- is a weight in [0.0, 1.0] — links with evidence <= 0.5 are NOT
-- persisted by ``infer_causal_links`` (the plan's quality floor).
-- ``last_evidence_at`` is bumped on every observed reuse so the
-- Conscious Agent can prune links that haven't been touched in 90 days.
-- ``link_origin`` distinguishes ``observed`` (direct transcript pair,
-- parent_uuid_chain, or other ground-truth) from ``inferred``
-- (heuristic guess from co-occurrence).
--
-- Note: no FK to ``conversations_v2(id)`` because the source rows
-- are not necessarily conversations — the schema is open to links
-- from any future memory primitive (reflections, distilled skills,
-- etc.). Application-level cascade is in the adapter's delete path.
CREATE TABLE IF NOT EXISTS causal_links (
    id TEXT PRIMARY KEY,
    from_id TEXT NOT NULL,
    to_id TEXT NOT NULL,
    link_type TEXT NOT NULL,
    evidence REAL NOT NULL CHECK (evidence > 0.0 AND evidence <= 1.0),
    last_evidence_at TIMESTAMP NOT NULL DEFAULT now(),
    link_origin TEXT NOT NULL CHECK (link_origin IN ('observed', 'inferred')),
    created_at TIMESTAMP NOT NULL DEFAULT now(),
    depth INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_causal_from ON causal_links(from_id);
CREATE INDEX IF NOT EXISTS idx_causal_to ON causal_links(to_id);
CREATE INDEX IF NOT EXISTS idx_causal_last_evidence ON causal_links(last_evidence_at);

-- Skill Distillation (Phase 1.5 #6).
-- A distilled skill is a learnable pattern extracted from observed
-- session activity. The shape is "for problems like X, try Y because
-- Z worked in N prior cases" — three short fields plus evidence.
--
-- The CHECK constraint on ``importance_score >= 0.7`` is the plan's
-- quality floor: skills below this threshold are not persisted
-- (the distiller filters them out at the application layer). The
-- Conscious Agent's LLM synthesis path can also rewrite
-- ``suggested_approach`` into better prose. The data layer doesn't
-- care which path produced the text — the ``model`` column records it.
--
-- ``source_memory_ids`` is a JSON array (stored as VARCHAR per the
-- v2 ``metadata`` pattern, no native JSON column in DuckDB). Each
-- entry is a conversation id that contributed to the distillation.
-- This is provenance for the skill: "N prior cases" comes from this
-- list's length.
CREATE TABLE IF NOT EXISTS distilled_skills (
    id TEXT PRIMARY KEY,
    problem_pattern TEXT NOT NULL,
    suggested_approach TEXT NOT NULL,
    because TEXT NOT NULL,
    evidence_count INTEGER NOT NULL DEFAULT 0,
    source_memory_ids VARCHAR,  -- JSON array of conversation ids
    importance_score REAL NOT NULL CHECK (importance_score >= 0.7 AND importance_score <= 1.0),
    model TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT now(),
    last_reinforced_at TIMESTAMP NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_distilled_importance ON distilled_skills(importance_score DESC);
CREATE INDEX IF NOT EXISTS idx_distilled_last_reinforced ON distilled_skills(last_reinforced_at DESC);
"""

# v2.1 (added 2026-08-05, cross-repo-checkpoint-accounting plan, Task 2).
#
# ``session_windows`` is the new canonical conversation-identity table.
# ``conversations_v2`` is the Memori-style memory-entry table (one row per
# stored memory, id = memory entry id).  Prior v2.0 work conflated these
# two meanings: Task 2 of the 2026-08-05 plan splits them so the
# ``conversation_id`` returned by ``_start_impl`` is a UUIDv7 in 32-char
# lowercase hex form stored in ``session_windows.id``, while individual
# memory entries stay in ``conversations_v2`` with their own ids.  (Both
# were 26-char Crockford ULIDs before the 2026-10-11 uuid7 consolidation.)
#
# DuckDB does not support FOREIGN KEY constraints that reference another
# table from an ALTER, and we don't need CASCADE; referential integrity on
# ``cross_repo_work_v2.conversation_id -> session_windows.id`` is enforced
# at the application layer in the CrossRepoPusher via a
# ``SELECT 1 FROM session_windows WHERE id = ?`` probe before INSERT.
CROSS_REPO_CHECKPOINT_V2_1_DDL = """
CREATE TABLE IF NOT EXISTS session_windows (
    id              TEXT PRIMARY KEY,                -- UUIDv7 hex (32 chars)
    working_directory TEXT NOT NULL,
    project         TEXT,
    started_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    ended_at        TIMESTAMP WITH TIME ZONE,
    session_metadata JSON NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS cross_repo_work_v2 (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL,                  -- FK -> session_windows.id (app-layer)
    repo_name       TEXT NOT NULL,
    repo_path       TEXT NOT NULL,
    repo_role       TEXT,
    session_window_start  TIMESTAMP WITH TIME ZONE NOT NULL,
    session_window_end    TIMESTAMP WITH TIME ZONE NOT NULL,
    work_entries    JSON NOT NULL,
    contributor_sources JSON NOT NULL DEFAULT '[]',
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_cross_repo_work_v2_conv_repo
    ON cross_repo_work_v2 (conversation_id, repo_name);
"""

# The v2.1 DDL (cross-repo checkpoint tables) is appended to the canonical
# v2 SQL so the read-side ``require_reflection_database()`` adapter emits
# the new tables on a fresh DB. V1 was retired 2026-10-04 — there is no
# migration path from a V1 database; greenfield V2 only.


def schema_v2_sql(embedding_dim: int = DEFAULT_EMBEDDING_DIM) -> str:
    """Return the V2 DDL for the given embedding dimension.

    Args:
        embedding_dim: Width of the ``FLOAT[N]`` embedding columns. Must
            match the embedding provider's output width — see
            ``session_buddy.memory.embedding_dim``.

    Returns:
        The complete V2 schema DDL, ready to execute.
    """
    return (
        _SCHEMA_V2_TEMPLATE.replace("__EMBEDDING_DIM__", str(embedding_dim))
        + CROSS_REPO_CHECKPOINT_V2_1_DDL
    )


def conversations_v2_create_sql(embedding_dim: int = DEFAULT_EMBEDDING_DIM) -> str:
    """Return the canonical ``CREATE TABLE`` statement for ``conversations_v2``."""
    prefix = "CREATE TABLE IF NOT EXISTS conversations_v2"
    start = _SCHEMA_V2_TEMPLATE.index(prefix)
    end = _SCHEMA_V2_TEMPLATE.index(");", start) + 2
    return _SCHEMA_V2_TEMPLATE[start:end].replace(
        "__EMBEDDING_DIM__", str(embedding_dim)
    )


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table_columns(conn: t.Any, qualified_name: str) -> list[str]:
    cursor = conn.execute(f"SELECT * FROM {qualified_name} LIMIT 0")
    return [column[0] for column in (cursor.description or [])]


def _split_top_level(text: str, separator: str = ",") -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    index += 1
                else:
                    quote = None
        elif char == "-" and index + 1 < len(text) and text[index + 1] == "-":
            newline = text.find("\n", index + 2)
            if newline == -1:
                break
            index = newline
        elif char in ("'", '"'):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == separator and depth == 0:
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return parts


def _replace_source_type_check(column_def: str, required: str) -> str:
    lower = column_def.lower()
    check_index = lower.find("check")
    if check_index == -1:
        return column_def
    open_index = column_def.find("(", check_index)
    if open_index == -1:
        return column_def
    depth = 0
    quote: str | None = None
    end_index = len(column_def)
    index = open_index
    while index < len(column_def):
        char = column_def[index]
        if quote is not None:
            if char == quote:
                if index + 1 < len(column_def) and column_def[index + 1] == quote:
                    index += 1
                else:
                    quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                end_index = index + 1
                break
        index += 1
    allowed = re.findall(r"'([^']+)'", column_def[open_index:end_index])
    if required not in allowed:
        allowed.append(required)
    values = ", ".join(f"'{value}'" for value in allowed)
    check_sql = f"CHECK (source_type IS NULL OR source_type IN ({values}))"
    return column_def[:check_index] + check_sql + column_def[end_index:]


def _upgrade_conversations_v2_ddl(conn: t.Any, required: str) -> str | None:
    row = conn.execute(
        """
        SELECT sql FROM duckdb_tables()
        WHERE schema_name = 'main' AND table_name = 'conversations_v2'
        """
    ).fetchone()
    if not row or not isinstance(row[0], str):
        return None
    ddl = row[0]
    open_index = ddl.find("(")
    close_index = ddl.rfind(")")
    if open_index == -1 or close_index <= open_index:
        return None
    columns = _split_top_level(ddl[open_index + 1 : close_index])
    rewritten: list[str] = []
    changed = False
    for column in columns:
        lowered = column.lower()
        if "check" in lowered and "source_type" in lowered:
            updated = _replace_source_type_check(column, required)
            changed = changed or updated != column
            rewritten.append(updated)
        else:
            rewritten.append(column)
    if not changed:
        return None
    return ddl[: open_index + 1] + ",".join(rewritten) + ddl[close_index:]


def _column_name_from_ddl_part(part: str) -> str | None:
    lines = [
        line
        for line in part.splitlines()
        if line.strip() and not line.strip().startswith("--")
    ]
    stripped = "\n".join(lines).strip()
    if not stripped:
        return None
    upper = stripped.upper()
    if upper.startswith(("CHECK", "PRIMARY", "UNIQUE", "FOREIGN", "CONSTRAINT")):
        return None
    if stripped.startswith('"'):
        chars: list[str] = []
        index = 1
        while index < len(stripped):
            char = stripped[index]
            if char == '"':
                if index + 1 < len(stripped) and stripped[index + 1] == '"':
                    chars.append('"')
                    index += 2
                    continue
                return "".join(chars)
            chars.append(char)
            index += 1
        return None
    token = stripped.split(None, 1)[0]
    return token or None


def _live_conversations_columns(
    conn: t.Any,
) -> list[tuple[str, str, bool, str | None]]:
    rows = conn.execute(
        """
        SELECT column_name, data_type, is_nullable, column_default
        FROM duckdb_columns()
        WHERE schema_name = 'main' AND table_name = 'conversations_v2'
        ORDER BY column_index
        """
    ).fetchall()
    return [
        (
            str(row[0]),
            str(row[1]),
            bool(row[2]),
            row[3] if isinstance(row[3], str) else None,
        )
        for row in rows
    ]


def _fallback_conversations_v2_ddl(
    conn: t.Any,
    embedding_dim: int | None,
) -> str:
    live_width = read_live_embedding_width(conn, "conversations_v2")
    width = live_width or embedding_dim or DEFAULT_EMBEDDING_DIM
    canonical = conversations_v2_create_sql(width)
    open_index = canonical.find("(")
    close_index = canonical.rfind(")")
    if open_index == -1 or close_index <= open_index:
        msg = "cannot migrate conversations_v2: canonical DDL has no column list"
        raise RuntimeError(msg)
    canonical_columns = {
        name
        for part in _split_top_level(canonical[open_index + 1 : close_index])
        if (name := _column_name_from_ddl_part(part)) is not None
    }
    extra_definitions: list[str] = []
    for name, data_type, is_nullable, default in _live_conversations_columns(conn):
        if name in canonical_columns:
            continue
        definition = f"{_quote_identifier(name)} {data_type}"
        if not is_nullable:
            definition += " NOT NULL"
        if default is not None:
            definition += f" DEFAULT {default}"
        extra_definitions.append(definition)
    if not extra_definitions:
        return canonical
    joined = ",\n    ".join(extra_definitions)
    return canonical[:close_index] + ",\n    " + joined + "\n" + canonical[close_index:]


def _topological_table_order(conn: t.Any, root: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT table_name, referenced_table
        FROM duckdb_constraints()
        WHERE schema_name = 'main'
          AND constraint_type = 'FOREIGN KEY'
          AND referenced_table IS NOT NULL
        """
    ).fetchall()
    children: dict[str, set[str]] = defaultdict(set)
    parents: dict[str, set[str]] = defaultdict(set)
    for child, parent in rows:
        if child == parent:
            continue
        children[parent].add(child)
        parents[child].add(parent)
    reachable: set[str] = set()
    stack = [root]
    while stack:
        parent = stack.pop()
        for child in children.get(parent, set()):
            if child not in reachable:
                reachable.add(child)
                stack.append(child)
    remaining = {root} | reachable
    ordered: list[str] = []
    while remaining:
        ready = sorted(
            table for table in remaining if not (parents.get(table, set()) & remaining)
        )
        if not ready:
            msg = "foreign-key cycle prevents conversations_v2 migration"
            raise RuntimeError(msg)
        ordered.extend(ready)
        remaining.difference_update(ready)
    return ordered


def _table_ddls(conn: t.Any, tables: list[str]) -> dict[str, str]:
    if not tables:
        return {}
    placeholders = ", ".join("?" for _ in tables)
    rows = conn.execute(
        f"""
        SELECT table_name, sql FROM duckdb_tables()
        WHERE schema_name = 'main' AND table_name IN ({placeholders})
        """,
        tables,
    ).fetchall()
    return {name: sql for name, sql in rows if isinstance(sql, str)}


def _table_indexes(conn: t.Any, tables: list[str]) -> list[str]:
    if not tables:
        return []
    placeholders = ", ".join("?" for _ in tables)
    rows = conn.execute(
        f"""
        SELECT sql FROM duckdb_indexes()
        WHERE schema_name = 'main' AND sql IS NOT NULL
          AND table_name IN ({placeholders})
        """,
        tables,
    ).fetchall()
    return [sql for (sql,) in rows if isinstance(sql, str)]


def _copy_table_data(conn: t.Any, source_table: str, target_table: str) -> None:
    source_q = _quote_identifier(source_table)
    target_q = _quote_identifier(target_table)
    source_columns = _table_columns(conn, source_q)
    target_columns = _table_columns(conn, target_q)
    shared = [column for column in target_columns if column in set(source_columns)]
    if not shared:
        return
    columns = ", ".join(_quote_identifier(column) for column in shared)
    conn.execute(f"INSERT INTO {target_q} ({columns}) SELECT {columns} FROM {source_q}")


def _conversations_v2_source_checks(conn: t.Any) -> list[str] | None:
    """Return source_type CHECK texts, or None when conversations_v2 is absent."""
    exists = conn.execute(
        """
        SELECT 1 FROM duckdb_tables()
        WHERE schema_name = 'main' AND table_name = 'conversations_v2'
        """
    ).fetchone()
    if exists is None:
        return None
    check_rows = conn.execute(
        """
        SELECT constraint_text FROM duckdb_constraints()
        WHERE schema_name = 'main'
          AND table_name = 'conversations_v2'
          AND constraint_type = 'CHECK'
        """
    ).fetchall()
    return [
        row[0]
        for row in check_rows
        if isinstance(row[0], str) and "source_type" in row[0].lower()
    ]


def _migration_ddls(
    conn: t.Any,
    dependent_tables: list[str],
    required_source_type: str,
    embedding_dim: int | None,
) -> tuple[dict[str, str], str]:
    """Return dependent-table DDL and the rebuilt root DDL."""
    ddls = _table_ddls(conn, dependent_tables)
    missing = [table for table in dependent_tables if table not in ddls]
    if missing:
        msg = f"cannot migrate conversations_v2: missing DDL for {missing}"
        raise RuntimeError(msg)
    new_root_ddl = _upgrade_conversations_v2_ddl(conn, required_source_type)
    if new_root_ddl is None:
        new_root_ddl = _fallback_conversations_v2_ddl(conn, embedding_dim)
    return ddls, new_root_ddl


def _rebuild_conversations_v2(
    conn: t.Any,
    order: list[str],
    dependent_tables: list[str],
    ddls: dict[str, str],
    new_root_ddl: str,
    backups: dict[str, str],
) -> None:
    """Rebuild the conversations_v2 table tree in one transaction."""
    import duckdb

    try:
        conn.execute("BEGIN TRANSACTION")
        for table, backup in backups.items():
            conn.execute(
                f"CREATE OR REPLACE TABLE {_quote_identifier(backup)} AS "
                f"SELECT * FROM {_quote_identifier(table)}"
            )
        for table in reversed(order):
            conn.execute(f"DROP TABLE {_quote_identifier(table)}")
        conn.execute(new_root_ddl)
        _copy_table_data(conn, backups["conversations_v2"], "conversations_v2")
        for table in dependent_tables:
            conn.execute(ddls[table])
            _copy_table_data(conn, backups[table], table)
        for backup in backups.values():
            conn.execute(f"DROP TABLE {_quote_identifier(backup)}")
        conn.execute("COMMIT")
    except Exception as exc:
        try:
            conn.execute("ROLLBACK")
        except duckdb.Error:
            pass
        msg = f"failed to upgrade conversations_v2 source_type CHECK: {exc}"
        raise RuntimeError(msg) from exc


def _recreate_migration_indexes(conn: t.Any, indexes: list[str]) -> None:
    """Recreate indexes after a conversations_v2 rebuild, warning on failure."""
    import duckdb

    for index_sql in indexes:
        try:
            conn.execute(index_sql)
        except (duckdb.Error, OSError) as exc:
            logger.warning(
                "index recreation skipped after conversations_v2 migration "
                "(adapter rebuilds HNSW indexes after loading VSS): %s",
                exc,
            )


def ensure_source_type_vocabulary(
    conn: t.Any,
    required_source_type: str = "pax_session",
    *,
    embedding_dim: int | None = None,
) -> bool:
    """Upgrade an existing ``conversations_v2`` CHECK to admit a source type.

    Fresh databases get the updated CHECK from :func:`schema_v2_sql`. Existing
    databases whose ``source_type`` column was added by ``ALTER TABLE`` have no
    CHECK and need no migration. Only a database created with an older inline
    CHECK needs the table rebuilt. The rebuild runs in one transaction, keeps
    rows, dependent tables and their indexes, and rolls back untouched on
    failure.

    Returns:
        ``True`` when the table was rebuilt, ``False`` when no action was
        needed.
    """
    source_checks = _conversations_v2_source_checks(conn)
    if not source_checks:
        return False
    allowed_token = f"'{required_source_type}'"
    if any(allowed_token in check_text for check_text in source_checks):
        return False

    order = _topological_table_order(conn, "conversations_v2")
    dependent_tables = order[1:]
    ddls, new_root_ddl = _migration_ddls(
        conn, dependent_tables, required_source_type, embedding_dim
    )
    indexes = _table_indexes(conn, order)
    backups = {
        table: f"__sb_mig_{index}_{table}_bak" for index, table in enumerate(order)
    }
    _rebuild_conversations_v2(
        conn, order, dependent_tables, ddls, new_root_ddl, backups
    )
    _recreate_migration_indexes(conn, indexes)
    return True


# Migration from v1 to v2
MIGRATION_SQL = """
-- Migrate existing conversations to v2 schema
INSERT INTO conversations_v2 (
    id, content, embedding, category, memory_tier,
    project, timestamp, searchable_content
)
SELECT
    id,
    content,
    embedding,
    CASE
        WHEN content LIKE '%prefer%' THEN 'preferences'
        WHEN content LIKE '%error%' OR content LIKE '%bug%' THEN 'context'
        ELSE 'facts'
    END as category,
    'long_term' as memory_tier,
    project,
    timestamp,
    content as searchable_content
FROM conversations
WHERE id NOT IN (SELECT id FROM conversations_v2);

-- Migrate existing reflections
INSERT INTO reflections_v2 (
    id, content, embedding, category, tags, timestamp, project
)
SELECT
    id,
    content,
    embedding,
    'context' as category,  -- Default category
    tags,
    timestamp,
    NULL as project
FROM reflections
WHERE id NOT IN (SELECT id FROM reflections_v2);
"""
