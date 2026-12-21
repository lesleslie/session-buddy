"""Canonical embedding dimension for the memory subsystem.

Single source of truth for the DuckDB fixed-size ARRAY width shared by the
``embedding`` columns and the ``array_cosine_similarity`` casts.

The dimension MUST match the vector length returned by the configured
embedding provider. A mismatch is a loud failure rather than a silent
one: binding a wrong-length vector into a fixed-size ARRAY raises a
clean ``ConversionException`` ("Cannot cast list with length 1536 to
array with length 4096") and leaves the instance healthy -- the next
``CHECKPOINT`` still succeeds.

That correction matters, because the failure was previously attributed
to the wrong cause. The fatal ``"Operation requires a flat or constant
vector but a non-flat/non-constant vector was encountered"`` comes from
the HNSW index rebuild over rows replayed from a WAL sidecar -- a
DuckDB 2.0.0 regression in the ``vss`` extension, not from the width
mismatch. See ``session_buddy/memory/duckdb_open.py`` for that recovery.
The width still has to match, but because the column is a fixed-size
ARRAY, not because a mismatch corrupts the instance.

Historically this was 384 (all-MiniLM-L6-v2), then 768 (``text-embedding-3-small``
shortened via ``dimensions``), then 4096 (the llama-server's Qwen3-8B). It is
now **1024**, the fleet-standard width, served by OpenAI's
``text-embedding-3-large`` (natively 3072, shortened via its ``dimensions``
parameter). This constant is the single source of truth: every provider leg
and the reflection embedding module derive their width from it rather than
writing the literal again.
"""

from __future__ import annotations

import logging
import re
from typing import Any

# Width of the DuckDB ``FLOAT[N]`` embedding columns. Match this to the
# embedding provider's output width. The provider chain in
# ``session_buddy/reflection/embeddings.py`` only admits a leg whose width
# matches this, so changing the constant switches providers as well as
# schema -- see ``docs/plans/2026-11-19-fleet-standardisation.md``.
DEFAULT_EMBEDDING_DIM = 1024

logger = logging.getLogger(__name__)


def coerce_embedding(
    embedding: list[float] | None,
    embedding_dim: int = DEFAULT_EMBEDDING_DIM,
) -> list[float]:
    """Return ``embedding`` when its width matches ``embedding_dim``, else raise.

    This is the authoritative width gate at the write boundary: a missing
    vector or a wrong-width vector cannot be bound into a ``FLOAT[N]``
    column, and storing the row without a vector would silently create an
    embedding-less row. Both conditions raise ``ValueError`` so no degraded
    row is stored.

    Args:
        embedding: Candidate vector, or ``None`` when generation failed.
        embedding_dim: Expected width.

    Returns:
        The vector unchanged when it matches.

    Raises:
        ValueError: The embedding is missing or its length differs from
            ``embedding_dim``.
    """
    if embedding is None:
        msg = (
            "Refusing to store an embedding-less row: embedding is missing "
            f"(required width {embedding_dim})"
        )
        raise ValueError(msg)
    if len(embedding) != embedding_dim:
        msg = (
            f"Embedding width mismatch: got {len(embedding)} dims, "
            f"expected {embedding_dim}"
        )
        raise ValueError(msg)
    return embedding


def read_live_embedding_width(
    conn: Any,
    table_name: str,
    column_name: str = "embedding",
) -> int | None:
    """Return the ``FLOAT[N]`` width of a live embedding column, or ``None``.

    A DuckDB embedding column is a fixed-size ARRAY, and DuckDB cannot
    widen one in place. A database created while the canonical width was
    some other value therefore keeps that width forever, and binding a
    canonical-width vector into it raises a ``ConversionException``.

    The live schema is the authority on what fits, so a caller that writes
    vectors reads the width from the column it is about to write to.

    Args:
        conn: An open DuckDB connection.
        table_name: The table holding the embedding column.
        column_name: The embedding column's name.

    Returns:
        The width, or ``None`` when the column does not exist, its type is
        not a fixed-size ``FLOAT[N]``, or the catalog cannot be read.
    """
    try:
        row = conn.execute(
            "SELECT data_type FROM duckdb_columns() "
            "WHERE database_name = current_database() "
            "AND table_name = ? "
            "AND column_name = ?",
            [table_name, column_name],
        ).fetchone()
    except Exception:
        logger.debug("Could not read the live embedding width", exc_info=True)
        return None
    if not row:
        return None
    match = re.fullmatch(r"FLOAT\[(\d+)\]", str(row[0]))
    if match is None:
        return None
    return int(match.group(1))


__all__ = [
    "DEFAULT_EMBEDDING_DIM",
    "coerce_embedding",
    "read_live_embedding_width",
]
