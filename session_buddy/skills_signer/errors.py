"""Re-export of :mod:`mcp_common.skills_signer.errors`.

The exception hierarchy lives in ``mcp-common``. This module keeps the
historical ``session_buddy.skills_signer.errors`` import path working.
"""

from __future__ import annotations

from mcp_common.skills_signer.errors import (
    InvalidManifestAlgorithmError,
    MalformedManifestError,
    SkillsSignerError,
    UnknownKeyIdError,
)

__all__ = [
    "InvalidManifestAlgorithmError",
    "MalformedManifestError",
    "SkillsSignerError",
    "UnknownKeyIdError",
]
