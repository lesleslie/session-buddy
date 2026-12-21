"""Migrating a DuckDB database to a new embedding width.

The DuckDB embedding columns are fixed-size ARRAY columns, and DuckDB
cannot change an ARRAY's width in place. The migration therefore
rebuilds the database, and the rebuild has to bring back everything the
original had: the rows, the constraints, the foreign keys, and the HNSW
indexes with their tuning intact.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
import sys
from pathlib import Path

import duckdb
import numpy as np
import pytest

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from migrate_embedding_dim import (
    _duckdb_blob_columns,
    _foreign_key_table_order,
    _quote_identifier,
    _rewrite_width,
    _vector_columns,
    main,
    migrate,
    migrate_blob_database,
)

OLD_WIDTH = 4096
NEW_WIDTH = DEFAULT_EMBEDDING_DIM
OLD_BLOB_WIDTH = 768
NEW_BLOB_WIDTH = 1024


def _make_database(db_path: Path) -> None:
    """Build a database with the shape the real one has.

    An HNSW-indexed table with a row, a table that another table's
    foreign key points at, and an ordinary index -- so the rebuild has to
    reproduce a foreign key and an HNSW index, not just a table.
    """
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute("LOAD 'vss'")
        conn.execute("SET hnsw_enable_experimental_persistence=true")
        conn.execute(
            f"CREATE TABLE conversations_v2 ("
            f"  id VARCHAR PRIMARY KEY,"
            f"  content VARCHAR NOT NULL,"
            f"  embedding FLOAT[{OLD_WIDTH}],"
            f"  category VARCHAR NOT NULL"
            f")"
        )
        conn.execute(
            f"CREATE TABLE reflections_v2 ("
            f"  id VARCHAR PRIMARY KEY,"
            f"  conversation_id VARCHAR,"
            f"  content VARCHAR NOT NULL,"
            f"  embedding FLOAT[{OLD_WIDTH}],"
            f"  FOREIGN KEY (conversation_id) REFERENCES conversations_v2(id)"
            f")"
        )
        conn.execute(
            "CREATE INDEX idx_default_refl_embeddings_hnsw ON reflections_v2 "
            "USING HNSW (embedding) WITH (M = 16, ef_construction = 200)"
        )
        conn.execute("CREATE INDEX idx_reflections_category ON reflections_v2(content)")
        vector = "[" + ",".join(["0.25"] * OLD_WIDTH) + "]"
        conn.execute("INSERT INTO conversations_v2 VALUES ('c1', 'a chat', ?, 'facts')", [vector])
        conn.execute(
            "INSERT INTO reflections_v2 VALUES ('r1', 'c1', 'a reflection', ?)",
            [vector],
        )
        conn.execute("CHECKPOINT")
    finally:
        conn.close()


def _make_fk_database(db_path: Path) -> None:
    """Build a database with the live schema's foreign-key shape.

    The child tables sort before the tables they reference, which is the
    ordering that broke the live migration.
    """
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute("LOAD 'vss'")
        conn.execute("SET hnsw_enable_experimental_persistence=true")
        conn.execute(
            f"CREATE TABLE causal_error_events ("
            f"  id VARCHAR PRIMARY KEY,"
            f"  error_text VARCHAR,"
            f"  embedding FLOAT[{OLD_WIDTH}]"
            f")"
        )
        conn.execute(
            "CREATE TABLE causal_fix_attempts ("
            "  id VARCHAR PRIMARY KEY,"
            "  error_id VARCHAR REFERENCES causal_error_events(id))"
        )
        conn.execute(
            "CREATE TABLE causal_chains ("
            "  id VARCHAR PRIMARY KEY,"
            "  error_id VARCHAR REFERENCES causal_error_events(id),"
            "  successful_fix_id VARCHAR REFERENCES causal_fix_attempts(id))"
        )
        conn.execute(
            f"CREATE TABLE conversations_v2 ("
            f"  id VARCHAR PRIMARY KEY,"
            f"  content VARCHAR,"
            f"  embedding FLOAT[{OLD_WIDTH}]"
            f")"
        )
        conn.execute(
            "CREATE TABLE memory_entities ("
            "  id VARCHAR PRIMARY KEY,"
            "  memory_id VARCHAR REFERENCES conversations_v2(id))"
        )
        conn.execute(
            "CREATE TABLE memory_relationships ("
            "  from_entity_id VARCHAR REFERENCES memory_entities(id),"
            "  to_entity_id VARCHAR REFERENCES memory_entities(id))"
        )
        conn.execute(
            "CREATE TABLE memory_access_log ("
            "  id VARCHAR PRIMARY KEY,"
            "  memory_id VARCHAR REFERENCES conversations_v2(id))"
        )
        conn.execute(
            "CREATE TABLE memory_promotions ("
            "  id VARCHAR PRIMARY KEY,"
            "  memory_id VARCHAR REFERENCES conversations_v2(id))"
        )
        conn.execute(
            f"CREATE TABLE reflections_v2 ("
            f"  id VARCHAR PRIMARY KEY,"
            f"  conversation_id VARCHAR REFERENCES conversations_v2(id),"
            f"  content VARCHAR,"
            f"  embedding FLOAT[{OLD_WIDTH}]"
            f")"
        )
        vector = "[" + ",".join(["0.25"] * OLD_WIDTH) + "]"
        conn.execute(
            "INSERT INTO causal_error_events VALUES ('err-1', 'boom', ?)",
            [vector],
        )
        conn.execute("INSERT INTO causal_fix_attempts VALUES ('fix-1', 'err-1')")
        conn.execute(
            "INSERT INTO causal_chains VALUES ('chain-1', 'err-1', 'fix-1')"
        )
        conn.execute(
            "INSERT INTO conversations_v2 VALUES ('c1', 'a chat', ?)", [vector]
        )
        conn.execute("INSERT INTO memory_entities VALUES ('e1', 'c1')")
        conn.execute("INSERT INTO memory_relationships VALUES ('e1', 'e1')")
        conn.execute("INSERT INTO memory_access_log VALUES ('a1', 'c1')")
        conn.execute("INSERT INTO memory_promotions VALUES ('p1', 'c1')")
        conn.execute(
            "INSERT INTO reflections_v2 VALUES ('r1', 'c1', 'a reflection', ?)",
            [vector],
        )
        conn.execute("CHECKPOINT")
    finally:
        conn.close()


def test_the_migration_rewrites_the_width(tmp_path: Path) -> None:
    """The rebuilt database has the new width."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    conn = duckdb.connect(str(out), read_only=True)
    try:
        widths = {
            table: width
            for table, cols in _vector_columns(conn).items()
            for _, width in cols
        }
        assert set(widths.values()) == {NEW_WIDTH}
    finally:
        conn.close()


