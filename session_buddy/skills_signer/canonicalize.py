"""Re-export of :mod:`mcp_common.skills_signer.canonicalize`.

The canonicalization implementation lives in ``mcp-common`` (shared across
every Bodai server and client). This module keeps the historical
``session_buddy.skills_signer.canonicalize`` import path working.
"""

from __future__ import annotations

from mcp_common.skills_signer.canonicalize import (
    SIGNATURE_FIELDS_TO_STRIP,
    canonical_payload_for_signing,
    canonicalize_payload,
)

__all__ = [
    "SIGNATURE_FIELDS_TO_STRIP",
    "canonical_payload_for_signing",
    "canonicalize_payload",
]
