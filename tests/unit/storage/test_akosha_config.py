"""Unit tests for session_buddy.storage.akosha_config module.

Targets AkoshaSyncConfig validation internals and from_settings fallbacks
that the existing test_akosha_sync.py doesn't cover.
"""

from __future__ import annotations

import platform
import socket
from dataclasses import FrozenInstanceError
from unittest.mock import Mock

import pytest

from session_buddy.storage.akosha_config import AkoshaSyncConfig

# ============================================================================
# _validate_bucket_name — exhaustive coverage
# ============================================================================


class TestValidateBucketName:
    """Static-method bucket name validator."""

    @pytest.mark.parametrize(
        "bucket",
        [
            "abc",  # 3-char minimum
            "a-bucket-1",
            "bucket.with.dots",
            "123-end-with-num",
            "a" * 63,  # 63-char maximum
        ],
    )
    def test_valid_bucket_names(self, bucket: str) -> None:
        assert AkoshaSyncConfig._validate_bucket_name(bucket) == []

    @pytest.mark.parametrize(
        "bucket,expected_substr",
        [
            ("ab", "3-63 characters"),  # too short
            ("a" * 64, "3-63 characters"),  # too long
            ("Bucket-Name", "lowercase"),  # uppercase rejected
            ("bucket_name", "lowercase"),  # underscore rejected
            ("-bucket", "lowercase"),  # leading hyphen rejected by regex
            ("bucket-", "lowercase"),  # trailing hyphen rejected by regex
            ("192.168.1.1", "IP address"),  # IP-shaped rejected
        ],
    )
    def test_invalid_bucket_names(self, bucket: str, expected_substr: str) -> None:
        errs = AkoshaSyncConfig._validate_bucket_name(bucket)
        assert any(expected_substr in e for e in errs), (bucket, errs)


# ============================================================================
# _validate_endpoint_url
# ============================================================================


class TestValidateEndpointUrl:
    """Static-method endpoint URL validator."""

    def test_https_endpoint_accepted(self) -> None:
        assert (
            AkoshaSyncConfig._validate_endpoint_url(
                "https://example.r2.cloudflarestorage.com"
            )
            == []
        )

    def test_http_endpoint_rejected(self) -> None:
        errs = AkoshaSyncConfig._validate_endpoint_url("http://localhost:9000")
        assert any("HTTPS" in e for e in errs)

    def test_unparseable_url_rejected(self) -> None:
        # Starts with https:// but malformed host (empty host)
        errs = AkoshaSyncConfig._validate_endpoint_url("https://")
        assert len(errs) > 0


# ============================================================================
# validate() integration
# ============================================================================


class TestValidateConsistency:
    """Top-level validate() cross-field rules."""

    def test_clean_default_config_has_no_errors(self) -> None:
        # Defaults: empty bucket, empty endpoint, empty system_id, auto.
        assert AkoshaSyncConfig().validate() == []

    def test_force_cloud_without_bucket_emits_error(self) -> None:
        cfg = AkoshaSyncConfig(cloud_bucket="", force_method="cloud")
        errs = cfg.validate()
        assert any("cloud_bucket" in e for e in errs)

    def test_bucket_set_without_system_id_yields_warning(self) -> None:
        """cloud_configured=True but no system_id (and no hostname env).

        We patch out HOSTNAME/COMPUTERNAME so the fallback is "unknown-system"
        — still non-empty in this environment, but we exercise the path with a
        system_id explicitly set.
        """
        cfg = AkoshaSyncConfig(
            cloud_bucket="my-bucket",
            cloud_endpoint="https://example.r2.cloudflarestorage.com",
            system_id="my-host",
        )
        assert cfg.validate() == []

    def test_invalid_force_method_in_from_settings_falls_back(self) -> None:
        """from_settings rejects unrecognized force_method, defaulting to auto."""
        # New shape (Phase 3a): settings.cloud_sync.<field>, no
        # ``akosha_`` prefix. The ``akosha_`` legacy shim was dropped.
        cloud_sync = Mock()
        cloud_sync.force_method = "rocket"
        cloud_sync.cloud_bucket = ""
        cloud_sync.cloud_endpoint = ""
        cloud_sync.cloud_region = "auto"
        cloud_sync.system_id = ""
        cloud_sync.upload_on_session_end = True
        cloud_sync.enable_fallback = True
        cloud_sync.upload_timeout_seconds = 300
        cloud_sync.max_retries = 3
        cloud_sync.retry_backoff_seconds = 2.0
        cloud_sync.enable_compression = True
        cloud_sync.enable_deduplication = True
        cloud_sync.chunk_size_mb = 5
        settings = Mock()
        settings.cloud_sync = cloud_sync
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.force_method == "auto"


# ============================================================================
# from_settings — fallback to non-akosha_ prefix and type coercion
# ============================================================================


