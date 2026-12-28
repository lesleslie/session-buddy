---
title: Session-Buddy Topic Vocabulary
status: active
role: canonical
topic: lifecycle
last_reviewed: 2026-12-27
---

# Topic Vocabulary v1

**Date:** 2026-12-27
**Status:** accepted <!-- legacy status — see YAML frontmatter -->

## Goal

Repo-local topic-vocabulary supplement for Session-Buddy. The frontmatter
validator unions this `## Seed List` table with the packaged
`oneiric.schemas/topic-vocabulary-v1.md` seed list, so this file adds only the
topics Session-Buddy documents that are not yet in the canonical list.

## Seed List

| Slug | Definition |
|------|------------|
| `code-analysis` | Code parsing, symbol extraction, and knowledge-graph indexing. |
| `tooling` | Developer tooling, release audits, and repository automation. |

## Contribution Workflow

Add a topic by editing this file's seed list table in a PR that names the slug,
a one-line definition, and the Session-Buddy area it covers. Slugs are kebab-case
matching `^[a-z][a-z0-9-]{2,40}$`, unique, and not reserved words.

## Cross-Reference

See `oneiric.schemas/topic-vocabulary-v1.md` for the canonical vocabulary and
`document-frontmatter-v1.md` for the frontmatter contract that consumes it.
