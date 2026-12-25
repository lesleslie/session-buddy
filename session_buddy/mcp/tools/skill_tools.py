"""Phase 1 server-published skills tools for Session-Buddy.

Exposes the ``mcp__session_buddy__session_buddy_list_skills`` and
``mcp__session_buddy__session_buddy_get_skill`` tools that advertise the
server-defined skills to Phase 2's installer and the Claude Code picker.
Skills live as markdown bodies under
``session_buddy/mcp/skills_catalog/<name>.md``.

This module is a thin server-specific wrapper around
:func:`mcp_common.skills_tools.build_register_skills_tools`. The
factory owns the mechanism — the B-4 allowlist, the B-6 body
normalization + content-hash, the wire shape, the success/error
envelope, and the registration plumbing. Session-Buddy owns the
policy: the catalog, where bodies live, the tool name prefix
(``"session_buddy_"``), how the signer is acquired (lifespan via
``signer_feed.get_signer_feed_state()``), and the signing function
(canonicalization via session-buddy's local
``canonical_payload_for_signing``).

H-6 collision (plan §11 H-6): the previous ``mcp__session_buddy__list_skills``
(returning LEARNED workflow patterns from the IntelligenceEngine) was
renamed to ``mcp__session_buddy__session_buddy_list_workflow_patterns`` in
the prior commit. This module reclaims the bare ``list_skills`` name for
the new packaging-metadata shape (per ``SkillMetadata``).

Security gates (per plan §11):

- **B-1** — every ``get_skill`` response carries an ed25519 signature over
  the canonicalized metadata (the Phase 2 installer verifies this before
  any write to ``~/.claude/skills/``).
- **B-4** — the path-traversal allowlist ``^[a-z0-9][a-z0-9._-]{0,62}$``
  lives in ``mcp_common.canonical_schemas._validators.NAME_OR_SERVER_RE``;
  the factory enforces it at the API boundary. The per-server regex copy
  that used to live here is gone.
- **B-6** — ``content_hash`` is the lowercase hex SHA-256 of the stripped
  body bytes. The factory computes it from the body so clients can verify
  against the same canonical content.
- **B-7** — each successful tool call invokes ``on_call``, which bumps
  ``SignerFeedState.cycles_total`` via :meth:`record_cycle` so the four
  mandatory feed signals stay accurate.

Non-goals:

- Body content is loaded at request time (L-6). No session-start pre-load.
- The 3 starter skills ship as static markdown files in
  ``skills_catalog/``; Phase 4's federation layer
  (``mcp__akosha__list_ecosystem_skills``) is what exposes them alongside
  the other 4 servers' catalogs.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from mcp_common.canonical_schemas.skill import SkillCanonicalSchema
from mcp_common.skills_tools import build_register_skills_tools

if TYPE_CHECKING:
    from mcp_common.fastmcp import FastMCP


# Catalog lives next to this module so deployment paths stay self-contained.
# The catalog is static — new skills are added by dropping a new ``.md``
# file under ``skills_catalog/`` and adding an entry to ``_STATIC_SKILLS``.
_CATALOG_DIR = Path(__file__).parent.parent / "skills_catalog"


# Phase 1: 3 starter skills with real session-buddy content. Each tuple
# is the body's filename (relative to ``skills_catalog/``), the semantic
# version, the description that goes in both the SkillMetadata AND the
# frontmatter, the list of MCP tool names the skill may invoke, and the
# dependency list (other skill names).
#
# Adding a new server-published skill: drop ``<name>.md`` under
# ``skills_catalog/`` AND add an entry below. The factory's catalog
# validation runs at module load — a missing file or duplicate name
# fails fast.
_STATIC_SKILLS: list[dict[str, Any]] = [
    {
        "name": "search-sessions",
        "body_filename": "search-sessions.md",
        "version": "1.0.0",
        "description": (
            "Use ONLY when the user explicitly types "
            "`/session-buddy:search-sessions` or selects this Skill from "
            "the picker to run hybrid semantic + lexical search across "
            "the Session-Buddy memory corpus. Do not auto-trigger. Routes "
            "through `mcp__session_buddy__session_buddy_search_by_concept` to find "
            "semantically similar reflections across the indexed "
            "conversation history, captured checkpoints, and learned "
            "patterns."
        ),
        "tool_refs": ["mcp__session_buddy__session_buddy_search_by_concept"],
        "allowed_tools": [
            "mcp__session_buddy__session_buddy_search_by_concept",
            "mcp__session_buddy__session_buddy_search_by_source",
            "mcp__session_buddy__session_buddy_quick_search",
            "Read",
        ],
        "dependencies": [],
    },
    {
        "name": "code-archaeologist",
        "body_filename": "code-archaeologist.md",
        "version": "1.0.0",
        "description": (
            "Use ONLY when the user explicitly types "
            "`/session-buddy:code-archaeologist` or selects this Skill "
            "from the picker to trace transitive caller/callee "
            "relationships of a symbol in the indexed Session-Buddy code "
            "graph. Do not auto-trigger. Routes through "
            "`mcp__session_buddy__session_buddy_code_call_chain` with configurable "
            "direction (callers | callees | both) and max_depth "
            "(1-10)."
        ),
        "tool_refs": ["mcp__session_buddy__session_buddy_code_call_chain"],
        "allowed_tools": [
            "mcp__session_buddy__session_buddy_code_call_chain",
            "mcp__session_buddy__session_buddy_code_impact_analysis",
            "mcp__session_buddy__code_search_symbols",
            "Read",
        ],
        "dependencies": [],
    },
    {
        "name": "pattern-capture",
        "body_filename": "pattern-capture.md",
        "version": "1.0.0",
        "description": (
            "Use ONLY when the user explicitly types "
            "`/session-buddy:pattern-capture` or selects this Skill from "
            "the picker to persist a high-quality workflow pattern into "
            "the Session-Buddy reflection database for cross-project "
            "reuse. Do not auto-trigger. Routes through "
            "`mcp__session_buddy__session_buddy_capture_successful_pattern` with strict "
            "outcome_score thresholding (>= 0.75 for cross-project "
            "promotion; 0.50-0.74 for project-local capture)."
        ),
        "tool_refs": ["mcp__session_buddy__session_buddy_capture_successful_pattern"],
        "allowed_tools": [
            "mcp__session_buddy__session_buddy_capture_successful_pattern",
            "mcp__session_buddy__session_buddy_search_similar_patterns",
            "mcp__session_buddy__session_buddy_apply_pattern",
            "Read",
        ],
        "dependencies": [],
    },
    {
        "name": "bodai-session-buddy-task-system",
        "body_filename": "bodai-session-buddy-task-system.md",
        "version": "1.0.0",
        "description": (
            "Use ONLY when the user explicitly types "
            "`/session-buddy:bodai-session-buddy-task-system` or selects "
            "this Skill from the picker to track, list, or complete work "
            "items that should survive the session. Routes through "
            "`mcp__session_buddy__tasks_*` for the typed task system, with "
            "fallback decision tree in the body for ephemeral vs. "
            "persistent, subagent TodoWrite delegation, mahavishnu workflow "
            "handoff, and akosha read-side analytics."
        ),
        "tool_refs": [
            "mcp__session_buddy__session_buddy_tasks_create",
            "mcp__session_buddy__session_buddy_tasks_list",
            "mcp__session_buddy__session_buddy_tasks_get",
            "mcp__session_buddy__session_buddy_tasks_update",
            "mcp__session_buddy__session_buddy_tasks_complete",
            "mcp__session_buddy__session_buddy_tasks_search",
            "mcp__session_buddy__session_buddy_tasks_history",
            "mcp__mahavishnu__mahavishnu_tasks_handoff_to_workflow",
            "mcp__akosha__tasks_blocking",
            "mcp__akosha__tasks_overdue_for",
            "mcp__akosha__tasks_similar_to",
        ],
        "allowed_tools": [
            "mcp__session_buddy__session_buddy_tasks_create",
            "mcp__session_buddy__session_buddy_tasks_list",
            "mcp__session_buddy__session_buddy_tasks_get",
            "mcp__session_buddy__session_buddy_tasks_update",
            "mcp__session_buddy__session_buddy_tasks_complete",
            "mcp__session_buddy__session_buddy_tasks_search",
            "mcp__session_buddy__session_buddy_tasks_history",
            "mcp__mahavishnu__mahavishnu_tasks_handoff_to_workflow",
            "mcp__akosha__tasks_blocking",
            "mcp__akosha__tasks_overdue_for",
            "mcp__akosha__tasks_similar_to",
            "Read",
            "Write",
        ],
        "dependencies": [],
    },
]


# Note: server_key uses underscore ("session_buddy"), not hyphen.
# The MCP tool name prefix is "session_buddy_" to match the
# existing wire names (mcp__session_buddy__session_buddy_*).
_SERVER_KEY = "session_buddy"


# Name-indexed view of the static catalog — built once at module load
# so the body loader can do O(1) lookups instead of scanning the list.
_STATIC_SKILLS_BY_NAME: dict[str, dict[str, Any]] = {
    entry["name"]: entry for entry in _STATIC_SKILLS
}


# --- Body source (server-specific) ------------------------------------


def _read_body(filename: str) -> str:
    """Load a skill body from the catalog, asserting the file exists.

    The validator at module load time catches missing files before any
    MCP request reaches the runtime path. Returns the body as UTF-8 text.
    """
    path = _CATALOG_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(
            f"Skill body {filename!r} missing from catalog at {path}"
        )
    return path.read_text(encoding="utf-8")


def _body_loader(name: str) -> str:
    """Factory's body source: read the file from disk.

    The factory's ``_build_unsigned_metadata`` calls this on demand for
    any catalog entry. The factory strips the returned string and
    computes the B-6 content_hash from the stripped bytes.
    """
    return _read_body(_STATIC_SKILLS_BY_NAME[name]["body_filename"])


# --- Signing policy (server-specific) ---------------------------------


def _sign(metadata: SkillCanonicalSchema) -> SkillCanonicalSchema:
    """Apply an ed25519 signature using the lifespan-owned signer.

    The factory hands the unsigned metadata to this callable and
    receives the signed copy. Acquires the signer via
    :func:`session_buddy.mcp.signer_feed.get_signer_feed_state`
    (lifespan-owned), canonicalizes via session-buddy's local
    :func:`canonical_payload_for_signing` (which strips the
    ``signature`` + ``server_pubkey_id`` fields before signing so the
    signature doesn't cover itself), and attaches the result.

    Raises if the signer feed state isn't initialized (server still
    starting up, or pre-Phase-1.5 lite mode). The factory converts the
    exception into the standard error envelope.
    """
    from session_buddy.mcp.signer_feed import get_signer_feed_state
    from session_buddy.skills_signer import canonical_payload_for_signing

    state = get_signer_feed_state()
    if state is None:
        raise RuntimeError("signer not initialized (server may still be starting up)")

    canonical = canonical_payload_for_signing(metadata.to_dict())
    signed = state.signer.sign(canonical)
    return metadata.model_copy(
        update={
            "signature": signed.signature_b64,
            "server_pubkey_id": signed.key_id,
        }
    )


# --- B-7 cycle bump (server-specific) ---------------------------------


def _on_call() -> None:
    """B-7: bump ``SignerFeedState.cycles_total`` on every tool call.

    The factory invokes this at the start of every list_skills and
    get_skill call so the four mandatory feed signals stay accurate.
    No-op if the signer feed state isn't initialized yet (matches the
    pre-refactor behavior).
    """
    from session_buddy.mcp.signer_feed import get_signer_feed_state

    state = get_signer_feed_state()
    if state is not None:
        state.record_cycle()


# --- Tool registration ------------------------------------------------


def register_skill_tools(app: FastMCP) -> None:
    """Register ``session_buddy_list_skills`` and ``session_buddy_get_skill``.

    Idempotent at module level (the static catalog is loaded once at
    import). Calling this twice is safe — FastMCP's ``@app.tool``
    decorator is idempotent within a single ``app`` instance.

    Delegates to :func:`mcp_common.skills_tools.build_register_skills_tools`
    with session-buddy's catalog, body source, signing policy,
    cycle-bump hook, and tool name prefix. The wire shape, allowlist
    enforcement, and envelope contract all live in the factory;
    session-buddy only owns the data, the signer, and the prefix.

    The tools access the lifespan-owned :class:`SkillsSigner` via
    ``get_signer_feed_state()``; if the server is running without the
    Phase 1.5 wiring (lite mode / pre-startup), both tools return an
    error envelope rather than raising.

    The call site is profile-gated (see
    ``session_buddy/mcp/tools/profiles.py``) so the tool registration
    respects the active ``SESSION_BUDDY_TOOL_PROFILE`` environment
    variable.
    """
    build_register_skills_tools(
        server_key=_SERVER_KEY,
        catalog=_STATIC_SKILLS,
        body_loader=_body_loader,
        sign=_sign,
        on_call=_on_call,
        tool_name_prefix=f"{_SERVER_KEY}_",
        # The hook and any in-flight clients expect the
        # "session_buddy_" prefix on both tool names.
    )(app)


__all__ = ["register_skill_tools"]
