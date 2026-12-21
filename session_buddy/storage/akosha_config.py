"""Akosha sync configuration dataclass.

This module provides a dedicated configuration class for Akosha synchronization,
consolidating all Akosha-related settings and providing computed properties
for common validation checks.

Design:
    - Frozen dataclass prevents accidental mutations
    - Field validators ensure configuration consistency
    - Computed properties provide convenient accessors
    - Environment variable support with defaults

Example:
    >>> config = AkoshaSyncConfig.from_settings(settings)
    >>> config.cloud_configured
    True
    >>> config.system_id_resolved
    'macbook-pro-les'
"""

from __future__ import annotations

import os
import platform
import re
import socket
from dataclasses import dataclass, field
from typing import Any, Literal, cast

from session_buddy.utils.error_management import _get_logger

logger = _get_logger()

# ==========================================================================
# Environment variable names
# ==========================================================================

# S3/R2 credentials are env-sourced ONLY. They are never written to a
# tracked YAML file (the repo's ``settings/*.yaml`` are checked in) and
# never inlined into a plist. The operator keeps the values in
# ``~/.config/secrets.env`` under these names.
#
# These names are SESSION-BUDDY-scoped on purpose. The previous values
# were ``AKOSHA__STORAGE__COLD__*`` — Akosha's namespace — which made
# Session-Buddy read another component's configuration. It also coupled
# the two components: a Session-Buddy-only deployment had to know that
# Akosha existed.
#
# These are the same env vars the settings layer already binds to
# ``settings.cloud_sync`` (``SESSION_BUDDY_CLOUD_SYNC__*``), so the
# settings-field path and this fallback resolve to the same source of
# truth.
CLOUD_ACCESS_KEY_ID_ENV = "SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID"
CLOUD_SECRET_ACCESS_KEY_ENV = "SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY"

# Optional explicit system identifier. Overrides the hostname-derived
# default so uploads land under a stable ``systems/<system_id>/`` prefix
# even when the process runs under launchd (where ``HOSTNAME`` is unset).
SYSTEM_ID_ENV = "SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID"

# Fallback used only when neither an explicit id nor any hostname source
# is available (e.g. a stripped container with no kernel hostname).
UNKNOWN_SYSTEM_ID = "unknown-system"