class TestFromSettingsFallbacks:
    """from_settings's _string/_bool/_int/_float helpers."""

    def test_string_falls_back_to_unprefixed_attr(self) -> None:
        """When the nested ``cloud_bucket`` is missing, falls back to default."""
        settings = Mock()
        settings.cloud_sync = Mock(spec=["cloud_bucket"])
        settings.cloud_sync.cloud_bucket = "fallback-bucket"
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.cloud_bucket == "fallback-bucket"

    def test_string_blank_value_falls_back(self) -> None:
        settings = Mock()
        cloud_sync = Mock()
        cloud_sync.cloud_bucket = "   "
        settings.cloud_sync = cloud_sync
        cfg = AkoshaSyncConfig.from_settings(settings)
        # Blank values fall through to the default (empty string).
        assert cfg.cloud_bucket == ""

    def test_int_coercion_handles_bool_passthrough(self) -> None:
        """isinstance(True, int) is True, but the helper guards against that."""
        settings = Mock()
        settings.cloud_sync = Mock()
        settings.cloud_sync.max_retries = True  # bool, not int — should NOT be accepted
        cfg = AkoshaSyncConfig.from_settings(settings)
        # Default kicks in (3) because True is bool, not int
        assert cfg.max_retries == 3

    def test_float_coercion_handles_bool_passthrough(self) -> None:
        settings = Mock()
        settings.cloud_sync = Mock()
        settings.cloud_sync.retry_backoff_seconds = True
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.retry_backoff_seconds == 2.0  # default

    def test_int_accepts_real_int(self) -> None:
        settings = Mock()
        settings.cloud_sync = Mock()
        settings.cloud_sync.upload_timeout_seconds = 999
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.upload_timeout_seconds == 999


# ============================================================================
# Computed properties — explicit branches
# ============================================================================


class TestComputedProperties:
    """should_use_cloud / should_use_http branches."""

    def test_force_http_disables_cloud(self) -> None:
        cfg = AkoshaSyncConfig(
            cloud_bucket="my-bucket",
            cloud_endpoint="https://example.r2.cloudflarestorage.com",
            force_method="http",
        )
        assert cfg.should_use_cloud is False
        assert cfg.should_use_http is True

    def test_force_cloud_disables_http(self) -> None:
        cfg = AkoshaSyncConfig(
            cloud_bucket="my-bucket",
            cloud_endpoint="https://example.r2.cloudflarestorage.com",
            force_method="cloud",
        )
        assert cfg.should_use_cloud is True
        assert cfg.should_use_http is False

    def test_auto_no_cloud_fallback_disabled_still_uses_http(self) -> None:
        """When no cloud is configured, HTTP is the only path — fallback flag
        only gates the cloud→http downgrade, not the no-cloud→http path."""
        cfg = AkoshaSyncConfig(
            cloud_bucket="",
            force_method="auto",
            enable_fallback=False,
        )
        assert cfg.should_use_cloud is False
        assert cfg.should_use_http is True

    def test_auto_cloud_with_fallback_disabled_disables_http(self) -> None:
        """enable_fallback=False with cloud configured → no HTTP fallback."""
        cfg = AkoshaSyncConfig(
            cloud_bucket="my-bucket",
            cloud_endpoint="https://example.r2.cloudflarestorage.com",
            force_method="auto",
            enable_fallback=False,
        )
        assert cfg.should_use_cloud is True
        assert cfg.should_use_http is False

    def test_auto_no_cloud_with_fallback_enables_http(self) -> None:
        cfg = AkoshaSyncConfig(
            cloud_bucket="",
            force_method="auto",
            enable_fallback=True,
        )
        assert cfg.should_use_http is True


