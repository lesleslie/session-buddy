---
status: active
role: implementation
date: 2026-11-30
last_reviewed: 2026-11-30
superseded_by:
blocks_on: []
topic: code-analysis
---

# Content-Keyed Parse Cache for the Code Knowledge Graph

**Goal:** Re-indexing a code tree parses only the files that actually
changed, instead of re-parsing every file in it.

**Success signal:** extracting the same unchanged file twice performs one
tree-sitter parse and two graph writes; the parse count is asserted, not
inferred.

## 1. Outcome

`KGExtractor.extract_and_store` consults a process-local cache of
tree-sitter parse results before parsing. The cache key is derived from
the file's *contents*, so an edited file can never hit a stale entry.
The knowledge-graph write is unaffected: entities are stored on every
call, hit or miss.

## 2. Goals

1. A file whose bytes have not changed is not re-parsed.
2. A file whose bytes have changed is re-parsed, always.
3. The graph is written on every extraction, so a cache hit can never
   leave the graph missing an entity.
4. The cache is bounded in memory and local to the process.

## 3. Non-Goals

- **Skipping the graph write on a cache hit.** The write is the
  side-effecting half; skipping it would leave the graph empty after a
  clear-and-rebuild cycle while the cache still said "unchanged".
- Cross-process or on-disk persistence. The cache is a parse cache, not
  a store.
- Caching the `ast` fallback path. It exists for environments without
  a tree-sitter grammar, where parsing is already cheap.
- Changing the `extract_and_store` signature or its result shape.

## 4. Current Findings

`session_buddy/code_analysis/kg_extractor.py:109` calls
`parser.parse_file(file_path, language=lang)` on every call, with no
change detection of any kind. `extract_directory`
(`kg_extractor.py:263`) loops up to `max_files` files and calls
`extract_and_store` for each, so re-indexing a tree of 100 files pays
100 parses even when one file changed.

There is no content hash anywhere in the module: the only `hashlib` use
in `session_buddy/` is for identifier derivation
(`multi_project_coordinator.py`, `advanced_search.py`,
`team_knowledge.py`), never for change detection.

`cachetools` is already a declared dependency of this repo, so a bounded
LRU needs no new dependency.

## 5. Design

A new module `session_buddy/code_analysis/parse_cache.py` owns a
process-local `cachetools.LRUCache` mapping a cache key to a tree-sitter
`ParseResult`.

**Key:** `(resolved_path, content_sha256, language_value)`.

- `content_sha256` is the SHA-256 of the file's bytes. The tree-sitter
  parse is a pure function of the file's bytes and the language, so a
  content-derived key makes a stale entry impossible.
- `resolved_path` is in the key because a parse result carries the path
  it was produced from.
- `language_value` is in the key because an explicit language override
  and auto-detection can disagree for the same bytes.

**Flow in `extract_and_store`:** detect language, hash the bytes, look
up. On a hit, reuse the cached `ParseResult` and skip the parse. On a
miss, parse and store the result. Either way, the graph write runs.

**Bound:** the LRU is sized to a few hundred entries. A parse result
holds the symbols of one file; a few hundred of them is a few megabytes.

**Why process-local:** a tree-sitter grammar can be upgraded within a
process's lifetime only by a restart, so a process-local cache cannot
outlive the grammar it was produced with.

## 6. Integration Contract

| | |
|---|---|
| **Triggered from** | `session_buddy__code_ingest_file_impl` and `session_buddy__code_ingest_directory_impl` (`session_buddy/mcp/tools/code_analysis/tools.py`), which construct a fresh `KGExtractor` per call. The cache is therefore module-level, not instance-level — an instance-level cache would never survive to a second call. |
| **Returns to / updates** | Unchanged. `extract_and_store` returns the same result dict as before, with the same keys. `extract_directory` aggregates unchanged. No caller needs updating. |
| **Demonstrable by** | `tests/unit/test_kg_parse_cache.py` — the parse count is asserted directly: two extractions of an unchanged file call `parse_file` once; an edited file calls it twice; a cache hit still calls `create_entity` for every symbol. |
| **Rollback signal** | The cache module is additive and self-contained. Rollback is deleting `parse_cache.py` and the lookup block in `kg_extractor.py`; behaviour returns to parsing every file, exactly as today. No data migration, no stored state. |
| **Observability added** | The extraction result dict gains a `cached_parse` boolean, so a caller can see whether the parse was reused. The graph write count is unchanged, so a cache hit is visible as "same entities, fewer parses". |

## 7. Verification

- New tests fail before the implementation and pass after.
- The full `tests/unit/test_kg_extractor.py` and the new cache test file
  pass together.
- `crackerjack run -v -f` passes.
- `ty` reports no diagnostics on the changed modules.

## 8. Risks

- **Memory.** A parse result per file. Bounded by the LRU size.
- **Staleness across a grammar upgrade.** Mitigated by the cache being
  process-local: an upgrade means a new process.
- **A caller wanting a guaranteed-fresh parse.** Not possible to want
  one — the key is the content, so a "fresh" parse of unchanged bytes
  would produce the same result.
