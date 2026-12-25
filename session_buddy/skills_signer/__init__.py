"""ed25519 signing infrastructure for skill/agent distribution.

The implementation lives in :mod:`mcp_common.skills_signer` (shared across
Bodai servers and clients). This package keeps the historical
``session_buddy.skills_signer`` import paths working as thin re-exports::

    from session_buddy.skills_signer import verify_signature
    from session_buddy.skills_signer.manifest import PubkeyManifest

Public surface:

- :func:`generate_keypair` — produce a fresh ed25519 keypair with a
  deterministic 16-char hex ``key_id``.
- :func:`load_or_create_keypair` — load a persisted keypair from PEM,
  or generate + persist a fresh one.
- :class:`Keypair` — the private + public key halves plus ``key_id``.
- :class:`SkillsSigner` — wraps a private key, exposes
  :meth:`SkillsSigner.sign` and :meth:`SkillsSigner.pubkey_manifest`.
- :class:`PubkeyManifest` / :class:`PubkeyManifestEntry` — the set of
  trusted public keys for a server.
- :func:`build_pubkey_manifest` / :func:`merge_manifests` —
  constructors for :class:`PubkeyManifest`.
- :func:`manifest_from_dict` / :func:`manifest_entry_from_dict` —
  deserialize a manifest from a ``/health`` JSON payload.
- :func:`verify_signature` — pure-function verification against a
  pubkey manifest entry.
- :func:`canonicalize_payload` — deterministic JSON encoding (sorted
  keys, no whitespace, UTF-8).
- :func:`canonical_payload_for_signing` — strips post-signing
  annotation fields (``signature``, ``server_pubkey_id``) before
  canonicalization.
- Exception hierarchy: :class:`SkillsSignerError`,
  :class:`UnknownKeyIdError`, :class:`MalformedManifestError`,
  :class:`InvalidManifestAlgorithmError`.
"""

from __future__ import annotations

from session_buddy.skills_signer.canonicalize import (
    SIGNATURE_FIELDS_TO_STRIP,
    canonical_payload_for_signing,
    canonicalize_payload,
)
from session_buddy.skills_signer.errors import (
    InvalidManifestAlgorithmError,
    MalformedManifestError,
    SkillsSignerError,
    UnknownKeyIdError,
)
from session_buddy.skills_signer.keys import (
    KEY_ID_BYTES,
    Keypair,
    generate_keypair,
    load_or_create_keypair,
    public_key_from_bytes,
)
from session_buddy.skills_signer.manifest import (
    SUPPORTED_ALGORITHM,
    PubkeyManifest,
    PubkeyManifestEntry,
    build_pubkey_manifest,
    manifest_entry_from_dict,
    manifest_from_dict,
    merge_manifests,
)
from session_buddy.skills_signer.sign import SignedPayload, SkillsSigner
from session_buddy.skills_signer.verify import verify_signature

__all__ = [  # noqa: RUF022  # grouped with section comments; alphabetical sort would split them
    # Canonicalization
    "canonical_payload_for_signing",
    "canonicalize_payload",
    # Exceptions
    "InvalidManifestAlgorithmError",
    "MalformedManifestError",
    "SkillsSignerError",
    "UnknownKeyIdError",
    # Constants
    "KEY_ID_BYTES",
    "SIGNATURE_FIELDS_TO_STRIP",
    "SUPPORTED_ALGORITHM",
    # Key types and operations
    "Keypair",
    "generate_keypair",
    "load_or_create_keypair",
    "public_key_from_bytes",
    # Manifest types and operations
    "PubkeyManifest",
    "PubkeyManifestEntry",
    "build_pubkey_manifest",
    "manifest_entry_from_dict",
    "manifest_from_dict",
    "merge_manifests",
    # Signer
    "SignedPayload",
    "SkillsSigner",
    # Verification
    "verify_signature",
]
