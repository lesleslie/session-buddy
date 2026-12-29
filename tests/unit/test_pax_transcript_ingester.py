"""Tests for the Pax session transcript ingester."""

from __future__ import annotations

import json
import shutil
import typing as t
from pathlib import Path
from unittest.mock import AsyncMock

import duckdb
import pytest

from session_buddy.stores.reflection_oneiric import (
    ReflectionDatabaseAdapterOneiric,
)
from session_buddy.stores.settings import ReflectionAdapterSettings
from session_buddy.ingesters.pax_transcript_ingester import (
    CATEGORY,
    SOURCE_TYPE,
    PaxTranscriptIngester,
    _settings_for_db,
    main,
    normalize_project_name,
    parse_pax_lines,
    parse_pax_transcript,
)
from session_buddy.memory import schema_v2 as schema_v2_module
from session_buddy.memory.schema_v2 import (
    ensure_source_type_vocabulary,
    schema_v2_sql,
)

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "pax_transcripts"
    / "basic.jsonl"
)
SESSION_ID = "session-abc"
STORED_UUIDS = {
    "turn-user-1",
    "turn-assistant-text",
    "turn-user-string-content",
}


def _copy_fixture(tmp_path: Path, session_id: str = SESSION_ID) -> tuple[Path, Path]:
    source_dir = tmp_path / "transcripts"
    source_dir.mkdir()
    transcript = source_dir / f"{session_id}.jsonl"
    shutil.copyfile(FIXTURE, transcript)
    return source_dir, transcript


async def _make_adapter(tmp_path: Path) -> ReflectionDatabaseAdapterOneiric:
    settings = ReflectionAdapterSettings(
        database_path=tmp_path / "pax.duckdb",
        enable_embeddings=True,
        enable_vss=False,
        enable_hnsw_index=False,
    )
    adapter = ReflectionDatabaseAdapterOneiric(settings=settings)
    adapter._generate_embedding = AsyncMock(
        return_value=[0.01] * adapter.embedding_dim
    )
    await adapter.initialize()
    return adapter


@pytest.fixture
async def adapter(
    tmp_path: Path,
) -> t.AsyncIterator[ReflectionDatabaseAdapterOneiric]:
    instance = await _make_adapter(tmp_path)
    yield instance
    await instance.aclose()


def _rows_by_turn(
    adapter: ReflectionDatabaseAdapterOneiric,
) -> dict[str, tuple[t.Any, ...]]:
    rows = adapter.conn.execute(
        """
        SELECT id, content, category, memory_tier, project, source_type,
               turn_parent_id, metadata, embedding
        FROM conversations_v2
        """
    ).fetchall()
    mapped: dict[str, tuple[t.Any, ...]] = {}
    for row in rows:
        metadata = json.loads(row[7])
        mapped[metadata["turn_uuid"]] = row
    return mapped


def test_parse_pax_transcript_filters_noise_and_preserves_metadata() -> None:
    parsed = parse_pax_transcript(
        FIXTURE, session_id=SESSION_ID, project="demo-project"
    )
    assert parsed.session_id == SESSION_ID
    assert parsed.malformed_lines == 1
    assert parsed.skipped_empty == 2
    assert parsed.skipped_records == 3
    turns = {turn.uuid: turn for turn in parsed.turns}
    assert set(turns) == STORED_UUIDS

    user = turns["turn-user-1"]
    assert user.role == "user"
    assert user.content == "user: What changed in the fleet plan?"
    assert user.timestamp == "2026-12-20T10:00:00+00:00"
    assert user.project == "demo-project"

    assistant = turns["turn-assistant-text"]
    assert assistant.role == "assistant"
    assert assistant.content == "assistant: It added the Pax ingester."
    assert assistant.model == "test-model"
    assert assistant.tool_names == ("grep", "grep")
    assert assistant.tool_counts == {"grep": 2}
    assert assistant.token_usage == {
        "input_tokens": 12,
        "output_tokens": 8,
        "cache_read_input_tokens": 3,
    }
    assert "SECRET_TOOL_INPUT" not in assistant.text
    assert "SECRET_TOOL_RESULT" not in assistant.text

    string_content = turns["turn-user-string-content"]
    assert string_content.content == "user: Also preserve timestamps."