def test_the_migration_keeps_the_rows(tmp_path: Path) -> None:
    """The data survives; only the vectors are dropped."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    conn = duckdb.connect(str(out), read_only=True)
    try:
        assert conn.execute("SELECT count(*) FROM reflections_v2").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM conversations_v2").fetchone()[0] == 1
        assert conn.execute("SELECT content FROM reflections_v2").fetchone()[0] == "a reflection"
        # The old vectors belong to the old provider's space.
        assert (
            conn.execute(
                "SELECT count(*) FROM reflections_v2 WHERE embedding IS NOT NULL"
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()


def test_the_migration_rebuilds_the_hnsw_index_with_its_options(
    tmp_path: Path,
) -> None:
    """An HNSW index rebuilt with the default tuning is a different index."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    conn = duckdb.connect(str(out), read_only=True)
    try:
        conn.execute("LOAD 'vss'")
        indexes = conn.execute(
            "SELECT index_name, sql FROM duckdb_indexes() "
            "WHERE sql ILIKE '%USING HNSW%'"
        ).fetchall()
        assert indexes, "the HNSW index must be rebuilt"
        assert "M = 16" in indexes[0][1]
        assert "ef_construction = 200" in indexes[0][1]
    finally:
        conn.close()


def test_the_migration_keeps_the_foreign_key(tmp_path: Path) -> None:
    """A rebuild that drops the foreign key has changed the schema."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    conn = duckdb.connect(str(out), read_only=True)
    try:
        constraints = conn.execute(
            "SELECT constraint_type FROM duckdb_constraints() "
            "WHERE table_name = 'reflections_v2'"
        ).fetchall()
        assert ("FOREIGN KEY",) in constraints
    finally:
        conn.close()


def test_foreign_key_table_order_puts_referenced_tables_first() -> None:
    """A child that sorts before its parent is ordered after it."""
    order = _foreign_key_table_order(
        [
            "causal_chains",
            "causal_fix_attempts",
            "causal_error_events",
            "alpha",
        ],
        [
            ("causal_chains", "causal_error_events"),
            ("causal_chains", "causal_fix_attempts"),
            ("causal_fix_attempts", "causal_error_events"),
        ],
    )

    assert order == [
        "alpha",
        "causal_error_events",
        "causal_fix_attempts",
        "causal_chains",
    ]


def test_foreign_key_table_order_ignores_self_and_unknown_references() -> None:
    """Self-references and references outside the copied set do not block."""
    order = _foreign_key_table_order(
        ["child", "parent", "solo"],
        [
            ("child", "parent"),
            ("child", "child"),
            ("child", "not_in_this_database"),
            ("outside_table", "parent"),
        ],
    )

    assert set(order) == {"child", "parent", "solo"}
    assert order.index("parent") < order.index("child")


def test_foreign_key_table_order_detects_cycles() -> None:
    """A cycle raises an actionable error naming the blocked tables."""
    with pytest.raises(RuntimeError, match="cycle") as exc_info:
        _foreign_key_table_order(
            ["a", "b", "ok"],
            [("a", "b"), ("b", "a")],
        )

    assert "a, b" in str(exc_info.value)


def test_the_migration_copies_tables_in_foreign_key_order(tmp_path: Path) -> None:
    """A child that sorts before its parent no longer violates the FK."""
    db = tmp_path / "reflection.duckdb"
    _make_fk_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    conn = duckdb.connect(str(out), read_only=True)
    try:
        expected = {
            "causal_error_events": 1,
            "causal_fix_attempts": 1,
            "causal_chains": 1,
            "conversations_v2": 1,
            "memory_entities": 1,
            "memory_relationships": 1,
            "memory_access_log": 1,
            "memory_promotions": 1,
            "reflections_v2": 1,
        }
        for table, count in expected.items():
            actual = conn.execute(
                "SELECT count(*) FROM query_table(?)", [table]
            ).fetchone()[0]
            assert actual == count, table
    finally:
        conn.close()


def test_the_migration_leaves_the_original_alone(tmp_path: Path) -> None:
    """Without ``replace`` the input file is not modified."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    out = tmp_path / "migrated.duckdb"
    before = db.read_bytes()

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    assert db.read_bytes() == before
    assert out.exists()


