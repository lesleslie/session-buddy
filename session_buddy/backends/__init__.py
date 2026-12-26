"""Storage backends for serverless session management.

This package provides the storage interface (``SessionStorage``) and the
session state record (``SessionState``) that Session-Buddy's storage
implementations share.

The concrete backends live with their implementations:

- ``session_buddy.stores.serverless_storage.ServerlessStorageAdapter``
  - the file, memory, s3, azure and gcs backends.
- Oneiric's own storage for the redis backend.
"""

from session_buddy.backends.base import SessionState, SessionStorage

__all__ = [
    "SessionState",
    "SessionStorage",
]
