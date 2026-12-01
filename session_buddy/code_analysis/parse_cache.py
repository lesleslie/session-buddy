"""Content-keyed cache of tree-sitter parse results.

The tree-sitter parse of a source file is a pure function of the file's
bytes and the language it is parsed as. Caching it under a
content-derived key therefore cannot serve a stale entry: edit the
file and the key changes, so the next parse is a miss.

This module holds *parses* only. The knowledge-graph write that follows
a parse is a side effect and always runs, so a cache hit can never
leave the graph missing an entity. That separation is deliberate: the
safe half of the work is cached, the effectful half is not.

The cache is process-local on purpose. A tree-sitter grammar is
upgraded by upgrading the environment, which means a new process, so a
process-local cache cannot outlive the grammar that produced its
entries.

The cache is stdlib-only on purpose too. ``cachetools`` is present in
this environment but only as a transitive dependency, and a bounded LRU
is a few lines of ``OrderedDict`` — not worth a declared dependency.
"""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp_common.parsing.tree_sitter import ParseResult

#: How many parse results to keep. A result holds one file's symbols;
#: a few hundred of them is a few megabytes.
MAX_ENTRIES = 256

#: Cache key: resolved path, content digest, language value.
CacheKey = tuple[str, str, str]

_PARSE_CACHE: OrderedDict[CacheKey, ParseResult] = OrderedDict()


def content_digest(file_path: Path) -> str:
    """SHA-256 of the file's bytes.

    Args:
        file_path: Path to the source file.

    Returns:
        The hex digest, or an empty string when the file cannot be read.
        An empty digest is never cached, so an unreadable file is
        re-read on every attempt rather than pinning a bad entry.
    """
    try:
        return hashlib.sha256(file_path.read_bytes()).hexdigest()
    except OSError:
        return ""


def cache_key(file_path: Path, digest: str, language: str) -> CacheKey:
    """Build the cache key for a parse.

    Args:
        file_path: Path to the source file.
        digest: Content digest from :func:`content_digest`.
        language: The language value the file is parsed as.

    Returns:
        A ``(resolved path, digest, language)`` key.
    """
    return (str(file_path.resolve()), digest, language)


def get(key: CacheKey) -> ParseResult | None:
    """Return the cached parse for ``key``, or None.

    A hit marks the entry as most recently used.
    """
    try:
        result = _PARSE_CACHE.pop(key)
    except KeyError:
        return None
    _PARSE_CACHE[key] = result
    return result


def put(key: CacheKey, result: ParseResult) -> None:
    """Store a successful parse under ``key``, evicting the oldest if full."""
    _PARSE_CACHE[key] = result
    _PARSE_CACHE.move_to_end(key)
    while len(_PARSE_CACHE) > MAX_ENTRIES:
        _PARSE_CACHE.popitem(last=False)


def clear() -> None:
    """Empty the cache. Used by tests and by an explicit operator reset."""
    _PARSE_CACHE.clear()