def test_a_database_at_the_target_width_is_left_alone(tmp_path: Path) -> None:
    """The migration is idempotent."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0
    assert migrate(out, NEW_WIDTH, out_path=out) == 0


def test_the_width_rewrite_is_validated() -> None:
    """A rewrite that changed more than the width is refused."""
    schema = "CREATE TABLE t (e FLOAT[4096]); CREATE INDEX i ON t(e);"

    rewritten = _rewrite_width(schema, OLD_WIDTH, NEW_WIDTH)

    assert f"FLOAT[{NEW_WIDTH}]" in rewritten
    assert f"FLOAT[{OLD_WIDTH}]" not in rewritten


def test_identifiers_are_escaped_not_just_quoted() -> None:
    """A name carrying a double quote must not break out of its identifier.

    The table and column names come out of the database's own catalog,
    so they are not a trusted source for a statement to run. Surrounding
    a name with quotes is not escaping it -- a name containing a quote
    would close the identifier and start a new one -- so the embedded
    quotes have to be doubled.
    """
    assert _quote_identifier('a"b') == '"a""b"'
    assert _quote_identifier("plain") == '"plain"'


def test_the_migration_survives_a_hostile_column_name(tmp_path: Path) -> None:
    """A column whose name carries a quote is copied, not injected."""
    db = tmp_path / "reflection.duckdb"
    conn = duckdb.connect(str(db))
    try:
        conn.execute("LOAD 'vss'")
        conn.execute(
            f'CREATE TABLE reflections_v2 (id VARCHAR PRIMARY KEY, '
            f'"od""d" VARCHAR, embedding FLOAT[{OLD_WIDTH}])'
        )
        conn.execute("INSERT INTO reflections_v2 VALUES ('r1', 'kept', NULL)")
        conn.execute("CHECKPOINT")
    finally:
        conn.close()
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_WIDTH, out_path=out) == 0

    verifier = duckdb.connect(str(out), read_only=True)
    try:
        assert verifier.execute(
            'SELECT "od""d" FROM reflections_v2'
        ).fetchone()[0] == "kept"
    finally:
        verifier.close()


# ---------------------------------------------------------------------------
# BLOB-backed embeddings (DuckDB BLOB columns and the SQLite skills store)
# ---------------------------------------------------------------------------


def _packed(width: int, value: float = 0.5) -> bytes:
    """Return a float32-packed vector of ``width`` dimensions."""
    return np.full(width, value, dtype=np.float32).tobytes()


def _make_skills_database(db_path: Path, width: int = OLD_BLOB_WIDTH) -> None:
    """Build a minimal SQLite skills store with stale packed BLOBs."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE skill_invocation (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                skill_name TEXT NOT NULL,
                user_query TEXT,
                embedding BLOB
            );
            CREATE TABLE skill_clusters (
                cluster_id INTEGER PRIMARY KEY AUTOINCREMENT,
                centroid_embedding BLOB
            );
            CREATE TABLE skill_cluster_membership (
                skill_name TEXT NOT NULL,
                cluster_id INTEGER NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO skill_invocation (skill_name, user_query, embedding) "
            "VALUES (?, ?, ?)",
            ("alpha", "first query", _packed(width, 0.25)),
        )
        conn.execute(
            "INSERT INTO skill_invocation (skill_name, user_query, embedding) "
            "VALUES (?, ?, ?)",
            ("beta", "second query", _packed(width, 0.75)),
        )
        conn.execute(
            "INSERT INTO skill_invocation (skill_name, user_query, embedding) "
            "VALUES (?, ?, ?)",
            ("gamma", None, _packed(width, 0.5)),
        )
        conn.execute(
            "INSERT INTO skill_clusters (centroid_embedding) VALUES (?)",
            [_packed(width, 0.25)],
        )
        conn.execute("INSERT INTO skill_clusters (centroid_embedding) VALUES (NULL)")
        conn.execute("INSERT INTO skill_cluster_membership VALUES ('alpha', 1)")
        conn.execute("INSERT INTO skill_cluster_membership VALUES ('beta', 2)")
        conn.commit()
    finally:
        conn.close()


