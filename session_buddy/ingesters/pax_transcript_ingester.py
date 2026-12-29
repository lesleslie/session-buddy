"""Ingest Pax session transcripts into ``conversations_v2``.

Pax writes one JSONL transcript per session at
``~/.config/pydantic-ai-pax/hooks/state/transcripts/<session-id>.jsonl``.
Each record has ``type`` (``user`` / ``assistant``), ``message`` (``role``,
``content``, and sometimes ``model``), ``uuid`` and ``timestamp``. Message
content is either a string or a list of blocks: ``text``, ``tool_use`` and
``tool_result`` are the shapes Pax currently emits.

Stored vs skipped
-----------------
* One row is written per user/assistant message that contains at least one
  non-empty ``text`` block. Stored content is role-prefixed
  (``user: ...`` / ``assistant: ...``).
* ``tool_use`` names and counts are recorded in metadata; ``tool_use``
  inputs and ``tool_result`` bodies are never stored.
* A record whose only blocks are ``tool_use`` / ``tool_result`` / thinking /
  images has no prose and is skipped. Malformed JSON lines (including valid
  JSON that is not an object), meta records (``isMeta`` or ``is_meta``),
  summary/system records, unknown record types, mismatched roles such as
  ``type='user'`` with ``message.role='system'``, and sidechain records
  (unless explicitly requested) are also skipped.
* Provenance is written through the shared provenance-capable adapter writer
  with ``source_type='pax_session'`` and ``category='claude_turn'`` (the
  existing transcript-turn category; the name predates Pax).

Parent chaining
---------------
``turn_parent_id`` points at the row for the record's explicit parent UUID
when present (and resolvable), otherwise at the previous stored turn in
transcript order. A dangling ``parentUuid`` on the first stored turn leaves
``turn_parent_id`` NULL while its source UUID is still recorded in
``parent_uuid_chain`` metadata; a dangling parent on a later turn falls back
to the previous stored turn.

Idempotency
-----------
The source JSONL ``uuid`` is stored in allowlisted metadata as ``turn_uuid``
alongside ``source_session``. Before writing, existing
``(source_session, turn_uuid)`` pairs for each session are loaded from
``conversations_v2`` and skipped, so re-running over a growing transcript is
incremental and does not duplicate turns. This is check-then-act because the
shared writer has no unique key on ``(source_session, turn_uuid)`` yet:
sequential reruns are safe, but concurrent runs over the same session can
duplicate turns until the core slice's unique constraint lands.

Pax transcripts do not currently embed a ``sessionId`` or ``cwd``; the
filename stem supplies the session id and the optional ``project`` argument
(or a future record-level ``cwd`` / ``project`` / ``workspace`` field)
supplies project metadata. The server lifespan starts
``session_buddy.mcp.pax_transcript_lifespan.PaxTranscriptIngestLoop`` when
``session.pax_transcript_ingest_enabled`` is true, so new transcripts are
ingested automatically; this module remains the operator/CLI and importable
API entry point.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import typing as t
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import duckdb

from session_buddy.hooks.pax.contract import PAX_HARNESS
from session_buddy.stores.reflection_oneiric import (
    ReflectionDatabaseAdapterOneiric,
)
from session_buddy.stores.settings import ReflectionAdapterSettings

logger = logging.getLogger(__name__)

SOURCE_TYPE = "pax_session"
CATEGORY = "claude_turn"
DEFAULT_SOURCE_DIR = (
    Path.home() / ".config" / "pydantic-ai-pax" / "hooks" / "state" / "transcripts"
)

_TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
_PROJECT_MARKERS = frozenset({"Projects", "src", "repos", "code", "workspace"})
_CONVERSATION_TYPES = frozenset({"user", "assistant", "message"})


@dataclass(frozen=True, slots=True)
class PaxTurn:
    """One conversational turn parsed from a Pax transcript record."""

    uuid: str
    parent_uuid: str | None
    session_id: str
    timestamp: str | None
    role: str
    text: str
    tool_names: tuple[str, ...] = ()
    tool_counts: dict[str, int] = field(default_factory=dict)
    model: str | None = None
    token_usage: dict[str, int] = field(default_factory=dict)
    project: str | None = None
    is_sidechain: bool = False

    @property
    def content(self) -> str:
        """Return the role-prefixed stored content."""
        return f"{self.role}: {self.text}"


@dataclass(frozen=True, slots=True)
class ParsedTranscript:
    """Result of parsing one transcript file or line stream."""

    turns: tuple[PaxTurn, ...]
    malformed_lines: int = 0
    skipped_records: int = 0
    skipped_empty: int = 0
    session_id: str | None = None


@dataclass(slots=True)
class IngestStats:
    """Counts from one file or directory ingest run."""

    files_scanned: int = 0
    files_failed: int = 0
    sessions_seen: int = 0
    turns_parsed: int = 0
    turns_stored: int = 0
    turns_skipped_existing: int = 0
    turns_skipped_empty: int = 0
    skipped_records: int = 0
    malformed_lines: int = 0

    def merge(self, other: IngestStats) -> None:
        """Add another stats object's counts into this one."""
        self.files_scanned += other.files_scanned
        self.files_failed += other.files_failed
        self.sessions_seen += other.sessions_seen
        self.turns_parsed += other.turns_parsed
        self.turns_stored += other.turns_stored
        self.turns_skipped_existing += other.turns_skipped_existing
        self.turns_skipped_empty += other.turns_skipped_empty
        self.skipped_records += other.skipped_records
        self.malformed_lines += other.malformed_lines


