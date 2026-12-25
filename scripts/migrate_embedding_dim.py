#!/usr/bin/env python3
"""Migrate a DuckDB reflection database to a new embedding width.

The DuckDB embedding columns are fixed-size ARRAY columns (``FLOAT[N]``),
and DuckDB cannot change an ARRAY's width in place:

    ALTER TABLE t ALTER COLUMN embedding TYPE FLOAT[1024]
      -> Conversion Error: Cannot cast array of size 4096 to array of size 1024

It cannot be widened by dropping and re-adding the column either, because
a column cannot be dropped while an index covers a later column, and a
table cannot be altered while a foreign key points at it. So the
migration rebuilds the database.

The rebuild uses DuckDB's own ``EXPORT DATABASE`` / ``IMPORT DATABASE``
machinery, which is the only route that reproduces the schema faithfully:
every constraint, check, foreign key and index -- including the HNSW
indexes with their ``WITH (M = ..., ef_construction = ...)`` options --
comes back exactly as it was.

What changes:

* Every ``FLOAT[old]`` column becomes ``FLOAT[new]``.
* DuckDB ``BLOB`` embedding columns (if any) have their old packed
  vectors cleared and, with ``--re-embed``, re-packed at the new width.
* The vectors in the ``FLOAT[N]`` columns are **dropped**. They were
  produced by the old provider in the old vector space and carry no
  meaning in the new one; they are re-embedded from the row's text by
  ``--re-embed``.
* With ``--skills-db``, the SQLite skills store's BLOB embeddings
  (``skill_invocation.embedding`` and ``skill_clusters.centroid_embedding``)
  are migrated too: stale-width blobs are cleared to NULL and, with
  ``--re-embed``, re-embedded from ``user_query`` (and cluster centroids
  recomputed from member embeddings) and re-packed at ``new_width * 4``
  bytes. NULL invocation rows with a non-empty ``user_query`` are backfilled
  by ``--re-embed``, and a row-level failure aborts without replacing the
  database. That keeps ``unpack_embedding`` from raising on a wrong-width
  blob after the code moves to the new width. DuckDB
  ``centroid_embedding`` BLOB columns are rejected rather than silently
  cleared, because they cannot be safely re-packed from the DuckDB file.

``--re-embed`` probes the embedding provider before changing anything: if
no provider returns a vector of the target width, the script stops with an
error and leaves every database untouched.

Usage::

    # Stop the server first -- DuckDB is single-writer and the file must
    # not be held open.
    python scripts/migrate_embedding_dim.py --dry-run
    python scripts/migrate_embedding_dim.py --to-dim 1024 --replace --re-embed
    python scripts/migrate_embedding_dim.py --to-dim 1024 --replace --re-embed \
        --skills-db .session-buddy/skills.db

The original file is copied to ``<path>.pre-migration.bak`` before the
new one is put in place.
"""

from __future__ import annotations

import argparse
import asyncio
import heapq
import re
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import duckdb
import numpy as np

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM
from session_buddy.paths import data_dir

#: A fixed-size ARRAY column in the exported schema.
_VECTOR_TYPE = re.compile(r"FLOAT\[(?P<width>\d+)\]")

#: BLOB-backed embedding columns, keyed by the SQLite table that holds them.
#: The skills metrics store stores packed float32 vectors as BLOBs;
#: ``unpack_embedding`` checks the byte length against ``width * 4`` (4096
#: bytes at width 1024).
_BLOB_EMBEDDING_COLUMNS: dict[str, tuple[str, ...]] = {
    "skill_invocation": ("embedding",),
    "skill_clusters": ("centroid_embedding",),
}

#: Column names used when discovering BLOB-backed embeddings in DuckDB.
_DUCKDB_BLOB_EMBEDDING_COLUMNS = ("embedding", "centroid_embedding")

#: Text column used to re-embed a SQLite table's BLOB embeddings.
_BLOB_TEXT_COLUMNS: dict[str, str] = {
    "skill_invocation": "user_query",
}


def _quote_identifier(value: str) -> str:
    """Quote a SQL identifier, escaping any embedded double quote.

    The identifiers here come out of the database's own catalog, so they
    are not a trusted source for a statement to run. Surrounding a name
    with quotes is not escaping it -- a name containing a quote would
    close the identifier and start a new one -- so the embedded quotes
    are doubled, which is what SQL defines the escape to be.

    Args:
        value: The identifier to quote.

    Returns:
        The quoted identifier.
    """
    return '"' + value.replace('"', '""') + '"'


def _quote_literal(value: str) -> str:
    """Quote a string literal, escaping any embedded single quote.

    DuckDB exposes no parameter binding for ``EXPORT DATABASE``, so the
    path has to be spelled out in the statement. A single quote is
    escaped by doubling it.

    Args:
        value: The literal to quote.

    Returns:
        The quoted literal.
    """
    return "'" + value.replace("'", "''") + "'"


def _vector_columns(
    conn: duckdb.DuckDBPyConnection,
) -> dict[str, list[tuple[str, int]]]:
    """Map each table to its fixed-size ARRAY columns and their widths.

    Args:
        conn: A connection to the database.

    Returns:
        ``{table_name: [(column_name, width), ...]}``.
    """
    rows = conn.execute(
        "SELECT table_name, column_name, data_type FROM duckdb_columns() "
        "WHERE database_name = current_database() AND schema_name = 'main' "
        "AND data_type LIKE 'FLOAT%' ORDER BY table_name, column_index"
    ).fetchall()
    columns: dict[str, list[tuple[str, int]]] = {}
    for table_name, column_name, data_type in rows:
        match = re.fullmatch(r"FLOAT\[(\d+)\]", str(data_type))
        if match is None:
            continue
        columns.setdefault(str(table_name), []).append(
            (str(column_name), int(match.group(1)))
        )
    return columns


def _duckdb_blob_columns(conn: duckdb.DuckDBPyConnection) -> dict[str, list[str]]:
    """Map each DuckDB table to its BLOB-backed embedding columns.

    Args:
        conn: A connection to the database.

    Returns:
        ``{table_name: [column_name, ...]}``.
    """
    rows = conn.execute(
        "SELECT table_name, column_name FROM duckdb_columns() "
        "WHERE database_name = current_database() AND schema_name = 'main' "
        "AND data_type = 'BLOB' "
        "AND column_name IN (?, ?) "
        "ORDER BY table_name, column_index",
        list(_DUCKDB_BLOB_EMBEDDING_COLUMNS),
    ).fetchall()
    columns: dict[str, list[str]] = {}
    for table_name, column_name in rows:
        columns.setdefault(str(table_name), []).append(str(column_name))
    return columns