def test_parse_sidechain_records_can_be_included() -> None:
    parsed = parse_pax_transcript(
        FIXTURE,
        session_id=SESSION_ID,
        include_sidechain=True,
    )
    sidechain = [turn for turn in parsed.turns if turn.uuid == "turn-sidechain"]
    assert len(sidechain) == 1
    assert sidechain[0].is_sidechain is True
    assert len(parsed.turns) == len(STORED_UUIDS) + 1
    assert parsed.skipped_records == 2


def test_parser_skips_meta_variants_mismatched_role_and_non_dict_lines() -> None:
    lines = [
        json.dumps(
            {
                "type": "user",
                "isMeta": True,
                "message": {"role": "user", "content": "META IGNORED"},
                "uuid": "meta",
            }
        ),
        json.dumps(
            {
                "type": "assistant",
                "is_meta": True,
                "message": {"role": "assistant", "content": "META IGNORED"},
                "uuid": "meta-snake",
            }
        ),
        json.dumps(
            {
                "type": "user",
                "message": {"role": "system", "content": "SYSTEM IGNORED"},
                "uuid": "system-role",
            }
        ),
        "[1, 2]",
        "42",
        json.dumps(
            {
                "type": "user",
                "message": {"role": "user", "content": "kept"},
                "uuid": "kept",
                "timestamp": "2026-12-20T10:00:00+00:00",
            }
        ),
    ]
    parsed = parse_pax_lines(lines, session_id="sid")
    assert [turn.uuid for turn in parsed.turns] == ["kept"]
    assert parsed.malformed_lines == 2
    assert parsed.skipped_records == 3


def test_parse_pax_lines_preserves_record_cwd_project() -> None:
    line = json.dumps(
        {
            "type": "user",
            "message": {"role": "user", "content": "hello"},
            "uuid": "cwd-turn",
            "timestamp": "2026-12-20T10:00:00+00:00",
            "cwd": "/Users/les/Projects/mahavishnu",
        }
    )
    parsed = parse_pax_lines(
        [line],
        session_id="sid",
        default_project="fallback",
    )
    assert len(parsed.turns) == 1
    assert parsed.turns[0].project == "mahavishnu"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("/Users/les/Projects/mahavishnu", "mahavishnu"),
        ("mahavishnu", "mahavishnu"),
        ("/tmp/session-buddy/", "session-buddy"),
        (None, None),
    ],
)
def test_normalize_project_name(value: str | None, expected: str | None) -> None:
    assert normalize_project_name(value) == expected


async def test_ingest_writes_provenance_and_chains_turns(
    tmp_path: Path,
    adapter: ReflectionDatabaseAdapterOneiric,
) -> None:
    source_dir, _ = _copy_fixture(tmp_path)
    ingester = PaxTranscriptIngester(
        adapter,
        source_dir=source_dir,
        project="demo-project",
    )
    stats = await ingester.ingest_directory()
    assert stats.files_scanned == 1
    assert stats.sessions_seen == 1
    assert stats.turns_parsed == 3
    assert stats.turns_stored == 3
    assert stats.turns_skipped_existing == 0
    assert stats.turns_skipped_empty == 2
    assert stats.skipped_records == 3
    assert stats.malformed_lines == 1

    rows = _rows_by_turn(adapter)
    assert set(rows) == STORED_UUIDS
    for turn_uuid, row in rows.items():
        assert row[2] == CATEGORY
        assert row[3] == "short_term"
        assert row[4] == "demo-project"
        assert row[5] == SOURCE_TYPE
        assert row[8] is not None
        metadata = json.loads(row[7])
        assert metadata["source_session"] == SESSION_ID
        assert metadata["turn_uuid"] == turn_uuid
        assert metadata["project"] == "demo-project"
        assert metadata["harness"] == "pax"
        assert metadata["extracted_at"]
        assert "SECRET_TOOL" not in row[1]
        assert "SECRET_TOOL" not in row[7]

    user_row = rows["turn-user-1"]
    assistant_row = rows["turn-assistant-text"]
    followup_row = rows["turn-user-string-content"]
    assert user_row[6] is None
    assert assistant_row[6] == user_row[0]
    assert followup_row[6] == assistant_row[0]
    assistant_metadata = json.loads(assistant_row[7])
    assert assistant_metadata["model"] == "test-model"
    assert assistant_metadata["tool_names"] == ["grep", "grep"]
    assert assistant_metadata["tool_counts"] == {"grep": 2}
    assert assistant_metadata["token_usage"] == {
        "input_tokens": 12,
        "output_tokens": 8,
        "cache_read_input_tokens": 3,
    }
    assert assistant_metadata["turn_timestamp"] == "2026-12-20T10:00:03+00:00"
    assert assistant_metadata["parent_uuid_chain"] == ["turn-user-1"]
    assert json.loads(followup_row[7])["parent_uuid_chain"] == [
        "turn-assistant-text"
    ]

    provenance = adapter.conn.execute(
        "SELECT memory_id, source_type, source_ref, model FROM memory_provenance"
    ).fetchall()
    assert len(provenance) == 3
    assert {row[1] for row in provenance} == {SOURCE_TYPE}
    assert {row[2] for row in provenance} == {SESSION_ID}
    assert "test-model" in {row[3] for row in provenance}
    assert None in {row[3] for row in provenance}

    found = await adapter.search_by_source("Pax ingester", source_type=SOURCE_TYPE)
    assert len(found) == 1
    assert found[0]["category"] == CATEGORY


