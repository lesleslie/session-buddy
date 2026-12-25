"""Re-export of :mod:`mcp_common.skills_signer.keys`.

The ed25519 keypair implementation lives in ``mcp-common``. This module
keeps the historical ``session_buddy.skills_signer.keys`` import path
working, including the private ``_derive_key_id`` helper.

``load_or_create_keypair`` is overridden locally for now (see its docstring).
"""

from __future__ import annotations

from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from mcp_common.atomic import atomic_write_bytes
from mcp_common.skills_signer.keys import (
    KEY_ID_BYTES,
    Keypair,
    _derive_key_id,
    generate_keypair,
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


def load_or_create_keypair(path: Path) -> Keypair:
    """Load the persisted keypair at ``path`` or generate + persist a fresh one.

    TODO(hostint-p3): Remove this override and re-export mcp-common's
    ``load_or_create_keypair`` once mcp-common 0.38.1 ships atomic owner-only
    key persistence. mcp-common 0.38.0 writes the PEM with
    ``Path.write_bytes`` (ambient umask, 0644) and only chmods afterwards, so
    the private key is briefly world-readable.

    The parent directory is created with ``0o700`` and the key file with
    ``0o600``, written through :func:`mcp_common.atomic.atomic_write_bytes`
    so the file is created at ``0o600`` and never exists at a wider mode.

    Args:
        path: PEM file path. Will be created (with parents) at ``0o600``
            if it does not exist.

    Returns:
        The loaded :class:`Keypair`, or the freshly-generated one.

    Raises:
        ValueError: when the file exists but is not a valid ed25519
            PEM private key.
        OSError: when ``path`` cannot be read or written.
    """
    if path.exists():
        raw = path.read_bytes()
        loaded = serialization.load_pem_private_key(raw, password=None)
        if not isinstance(loaded, ed25519.Ed25519PrivateKey):
            raise ValueError(
                f"key at {path} is not an ed25519 private key "
                f"(got {type(loaded).__name__})"
            )
        public_key = loaded.public_key()
        return Keypair(
            key_id=_derive_key_id(public_key),
            private_key=loaded,
            public_key=public_key,
        )

    # Generate and persist. Create parent dirs with restrictive perms first
    # so the new file doesn't briefly sit under permissive defaults.
    path.parent.mkdir(parents=True, exist_ok=True)
    # ``exist_ok=True`` may have created with default umask; tighten now.
    Path.chmod(path.parent, 0o700)

    keypair = generate_keypair()
    pem = keypair.private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    atomic_write_bytes(path, pem)
    return keypair