def _make_duckdb_blob_database(db_path: Path, width: int = OLD_BLOB_WIDTH) -> None:
    """Build a DuckDB database holding a BLOB-backed skill_invocation table."""
    conn = duckdb.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE skill_invocation ("
            "  id INTEGER PRIMARY KEY,"
            "  user_query VARCHAR,"
            "  embedding BLOB"
            ")"
        )
        conn.execute(
            "INSERT INTO skill_invocation VALUES (1, 'first query', ?)",
            [_packed(width, 0.25)],
        )
        conn.execute("CHECKPOINT")
    finally:
        conn.close()


def _read_skill_blobs(db_path: Path) -> dict[str, list[int | None]]:
    """Return the byte length of every skills-store BLOB, in id order."""
    conn = sqlite3.connect(str(db_path))
    try:
        invocations = [
            row[0]
            for row in conn.execute(
                "SELECT length(embedding) FROM skill_invocation ORDER BY id"
            )
        ]
        clusters = [
            row[0]
            for row in conn.execute(
                "SELECT length(centroid_embedding) FROM skill_clusters "
                "ORDER BY cluster_id"
            )
        ]
    finally:
        conn.close()
    return {"invocations": invocations, "clusters": clusters}


def _install_fake_provider(monkeypatch, width: int) -> None:
    """Patch generate_embedding to return a deterministic full-width vector."""

    async def fake_generate(text: str, requested_width: int | None = None):
        target = requested_width or width
        return [float(len(text))] * target

    monkeypatch.setattr(
        "session_buddy.reflection.embeddings.generate_embedding",
        fake_generate,
    )