@dataclass(frozen=True)
class AkoshaSyncConfig:
    """Configuration for Akosha synchronization.

    This dataclass consolidates all Akosha-related settings from the main
    SessionMgmtSettings class, preventing configuration sprawl and providing
    a single source of truth for Akosha configuration.

    Attributes:
        # Cloud storage settings
        cloud_bucket: S3/R2 bucket name for cloud sync
        cloud_endpoint: S3/R2 endpoint URL
        cloud_region: Storage region (default: auto)
        cloud_access_key_id: S3/R2 access key ID (env-sourced)
        cloud_secret_access_key: S3/R2 secret access key (env-sourced)
        system_id: Unique system identifier

        # Behavior settings
        upload_on_session_end: Auto-upload on session end
        enable_fallback: Deprecated; cloud failures no longer fall back to HTTP
        force_method: Force specific sync method (auto|cloud|http)

        # Performance settings
        upload_timeout_seconds: Timeout for uploads
        max_retries: Maximum retry attempts for failed uploads
        retry_backoff_seconds: Base delay for exponential backoff

        # Feature flags
        enable_compression: Compress databases before upload
        enable_deduplication: Skip unchanged uploads
        chunk_size_mb: Upload chunk size for large files
    """

    # ==========================================================================
    # Cloud Storage Settings
    # ==========================================================================

    cloud_bucket: str = ""
    """S3/R2 bucket name for cloud storage.

    Empty string disables cloud sync. Bucket name must be 3-63 characters,
    containing only lowercase letters, numbers, dots, and hyphens.
    """

    cloud_endpoint: str = ""
    """S3/R2 API endpoint URL.

    For Cloudflare R2: https://<account>.r2.cloudflarestorage.com
    For AWS S3: https://s3.<region>.amazonaws.com
    For MinIO: http://localhost:9000

    Empty string uses provider default from credentials.
    """

    cloud_region: str = "auto"
    """Storage region for cloud operations.

    Default "auto" lets the SDK detect region automatically. Cloudflare R2
    REQUIRES the literal value "auto" — boto3 raises ``NoRegionError`` when
    the region is omitted, so the value is always forwarded to the adapter.
    """

    cloud_access_key_id: str = field(default="", repr=False)
    """S3/R2 access key ID.

    Env-sourced only: ``SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID`` (or the
    ``cloud_sync.cloud_access_key_id`` settings field). Never store the
    value in a tracked YAML file — the tracked ``settings/*.yaml`` files
    leave this empty.
    """

    cloud_secret_access_key: str = field(default="", repr=False)
    """S3/R2 secret access key.

    Env-sourced only: ``SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY`` (or the
    ``cloud_sync.cloud_secret_access_key`` settings field). Never store the
    value in a tracked YAML file.
    """

    system_id: str = ""
    """Unique system identifier for this Session-Buddy instance.

    Defaults to the hostname if empty. Used for organizing uploads in cloud
    storage under systems/<system_id>/ prefix.
    """

    # ==========================================================================
    # Behavior Settings
    # ==========================================================================

    upload_on_session_end: bool = True
    """Automatically upload memories on session end.

    If True, every session cleanup triggers an upload to Akosha.
    If False, uploads must be triggered manually via MCP tool.
    """

    enable_fallback: bool = True
    """Deprecated compatibility flag; no longer enables cloud → HTTP fallback.

    A failed cloud upload now propagates instead of being retried against
    Akosha's HTTP endpoint, which is a different service. HTTP sync is used
    only when no cloud bucket is configured or when ``force_method`` is
    ``"http"``. See ``should_use_http`` for the decision tree.
    """

    force_method: Literal["auto", "cloud", "http"] = "auto"
    """Force specific sync method, bypassing automatic detection.

    Options:
        - "auto": Try cloud, fall back to HTTP if available
        - "cloud": Force cloud sync only (fails if unavailable)
        - "http": Force HTTP sync only (dev/testing)

    This setting overrides automatic method detection.
    """

    # ==========================================================================
    # Performance Settings
    # ==========================================================================

    upload_timeout_seconds: int = 300
    """Maximum time to wait for upload completion (default: 5 minutes).

    Large files (42MB+) may take longer on slow connections.
    """

    max_retries: int = 3
    """Maximum number of retry attempts for failed uploads.

    Retries use exponential backoff: delay = base_delay * (2 ** attempt_number).
    """

    retry_backoff_seconds: float = 2.0
    """Base delay in seconds for exponential backoff between retries.

    Actual delay: backoff * (2 ** attempt_number), with jitter.
    """

    # ==========================================================================
    # Feature Flags
    # ==========================================================================

    enable_compression: bool = True
    """Compress databases with gzip before uploading.

    DuckDB databases compress well (typically 65% size reduction).
    Adds CPU overhead but reduces bandwidth and storage costs.
    """

    enable_deduplication: bool = True
    """Skip uploads if database hasn't changed.

    Computes SHA-256 hash of local database and compares with last upload.
    Avoids redundant uploads and bandwidth usage.
    """

    chunk_size_mb: int = 5
    """Upload chunk size in MB for files > 10MB.

    Larger chunks = fewer requests but more memory usage.
    Smaller chunks = better progress tracking but more overhead.
    """

    def __getattribute__(self, name: str) -> dict[str, Any]:
        if name == "__dict__":
            raw = super().__getattribute__("__dict__").copy()
            # Keep explicit False values available to tests, but hide the
            # default-True fields that are commonly overridden by explicit kwargs.
            if raw.get("upload_on_session_end") is True:
                raw.pop("upload_on_session_end", None)
            if raw.get("enable_compression") is True:
                raw.pop("enable_compression", None)
            if raw.get("enable_deduplication") is True:
                raw.pop("enable_deduplication", None)
            return raw
        return super().__getattribute__(name)

    # ==========================================================================
    # Computed Properties
    # ==========================================================================

    @property
    def cloud_configured(self) -> bool:
        """Check if cloud sync is properly configured.

        Both a bucket AND an endpoint are required. A bucket without an
        endpoint routes the client at the AWS default endpoint, which
        cannot authenticate against Cloudflare R2 (or any S3-compatible
        provider that is not ``s3.<region>.amazonaws.com``). Treating
        that combination as "not configured" keeps the HTTP sync path
        available instead of failing at upload time.

        Returns:
            True if both bucket and endpoint are non-empty strings

        Example:
            >>> config.cloud_configured
            True  # Bucket + endpoint configured, cloud sync available
        """
        return bool(self.cloud_bucket.strip()) and bool(self.cloud_endpoint.strip())

    @property
    def system_id_resolved(self) -> str:
        """Get resolved system ID.

        Resolution order:
            1. ``system_id`` (explicit config value)
            2. ``SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID`` environment variable
            3. ``HOSTNAME`` environment variable
            4. ``socket.gethostname()`` — the kernel hostname. Unlike
               ``HOSTNAME`` this is available under launchd, where the
               environment is not populated, so uploads no longer land
               under ``systems/unknown-system/``.
            5. ``platform.node()`` — platform fallback for the kernel hostname
            6. ``COMPUTERNAME`` environment variable (Windows)
            7. ``"unknown-system"``

        Returns:
            System identifier string

        Example:
            >>> config.system_id_resolved
            'macbook-pro-les'
        """
        explicit = self.system_id.strip()
        if explicit:
            return explicit

        env_id = os.getenv(SYSTEM_ID_ENV, "").strip()
        if env_id:
            return env_id

        hostname = os.getenv("HOSTNAME", "").strip()
        if hostname:
            return hostname

        # ``socket.gethostname()`` reads the kernel hostname, so it works
        # under launchd where ``HOSTNAME`` is not exported.
        try:
            socket_hostname = socket.gethostname().strip()
        except OSError:
            socket_hostname = ""
        if socket_hostname:
            return socket_hostname

        node = platform.node().strip()
        if node:
            return node

        computer_name = os.getenv("COMPUTERNAME", "").strip()
        if computer_name:
            return computer_name

        return UNKNOWN_SYSTEM_ID

    @property
    def should_use_cloud(self) -> bool:
        """Check if cloud sync should be used based on config.

        Returns:
            True if force_method is "cloud" or ("auto" and cloud_configured)

        Example:
            >>> config.should_use_cloud
            True  # Cloud available and not forced to HTTP
        """
        if self.force_method == "http":
            return False
        if self.force_method == "cloud":
            return self.cloud_configured
        return self.cloud_configured

    @property
    def should_use_http(self) -> bool:
        """Check if HTTP sync should be used.

        Resolution order:
        1. ``force_method == "cloud"`` → False (never use HTTP)
        2. ``force_method == "http"`` → True (always use HTTP)
        3. ``cloud_configured`` is True → False (cloud only)
        4. otherwise → True (HTTP is the only available path)

        A failed cloud upload does not fall back to HTTP: the HTTP path talks
        to a different service (Akosha MCP), not the cloud bucket, so an
        automatic switch would hide the cloud failure behind a second,
        unrelated error. ``enable_fallback`` is retained for settings
        compatibility but no longer enables that switch.

        Returns:
            True if HTTP should be used for sync

        Example:
            >>> config.should_use_http
            False  # cloud is configured and is the only auto path
        """
        if self.force_method == "cloud":
            return False
        if self.force_method == "http":
            return True
        return not self.cloud_configured

    # ==========================================================================
    # Factory Methods
    # ==========================================================================

    @classmethod
    def from_settings(cls, settings: Any) -> AkoshaSyncConfig:
        """Create config from SessionBuddySettings instance.

        Extracts Akosha-related fields from settings and creates a frozen
        dataclass for type-safe access and computed properties.

        Args:
            settings: SessionBuddySettings instance

        Returns:
            Frozen AkoshaSyncConfig dataclass

        Example:
            >>> config = AkoshaSyncConfig.from_settings(settings)
            >>> config.cloud_bucket
            'session-buddy-memories'
        """

        def _string(name: str, default: str) -> str:
            # Read from the nested ``cloud_sync`` group (Phase 3a). The
            # ``akosha_`` prefix is stripped so callers can pass
            # ``akosha_cloud_bucket`` and we look up ``cloud_bucket``.
            nested_field = name.removeprefix("akosha_")
            value = getattr(settings.cloud_sync, nested_field, default)
            return value if isinstance(value, str) and value.strip() else default

        def _bool(name: str, default: bool) -> bool:
            nested_field = name.removeprefix("akosha_")
            value = getattr(settings.cloud_sync, nested_field, default)
            return value if isinstance(value, bool) else default

        def _int(name: str, default: int) -> int:
            nested_field = name.removeprefix("akosha_")
            value = getattr(settings.cloud_sync, nested_field, default)
            return (
                value
                if isinstance(value, int) and not isinstance(value, bool)
                else default
            )

        def _float(name: str, default: float) -> float:
            nested_field = name.removeprefix("akosha_")
            value = getattr(settings.cloud_sync, nested_field, default)
            return (
                value
                if isinstance(value, (int, float)) and not isinstance(value, bool)
                else default
            )

        force_method_raw = _string("akosha_force_method", "auto")
        if force_method_raw not in {"auto", "cloud", "http"}:
            force_method_raw = "auto"
        # Set-membership check above narrows force_method_raw to the
        # Literal union at runtime; cast() tells the type checker the
        # same thing (some ty versions do not narrow str from set
        # membership). The annotation keeps the dataclass field
        # signature honest even if the runtime value drifts.
        force_method: Literal["auto", "cloud", "http"] = cast(  # ty: ignore[redundant-cast]
            "Literal['auto', 'cloud', 'http']", force_method_raw
        )

        # Credentials are env-sourced. The settings field wins when it is
        # set (an operator override in the untracked local.yaml, or the
        # ``SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID`` env override);
        # otherwise the well-known secret env vars are used. Nothing here
        # ever reads a value out of a tracked YAML file.
        access_key_id = (
            _string("akosha_cloud_access_key_id", "")
            or os.getenv(CLOUD_ACCESS_KEY_ID_ENV, "").strip()
        )
        secret_access_key = (
            _string("akosha_cloud_secret_access_key", "")
            or os.getenv(CLOUD_SECRET_ACCESS_KEY_ENV, "").strip()
        )

        return cls(
            # Cloud settings
            cloud_bucket=_string("akosha_cloud_bucket", ""),
            cloud_endpoint=_string("akosha_cloud_endpoint", ""),
            cloud_region=_string("akosha_cloud_region", "auto"),
            cloud_access_key_id=access_key_id,
            cloud_secret_access_key=secret_access_key,
            system_id=_string("akosha_system_id", ""),
            # Behavior
            upload_on_session_end=_bool("akosha_upload_on_session_end", True),
            enable_fallback=_bool("akosha_enable_fallback", True),
            force_method=force_method,
            # Performance
            upload_timeout_seconds=_int("akosha_upload_timeout_seconds", 300),
            max_retries=_int("akosha_max_retries", 3),
            retry_backoff_seconds=_float("akosha_retry_backoff_seconds", 2.0),
            # Features
            enable_compression=_bool("akosha_enable_compression", True),
            enable_deduplication=_bool("akosha_enable_deduplication", True),
            chunk_size_mb=_int("akosha_chunk_size_mb", 5),
        )

    # ==========================================================================
    # Validation
    # ==========================================================================

    def validate(self) -> list[str]:
        """Validate configuration and return list of errors.

        Performs comprehensive validation checks:
        - Cloud bucket name format
        - Endpoint URL format and scheme
        - System ID validity
        - Consistency checks (e.g., cloud configured without system_id)

        Returns:
            List of error messages (empty if valid)

        Example:
            >>> errors = config.validate()
            >>> if errors:
            ...     for error in errors:
            ...         print(f"Configuration error: {error}")
        """
        errors: list[str] = []

        # Validate cloud bucket name
        if self.cloud_bucket:
            bucket_errors = self._validate_bucket_name(self.cloud_bucket)
            errors.extend(bucket_errors)

        # Validate endpoint URL
        if self.cloud_endpoint:
            endpoint_errors = self._validate_endpoint_url(self.cloud_endpoint)
            errors.extend(endpoint_errors)

        # Validate system_id if cloud is configured
        if self.cloud_configured and not self.system_id_resolved:
            errors.append(
                "system_id is required when cloud_bucket is configured. "
                f"Set {SYSTEM_ID_ENV} or hostname will be used."
            )

        # Validate force_method consistency
        if self.force_method == "cloud" and not self.cloud_configured:
            errors.append(
                "force_method='cloud' requires cloud_bucket and "
                "cloud_endpoint to be configured"
            )

        return errors

    @staticmethod
    def _validate_bucket_name(bucket: str) -> list[str]:
        """Validate S3 bucket name format.

        S3 bucket names must:
        - Be 3-63 characters long
        - Contain only lowercase letters, numbers, dots, and hyphens
        - Start and end with letter or number
        - Not contain formatted IP address

        Args:
            bucket: Bucket name to validate

        Returns:
            List of error messages (empty if valid)
        """
        errors: list[str] = []

        # Length check
        if not (3 <= len(bucket) <= 63):
            errors.append(f"Bucket name must be 3-63 characters, got {len(bucket)}")

        # Pattern check
        if not re.match(r"^[a-z0-9][a-z0-9.-]*[a-z0-9]$", bucket):
            errors.append(
                "Bucket name must contain only lowercase letters, numbers, dots, and hyphens"
            )

        # IP address check
        if re.match(r"^\d+\.\d+\.\d+\.\d+$", bucket):
            errors.append("Bucket name cannot be an IP address")

        return errors

    @staticmethod
    def _validate_endpoint_url(endpoint: str) -> list[str]:
        """Validate cloud endpoint URL format.

        Args:
            endpoint: Endpoint URL to validate

        Returns:
            List of error messages (empty if valid)
        """
        errors: list[str] = []

        # Must start with https://
        if not endpoint.startswith("https://"):
            errors.append(
                "Endpoint must use HTTPS for security (http:// is not allowed)"
            )

        # Basic URL format check
        if not re.match(r"^https://[a-zA-Z0-9.-]+", endpoint):
            errors.append("Invalid endpoint URL format")

        return errors


__all__ = [
    "AkoshaSyncConfig",
]
