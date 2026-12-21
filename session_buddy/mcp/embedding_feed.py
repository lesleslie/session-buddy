"""Lifespan-owned embedding feed state for Session-Buddy's ``/health`` aggregator.

The :class:`EmbeddingFeedState` is the lifespan's single source of truth
for what the ``embedding`` feed reports to ``/health``. It bundles:

- the embedding system info from :func:`get_embedding_system_info` (the
  frozen index space plus the separately configurable ranker, per fleet
  standard §1.2)
- the startup-gate outcome (``reachable``, serving ``provider`` and
  ``width``)
- the four mandatory feed signals required by
  ``mcp-backend-wiring-discipline.md`` (``entities_count``,
  ``last_updated_timestamp``, ``cycles_total``, ``errors_total``)
- a ``generation`` token so re-init invalidates old references

Mirrors :mod:`session_buddy.mcp.signer_feed`: the state is constructed
inside ``session_lifecycle``'s pre-yield section so ``/health`` always
sees either a fully-initialized state or no state at all, never a
half-built object. The module-level singleton is read by
``server_optimized.py``'s ``/health`` closure, which is registered before
the lifespan runs and cannot close over the state directly.

A missing provider or failed startup gate must surface as a failed feed,
never as a green empty feed: ``init_embedding_feed_state`` only marks the
state reachable when the gate returned a serving provider at the
canonical width, and :func:`record_embedding_gate_failure` records the
failure so the health rollup reports it.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from session_buddy.reflection.embeddings import (
    EMBEDDING_DIM,
    get_embedding_system_info,
)

logger = logging.getLogger(__name__)

# Module-level singleton for the EmbeddingFeedState. Initialized inside
# the lifespan's pre-yield section. ``/health`` reads it via
# ``get_embedding_feed_state()``. Before init (or after a gate failure),
# ``/health`` surfaces the embedding feed as failed rather than green.
_embedding_feed_state: EmbeddingFeedState | None = None


def get_embedding_feed_state() -> EmbeddingFeedState | None:
    """Return the current :class:`EmbeddingFeedState` or ``None`` if not
    yet initialized.
    """
    return _embedding_feed_state


def init_embedding_feed_state(
    *,
    provider: str | None = None,
    width: int | None = None,
) -> EmbeddingFeedState:
    """Install a fresh :class:`EmbeddingFeedState` after the startup gate.

    Called by ``session_lifecycle`` immediately after
    :func:`verify_provider_reachable` succeeds. The system info is read
    from :func:`get_embedding_system_info` so the feed reports the index
    space and ranker separately.

    Args:
        provider: The serving leg returned by the startup gate.
        width: The width of the vector returned by the startup gate.

    Returns:
        The newly installed state.
    """
    global _embedding_feed_state

    info = get_embedding_system_info()
    active_provider = provider or info.get("active_provider")
    active_width = width if width is not None else info.get("active_dimension")
    reachable = bool(active_provider) and active_width == EMBEDDING_DIM

    generation = (
        _embedding_feed_state.generation + 1 if _embedding_feed_state is not None else 0
    )
    new_state = EmbeddingFeedState(
        info=info,
        reachable=reachable,
        provider=active_provider,
        width=active_width,
        generation=generation,
    )
    _embedding_feed_state = new_state

    if reachable:
        new_state.record_cycle()
        logger.info(
            "embedding feed state initialized provider=%s width=%s index_space=%s ranker=%s",
            active_provider,
            active_width,
            (info.get("index_space") or {}).get("space_id"),
            (info.get("ranker") or {}).get("space_id"),
        )
    else:
        new_state.record_error(
            f"no real embedding provider reachable; required width {EMBEDDING_DIM}"
        )
        logger.error(
            "embedding feed state initialized unreachable provider=%s width=%s",
            active_provider,
            active_width,
        )
    return new_state


def record_embedding_gate_failure(message: str) -> EmbeddingFeedState:
    """Install an unreachable state after the startup gate fails.

    The lifespan aborts before yielding when the gate fails, so this state
    is mostly a truthful record for tests and for any surface that reads
    the snapshot after catching the startup error. It is never reported as
    a healthy empty feed.

    Args:
        message: The failure message from the startup gate.

    Returns:
        The newly installed state.
    """
    global _embedding_feed_state

    info = get_embedding_system_info()
    generation = (
        _embedding_feed_state.generation + 1 if _embedding_feed_state is not None else 0
    )
    new_state = EmbeddingFeedState(
        info=info,
        reachable=False,
        provider=None,
        width=None,
        generation=generation,
    )
    _embedding_feed_state = new_state
    new_state.record_error(message)
    logger.error("embedding gate failed: %s", message)
    return new_state


def reset_embedding_feed_state() -> None:
    """Clear the module singleton (test helper)."""
    global _embedding_feed_state
    _embedding_feed_state = None


@dataclass
class EmbeddingFeedState:
    """Lifespan-owned state for the embedding ``/health`` feed.

    Attributes:
        info: Snapshot from :func:`get_embedding_system_info` carrying
            ``index_space``, ``ranker``, ``active_provider``,
            ``active_dimension``, ``eligible_providers`` and
            ``skipped_providers``.
        reachable: True when the startup gate found a serving provider at
            the canonical width.
        provider: The serving leg returned by the startup gate.
        width: The width returned by the startup gate.
        last_updated_timestamp: unix timestamp of the most recent update.
        cycles_total: count of successful feed update cycles since startup.
        errors_total: count of failed feed update cycles since startup.
        last_error_at: unix timestamp of the most recent
            :meth:`record_error` call, or ``None`` if no error has been
            recorded.
        last_error: human-readable message for the most recent error.
        generation: monotonic token so teardown can detect cross-app state
            contamination.
    """

    info: dict[str, Any] = field(default_factory=dict)
    reachable: bool = False
    provider: str | None = None
    width: int | None = None
    last_updated_timestamp: float = field(default_factory=time.time)
    cycles_total: int = 0
    errors_total: int = 0
    last_error_at: float | None = None
    last_error: str | None = None
    generation: int = 0

    def record_cycle(self) -> None:
        """Mark a successful feed update. Bumps ``cycles_total`` and
        ``last_updated_timestamp``.
        """
        self.cycles_total += 1
        self.last_updated_timestamp = time.time()

    def record_error(self, message: str | None = None) -> None:
        """Mark a failed feed update. Bumps ``errors_total``,
        ``last_error_at``, and ``last_updated_timestamp``.
        """
        self.errors_total += 1
        self.last_error_at = time.time()
        self.last_updated_timestamp = time.time()
        if message is not None:
            self.last_error = message

    def is_ok(self) -> bool:
        """True when the gate found a provider and the system info is valid.

        A missing provider, a wrong-width serving vector, or an invalid
        index space/ranker reports False so ``/health`` cannot show a green
        empty feed.
        """
        index_space = self.info.get("index_space") or {}
        ranker = self.info.get("ranker") or {}
        return (
            self.reachable
            and bool(self.provider)
            and self.width == EMBEDDING_DIM
            and index_space.get("dimensions") == EMBEDDING_DIM
            and bool(ranker.get("space_id"))
        )

    def active_provider(self) -> str | None:
        """The serving provider, preferring the gate's result."""
        return self.provider or self.info.get("active_provider")

    def active_dimension(self) -> int | None:
        """The serving width, preferring the gate's result."""
        if self.width is not None:
            return self.width
        return self.info.get("active_dimension")

    def as_dict(self) -> dict[str, Any]:
        """Serialize the embedding feed for the ``/health`` payload."""
        return {
            "ok": self.is_ok(),
            "feed": "embedding",
            "reachable": self.reachable,
            "provider": self.active_provider(),
            "width": self.active_dimension(),
            "model_dim": self.info.get("model_dim", EMBEDDING_DIM),
            "index_space": self.info.get("index_space"),
            "ranker": self.info.get("ranker"),
            "active_provider": self.active_provider(),
            "active_dimension": self.active_dimension(),
            "eligible_providers": self.info.get("eligible_providers", []),
            "skipped_providers": self.info.get("skipped_providers", []),
            "cycles_total": self.cycles_total,
            "errors_total": self.errors_total,
            "last_updated_timestamp": self.last_updated_timestamp,
            "generation": self.generation,
        }


__all__ = [
    "EmbeddingFeedState",
    "get_embedding_feed_state",
    "init_embedding_feed_state",
    "record_embedding_gate_failure",
    "reset_embedding_feed_state",
]