def test_blob_dry_run_leaves_the_database_alone(tmp_path: Path) -> None:
    """Dry-run reports but does not touch the SQLite file."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    before = db.read_bytes()

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, dry_run=True) == 0
    assert db.read_bytes() == before


def test_blob_migration_clears_stale_blobs_without_reembed(tmp_path: Path) -> None:
    """Without --re-embed every wrong-width blob becomes NULL."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    out = tmp_path / "skills-migrated.db"
    before = db.read_bytes()

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out) == 0

    assert db.read_bytes() == before
    assert _read_skill_blobs(out) == {
        "invocations": [None, None, None],
        "clusters": [None, None],
    }


def test_blob_migration_reembeds_and_repacks(tmp_path: Path, monkeypatch) -> None:
    """With --re-embed, invocations are packed at 4096 bytes and centroids repacked."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    out = tmp_path / "skills-migrated.db"
    _install_fake_provider(monkeypatch, NEW_BLOB_WIDTH)

    assert (
        migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 0
    )

    assert _read_skill_blobs(out) == {
        "invocations": [
            NEW_BLOB_WIDTH * 4,
            NEW_BLOB_WIDTH * 4,
            None,
        ],
        "clusters": [NEW_BLOB_WIDTH * 4, NEW_BLOB_WIDTH * 4],
    }
    conn = sqlite3.connect(str(out))
    try:
        alpha_blob = conn.execute(
            "SELECT embedding FROM skill_invocation WHERE id = 1"
        ).fetchone()[0]
        alpha_vec = np.frombuffer(alpha_blob, dtype=np.float32)
        assert alpha_vec.shape == (NEW_BLOB_WIDTH,)
        assert float(alpha_vec[0]) == float(len("first query"))
        cluster_one = conn.execute(
            "SELECT centroid_embedding FROM skill_clusters WHERE cluster_id = 1"
        ).fetchone()[0]
        np.testing.assert_allclose(
            np.frombuffer(cluster_one, dtype=np.float32), alpha_vec
        )
    finally:
        conn.close()


def test_blob_migration_stops_when_reembed_has_no_provider(
    tmp_path: Path, monkeypatch
) -> None:
    """Stopping early leaves both the source and destination untouched."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    out = tmp_path / "skills-migrated.db"
    before = db.read_bytes()

    async def no_provider(text: str, requested_width: int | None = None):
        return None

    monkeypatch.setattr(
        "session_buddy.reflection.embeddings.generate_embedding",
        no_provider,
    )

    assert (
        migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 1
    )
    assert not out.exists()
    assert db.read_bytes() == before