async def test_ingest_is_idempotent_and_incremental(
    tmp_path: Path,
    adapter: ReflectionDatabaseAdapterOneiric,
) -> None:
    source_dir, transcript = _copy_fixture(tmp_path)
    ingester = PaxTranscriptIngester(
        adapter,
        source_dir=source_dir,
        project="demo-project",
    )
    first = await ingester.ingest_directory()
    assert first.turns_stored == 3

    second = await ingester.ingest_directory()
    assert second.turns_stored == 0
    assert second.turns_skipped_existing == 3
    assert len(_rows_by_turn(adapter)) == 3

    with transcript.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "type": "user",
                    "message": {
                        "role": "user",
                        "content": "New follow-up turn.",
                    },
                    "uuid": "turn-user-2",
                    "timestamp": "2026-12-20T10:01:00+00:00",
                }
            )
            + "\n"
        )

    third = await ingester.ingest_directory()
    assert third.turns_stored == 1
    assert third.turns_skipped_existing == 3
    rows = _rows_by_turn(adapter)
    assert len(rows) == 4
    previous = rows["turn-user-string-content"]
    new_row = rows["turn-user-2"]
    assert new_row[6] == previous[0]
    assert json.loads(new_row[7])["parent_uuid_chain"] == [
        "turn-user-string-content"
    ]


async def test_explicit_parent_uuid_resolves_to_parent_row(
    tmp_path: Path,
    adapter: ReflectionDatabaseAdapterOneiric,
) -> None:
    source_dir = tmp_path / "transcripts"
    source_dir.mkdir()
    transcript = source_dir / "explicit-parent.jsonl"
    records = [
        {
            "type": "user",
            "message": {"role": "user", "content": "first"},
            "uuid": "u1",
            "parentUuid": "missing-parent",
            "timestamp": "2026-12-20T10:00:00+00:00",
        },
        {
            "type": "assistant",
            "message": {"role": "assistant", "content": "second"},
            "uuid": "a1",
            "parentUuid": "u1",
            "timestamp": "2026-12-20T10:00:01+00:00",
        },
        {
            "type": "assistant",
            "message": {"role": "assistant", "content": "third"},
            "uuid": "a2",
            "parentUuid": "u1",
            "timestamp": "2026-12-20T10:00:02+00:00",
        },
    ]
    transcript.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    ingester = PaxTranscriptIngester(adapter, source_dir=source_dir)
    stats = await ingester.ingest_directory()
    assert stats.turns_stored == 3
    rows = _rows_by_turn(adapter)
    assert rows["u1"][6] is None
    assert json.loads(rows["u1"][7])["parent_uuid_chain"] == ["missing-parent"]
    assert rows["a1"][6] == rows["u1"][0]
    assert rows["a2"][6] == rows["u1"][0]
    assert json.loads(rows["a2"][7])["parent_uuid_chain"] == ["u1"]


async def test_ingest_directory_rejects_missing_and_non_directory_paths(
    tmp_path: Path,
    adapter: ReflectionDatabaseAdapterOneiric,
) -> None:
    ingester = PaxTranscriptIngester(adapter, source_dir=tmp_path / "missing")
    with pytest.raises(FileNotFoundError):
        await ingester.ingest_directory()
    not_dir = tmp_path / "not-a-directory.jsonl"
    not_dir.write_text("", encoding="utf-8")
    ingester = PaxTranscriptIngester(adapter, source_dir=not_dir)
    with pytest.raises(NotADirectoryError):
        await ingester.ingest_directory()