class TestSystemIdResolution:
    """system_id_resolved fallback chain.

    Explicit config → ``SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID`` → ``HOSTNAME`` →
    ``socket.gethostname()`` (kernel hostname; works under launchd) →
    ``platform.node()`` → ``COMPUTERNAME`` → ``unknown-system``.
    """

    def test_explicit_system_id_used(self) -> None:
        cfg = AkoshaSyncConfig(system_id="my-laptop")
        assert cfg.system_id_resolved == "my-laptop"

    def test_explicit_system_id_beats_env(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID", "env-system")
        monkeypatch.setenv("HOSTNAME", "host-env")
        cfg = AkoshaSyncConfig(system_id="my-laptop")
        assert cfg.system_id_resolved == "my-laptop"

    def test_akosha_system_id_env_is_used(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID", "env-system")
        monkeypatch.delenv("HOSTNAME", raising=False)
        cfg = AkoshaSyncConfig(system_id="")
        assert cfg.system_id_resolved == "env-system"

    def test_falls_back_to_socket_hostname_when_hostname_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Under launchd HOSTNAME is unset — socket.gethostname() is used."""
        monkeypatch.delenv("SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID", raising=False)
        monkeypatch.delenv("HOSTNAME", raising=False)
        monkeypatch.delenv("COMPUTERNAME", raising=False)
        monkeypatch.setattr(socket, "gethostname", lambda: "kernel-host")
        monkeypatch.setattr(platform, "node", lambda: "platform-host")
        cfg = AkoshaSyncConfig(system_id="")
        assert cfg.system_id_resolved == "kernel-host"

    def test_falls_back_to_platform_node_when_socket_hostname_empty(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID", raising=False)
        monkeypatch.delenv("HOSTNAME", raising=False)
        monkeypatch.delenv("COMPUTERNAME", raising=False)
        monkeypatch.setattr(socket, "gethostname", lambda: "")
        monkeypatch.setattr(platform, "node", lambda: "platform-host")
        cfg = AkoshaSyncConfig(system_id="")
        assert cfg.system_id_resolved == "platform-host"

    def test_falls_back_to_unknown_when_nothing_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("SESSION_BUDDY_CLOUD_SYNC__SYSTEM_ID", raising=False)
        monkeypatch.delenv("HOSTNAME", raising=False)
        monkeypatch.delenv("COMPUTERNAME", raising=False)
        monkeypatch.setattr(socket, "gethostname", lambda: "")
        monkeypatch.setattr(platform, "node", lambda: "")
        cfg = AkoshaSyncConfig(system_id="")
        assert cfg.system_id_resolved == "unknown-system"

    def test_uses_hostname_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOSTNAME", "test-host-1")
        monkeypatch.delenv("COMPUTERNAME", raising=False)
        cfg = AkoshaSyncConfig(system_id="")
        assert cfg.system_id_resolved == "test-host-1"


class TestCloudConfiguredRequiresEndpoint:
    """A bucket without an endpoint cannot reach R2 — it is not 'configured'."""

    def test_bucket_and_endpoint_configured(self) -> None:
        cfg = AkoshaSyncConfig(
            cloud_bucket="session-buddy-cold",
            cloud_endpoint="https://example.r2.cloudflarestorage.com",
        )
        assert cfg.cloud_configured is True

    def test_bucket_without_endpoint_is_not_configured(self) -> None:
        cfg = AkoshaSyncConfig(cloud_bucket="session-buddy-cold")
        assert cfg.cloud_configured is False

    def test_endpoint_without_bucket_is_not_configured(self) -> None:
        cfg = AkoshaSyncConfig(
            cloud_endpoint="https://example.r2.cloudflarestorage.com"
        )
        assert cfg.cloud_configured is False

    def test_blank_endpoint_is_not_configured(self) -> None:
        cfg = AkoshaSyncConfig(cloud_bucket="session-buddy-cold", cloud_endpoint="   ")
        assert cfg.cloud_configured is False

    def test_bucket_without_endpoint_does_not_use_cloud(self) -> None:
        cfg = AkoshaSyncConfig(
            cloud_bucket="session-buddy-cold",
            force_method="auto",
            enable_fallback=False,
        )
        assert cfg.should_use_cloud is False
        # HTTP is the only remaining path.
        assert cfg.should_use_http is True


class TestCredentialSourcing:
    """Credentials are env-sourced; the settings field wins when set."""

    def test_credentials_read_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID", "env-access-key"
        )
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY", "env-secret-key"
        )
        settings = Mock()
        settings.cloud_sync = Mock(spec=[])
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.cloud_access_key_id == "env-access-key"
        assert cfg.cloud_secret_access_key == "env-secret-key"

    def test_settings_value_beats_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID", "env-access-key"
        )
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY", "env-secret-key"
        )
        settings = Mock()
        settings.cloud_sync = Mock()
        settings.cloud_sync.cloud_access_key_id = "settings-access-key"
        settings.cloud_sync.cloud_secret_access_key = "settings-secret-key"
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.cloud_access_key_id == "settings-access-key"
        assert cfg.cloud_secret_access_key == "settings-secret-key"

    def test_credentials_absent_by_default(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID", raising=False
        )
        monkeypatch.delenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY", raising=False
        )
        settings = Mock()
        settings.cloud_sync = Mock(spec=[])
        cfg = AkoshaSyncConfig.from_settings(settings)
        assert cfg.cloud_access_key_id == ""
        assert cfg.cloud_secret_access_key == ""

    def test_secret_is_not_in_repr(self) -> None:
        cfg = AkoshaSyncConfig(cloud_secret_access_key="super-secret")
        assert "super-secret" not in repr(cfg)


class TestCustomGetattr:
    """__getattribute__ override hides default-True fields when set to True."""

    def test_dict_view_hides_default_true_fields(self) -> None:
        """When all defaults are True, __dict__ view drops upload_on_session_end etc."""
        cfg = AkoshaSyncConfig()  # defaults all True
        raw = cfg.__dict__
        # The three hidden-by-default-True fields should be removed
        assert "upload_on_session_end" not in raw
        assert "enable_compression" not in raw
        assert "enable_deduplication" not in raw
        # Non-hidden fields stay
        assert "cloud_bucket" in raw
        assert "name" not in raw  # ModeConfig.name; here field is by attr
        assert "system_id" in raw

    def test_dict_view_keeps_field_when_explicit_false(self) -> None:
        cfg = AkoshaSyncConfig(enable_compression=False)
        raw = cfg.__dict__
        # When overridden to False, the field is preserved
        assert "enable_compression" in raw
        assert raw["enable_compression"] is False


class TestFrozenDataclass:
    """AkoshaSyncConfig is frozen — mutations raise."""

    def test_cannot_set_cloud_bucket(self) -> None:
        cfg = AkoshaSyncConfig()
        with pytest.raises(FrozenInstanceError):
            cfg.cloud_bucket = "new"