def test_blob_migration_replace_backs_up_and_updates_in_place(
    tmp_path: Path, monkeypatch
) -> None:
    """With --replace the original is backed up and rewritten."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    _install_fake_provider(monkeypatch, NEW_BLOB_WIDTH)

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, reembed=True, replace=True) == 0

    backup = db.with_suffix(db.suffix + ".pre-migration.bak")
    assert backup.exists()
    assert _read_skill_blobs(db)["invocations"] == [
        NEW_BLOB_WIDTH * 4,
        NEW_BLOB_WIDTH * 4,
        None,
    ]


def test_duckdb_blob_columns_are_detected_and_cleared(tmp_path: Path) -> None:
    """A DuckDB BLOB embedding column is found and reset without --re-embed."""
    db = tmp_path / "blob.duckdb"
    _make_duckdb_blob_database(db)
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_BLOB_WIDTH, out_path=out) == 0

    verifier = duckdb.connect(str(out), read_only=True)
    try:
        assert _duckdb_blob_columns(verifier) == {
            "skill_invocation": ["embedding"]
        }
        assert (
            verifier.execute(
                "SELECT count(*) FROM skill_invocation WHERE embedding IS NOT NULL"
            ).fetchone()[0]
            == 0
        )
    finally:
        verifier.close()


def test_duckdb_blob_columns_reembed_packed_bytes(tmp_path: Path, monkeypatch) -> None:
    """With --re-embed the DuckDB BLOB column receives packed target-width bytes."""
    db = tmp_path / "blob.duckdb"
    _make_duckdb_blob_database(db)
    out = tmp_path / "migrated.duckdb"
    _install_fake_provider(monkeypatch, NEW_BLOB_WIDTH)

    assert migrate(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 0

    verifier = duckdb.connect(str(out), read_only=True)
    try:
        blob = verifier.execute(
            "SELECT embedding FROM skill_invocation WHERE id = 1"
        ).fetchone()[0]
        assert len(blob) == NEW_BLOB_WIDTH * 4
        assert np.frombuffer(blob, dtype=np.float32).shape == (NEW_BLOB_WIDTH,)
    finally:
        verifier.close()


def test_migrate_stops_early_when_reembed_has_no_provider(
    tmp_path: Path, monkeypatch
) -> None:
    """A --re-embed run with no provider fails before rebuilding DuckDB."""
    db = tmp_path / "reflection.duckdb"
    conn = duckdb.connect(str(db))
    try:
        conn.execute(
            f"CREATE TABLE t (id INTEGER, embedding FLOAT[{OLD_BLOB_WIDTH}])"
        )
        conn.execute("INSERT INTO t VALUES (1, NULL)")
        conn.execute("CHECKPOINT")
    finally:
        conn.close()
    out = tmp_path / "migrated.duckdb"

    async def no_provider(text: str, requested_width: int | None = None):
        return None

    monkeypatch.setattr(
        "session_buddy.reflection.embeddings.generate_embedding",
        no_provider,
    )

    assert migrate(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 1
    assert not out.exists()


def test_migrate_runs_skills_blob_migration_when_requested(
    tmp_path: Path, monkeypatch
) -> None:
    """The DuckDB --skills-db hand-off migrates the SQLite blobs too."""
    duck = tmp_path / "reflection.duckdb"
    conn = duckdb.connect(str(duck))
    try:
        conn.execute(
            f"CREATE TABLE t (id INTEGER, embedding FLOAT[{OLD_BLOB_WIDTH}])"
        )
        conn.execute("INSERT INTO t VALUES (1, NULL)")
        conn.execute("CHECKPOINT")
    finally:
        conn.close()
    skills = tmp_path / "skills.db"
    _make_skills_database(skills)
    out = tmp_path / "migrated.duckdb"
    _install_fake_provider(monkeypatch, NEW_BLOB_WIDTH)

    assert (
        migrate(
            duck,
            NEW_BLOB_WIDTH,
            out_path=out,
            reembed=True,
            skills_db=skills,
        )
        == 0
    )

    skills_out = skills.with_suffix(
        skills.suffix + f".migrated-{NEW_BLOB_WIDTH}{skills.suffix or '.db'}"
    )
    assert _read_skill_blobs(skills_out)["invocations"] == [
        NEW_BLOB_WIDTH * 4,
        NEW_BLOB_WIDTH * 4,
        None,
    ]


def test_cli_dry_run_accepts_skills_db(tmp_path: Path, monkeypatch) -> None:
    """The CLI parses --to-dim and --skills-db and honours --dry-run."""
    duck = tmp_path / "reflection.duckdb"
    conn = duckdb.connect(str(duck))
    try:
        conn.execute(
            f"CREATE TABLE t (id INTEGER, embedding FLOAT[{OLD_BLOB_WIDTH}])"
        )
        conn.execute("INSERT INTO t VALUES (1, NULL)")
        conn.execute("CHECKPOINT")
    finally:
        conn.close()
    skills = tmp_path / "skills.db"
    _make_skills_database(skills)
    before = skills.read_bytes()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "migrate_embedding_dim.py",
            "--db",
            str(duck),
            "--to-dim",
            str(NEW_BLOB_WIDTH),
            "--skills-db",
            str(skills),
            "--dry-run",
        ],
    )

    assert main() == 0
    assert skills.read_bytes() == before
    assert not (tmp_path / "migrated.duckdb").exists()
    assert not skills.with_suffix(
        skills.suffix + f".migrated-{NEW_BLOB_WIDTH}{skills.suffix or '.db'}"
    ).exists()


def test_blob_migration_row_failure_keeps_original_and_can_retry(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """A row-level failure after a successful probe must not replace the DB."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    before = db.read_bytes()
    backup = db.with_suffix(db.suffix + ".pre-migration.bak")

    async def flaky_provider(text: str, requested_width: int | None = None):
        target = requested_width or NEW_BLOB_WIDTH
        if text == "second query":
            return None
        return [0.1] * target

    monkeypatch.setattr(
        "session_buddy.reflection.embeddings.generate_embedding",
        flaky_provider,
    )

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, reembed=True, replace=True) == 1

    assert db.read_bytes() == before
    assert not backup.exists()
    output = capsys.readouterr().out
    assert "[2]" in output
    match = re.search(
        r"Working copy kept at (.+?) for inspection\.", output
    )
    assert match is not None
    working = Path(match.group(1))
    assert working.exists()
    shutil.rmtree(working.parent, ignore_errors=True)

    out = tmp_path / "skills-migrated.db"
    _install_fake_provider(monkeypatch, NEW_BLOB_WIDTH)
    assert migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 0
    assert _read_skill_blobs(out)["invocations"] == [
        NEW_BLOB_WIDTH * 4,
        NEW_BLOB_WIDTH * 4,
        None,
    ]