def _duckdb_blob_lengths(
    conn: duckdb.DuckDBPyConnection,
    blob_columns: dict[str, list[str]],
) -> dict[tuple[str, str], list[tuple[int, int]]]:
    """Return the distinct byte lengths of each DuckDB BLOB embedding column.

    Args:
        conn: A connection to the database.
        blob_columns: BLOB embedding columns, per table.

    Returns:
        ``{(table, column): [(byte_length, row_count), ...]}``.
    """
    lengths: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for table, columns in blob_columns.items():
        for column in columns:
            rows = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
                f"SELECT octet_length({_quote_identifier(column)}), count(*) "
                f"FROM {_quote_identifier(table)} "
                f"WHERE {_quote_identifier(column)} IS NOT NULL "
                "GROUP BY 1 ORDER BY 1"
            ).fetchall()
            lengths[(table, column)] = [
                (int(length), int(count)) for length, count in rows
            ]
    return lengths


def _pack_vector(vector: list[float], width: int) -> bytes:
    """Pack a float vector as float32 bytes at ``width``.

    Args:
        vector: The vector to pack.
        width: Expected number of dimensions.

    Returns:
        The packed bytes (``width * 4`` bytes).

    Raises:
        ValueError: If the vector's width differs from ``width``.
    """
    array = np.asarray(vector, dtype=np.float32)
    if array.shape != (width,):
        raise ValueError(f"Expected a {width}-dim vector, got shape {array.shape}")
    return array.tobytes()


