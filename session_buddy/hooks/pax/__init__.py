"""Session-Buddy's Pax capture hook set (REQ-FLEETMEM-005).

Publishes the narrow capture contract for Pax sessions on the
``bodai.hooks.*`` channels the spine's decoder consumes: the transcript or
session-store reference, ``session_id``, and the ``pax`` harness identity.
No transcript parsing or content storage happens here.
"""

from __future__ import annotations

from .capture import (
    CapturePublisher,
    PaxCaptureHooks,
    build_pax_capture_event,
    capture_coverage,
    publish_pax_capture_event,
)
from .contract import (
    CHANNEL_PREFIX,
    PAX_HARNESS,
    PaxCaptureEvent,
    channel_for,
    normalize_event_name,
)
from .runner import parse_hook_payload, run_hook
from .store import (
    PaxStoreConfig,
    PaxStoreReference,
    StoreKind,
    resolve_store_reference,
)

__all__ = [
    "CHANNEL_PREFIX",
    "PAX_HARNESS",
    "CapturePublisher",
    "PaxCaptureEvent",
    "PaxCaptureHooks",
    "PaxStoreConfig",
    "PaxStoreReference",
    "StoreKind",
    "build_pax_capture_event",
    "capture_coverage",
    "channel_for",
    "normalize_event_name",
    "parse_hook_payload",
    "publish_pax_capture_event",
    "resolve_store_reference",
    "run_hook",
]