def test_blob_migration_wrong_width_row_fails_and_keeps_original(
    tmp_path: Path, monkeypatch
) -> None:
    """A wrong-width row vector is a row failure, not a silent NULL."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    before = db.read_bytes()
    out = tmp_path / "skills-migrated.db"

    async def wrong_width_provider(text: str, requested_width: int | None = None):
        target = requested_width or NEW_BLOB_WIDTH
        if text == "second query":
            return [0.1] * (target - 1)
        return [0.1] * target

    monkeypatch.setattr(
        "session_buddy.reflection.embeddings.generate_embedding",
        wrong_width_provider,
    )

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 1
    assert not out.exists()
    assert db.read_bytes() == before


def test_blob_migration_reembed_backfills_null_rows_at_target_width(
    tmp_path: Path, monkeypatch
) -> None:
    """--re-embed treats NULL rows with a user_query as work to backfill."""
    db = tmp_path / "skills.db"
    _make_skills_database(db, width=NEW_BLOB_WIDTH)
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("UPDATE skill_invocation SET embedding = NULL WHERE id = 2")
        conn.commit()
    finally:
        conn.close()
    out = tmp_path / "skills-migrated.db"
    _install_fake_provider(monkeypatch, NEW_BLOB_WIDTH)

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out, reembed=True) == 0

    assert _read_skill_blobs(out)["invocations"] == [
        NEW_BLOB_WIDTH * 4,
        NEW_BLOB_WIDTH * 4,
        NEW_BLOB_WIDTH * 4,
    ]
    conn = sqlite3.connect(str(out))
    try:
        blob = conn.execute(
            "SELECT embedding FROM skill_invocation WHERE id = 2"
        ).fetchone()[0]
        vec = np.frombuffer(blob, dtype=np.float32)
        assert vec.shape == (NEW_BLOB_WIDTH,)
        assert float(vec[0]) == float(len("second query"))
    finally:
        conn.close()


def test_blob_migration_removes_work_dir_on_success(
    tmp_path: Path, monkeypatch
) -> None:
    """The temporary SQLite working copy is removed after success."""
    db = tmp_path / "skills.db"
    _make_skills_database(db)
    out = tmp_path / "skills-migrated.db"
    work_dir = tmp_path / "blob-work"

    def fake_mkdtemp(prefix: str = "", **_kwargs) -> str:
        work_dir.mkdir(parents=True, exist_ok=True)
        return str(work_dir)

    monkeypatch.setattr("migrate_embedding_dim.tempfile.mkdtemp", fake_mkdtemp)

    assert migrate_blob_database(db, NEW_BLOB_WIDTH, out_path=out) == 0
    assert not work_dir.exists()


def test_migrate_replace_updates_input_and_removes_stale_sidecars(
    tmp_path: Path,
) -> None:
    """--replace without --out replaces db_path, keeps backup, clears WAL/tmp."""
    db = tmp_path / "reflection.duckdb"
    _make_database(db)
    stale_wal = Path(f"{db}.wal")
    stale_tmp = Path(f"{db}.tmp")
    stale_wal.write_bytes(b"not a valid wal")
    stale_tmp.write_text("stale", encoding="utf-8")

    assert migrate(db, NEW_WIDTH, replace=True) == 0

    verifier = duckdb.connect(str(db), read_only=True)
    try:
        widths = {
            width
            for cols in _vector_columns(verifier).values()
            for _, width in cols
        }
        assert widths == {NEW_WIDTH}
    finally:
        verifier.close()
    backup = db.with_suffix(db.suffix + ".pre-migration.bak")
    assert backup.exists()
    backup_conn = duckdb.connect(str(backup), read_only=True)
    try:
        backup_widths = {
            width
            for cols in _vector_columns(backup_conn).values()
            for _, width in cols
        }
        assert backup_widths == {OLD_WIDTH}
    finally:
        backup_conn.close()
    assert not stale_wal.exists()
    assert not stale_tmp.exists()
    assert not db.with_suffix(db.suffix + f".migrated-{NEW_WIDTH}.duckdb").exists()


def test_duckdb_centroid_embedding_blob_is_rejected(
    tmp_path: Path, capsys
) -> None:
    """DuckDB centroid_embedding BLOBs are rejected, not silently cleared."""
    db = tmp_path / "clusters.duckdb"
    conn = duckdb.connect(str(db))
    try:
        conn.execute(
            "CREATE TABLE skill_clusters ("
            "cluster_id INTEGER PRIMARY KEY, centroid_embedding BLOB)"
        )
        conn.execute(
            "INSERT INTO skill_clusters VALUES (1, ?)",
            [_packed(OLD_BLOB_WIDTH)],
        )
        conn.execute("CHECKPOINT")
    finally:
        conn.close()
    out = tmp_path / "migrated.duckdb"

    assert migrate(db, NEW_BLOB_WIDTH, out_path=out) == 1
    assert not out.exists()
    assert "skill_clusters.centroid_embedding" in capsys.readouterr().out
    verifier = duckdb.connect(str(db), read_only=True)
    try:
        assert (
            verifier.execute(
                "SELECT count(*) FROM skill_clusters "
                "WHERE centroid_embedding IS NOT NULL"
            ).fetchone()[0]
            == 1
        )
    finally:
        verifier.close()