def test_schema_and_adapter_vocabulary_accept_pax_session(tmp_path: Path) -> None:
    assert SOURCE_TYPE in ReflectionDatabaseAdapterOneiric._VALID_SOURCE_TYPES
    conn = duckdb.connect(str(tmp_path / "fresh.duckdb"))
    try:
        conn.execute(schema_v2_sql())
        checks = [
            row[0]
            for row in conn.execute(
                """
                SELECT constraint_text FROM duckdb_constraints()
                WHERE table_name = 'conversations_v2'
                  AND constraint_type = 'CHECK'
                """
            ).fetchall()
            if "source_type" in str(row[0])
        ]
        assert any("pax_session" in check for check in checks)
        conn.execute(
            """
            INSERT INTO conversations_v2
                (id, content, category, source_type)
            VALUES ('pax-1', 'turn', 'claude_turn', 'pax_session')
            """
        )
        with pytest.raises(duckdb.ConstraintException):
            conn.execute(
                """
                INSERT INTO conversations_v2
                    (id, content, category, source_type)
                VALUES ('bad-1', 'turn', 'claude_turn', 'not_a_source')
                """
            )
    finally:
        conn.close()


def test_migration_noop_when_source_type_check_is_absent(tmp_path: Path) -> None:
    conn = duckdb.connect(str(tmp_path / "live.duckdb"))
    try:
        conn.execute(
            """
            CREATE TABLE conversations_v2 (
                id TEXT PRIMARY KEY,
                content TEXT,
                source_type TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO conversations_v2 VALUES ('old-1', 'legacy', 'claude_code')"
        )
        assert ensure_source_type_vocabulary(conn) is False
        conn.execute(
            "INSERT INTO conversations_v2 VALUES ('new-1', 'turn', 'pax_session')"
        )
        assert conn.execute(
            "SELECT source_type FROM conversations_v2 WHERE id = 'new-1'"
        ).fetchone() == ("pax_session",)
    finally:
        conn.close()


def test_migration_rolls_back_when_rebuild_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = duckdb.connect(str(tmp_path / "rollback.duckdb"))
    try:
        old_sql = schema_v2_sql().replace(
            "'migration', 'pax_session'", "'migration'"
        )
        conn.execute(old_sql)
        conn.execute(
            """
            INSERT INTO conversations_v2
                (id, content, category, source_type)
            VALUES ('old-1', 'legacy', 'facts', 'claude_code')
            """
        )
        conn.execute(
            "CREATE INDEX idx_conv_content_custom ON conversations_v2(content)"
        )

        def _fail_copy(*args: object, **kwargs: object) -> None:
            msg = "injected copy failure"
            raise RuntimeError(msg)

        monkeypatch.setattr(schema_v2_module, "_copy_table_data", _fail_copy)
        with pytest.raises(RuntimeError, match="failed to upgrade conversations_v2"):
            ensure_source_type_vocabulary(conn)

        assert conn.execute(
            "SELECT id, content, source_type FROM conversations_v2"
        ).fetchall() == [("old-1", "legacy", "claude_code")]
        assert conn.execute(
            """
            SELECT COUNT(*) FROM duckdb_tables()
            WHERE table_name LIKE '__sb_mig_%'
            """
        ).fetchone() == (0,)
        with pytest.raises(duckdb.ConstraintException):
            conn.execute(
                """
                INSERT INTO conversations_v2
                    (id, content, category, source_type)
                VALUES ('new-1', 'turn', 'claude_turn', 'pax_session')
                """
            )
        index_names = {
            row[0]
            for row in conn.execute(
                """
                SELECT index_name FROM duckdb_indexes()
                WHERE table_name = 'conversations_v2'
                """
            ).fetchall()
        }
        assert "idx_conv_content_custom" in index_names
    finally:
        conn.close()


def test_migration_fallback_preserves_extra_columns_and_live_width(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = duckdb.connect(str(tmp_path / "fallback.duckdb"))
    try:
        old_sql = schema_v2_sql(embedding_dim=3).replace(
            "'migration', 'pax_session'", "'migration'"
        )
        conn.execute(old_sql)
        conn.execute(
            "ALTER TABLE conversations_v2 ADD COLUMN IF NOT EXISTS fingerprint BLOB"
        )
        conn.execute(
            """
            ALTER TABLE conversations_v2
            ADD COLUMN IF NOT EXISTS extra_note VARCHAR DEFAULT 'fallback'
            """
        )
        conn.execute(
            """
            INSERT INTO conversations_v2
                (id, content, category, source_type, embedding,
                 fingerprint, extra_note)
            VALUES ('old-1', 'legacy', 'facts', 'claude_code',
                    [0.2, 0.3, 0.4], 'xyz'::BLOB, 'kept')
            """
        )
        monkeypatch.setattr(
            schema_v2_module,
            "_upgrade_conversations_v2_ddl",
            lambda conn, required: None,
        )
        assert ensure_source_type_vocabulary(conn, embedding_dim=99) is True
        row = conn.execute(
            """
            SELECT embedding, fingerprint, extra_note
            FROM conversations_v2 WHERE id = 'old-1'
            """
        ).fetchone()
        assert len(row[0]) == 3
        assert list(row[0]) == pytest.approx([0.2, 0.3, 0.4], abs=1e-5)
        assert row[1] == b"xyz"
        assert row[2] == "kept"
        assert conn.execute(
            """
            SELECT data_type FROM duckdb_columns()
            WHERE table_name = 'conversations_v2'
              AND column_name = 'embedding'
            """
        ).fetchone() == ("FLOAT[3]",)
        conn.execute(
            """
            INSERT INTO conversations_v2
                (id, content, category, source_type)
            VALUES ('new-1', 'turn', 'claude_turn', 'pax_session')
            """
        )
    finally:
        conn.close()


async def test_adapter_initialize_upgrades_old_check_database(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "old.duckdb"
    old_sql = schema_v2_sql(embedding_dim=3).replace(
        "'migration', 'pax_session'", "'migration'"
    )
    conn = duckdb.connect(str(db_path))
    conn.execute(old_sql)
    conn.execute(
        "ALTER TABLE conversations_v2 ADD COLUMN IF NOT EXISTS fingerprint BLOB"
    )
    conn.execute(
        """
        INSERT INTO conversations_v2
            (id, content, category, source_type, embedding,
             fingerprint)
        VALUES ('old-1', 'legacy', 'facts', 'claude_code',
                [0.1, 0.2, 0.3], 'abc'::BLOB)
        """
    )
    conn.execute(
        """
        INSERT INTO memory_entities (id, memory_id, entity_type, entity_value)
        VALUES ('entity-1', 'old-1', 'project', 'x')
        """
    )
    conn.execute(
        """
        INSERT INTO memory_relationships
            (id, from_entity_id, to_entity_id, relationship_type)
        VALUES ('rel-1', 'entity-1', 'entity-1', 'related_to')
        """
    )
    conn.execute(
        "CREATE INDEX idx_conv_content_custom ON conversations_v2(content)"
    )
    conn.execute(
        "CREATE INDEX idx_entity_value_custom ON memory_entities(entity_value)"
    )
    conn.close()

    settings = ReflectionAdapterSettings(
        database_path=db_path,
        enable_embeddings=False,
        enable_vss=False,
        enable_hnsw_index=False,
    )
    adapter = ReflectionDatabaseAdapterOneiric(settings=settings)
    await adapter.initialize()
    try:
        row = adapter.conn.execute(
            """
            SELECT content, source_type, fingerprint, embedding
            FROM conversations_v2 WHERE id = 'old-1'
            """
        ).fetchone()
        assert row[0] == "legacy"
        assert row[1] == "claude_code"
        assert row[2] == b"abc"
        assert len(row[3]) == 3
        assert list(row[3]) == pytest.approx([0.1, 0.2, 0.3], abs=1e-5)
        assert adapter.conn.execute(
            """
            SELECT data_type FROM duckdb_columns()
            WHERE table_name = 'conversations_v2'
              AND column_name = 'embedding'
            """
        ).fetchone() == ("FLOAT[3]",)
        assert adapter.conn.execute(
            "SELECT id, memory_id FROM memory_entities"
        ).fetchall() == [("entity-1", "old-1")]
        assert adapter.conn.execute(
            "SELECT id FROM memory_relationships"
        ).fetchall() == [("rel-1",)]
        conv_indexes = {
            row[0]
            for row in adapter.conn.execute(
                """
                SELECT index_name FROM duckdb_indexes()
                WHERE table_name = 'conversations_v2'
                """
            ).fetchall()
        }
        assert {
            "idx_conv_content_custom",
            "idx_v2_source_type_project",
        } <= conv_indexes
        entity_indexes = {
            row[0]
            for row in adapter.conn.execute(
                """
                SELECT index_name FROM duckdb_indexes()
                WHERE table_name = 'memory_entities'
                """
            ).fetchall()
        }
        assert "idx_entity_value_custom" in entity_indexes
        adapter.conn.execute(
            """
            INSERT INTO conversations_v2
                (id, content, category, source_type)
            VALUES ('new-1', 'turn', 'claude_turn', 'pax_session')
            """
        )
        checks = [
            row[0]
            for row in adapter.conn.execute(
                """
                SELECT constraint_text FROM duckdb_constraints()
                WHERE table_name = 'conversations_v2'
                  AND constraint_type = 'CHECK'
                """
            ).fetchall()
            if "source_type" in str(row[0])
        ]
        assert any("pax_session" in check for check in checks)
        assert ensure_source_type_vocabulary(adapter.conn) is False
    finally:
        await adapter.aclose()


def test_cli_dry_run_reports_parsed_counts(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source_dir, _ = _copy_fixture(tmp_path)
    exit_code = main(
        [
            "--source-dir",
            str(source_dir),
            "--dry-run",
            "--json",
        ]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["files_scanned"] == 1
    assert payload["turns_parsed"] == 3
    assert payload["turns_skipped_empty"] == 2
    assert payload["malformed_lines"] == 1


def test_cli_validates_source_dir_before_creating_database(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_path = tmp_path / "should-not-exist.duckdb"
    exit_code = main(
        [
            "--source-dir",
            str(tmp_path / "missing"),
            "--db-path",
            str(db_path),
        ]
    )
    assert exit_code == 1
    assert "Pax transcript directory not found" in capsys.readouterr().err
    assert not db_path.exists()

    not_dir = tmp_path / "not-a-directory"
    not_dir.write_text("", encoding="utf-8")
    exit_code = main(
        [
            "--source-dir",
            str(not_dir),
            "--db-path",
            str(db_path),
        ]
    )
    assert exit_code == 1
    assert "is not a directory" in capsys.readouterr().err
    assert not db_path.exists()


def test_cli_non_dry_run_writes_turns_and_closes_adapter(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    source_dir, _ = _copy_fixture(tmp_path)
    db_path = tmp_path / "cli.duckdb"
    closed: list[bool] = []
    original_aclose = ReflectionDatabaseAdapterOneiric.aclose

    async def fake_generate_embedding(
        self: ReflectionDatabaseAdapterOneiric,
        text: str,
    ) -> list[float]:
        return [0.01] * self.embedding_dim

    async def recording_aclose(self: ReflectionDatabaseAdapterOneiric) -> None:
        closed.append(True)
        await original_aclose(self)

    monkeypatch.setattr(
        ReflectionDatabaseAdapterOneiric,
        "_generate_embedding",
        fake_generate_embedding,
    )
    monkeypatch.setattr(
        ReflectionDatabaseAdapterOneiric,
        "aclose",
        recording_aclose,
    )
    settings = _settings_for_db(db_path)
    assert settings.database_path == db_path
    exit_code = main(
        [
            "--source-dir",
            str(source_dir),
            "--db-path",
            str(db_path),
            "--project",
            "demo-project",
            "--json",
        ]
    )
    assert exit_code == 0
    assert closed == [True]
    payload = json.loads(capsys.readouterr().out)
    assert payload["turns_stored"] == 3
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        rows = conn.execute(
            """
            SELECT source_type, category, project, COUNT(*), COUNT(embedding)
            FROM conversations_v2
            GROUP BY 1, 2, 3
            """
        ).fetchall()
        assert rows == [(SOURCE_TYPE, CATEGORY, "demo-project", 3, 3)]
        assert conn.execute(
            """
            SELECT COUNT(*) FROM memory_provenance
            WHERE source_type = ?
            """,
            [SOURCE_TYPE],
        ).fetchone() == (3,)
    finally:
        conn.close()