def normalize_project_name(value: str | None) -> str | None:
    """Normalize a project path or bare name to its repository directory name."""
    if value is None:
        return None
    cleaned = value.strip().rstrip("/\\")
    if not cleaned:
        return None
    if "/" not in cleaned and "\\" not in cleaned:
        return cleaned
    path = Path(cleaned)
    parts = [part for part in path.parts if part not in (path.anchor, "/", "\\")]
    for index, part in enumerate(parts[:-1]):
        if part in _PROJECT_MARKERS:
            return parts[index + 1]
    return path.name or None


def _iter_blocks(content: object) -> list[dict[str, object]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if isinstance(content, dict):
        return [content]
    if isinstance(content, list):
        blocks: list[dict[str, object]] = []
        for item in content:
            if isinstance(item, dict):
                blocks.append(item)
            elif isinstance(item, str):
                blocks.append({"type": "text", "text": item})
        return blocks
    return []


def _extract_text_and_tools(
    content: object,
) -> tuple[list[str], tuple[str, ...], dict[str, int]]:
    text_blocks: list[str] = []
    tool_names: list[str] = []
    tool_counts: dict[str, int] = {}
    for block in _iter_blocks(content):
        block_type = block.get("type")
        if block_type == "text":
            text = block.get("text")
            if isinstance(text, str) and text.strip():
                text_blocks.append(text.strip())
        elif block_type == "tool_use":
            name = block.get("name")
            if isinstance(name, str) and name:
                tool_names.append(name)
                tool_counts[name] = tool_counts.get(name, 0) + 1
        # tool_result, thinking, image and unknown blocks are skipped.
    return text_blocks, tuple(tool_names), tool_counts


def _extract_token_usage(message: dict[str, object]) -> dict[str, int]:
    usage = message.get("usage")
    if not isinstance(usage, dict):
        return {}
    result: dict[str, int] = {}
    for key in _TOKEN_KEYS:
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            result[key] = value
    return result


def _extract_project(
    record: dict[str, object],
    message: dict[str, object],
    default_project: str | None,
) -> str | None:
    candidates: list[object] = [
        record.get("cwd"),
        record.get("project"),
        record.get("workspace"),
    ]
    record_metadata = record.get("metadata")
    if isinstance(record_metadata, dict):
        candidates.extend([record_metadata.get("cwd"), record_metadata.get("project")])
    candidates.extend([message.get("cwd"), message.get("project")])
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            normalized = normalize_project_name(candidate)
            if normalized:
                return normalized
    return normalize_project_name(default_project)


def _record_role(record: dict[str, object]) -> str | None:
    message = record.get("message")
    message_dict = message if isinstance(message, dict) else {}
    role = message_dict.get("role")
    record_type = record.get("type")
    if isinstance(record_type, str) and record_type not in _CONVERSATION_TYPES:
        return None
    if isinstance(role, str):
        return role if role in ("user", "assistant") else None
    if isinstance(record_type, str) and record_type in ("user", "assistant"):
        return record_type
    return None


def _record_parent_uuid(record: dict[str, object]) -> str | None:
    for key in ("parentUuid", "parent_uuid", "parentId"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _derive_turn_uuid(
    record: dict[str, object],
    session_id: str,
    role: str,
    timestamp: str | None,
    text: str,
) -> str:
    for key in ("uuid", "turn_uuid"):
        value = record.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    seed = json.dumps(
        {
            "session_id": session_id,
            "role": role,
            "timestamp": timestamp,
            "text": text,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return sha256(seed.encode("utf-8")).hexdigest()[:32]


def _parse_record(
    record: dict[str, object],
    *,
    session_id: str,
    default_project: str | None,
    include_sidechain: bool,
) -> tuple[PaxTurn | None, str]:
    if record.get("isMeta") or record.get("is_meta"):
        return None, "skipped"
    role = _record_role(record)
    if role is None:
        return None, "skipped"
    is_sidechain = bool(record.get("isSidechain") or record.get("is_sidechain"))
    if is_sidechain and not include_sidechain:
        return None, "skipped"
    message = record.get("message")
    message_dict = message if isinstance(message, dict) else {}
    content = message_dict.get("content", record.get("content"))
    text_blocks, tool_names, tool_counts = _extract_text_and_tools(content)
    if not text_blocks:
        return None, "empty"
    text = "\n".join(text_blocks).strip()
    if not text:
        return None, "empty"
    timestamp_raw = record.get("timestamp") or record.get("created_at")
    timestamp = timestamp_raw if isinstance(timestamp_raw, str) else None
    record_session = record.get("sessionId") or record.get("session_id")
    effective_session = (
        record_session.strip()
        if isinstance(record_session, str) and record_session.strip()
        else session_id
    )
    model_raw = message_dict.get("model") or record.get("model")
    model = model_raw if isinstance(model_raw, str) and model_raw else None
    usage_source = message_dict or record
    return (
        PaxTurn(
            uuid=_derive_turn_uuid(record, effective_session, role, timestamp, text),
            parent_uuid=_record_parent_uuid(record),
            session_id=effective_session,
            timestamp=timestamp,
            role=role,
            text=text,
            tool_names=tool_names,
            tool_counts=tool_counts,
            model=model,
            token_usage=_extract_token_usage(usage_source),
            project=_extract_project(record, message_dict, default_project),
            is_sidechain=is_sidechain,
        ),
        "ok",
    )


def parse_pax_lines(
    lines: t.Iterable[str],
    *,
    session_id: str,
    default_project: str | None = None,
    include_sidechain: bool = False,
) -> ParsedTranscript:
    """Parse Pax JSONL lines into canonical conversation turns."""
    turns: list[PaxTurn] = []
    malformed = 0
    skipped_records = 0
    skipped_empty = 0
    observed_session: str | None = None
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            malformed += 1
            continue
        if not isinstance(record, dict):
            malformed += 1
            continue
        turn, outcome = _parse_record(
            record,
            session_id=session_id,
            default_project=default_project,
            include_sidechain=include_sidechain,
        )
        if turn is None:
            if outcome == "empty":
                skipped_empty += 1
            else:
                skipped_records += 1
            continue
        observed_session = observed_session or turn.session_id
        turns.append(turn)
    return ParsedTranscript(
        turns=tuple(turns),
        malformed_lines=malformed,
        skipped_records=skipped_records,
        skipped_empty=skipped_empty,
        session_id=observed_session or session_id,
    )


def parse_pax_transcript(
    path: Path | str,
    *,
    session_id: str | None = None,
    project: str | None = None,
    include_sidechain: bool = False,
) -> ParsedTranscript:
    """Read and parse one Pax transcript JSONL file."""
    transcript_path = Path(path)
    resolved_session = session_id or transcript_path.stem
    text = transcript_path.read_text(encoding="utf-8", errors="replace")
    return parse_pax_lines(
        text.splitlines(),
        session_id=resolved_session,
        default_project=project,
        include_sidechain=include_sidechain,
    )


class PaxTranscriptIngester:
    """Write Pax transcript turns into ``conversations_v2`` idempotently."""

    def __init__(
        self,
        adapter: ReflectionDatabaseAdapterOneiric,
        *,
        source_dir: Path | str | None = None,
        project: str | None = None,
        include_sidechain: bool = False,
    ) -> None:
        self.adapter = adapter
        self.source_dir = (
            Path(source_dir).expanduser()
            if source_dir is not None
            else DEFAULT_SOURCE_DIR
        )
        self.project = normalize_project_name(project)
        self.include_sidechain = include_sidechain

    def _load_existing_turn_ids(self, session_id: str) -> dict[str, str]:
        rows = self.adapter.conn.execute(
            """
            SELECT id, metadata
            FROM conversations_v2
            WHERE source_type = ?
            """,
            [SOURCE_TYPE],
        ).fetchall()
        mapping: dict[str, str] = {}
        for row_id, metadata_raw in rows:
            if isinstance(metadata_raw, dict):
                metadata = metadata_raw
            elif isinstance(metadata_raw, str):
                try:
                    metadata = json.loads(metadata_raw)
                except json.JSONDecodeError:
                    continue
            else:
                continue
            if not isinstance(metadata, dict):
                continue
            if metadata.get("source_session") != session_id:
                continue
            turn_uuid = metadata.get("turn_uuid")
            if isinstance(turn_uuid, str) and turn_uuid:
                mapping[turn_uuid] = row_id
        return mapping

    def _metadata_for_turn(
        self,
        turn: PaxTurn,
        parent_uuid: str | None,
        extracted_at: str,
    ) -> dict[str, object]:
        metadata: dict[str, object] = {
            "source_session": turn.session_id,
            "turn_uuid": turn.uuid,
            "parent_uuid_chain": [parent_uuid] if parent_uuid else [],
            "extracted_at": extracted_at,
            "harness": PAX_HARNESS,
        }
        if turn.timestamp:
            metadata["turn_timestamp"] = turn.timestamp
        if turn.model:
            metadata["model"] = turn.model
        if turn.tool_names:
            metadata["tool_names"] = list(turn.tool_names)
        if turn.tool_counts:
            metadata["tool_counts"] = turn.tool_counts.copy()
        if turn.token_usage:
            metadata["token_usage"] = turn.token_usage.copy()
        effective_project = turn.project or self.project
        if effective_project:
            metadata["project"] = effective_project
        if turn.is_sidechain:
            metadata["is_sidechain"] = True
        return metadata

    async def ingest_file(
        self,
        path: Path | str,
        *,
        session_id: str | None = None,
    ) -> IngestStats:
        """Ingest one transcript file, skipping turns already present."""
        await self.adapter.initialize()
        parsed = parse_pax_transcript(
            path,
            session_id=session_id,
            project=self.project,
            include_sidechain=self.include_sidechain,
        )
        stats = IngestStats(
            files_scanned=1,
            sessions_seen=len({turn.session_id for turn in parsed.turns}),
            turns_parsed=len(parsed.turns),
            turns_skipped_empty=parsed.skipped_empty,
            skipped_records=parsed.skipped_records,
            malformed_lines=parsed.malformed_lines,
        )
        extracted_at = datetime.now(UTC).isoformat()
        existing_by_session: dict[str, dict[str, str]] = {}
        previous_by_session: dict[str, tuple[str, str]] = {}
        for turn in parsed.turns:
            existing = existing_by_session.get(turn.session_id)
            if existing is None:
                existing = self._load_existing_turn_ids(turn.session_id)
                existing_by_session[turn.session_id] = existing
            existing_id = existing.get(turn.uuid)
            if existing_id is not None:
                stats.turns_skipped_existing += 1
                previous_by_session[turn.session_id] = (turn.uuid, existing_id)
                continue
            previous_uuid: str | None = None
            previous_id: str | None = None
            if turn.session_id in previous_by_session:
                previous_uuid, previous_id = previous_by_session[turn.session_id]
            if turn.parent_uuid and turn.parent_uuid in existing:
                parent_id = existing[turn.parent_uuid]
                metadata_parent_uuid = turn.parent_uuid
            elif previous_id is not None:
                parent_id = previous_id
                metadata_parent_uuid = previous_uuid
            else:
                parent_id = None
                metadata_parent_uuid = turn.parent_uuid
            metadata = self._metadata_for_turn(turn, metadata_parent_uuid, extracted_at)
            conv_id = await self.adapter.store_conversation(
                turn.content,
                metadata=metadata,
                source_type=SOURCE_TYPE,
                category=CATEGORY,
                memory_tier="short_term",
                turn_parent_id=parent_id,
            )
            existing[turn.uuid] = conv_id
            previous_by_session[turn.session_id] = (turn.uuid, conv_id)
            stats.turns_stored += 1
        return stats

    async def ingest_directory(self) -> IngestStats:
        """Ingest every ``*.jsonl`` transcript in the source directory."""
        _validate_source_dir(self.source_dir)
        await self.adapter.initialize()
        stats = IngestStats()
        for path in sorted(self.source_dir.glob("*.jsonl")):
            if not path.is_file():
                continue
            try:
                file_stats = await self.ingest_file(path)
            except OSError as exc:
                logger.warning("failed to read Pax transcript %s: %s", path, exc)
                stats.files_scanned += 1
                stats.files_failed += 1
                continue
            stats.merge(file_stats)
        return stats


def _validate_source_dir(source_dir: Path) -> None:
    if not source_dir.exists():
        msg = f"Pax transcript directory not found: {source_dir}"
        raise FileNotFoundError(msg)
    if not source_dir.is_dir():
        msg = f"Pax transcript source is not a directory: {source_dir}"
        raise NotADirectoryError(msg)


def _collect_dry_run_stats(
    source_dir: Path,
    project: str | None,
    include_sidechain: bool,
) -> IngestStats:
    _validate_source_dir(source_dir)
    stats = IngestStats()
    for path in sorted(source_dir.glob("*.jsonl")):
        if not path.is_file():
            continue
        parsed = parse_pax_transcript(
            path,
            project=project,
            include_sidechain=include_sidechain,
        )
        stats.files_scanned += 1
        stats.sessions_seen += len({turn.session_id for turn in parsed.turns})
        stats.turns_parsed += len(parsed.turns)
        stats.turns_skipped_empty += parsed.skipped_empty
        stats.skipped_records += parsed.skipped_records
        stats.malformed_lines += parsed.malformed_lines
    return stats


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m session_buddy.ingesters.pax_transcript_ingester",
        description=(
            "Ingest Pax JSONL session transcripts into Session-Buddy "
            "conversations_v2 with provenance."
        ),
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=DEFAULT_SOURCE_DIR,
        help=(
            "Directory of <session-id>.jsonl transcripts "
            f"(default: {DEFAULT_SOURCE_DIR})."
        ),
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Override the DuckDB database path.",
    )
    parser.add_argument(
        "--project",
        default=None,
        help="Project metadata value for ingested turns.",
    )
    parser.add_argument(
        "--include-sidechain",
        action="store_true",
        help="Ingest sidechain (subagent) turns as well.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse transcripts and report counts without writing.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit the summary as JSON.",
    )
    return parser


def _settings_for_db(db_path: Path | None) -> ReflectionAdapterSettings:
    settings = ReflectionAdapterSettings.from_settings()
    if db_path is None:
        return settings
    return replace(settings, database_path=db_path.expanduser())


async def _run(args: argparse.Namespace) -> IngestStats:
    source_dir = Path(args.source_dir).expanduser()
    _validate_source_dir(source_dir)
    if args.dry_run:
        return _collect_dry_run_stats(source_dir, args.project, args.include_sidechain)
    adapter = ReflectionDatabaseAdapterOneiric(settings=_settings_for_db(args.db_path))
    try:
        await adapter.initialize()
        ingester = PaxTranscriptIngester(
            adapter,
            source_dir=source_dir,
            project=args.project,
            include_sidechain=args.include_sidechain,
        )
        return await ingester.ingest_directory()
    finally:
        await adapter.aclose()


def _print_stats(stats: IngestStats, *, json_output: bool) -> None:
    payload = asdict(stats)
    if json_output:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return
    print("Pax transcript ingest complete")
    for key in payload:
        print(f"{key}: {payload[key]}")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``python -m session_buddy.ingesters.pax_transcript_ingester``."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        stats = asyncio.run(_run(args))
    except (OSError, RuntimeError, duckdb.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _print_stats(stats, json_output=args.json_output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CATEGORY",
    "DEFAULT_SOURCE_DIR",
    "SOURCE_TYPE",
    "IngestStats",
    "ParsedTranscript",
    "PaxTranscriptIngester",
    "PaxTurn",
    "normalize_project_name",
    "parse_pax_lines",
    "parse_pax_transcript",
]
