"""Resolve where Pax keeps a session's transcript or session store.

Pax's hook payloads carry ``transcript_path`` when the harness wrote a
transcript, and otherwise only a ``session_id``. The resolver never falls
back to a hardcoded path: it takes the reference from the payload first,
then from the configured store (Session-Buddy settings), and returns None
when neither names one.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

StoreKind = Literal["transcript", "transcript_dir", "session_store"]

_TRANSCRIPT_KEYS = (
    "transcript_path",
    "transcriptPath",
    "session_transcript_path",
)
_STORE_KEYS = (
    "session_store_path",
    "sessionStorePath",
    "session_store",
    "sessionStore",
    "store_path",
    "storePath",
    "session_db_path",
    "sessionDbPath",
    "sessions_db_path",
    "sessionsDbPath",
    "store_ref",
    "storeRef",
    "database_path",
    "databasePath",
)
_NESTED_REFERENCE_KEYS = ("path", "ref", "location", "uri", "url")


@dataclass(frozen=True, slots=True)
class PaxStoreReference:
    """A location that lets a corpus reader find a Pax session."""

    kind: StoreKind
    location: str


@dataclass(frozen=True, slots=True)
class PaxStoreConfig:
    """Configured Pax locations, resolved from Session-Buddy settings."""

    transcript_dir: str | None = None
    session_store_path: str | None = None

    @classmethod
    def from_settings(cls, settings: Any) -> PaxStoreConfig:
        """Build the config from ``SessionBuddySettings``-shaped settings."""
        session = getattr(settings, "session", None)
        return cls(
            transcript_dir=_clean(
                getattr(session, "pax_transcript_ingest_source_dir", None)
            ),
            session_store_path=_clean(getattr(session, "pax_session_store_path", None)),
        )


def _clean(value: object) -> str | None:
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if isinstance(value, str) and value.strip():
        return os.path.expanduser(value.strip())
    return None


def _field(payload: Mapping[str, object], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, Mapping):
            for nested_key in _NESTED_REFERENCE_KEYS:
                nested = _clean(value.get(nested_key))
                if nested:
                    return nested
            continue
        cleaned = _clean(value)
        if cleaned:
            return cleaned
    return None


def resolve_store_reference(
    payload: Mapping[str, object] | None,
    config: PaxStoreConfig | None = None,
) -> PaxStoreReference | None:
    """Resolve the transcript or session-store reference for a hook payload."""
    data = payload or {}
    transcript = _field(data, _TRANSCRIPT_KEYS)
    if transcript:
        return PaxStoreReference(kind="transcript", location=transcript)
    store = _field(data, _STORE_KEYS)
    if store:
        return PaxStoreReference(kind="session_store", location=store)
    if config is not None:
        if config.session_store_path:
            return PaxStoreReference(
                kind="session_store", location=config.session_store_path
            )
        if config.transcript_dir:
            return PaxStoreReference(
                kind="transcript_dir", location=config.transcript_dir
            )
    return None


__all__ = [
    "PaxStoreConfig",
    "PaxStoreReference",
    "StoreKind",
    "resolve_store_reference",
]