def _sqlite_blob_columns(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Map each SQLite table to its BLOB-backed embedding columns.

    Args:
        conn: A connection to the SQLite skills database.

    Returns:
        ``{table_name: [column_name, ...]}``.
    """
    columns: dict[str, list[str]] = {}
    for table, candidates in _BLOB_EMBEDDING_COLUMNS.items():
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            [table],
        ).fetchone()
        if exists is None:
            continue
        present = {
            str(row[1])
            for row in conn.execute(
                f"PRAGMA table_info({_quote_literal(table)})"
            ).fetchall()
        }
        found = [name for name in candidates if name in present]
        if found:
            columns[table] = found
    return columns


def _sqlite_blob_lengths(
    conn: sqlite3.Connection,
    blob_columns: dict[str, list[str]],
) -> dict[tuple[str, str], list[tuple[int, int]]]:
    """Return the distinct byte lengths of each SQLite BLOB embedding.

    Args:
        conn: A connection to the SQLite skills database.
        blob_columns: BLOB embedding columns, per table.

    Returns:
        ``{(table, column): [(byte_length, row_count), ...]}``.
    """
    lengths: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for table, columns in blob_columns.items():
        for column in columns:
            rows = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
                f"SELECT length({_quote_identifier(column)}), count(*) "
                f"FROM {_quote_identifier(table)} "
                f"WHERE {_quote_identifier(column)} IS NOT NULL "
                "GROUP BY 1 ORDER BY 1"
            ).fetchall()
            lengths[(table, column)] = [
                (int(length), int(count)) for length, count in rows
            ]
    return lengths


def _count_reembeddable_null_invocations(
    conn: sqlite3.Connection,
    blob_columns: dict[str, list[str]],
) -> int:
    """Count NULL invocation embeddings with a non-empty ``user_query``.

    Args:
        conn: A connection to the SQLite skills database.
        blob_columns: BLOB embedding columns, per table.

    Returns:
        The number of rows ``--re-embed`` can backfill.
    """
    if "embedding" not in blob_columns.get("skill_invocation", []):
        return 0
    text_column = _BLOB_TEXT_COLUMNS["skill_invocation"]
    row = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
        "SELECT count(*) FROM skill_invocation "
        "WHERE embedding IS NULL "
        f"AND {_quote_identifier(text_column)} IS NOT NULL "
        f"AND trim({_quote_identifier(text_column)}) <> ''"
    ).fetchone()
    return int(row[0]) if row else 0


def _inspect_sqlite_blobs(
    db_path: Path,
    *,
    reembed: bool = False,
) -> tuple[
    dict[str, list[str]],
    dict[tuple[str, str], list[tuple[int, int]]],
    int,
]:
    """Read BLOB columns, byte lengths, and re-embeddable NULL rows.

    Args:
        db_path: The SQLite skills database.
        reembed: Whether ``--re-embed`` will backfill NULL rows.

    Returns:
        ``(blob_columns, blob_lengths, null_backfill_count)``.
    """
    conn = sqlite3.connect(str(db_path))
    try:
        columns = _sqlite_blob_columns(conn)
        lengths = _sqlite_blob_lengths(conn, columns) if columns else {}
        null_count = (
            _count_reembeddable_null_invocations(conn, columns)
            if reembed and columns
            else 0
        )
    finally:
        conn.close()
    return columns, lengths, null_count


def _stale_blob_counts(
    blob_columns: dict[str, list[str]],
    blob_lengths: dict[tuple[str, str], list[tuple[int, int]]],
    expected_bytes: int,
) -> dict[tuple[str, str], int]:
    """Count non-null blobs whose byte length is not ``expected_bytes``.

    Args:
        blob_columns: BLOB embedding columns, per table.
        blob_lengths: Observed byte lengths, per column.
        expected_bytes: The required packed byte length.

    Returns:
        ``{(table, column): stale_row_count}``.
    """
    return {
        (table, column): sum(
            count
            for length, count in blob_lengths.get((table, column), [])
            if length != expected_bytes
        )
        for table, columns in blob_columns.items()
        for column in columns
    }


def _print_blob_report(
    label: str,
    blob_columns: dict[str, list[str]],
    blob_lengths: dict[tuple[str, str], list[tuple[int, int]]],
    new_width: int,
    reembed: bool,
) -> None:
    """Print what the BLOB migration will do to each embedding column."""
    expected_bytes = new_width * 4
    print(f"{label} (expected {expected_bytes} bytes):")
    for table, columns in sorted(blob_columns.items()):
        for column in columns:
            entries = blob_lengths.get((table, column), [])
            observed = (
                ", ".join(f"{length} bytes x{count}" for length, count in entries)
                or "no non-null rows"
            )
            stale = sum(count for length, count in entries if length != expected_bytes)
            action = "re-embed" if reembed else "clear to NULL"
            print(f"  {table}.{column}: {observed}; {stale} stale -> {action}")


async def _probe_provider(width: int) -> bool:
    """Ask the embedding provider for a vector at ``width``.

    Args:
        width: The required vector width.

    Returns:
        ``True`` when a provider returns a ``width``-wide vector.
    """
    from session_buddy.reflection.embeddings import generate_embedding

    try:
        vector = await generate_embedding("embedding-migration-probe", width)
    except Exception:  # noqa: BLE001 - health_probe: any provider error means the probe reports unavailable
        return False
    return vector is not None and len(vector) == width


def _require_provider(width: int) -> bool:
    """Verify a provider is reachable before any ``--re-embed`` work.

    Args:
        width: The required vector width.

    Returns:
        ``True`` when a provider answers at ``width``.
    """
    try:
        available = asyncio.run(_probe_provider(width))
    except RuntimeError:
        available = False
    if not available:
        print(
            f"ERROR: --re-embed requested but no embedding provider returned "
            f"a {width}-wide vector; nothing was changed."
        )
        return False
    return True


def _copy_sqlite_database(source_path: Path, destination_path: Path) -> None:
    """Copy a SQLite database consistently, including any WAL contents."""
    source = sqlite3.connect(str(source_path))
    try:
        destination = sqlite3.connect(str(destination_path))
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def _clear_stale_blobs(
    conn: sqlite3.Connection,
    blob_columns: dict[str, list[str]],
    expected_bytes: int,
) -> int:
    """Set every wrong-width BLOB embedding to NULL.

    Args:
        conn: A connection to the working SQLite database.
        blob_columns: BLOB embedding columns, per table.
        expected_bytes: The required packed byte length.

    Returns:
        The number of rows whose embedding was cleared.
    """
    cleared = 0
    for table, columns in blob_columns.items():
        for column in columns:
            cursor = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
                f"UPDATE {_quote_identifier(table)} "
                f"SET {_quote_identifier(column)} = NULL "
                f"WHERE {_quote_identifier(column)} IS NOT NULL "
                f"AND length({_quote_identifier(column)}) <> ?",
                [expected_bytes],
            )
            cleared += max(cursor.rowcount, 0)
    return cleared


def _repack_cluster_centroids(
    conn: sqlite3.Connection,
    expected_bytes: int,
) -> int:
    """Recompute NULL cluster centroids from member invocation embeddings.

    Args:
        conn: A connection to the working SQLite database.
        expected_bytes: The required packed byte length.

    Returns:
        The number of cluster centroids written.
    """
    rows = conn.execute(
        "SELECT cluster_id FROM skill_clusters WHERE centroid_embedding IS NULL"
    ).fetchall()
    updated = 0
    for (cluster_id,) in rows:
        members = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
            "SELECT inv.embedding FROM skill_invocation inv "
            "JOIN skill_cluster_membership m ON m.skill_name = inv.skill_name "
            "WHERE m.cluster_id = ? AND inv.embedding IS NOT NULL",
            [cluster_id],
        ).fetchall()
        vectors = [
            np.frombuffer(blob, dtype=np.float32)
            for (blob,) in members
            if blob is not None and len(blob) == expected_bytes
        ]
        if not vectors:
            continue
        centroid = np.mean(np.stack(vectors), axis=0).astype(np.float32)
        conn.execute(
            "UPDATE skill_clusters SET centroid_embedding = ? WHERE cluster_id = ?",
            [centroid.tobytes(), cluster_id],
        )
        updated += 1
    return updated


async def _reembed_sqlite_blobs(
    conn: sqlite3.Connection,
    blob_columns: dict[str, list[str]],
    new_width: int,
) -> tuple[int, list[int]]:
    """Re-embed and re-pack the SQLite skills store's BLOB embeddings.

    Args:
        conn: A connection to the working SQLite database.
        blob_columns: BLOB embedding columns, per table.
        new_width: The target vector width.

    Returns:
        ``(updated, failed_row_ids)``.
    """
    from session_buddy.reflection.embeddings import generate_embedding

    expected_bytes = new_width * 4
    updated = 0
    failed: list[int] = []
    if "embedding" in blob_columns.get("skill_invocation", []):
        text_column = _BLOB_TEXT_COLUMNS["skill_invocation"]
        rows = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
            f"SELECT id, {_quote_identifier(text_column)} "
            "FROM skill_invocation "
            "WHERE embedding IS NULL "
            f"AND {_quote_identifier(text_column)} IS NOT NULL "
            f"AND trim({_quote_identifier(text_column)}) <> ''"
        ).fetchall()
        for row_id, text in rows:
            vector = await generate_embedding(str(text), new_width)
            if vector is None or len(vector) != new_width:
                failed.append(int(row_id))
                continue
            conn.execute(
                "UPDATE skill_invocation SET embedding = ? WHERE id = ?",
                [_pack_vector(vector, new_width), row_id],
            )
            updated += 1
    if "centroid_embedding" in blob_columns.get("skill_clusters", []):
        updated += _repack_cluster_centroids(conn, expected_bytes)
    return updated, failed


def _verify_sqlite_blobs(
    db_path: Path,
    new_width: int,
    expected_counts: dict[str, int],
    *,
    require_invocation_embeddings: bool = False,
) -> bool:
    """Verify the rebuilt SQLite BLOB database before it is put in place.

    Args:
        db_path: The working SQLite database.
        new_width: The target vector width.
        expected_counts: Row counts that must be preserved, per table.
        require_invocation_embeddings: Require a target-width blob on every
            invocation carrying a non-empty ``user_query``.

    Returns:
        ``True`` when the database passes verification.
    """
    conn = sqlite3.connect(str(db_path))
    try:
        blob_columns = _sqlite_blob_columns(conn)
        lengths = _sqlite_blob_lengths(conn, blob_columns)
        expected_bytes = new_width * 4
        bad = [
            (table, column, length)
            for (table, column), entries in lengths.items()
            for length, _ in entries
            if length != expected_bytes
        ]
        if bad:
            print(f"ERROR: verification failed -- wrong BLOB lengths: {bad}")
            return False
        if require_invocation_embeddings and "embedding" in blob_columns.get(
            "skill_invocation", []
        ):
            text_column = _BLOB_TEXT_COLUMNS["skill_invocation"]
            missing = [
                int(row[0])
                for row in conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
                    "SELECT id FROM skill_invocation "
                    "WHERE embedding IS NULL "
                    f"AND {_quote_identifier(text_column)} IS NOT NULL "
                    f"AND trim({_quote_identifier(text_column)}) <> ''"
                ).fetchall()
            ]
            if missing:
                print(
                    f"ERROR: verification failed -- rows missing embeddings: {missing}"
                )
                return False
        for table, count in expected_counts.items():
            actual = int(
                conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
                    f"SELECT count(*) FROM {_quote_identifier(table)}"
                ).fetchone()[0]
            )
            if actual != count:
                print(
                    f"ERROR: verification failed -- {table} has {actual} rows, "
                    f"expected {count}"
                )
                return False
        return True
    finally:
        conn.close()


def _migrate_blob_database(
    db_path: Path,
    new_width: int,
    *,
    out_path: Path | None = None,
    reembed: bool = False,
    replace: bool = False,
    dry_run: bool = False,
    check_provider: bool = True,
) -> int:
    """Migrate a SQLite skills database's packed BLOB embeddings.

    Args:
        db_path: The SQLite database to migrate.
        new_width: The target vector width.
        out_path: Where to write the migrated copy when not replacing.
        reembed: Re-embed and re-pack the stale blobs.
        replace: Replace the input file (backs it up first).
        dry_run: Report what would happen without changing anything.
        check_provider: Probe the provider when ``reembed`` is set.

    Returns:
        A process exit code.
    """
    if not db_path.exists():
        print(f"ERROR: {db_path} does not exist")
        return 1
    blob_columns, blob_lengths, null_count = _inspect_sqlite_blobs(
        db_path, reembed=reembed
    )
    if not blob_columns:
        print(f"No BLOB embedding columns found in {db_path}; nothing to migrate.")
        return 0
    expected_bytes = new_width * 4
    stale = _stale_blob_counts(blob_columns, blob_lengths, expected_bytes)
    if not any(stale.values()) and not (reembed and null_count):
        print(
            f"BLOB embeddings in {db_path} are already at width {new_width} "
            f"({expected_bytes} bytes); nothing to migrate."
        )
        return 0
    print(f"BLOB database : {db_path}")
    _print_blob_report("BLOB columns", blob_columns, blob_lengths, new_width, reembed)
    if reembed and null_count:
        print(
            f"Re-embed will backfill {null_count} NULL invocation embeddings "
            "with a non-empty user_query."
        )
    if dry_run:
        print("\nDry run -- nothing changed.")
        return 0
    if reembed and check_provider and not _require_provider(new_width):
        return 1

    work = Path(tempfile.mkdtemp(prefix="sb-blob-migrate-"))
    working = work / ("working" + (db_path.suffix or ".db"))
    _copy_sqlite_database(db_path, working)

    source_conn = sqlite3.connect(str(db_path))
    try:
        expected_counts = {
            table: int(
                source_conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query
                    f"SELECT count(*) FROM {_quote_identifier(table)}"
                ).fetchone()[0]
            )
            for table in blob_columns
        }
    finally:
        source_conn.close()

    conn = sqlite3.connect(str(working))
    try:
        cleared = _clear_stale_blobs(conn, blob_columns, expected_bytes)
        updated = 0
        failed_ids: list[int] = []
        if reembed:
            updated, failed_ids = asyncio.run(
                _reembed_sqlite_blobs(conn, blob_columns, new_width)
            )
        conn.commit()
    finally:
        conn.close()
    print(f"Cleared {cleared} stale BLOB embeddings.")
    if reembed:
        print(f"Re-embedded/repacked {updated} BLOB embeddings.")
    if failed_ids:
        print(
            f"ERROR: {len(failed_ids)} skill_invocation rows could not be "
            f"re-embedded (ids: {failed_ids}); the original database was not "
            "changed."
        )
        print(f"Working copy kept at {working} for inspection.")
        return 1

    if not _verify_sqlite_blobs(
        working,
        new_width,
        expected_counts,
        require_invocation_embeddings=reembed,
    ):
        print(f"Working copy kept at {working} for inspection.")
        return 1

    backup = db_path.with_suffix(db_path.suffix + ".pre-migration.bak")
    if replace:
        _copy_sqlite_database(db_path, backup)
        print(f"Backed up the original to {backup}")
        _copy_sqlite_database(working, db_path)
        print(f"Migrated {db_path} to {new_width}-dim BLOB embeddings.")
    else:
        destination = out_path or db_path.with_suffix(
            db_path.suffix + f".migrated-{new_width}{db_path.suffix or '.db'}"
        )
        _copy_sqlite_database(working, destination)
        print(f"Migrated copy written to {destination}.")
        print(
            "The original was not modified. Re-run with --replace to put it in place."
        )
    shutil.rmtree(work, ignore_errors=True)
    return 0


def migrate_blob_database(
    db_path: Path,
    new_width: int,
    *,
    out_path: Path | None = None,
    reembed: bool = False,
    replace: bool = False,
    dry_run: bool = False,
) -> int:
    """Migrate the BLOB-backed embeddings in a SQLite skills database.

    Args:
        db_path: The SQLite skills database to migrate.
        new_width: The target vector width.
        out_path: Where to write the migrated copy when not replacing.
        reembed: Re-embed and re-pack the stale blobs.
        replace: Replace the input file (backs it up first).
        dry_run: Report what would happen without changing anything.

    Returns:
        A process exit code.
    """
    return _migrate_blob_database(
        db_path,
        new_width,
        out_path=out_path,
        reembed=reembed,
        replace=replace,
        dry_run=dry_run,
        check_provider=True,
    )


def _rewrite_width(schema_sql: str, old_width: int, new_width: int) -> str:
    """Rewrite every ``FLOAT[old_width]`` to ``FLOAT[new_width]``.

    The rewrite is validated to be *width-only*: mapping the new width
    back to the old one must reproduce the original text exactly. That is
    what makes it safe to execute the result -- it is DuckDB's own
    serialisation of the schema being migrated, and the only thing that
    differs is the vector width.

    Args:
        schema_sql: The exported schema.
        old_width: The width being replaced.
        new_width: The width to write.

    Returns:
        The rewritten schema.

    Raises:
        ValueError: If the rewrite changed anything but the width.
    """
    rewritten = _VECTOR_TYPE.sub(
        lambda m: (
            f"FLOAT[{new_width}]" if int(m.group("width")) == old_width else m.group(0)
        ),
        schema_sql,
    )
    if rewritten == schema_sql:
        return rewritten
    restored = _VECTOR_TYPE.sub(
        lambda m: (
            f"FLOAT[{old_width}]" if int(m.group("width")) == new_width else m.group(0)
        ),
        rewritten,
    )
    if restored != schema_sql:
        raise ValueError(
            "the schema rewrite changed more than the vector width; refusing to migrate"
        )
    return rewritten


def _partition_statements(
    conn: duckdb.DuckDBPyConnection, schema_sql: str
) -> tuple[list[str], list[str]]:
    """Split the exported schema into table DDL and index DDL.

    The tables are created first and the indexes afterwards, so the data
    load happens on unindexed tables. That is deliberate: rebuilding an
    HNSW index over rows that came from a WAL replay is the operation
    that poisons the instance (see ``session_buddy/memory/duckdb_open.py``).

    Args:
        conn: A connection used only for its statement parser.
        schema_sql: The exported schema.

    Returns:
        ``(table_statements, index_statements)``.
    """
    tables: list[str] = []
    indexes: list[str] = []
    for statement in conn.extract_statements(schema_sql):
        sql = statement.query
        if not sql.strip():
            continue
        if "CREATE INDEX" in sql.upper():
            indexes.append(sql)
        else:
            tables.append(sql)
    return tables, indexes


def _foreign_key_table_order(
    table_names: list[str],
    foreign_keys: list[tuple[str, str]],
) -> list[str]:
    """Order tables so every referenced table is copied before its children.

    DuckDB enforces foreign keys per ``INSERT``, so an alphabetical copy
    order fails whenever a child table sorts before the table it references
    (for example ``causal_chains`` before ``causal_error_events``). Kahn's
    algorithm orders referenced tables first and breaks ties
    lexicographically so the order is deterministic.

    Foreign keys that point outside ``table_names`` and self-references are
    ignored: they impose no ordering constraint between the tables being
    copied.

    Args:
        table_names: Every table to order.
        foreign_keys: ``(referencing_table, referenced_table)`` pairs.

    Returns:
        The table names in dependency order.

    Raises:
        RuntimeError: If the foreign keys among ``table_names`` form a cycle.
    """
    known = set(table_names)
    dependencies: dict[str, set[str]] = {name: set() for name in table_names}
    dependents: dict[str, set[str]] = {name: set() for name in table_names}
    for child, parent in foreign_keys:
        if child == parent or child not in known or parent not in known:
            continue
        if parent not in dependencies[child]:
            dependencies[child].add(parent)
            dependents[parent].add(child)

    ready = [name for name in table_names if not dependencies[name]]
    heapq.heapify(ready)
    ordered: list[str] = []
    while ready:
        table = heapq.heappop(ready)
        ordered.append(table)
        for child in sorted(dependents[table]):
            dependencies[child].remove(table)
            if not dependencies[child]:
                heapq.heappush(ready, child)

    if len(ordered) != len(table_names):
        blocked = sorted(known.difference(ordered))
        msg = "foreign-key cycle prevents migration; blocked tables: " + ", ".join(
            blocked
        )
        raise RuntimeError(msg)
    return ordered


def _copy_data(
    target: duckdb.DuckDBPyConnection,
    vector_columns: dict[str, list[tuple[str, int]]],
    source_alias: str = "src",
    blob_columns: dict[str, list[str]] | None = None,
) -> dict[str, int]:
    """Copy every row from the attached source into the target, minus the vectors.

    Tables are copied in foreign-key dependency order so referenced rows
    exist before the rows that point at them. The vector columns are omitted
    so they default to NULL -- the old vectors belong to the old provider's
    space. BLOB embedding columns are omitted for the same reason: their
    packed bytes are the old width.

    Args:
        target: The database being built, with the source attached.
        vector_columns: The vector columns to omit, per table.
        source_alias: The name the source database is attached under.
        blob_columns: The BLOB embedding columns to omit, per table.

    Returns:
        ``{table_name: rows_copied}``.
    """
    copied: dict[str, int] = {}
    # An attached database has its own schema, and DuckDB names that
    # schema 'main' too -- so the database name is the discriminator that
    # keeps the source's tables out of the target's column list.
    table_names = [
        str(row[0])
        for row in target.execute(
            "SELECT table_name FROM duckdb_tables() "
            "WHERE database_name = current_database() "
            "AND schema_name = 'main' ORDER BY table_name"
        ).fetchall()
    ]
    foreign_keys = [
        (str(row[0]), str(row[1]))
        for row in target.execute(
            "SELECT table_name, referenced_table FROM duckdb_constraints() "
            "WHERE database_name = current_database() "
            "AND schema_name = 'main' "
            "AND constraint_type = 'FOREIGN KEY' "
            "AND referenced_table IS NOT NULL"
        ).fetchall()
    ]
    table_names = _foreign_key_table_order(table_names, foreign_keys)
    for table in table_names:
        all_columns = [
            str(row[0])
            for row in target.execute(
                "SELECT column_name FROM duckdb_columns() "
                "WHERE database_name = current_database() "
                "AND schema_name = 'main' AND table_name = ? "
                "ORDER BY column_index",
                [table],
            ).fetchall()
        ]
        omitted = {name for name, _ in vector_columns.get(table, [])}
        omitted.update((blob_columns or {}).get(table, []))
        kept = [name for name in all_columns if name not in omitted]
        if not kept:
            copied[table] = 0
            continue
        quoted_table = _quote_identifier(table)
        quoted_source = _quote_identifier(source_alias)
        quoted = ", ".join(_quote_identifier(name) for name in kept)
        # The INSERT reports how many rows it inserted, so the count
        # does not need a query of its own.
        #
        # SQL has no binding for identifiers, so the table and column
        # names have to be spelled out. They come out of the catalog and
        # are escaped by _quote_identifier; the values are parameters.
        #
        # The suppression has to sit on the line the match *starts* on --
        # semgrep attributes a trailing comment to its own line, and the
        # match starts at the ``execute(`` call, not at the argument.
        inserted = target.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
            f"INSERT INTO {quoted_table} ({quoted}) "
            f"SELECT {quoted} FROM {quoted_source}.{quoted_table}"
        ).fetchone()[0]
        copied[table] = int(inserted)
    return copied


async def _reembed(
    target_path: Path,
    tables: dict[str, list[str]],
    *,
    width: int | None = None,
) -> int:
    """Re-embed the rows of the given tables with the current provider.

    Args:
        target_path: The migrated database.
        tables: ``{table_name: [text_column, ...]}`` -- the first text
            column present in the table is used as the text to embed.
        width: The target vector width. Defaults to the canonical width.

    Returns:
        The number of rows that received an embedding.
    """
    target_width = DEFAULT_EMBEDDING_DIM if width is None else width
    from session_buddy.reflection.embeddings import generate_embedding

    conn = duckdb.connect(str(target_path))
    try:
        # The re-embed updates an HNSW-indexed table, and the extension
        # that owns the index type has to be loaded on the modifying
        # connection -- an extension binds to a database *instance*, not
        # to a file.
        conn.execute("LOAD 'vss'")
        conn.execute("SET hnsw_enable_experimental_persistence=true")
    except duckdb.Error:
        print(
            "WARNING: the vss extension is not available; the rows will be "
            "re-embedded later, from the server."
        )
    updated = 0
    try:
        for table, text_columns in tables.items():
            columns = [
                str(row[0])
                for row in conn.execute(
                    "SELECT column_name FROM duckdb_columns() "
                    "WHERE table_name = ? ORDER BY column_index",
                    [table],
                ).fetchall()
            ]
            if "embedding" not in columns:
                continue
            embedding_type = conn.execute(
                "SELECT data_type FROM duckdb_columns() "
                "WHERE database_name = current_database() "
                "AND schema_name = 'main' "
                "AND table_name = ? AND column_name = 'embedding'",
                [table],
            ).fetchone()
            is_blob = bool(embedding_type and str(embedding_type[0]).upper() == "BLOB")
            text_column = next((c for c in text_columns if c in columns), None)
            if text_column is None:
                continue
            rows = conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                f"SELECT id, {_quote_identifier(text_column)} "
                f"FROM {_quote_identifier(table)} "
                "WHERE embedding IS NULL AND "
                f"{_quote_identifier(text_column)} IS NOT NULL"
            ).fetchall()
            for row_id, text in rows:
                vector = await generate_embedding(str(text), target_width)
                if vector is None or len(vector) != target_width:
                    continue
                value = _pack_vector(vector, target_width) if is_blob else vector
                conn.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
                    f"UPDATE {_quote_identifier(table)} SET embedding = ? WHERE id = ?",
                    [value, row_id],
                )
                updated += 1
        conn.execute("CHECKPOINT")
    finally:
        conn.close()
    return updated


def _export_schema(source_file: Path, export_dir: Path) -> str:
    """Export the database and return its schema.

    Args:
        source_file: The database to export.
        export_dir: Where to write the export.

    Returns:
        The exported schema.
    """
    source = duckdb.connect(str(source_file))
    try:
        source.execute("LOAD 'vss'")
        source.execute("SET hnsw_enable_experimental_persistence=true")
        export_dir.mkdir(parents=True, exist_ok=True)
        # DuckDB exposes no parameter binding for EXPORT DATABASE -- the
        # statement is a parser error with a placeholder -- so the path
        # has to be spelled out. It is escaped as a string literal (a
        # single quote is escaped by doubling it), and the path comes
        # from tempfile.mkdtemp(), never from user input.
        #
        # The suppression has to sit on the line the match *starts* on --
        # semgrep attributes a trailing comment to its own line, and the
        # match starts at the ``execute(`` call, not at the argument.
        source.execute(  # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.lang.security.audit.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query
            f"EXPORT DATABASE {_quote_literal(str(export_dir))} (FORMAT PARQUET)"
        )
        return (export_dir / "schema.sql").read_text(encoding="utf-8")
    finally:
        # The file has to be closed before it can be attached to another
        # connection: DuckDB refuses to attach a file it already has a
        # handle on.
        source.close()


def _rebuild_database(
    source_file: Path,
    new_file: Path,
    export_dir: Path,
    vector_columns: dict[str, list[tuple[str, int]]],
    old_width: int,
    new_width: int,
    *,
    blob_columns: dict[str, list[str]] | None = None,
) -> dict[str, int]:
    """Rebuild the database at the new width.

    The tables are created first and the indexes afterwards, so the data
    load happens on unindexed tables. That is deliberate: rebuilding an
    HNSW index over rows that came from a WAL replay is the operation
    that poisons the instance (see ``session_buddy/memory/duckdb_open.py``).

    Args:
        source_file: The database to read from.
        new_file: The database to write.
        export_dir: Where to write the export.
        vector_columns: The vector columns, per table.
        old_width: The width being replaced.
        new_width: The width to write.
        blob_columns: The BLOB embedding columns to reset, per table.

    Returns:
        ``{table_name: rows_copied}``.
    """
    rewritten = _rewrite_width(
        _export_schema(source_file, export_dir), old_width, new_width
    )
    target = duckdb.connect(str(new_file))
    try:
        target.execute("LOAD 'vss'")
        target.execute("SET hnsw_enable_experimental_persistence=true")
        table_ddl, index_ddl = _partition_statements(target, rewritten)
        for statement in table_ddl:
            target.execute(statement)
        print(f"Created {len(table_ddl)} tables.")

        target.execute("ATTACH ? AS src (READ_ONLY)", [str(source_file)])
        try:
            copied = _copy_data(target, vector_columns, blob_columns=blob_columns)
        finally:
            target.execute("DETACH src")
        print(f"Copied {sum(copied.values())} rows.")

        for statement in index_ddl:
            target.execute(statement)
        print(f"Created {len(index_ddl)} indexes.")

        target.execute("CHECKPOINT")
        return copied
    finally:
        target.close()


def _verify_migration(
    new_file: Path, copied: dict[str, int], new_width: int
) -> int | None:
    """Check the rebuilt database before it is put in place.

    Args:
        new_file: The rebuilt database.
        copied: The row counts that were copied.
        new_width: The width every vector column must have.

    Returns:
        The number of indexes, or ``None`` when the verification failed.
    """
    verifier = duckdb.connect(str(new_file), read_only=True)
    try:
        verifier.execute("LOAD 'vss'")
        after = _vector_columns(verifier)
        bad = [
            (table, name, width)
            for table, cols in after.items()
            for name, width in cols
            if width != new_width
        ]
        if bad:
            print(f"ERROR: verification failed -- wrong widths: {bad}")
            return None
        blob_columns = _duckdb_blob_columns(verifier)
        if blob_columns:
            blob_lengths = _duckdb_blob_lengths(verifier, blob_columns)
            bad_blobs = [
                (table, column, length)
                for (table, column), entries in blob_lengths.items()
                for length, _ in entries
                if length != new_width * 4
            ]
            if bad_blobs:
                print(f"ERROR: verification failed -- wrong BLOB lengths: {bad_blobs}")
                return None
        for table, count in copied.items():
            # query_table() takes the table name as a parameter, so the
            # name never has to be interpolated into the statement.
            actual = verifier.execute(
                "SELECT count(*) FROM query_table(?)", [table]
            ).fetchone()[0]
            if int(actual) != count:
                print(
                    f"ERROR: verification failed -- {table} has {actual} rows, "
                    f"expected {count}"
                )
                return None
        return int(
            verifier.execute("SELECT count(*) FROM duckdb_indexes()").fetchone()[0]
        )
    finally:
        verifier.close()


def _remove_duckdb_sidecars(db_path: Path) -> None:
    """Remove stale WAL/tmp sidecars before replacing a DuckDB file."""
    for suffix in (".wal", ".tmp"):
        sidecar = Path(f"{db_path}{suffix}")
        try:
            if sidecar.is_dir():
                shutil.rmtree(sidecar)
            elif sidecar.exists():
                sidecar.unlink()
        except OSError as exc:
            print(f"WARNING: could not remove stale sidecar {sidecar}: {exc}")


def _migrate_duckdb_database(
    db_path: Path,
    new_width: int,
    *,
    out_path: Path | None,
    vector_columns: dict[str, list[tuple[str, int]]],
    blob_columns: dict[str, list[str]],
    old_width: int,
    reembed: bool,
    replace: bool,
) -> int:
    """Rebuild the DuckDB database at the new width and put it in place.

    Args:
        db_path: The DuckDB database being migrated.
        new_width: The target vector width.
        out_path: Where to write the rebuilt database.
        vector_columns: The FLOAT[N] columns, per table.
        blob_columns: The BLOB embedding columns, per table.
        old_width: The width being replaced.
        reembed: Whether to re-embed the rows after the rebuild.
        replace: Whether to replace the input file with the rebuild.

    Returns:
        A process exit code.
    """
    work = Path(tempfile.mkdtemp(prefix="sb-embed-migrate-"))
    source_file = work / "source.duckdb"
    new_file = work / "migrated.duckdb"
    export_dir = work / "export"

    # Work from a copy so the live file is never the thing being read
    # while the new one is written.
    shutil.copy2(db_path, source_file)
    wal = Path(f"{db_path}.wal")
    if wal.exists():
        shutil.copy2(wal, Path(f"{source_file}.wal"))

    copied = _rebuild_database(
        source_file,
        new_file,
        export_dir,
        vector_columns,
        old_width,
        new_width,
        blob_columns=blob_columns,
    )

    # Verify before the swap: the row counts, widths and BLOB lengths must match.
    index_count = _verify_migration(new_file, copied, new_width)
    if index_count is None:
        return 1
    print(f"Verified: {sum(copied.values())} rows, {index_count} indexes.")

    backup = db_path.with_suffix(db_path.suffix + ".pre-migration.bak")
    if out_path is not None:
        destination = out_path
    elif replace:
        destination = db_path
    else:
        destination = db_path.with_suffix(
            db_path.suffix + f".migrated-{new_width}.duckdb"
        )
    if replace:
        shutil.copy2(db_path, backup)
        if wal.exists():
            shutil.copy2(wal, Path(f"{backup}.wal"))
        print(f"Backed up the original to {backup}")
        if destination == db_path:
            _remove_duckdb_sidecars(db_path)
        new_file.replace(destination)
        if destination == db_path:
            print(f"Migrated {db_path} to FLOAT[{new_width}].")
        else:
            print(f"Migrated copy written to {destination}.")
    else:
        shutil.copy2(new_file, destination)
        print(f"Migrated copy written to {destination}.")
        print(
            "The original was not modified. Re-run with --replace to put it in place."
        )

    # The re-embed runs on the file that was just put in place, so a
    # failure here cannot cost the migration itself.
    if reembed:
        print("Re-embedding rows with the current provider...")
        updated = asyncio.run(
            _reembed(
                destination,
                {
                    "reflections_v2": ["content"],
                    "conversations_v2": ["content"],
                    "skill_invocation": ["user_query"],
                },
                width=new_width,
            )
        )
        print(f"Re-embedded {updated} rows.")

    print(f"Working files left in {work} for inspection.")
    return 0


def _open_duckdb_state(
    db_path: Path,
) -> (
    tuple[
        dict[str, list[tuple[str, int]]],
        dict[str, list[str]],
        dict[tuple[str, str], list[tuple[int, int]]],
    ]
    | None
):
    """Open DuckDB and return its vector columns, BLOB columns and blob lengths.

    Args:
        db_path: The DuckDB database to inspect.

    Returns:
        ``(vector_columns, blob_columns, blob_lengths)``, or ``None`` when
        the database cannot be opened.
    """
    try:
        conn = duckdb.connect(str(db_path))
    except (duckdb.Error, OSError) as exc:
        print(f"ERROR: could not open {db_path}: {exc}")
        print("DuckDB is single-writer -- stop the session-buddy server first.")
        return None
    try:
        conn.execute("LOAD 'vss'")
        conn.execute("SET hnsw_enable_experimental_persistence=true")
        vector_columns = _vector_columns(conn)
        blob_columns = _duckdb_blob_columns(conn)
        blob_lengths = _duckdb_blob_lengths(conn, blob_columns) if blob_columns else {}
    finally:
        conn.close()
    return vector_columns, blob_columns, blob_lengths


def _skills_blob_state(
    skills_db: Path | None,
    expected_bytes: int,
    reembed: bool,
) -> tuple[
    dict[str, list[str]],
    dict[tuple[str, str], list[tuple[int, int]]],
    bool,
]:
    """Inspect the optional SQLite skills store's BLOB embeddings.

    Args:
        skills_db: The optional SQLite skills database.
        expected_bytes: The required packed byte length.
        reembed: Whether ``--re-embed`` will backfill NULL rows.

    Returns:
        ``(columns, lengths, has_work)``.
    """
    if skills_db is None:
        return {}, {}, False
    columns, lengths, null_count = _inspect_sqlite_blobs(skills_db, reembed=reembed)
    stale = _stale_blob_counts(columns, lengths, expected_bytes)
    return columns, lengths, any(stale.values()) or null_count > 0


def _non_null_duckdb_centroid_columns(
    blob_columns: dict[str, list[str]],
    blob_lengths: dict[tuple[str, str], list[tuple[int, int]]],
) -> list[str]:
    """Return DuckDB ``centroid_embedding`` BLOB columns holding values."""
    return [
        f"{table}.{column}"
        for table, columns in blob_columns.items()
        for column in columns
        if column == "centroid_embedding" and blob_lengths.get((table, column))
    ]


def _print_nothing_to_migrate(
    widths: set[int],
    blob_columns: dict[str, list[str]],
    new_width: int,
    expected_bytes: int,
    skills_db: Path | None,
    skills_blob_columns: dict[str, list[str]],
) -> None:
    """Print why a run has nothing to migrate."""
    if widths or blob_columns:
        print(f"Already at width {new_width}; nothing to migrate.")
    else:
        print(
            "No fixed-size ARRAY columns or BLOB embedding columns found; "
            "nothing to migrate."
        )
    if skills_db is not None and skills_blob_columns:
        print(
            f"BLOB embeddings in {skills_db} are already at width "
            f"{new_width} ({expected_bytes} bytes); nothing to migrate."
        )


def _print_migration_plan(
    db_path: Path,
    skills_db: Path | None,
    new_width: int,
    old_width: int,
    vector_columns: dict[str, list[tuple[str, int]]],
    blob_columns: dict[str, list[str]],
    blob_lengths: dict[tuple[str, str], list[tuple[int, int]]],
    duckdb_work: bool,
    skills_blob_columns: dict[str, list[str]],
    skills_blob_lengths: dict[tuple[str, str], list[tuple[int, int]]],
    has_skills_blobs: bool,
    reembed: bool,
) -> None:
    """Print the planned DuckDB and SQLite BLOB migrations."""
    if duckdb_work:
        print(f"Database : {db_path}")
        print(f"Width    : {old_width} -> {new_width}")
        print("Columns  :")
        for table, cols in sorted(vector_columns.items()):
            for name, width in cols:
                print(f"  {table}.{name}: FLOAT[{width}] -> FLOAT[{new_width}]")
        if blob_columns:
            _print_blob_report(
                "DuckDB BLOB embeddings",
                blob_columns,
                blob_lengths,
                new_width,
                reembed,
            )
    if has_skills_blobs:
        print(f"BLOB database : {skills_db}")
        _print_blob_report(
            "BLOB columns",
            skills_blob_columns,
            skills_blob_lengths,
            new_width,
            reembed,
        )


def migrate(
    db_path: Path,
    new_width: int,
    *,
    out_path: Path | None = None,
    reembed: bool = False,
    replace: bool = False,
    dry_run: bool = False,
    skills_db: Path | None = None,
) -> int:
    """Migrate ``db_path`` to ``new_width``.

    The migration is **non-destructive by default**: the rebuilt database
    is written to ``out_path`` and the input is never modified. Passing
    ``replace`` additionally copies the original to a ``.bak`` and puts
    the rebuilt file in its place.

    When ``skills_db`` is given, the SQLite skills store's packed BLOB
    embeddings (``skill_invocation.embedding`` and
    ``skill_clusters.centroid_embedding``) are migrated in the same run.
    Stale-width blobs are cleared to NULL and, with ``reembed``,
    re-embedded/re-packed at ``new_width``. If ``reembed`` is requested and
    no provider returns a vector of ``new_width``, the script stops before
    changing either database.

    Args:
        db_path: The DuckDB file to migrate.
        new_width: The target vector width.
        out_path: Where to write the rebuilt database. Defaults to
            ``<db_path>.migrated-<width>.duckdb``.
        reembed: Whether to re-embed the rows after the migration.
        replace: Whether to replace the input file with the rebuild.
        dry_run: Report what would happen without changing anything.
        skills_db: Optional SQLite skills database whose BLOB embeddings
            are migrated too.

    Returns:
        A process exit code.
    """
    if not db_path.exists():
        print(f"ERROR: {db_path} does not exist")
        return 1
    if skills_db is not None and not skills_db.exists():
        print(f"ERROR: {skills_db} does not exist")
        return 1

    state = _open_duckdb_state(db_path)
    if state is None:
        return 1
    vector_columns, blob_columns, blob_lengths = state

    widths = {w for cols in vector_columns.values() for _, w in cols}
    if len(widths) > 1:
        print(f"ERROR: the database has mixed vector widths {sorted(widths)}")
        return 1

    expected_bytes = new_width * 4
    unsupported_centroids = _non_null_duckdb_centroid_columns(
        blob_columns, blob_lengths
    )
    if unsupported_centroids:
        print(
            "ERROR: DuckDB centroid_embedding BLOB columns cannot be safely "
            f"re-packed: {', '.join(unsupported_centroids)}. Migrate centroid "
            "embeddings in the SQLite skills store with --skills-db instead; "
            "nothing was changed."
        )
        return 1
    duckdb_stale = _stale_blob_counts(blob_columns, blob_lengths, expected_bytes)
    vector_needs_work = bool(widths) and widths != {new_width}
    duckdb_work = vector_needs_work or any(duckdb_stale.values())
    old_width = min(widths) if widths else new_width

    skills_blob_columns, skills_blob_lengths, has_skills_blobs = _skills_blob_state(
        skills_db, expected_bytes, reembed
    )

    if not duckdb_work and not has_skills_blobs:
        _print_nothing_to_migrate(
            widths,
            blob_columns,
            new_width,
            expected_bytes,
            skills_db,
            skills_blob_columns,
        )
        return 0

    _print_migration_plan(
        db_path,
        skills_db,
        new_width,
        old_width,
        vector_columns,
        blob_columns,
        blob_lengths,
        duckdb_work,
        skills_blob_columns,
        skills_blob_lengths,
        has_skills_blobs,
        reembed,
    )

    if dry_run:
        print("\nDry run -- nothing changed.")
        return 0

    if reembed and not _require_provider(new_width):
        return 1

    if duckdb_work:
        code = _migrate_duckdb_database(
            db_path,
            new_width,
            out_path=out_path,
            vector_columns=vector_columns,
            blob_columns=blob_columns,
            old_width=old_width,
            reembed=reembed,
            replace=replace,
        )
        if code != 0:
            return code

    if skills_db is not None and has_skills_blobs:
        return _migrate_blob_database(
            skills_db,
            new_width,
            reembed=reembed,
            replace=replace,
            dry_run=False,
            check_provider=False,
        )
    return 0


def main() -> int:
    """Parse the arguments and run the migration."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        type=Path,
        default=data_dir() / "reflection.duckdb",
        help="The DuckDB file to migrate.",
    )
    parser.add_argument(
        "--to-dim",
        type=int,
        default=DEFAULT_EMBEDDING_DIM,
        help="The target vector width.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Where to write the rebuilt database. Defaults to "
        "<db>.migrated-<width>.duckdb. The input is never modified.",
    )
    parser.add_argument(
        "--re-embed",
        action="store_true",
        help="Re-embed the rows with the current provider after migrating.",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Replace the input file with the rebuild (backs it up first).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would change without changing anything.",
    )
    parser.add_argument(
        "--skills-db",
        type=Path,
        default=None,
        help="Also migrate the SQLite skills store's BLOB embeddings "
        "(skill_invocation.embedding, skill_clusters.centroid_embedding).",
    )
    args = parser.parse_args()
    return migrate(
        args.db,
        args.to_dim,
        out_path=args.out,
        reembed=args.re_embed,
        replace=args.replace,
        dry_run=args.dry_run,
        skills_db=args.skills_db,
    )


if __name__ == "__main__":
    raise SystemExit(main())
