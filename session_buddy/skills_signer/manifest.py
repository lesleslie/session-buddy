"""Re-export of :mod:`mcp_common.skills_signer.manifest`.

The pubkey manifest implementation lives in ``mcp-common``. This module
keeps the historical ``session_buddy.skills_signer.manifest`` import path
working.
"""

from __future__ import annotations

from mcp_common.skills_signer.manifest import (
    SUPPORTED_ALGORITHM,
    PubkeyManifest,
    PubkeyManifestEntry,
    _public_key_to_b64,
    build_pubkey_manifest,
    manifest_entry_from_dict,
    manifest_from_dict,
    merge_manifests,
)

__all__ = [
    "SUPPORTED_ALGORITHM",
    "PubkeyManifest",
    "PubkeyManifestEntry",
    "_public_key_to_b64",
    "build_pubkey_manifest",
    "manifest_entry_from_dict",
    "manifest_from_dict",
    "merge_manifests",
]
