"""Re-export of :mod:`mcp_common.skills_signer.keys`.

The ed25519 keypair implementation lives in ``mcp-common``. This module
keeps the historical ``session_buddy.skills_signer.keys`` import path
working, including the private ``_derive_key_id`` helper.
"""

from __future__ import annotations

from mcp_common.skills_signer.keys import (
    KEY_ID_BYTES,
    Keypair,
    _derive_key_id,
    generate_keypair,
    load_or_create_keypair,
    public_key_from_bytes,
)

__all__ = [
    "KEY_ID_BYTES",
    "Keypair",
    "_derive_key_id",
    "generate_keypair",
    "load_or_create_keypair",
    "public_key_from_bytes",
]
