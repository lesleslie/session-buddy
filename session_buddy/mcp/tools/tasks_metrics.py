"""Prometheus metrics for the task claim-lease lifecycle.

Counters live in the default ``prometheus_client`` registry so the
``get_prometheus_metrics`` MCP tool exposes them alongside the rest of
Session-Buddy's metrics.

- ``session_buddy_task_claim_total{outcome}`` — one increment per
  ``tasks_claim`` call. Outcomes: ``claimed``, ``already_claimed``,
  ``not_owner``, ``invalid_state``, ``write_conflict``.
- ``session_buddy_task_lease_renew_total{outcome}`` — one increment per
  ``tasks_renew`` call. Outcomes: ``renewed``, ``not_owner``,
  ``lease_expired``, ``invalid_state``, ``write_conflict``.
- ``session_buddy_task_expired_in_progress`` — read-time gauge: tasks whose
  status is ``in_progress`` while their lease has expired (lazy expiry, no
  sweeper). Alert threshold: > 0 for 10 minutes (see
  ``docs/task-claim-leases.md``).
"""

from __future__ import annotations

from prometheus_client import Counter, Gauge

TASK_CLAIM_TOTAL: Counter = Counter(
    "session_buddy_task_claim_total",
    "Task claim attempts by outcome.",
    labelnames=("outcome",),
)

TASK_LEASE_RENEW_TOTAL: Counter = Counter(
    "session_buddy_task_lease_renew_total",
    "Task lease renewal attempts by outcome.",
    labelnames=("outcome",),
)

TASK_EXPIRED_IN_PROGRESS: Gauge = Gauge(
    "session_buddy_task_expired_in_progress",
    "Tasks in_progress whose claim lease has expired (computed on read).",
)


def record_claim_outcome(outcome: str) -> None:
    """Increment the claim counter for ``outcome``."""
    TASK_CLAIM_TOTAL.labels(outcome=outcome or "unknown").inc()


def record_lease_renew_outcome(outcome: str) -> None:
    """Increment the lease-renew counter for ``outcome``."""
    TASK_LEASE_RENEW_TOTAL.labels(outcome=outcome or "unknown").inc()


def set_expired_in_progress(count: int) -> None:
    """Set the read-time expired-in-progress gauge."""
    TASK_EXPIRED_IN_PROGRESS.set(max(0, count))


__all__ = [
    "TASK_CLAIM_TOTAL",
    "TASK_EXPIRED_IN_PROGRESS",
    "TASK_LEASE_RENEW_TOTAL",
    "record_claim_outcome",
    "record_lease_renew_outcome",
    "set_expired_in_progress",
]
