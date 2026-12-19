"""Tests for session_buddy.mcp.tools.memory.akosha_tools.

Covers the Akosha sync MCP tools:
- ``sync_to_akosha``: happy path (cloud + http), fallback disabled,
  exception → error result, forced method propagated, triggered_by
  metadata always set
- ``akosha_sync_status``: returns expected status dict shape,
  cloud_configured/cloud_should_use flags, configuration sub-dict
- ``register_akosha_tools``: attaches both tools to the MCP server
- ``__all__`` exports

The tests patch ``settings_module.get_settings`` and the
``HybridAkoshaSync.sync_memories`` to avoid real network/storage
operations.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from session_buddy.mcp.tools.memory import akosha_tools
from session_buddy.mcp.tools.memory.akosha_tools import (
    register_akosha_tools,
    session_buddy_akosha_sync_status,
    session_buddy_sync_to_akosha,
)
from session_buddy.storage.akosha_sync import HybridAkoshaSync

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fake_settings(**overrides) -> SimpleNamespace:
    """Build a settings namespace that AkoshaSyncConfig.from_settings consumes.

    New shape (Phase 3a): the akosha_* fields live under
    ``settings.cloud_sync.<field>``; the legacy ``akosha_`` prefix
    shim was dropped. The dict uses the nested field names directly.
    """
    base = {
        "cloud_bucket": "my-bucket",
        "cloud_endpoint": "https://s3.example.com",
        "cloud_region": "us-east-1",
        "system_id": "test-system",
        "upload_on_session_end": True,
        "enable_fallback": True,
        "force_method": "auto",
        "upload_timeout_seconds": 300,
        "max_retries": 3,
        "retry_backoff_seconds": 2.0,
        "enable_compression": True,
        "enable_deduplication": True,
        "chunk_size_mb": 5,
    }
    base.update(overrides)
    return SimpleNamespace(cloud_sync=SimpleNamespace(**base))


# ---------------------------------------------------------------------------
# sync_to_akosha
# ---------------------------------------------------------------------------


class TestSyncToAkosha:
    @pytest.mark.asyncio
    async def test_happy_path_auto(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        # Patch HybridAkoshaSync.sync_memories
        async def fake_sync_memories(self, force_method="auto"):
            assert force_method == "auto"
            return {
                "method": "cloud",
                "success": True,
                "files_uploaded": ["x"],
                "bytes_transferred": 100,
                "duration_seconds": 1.5,
                "upload_id": "upl-1",
                "error": None,
            }

        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", fake_sync_memories)

        result = await session_buddy_sync_to_akosha(method="auto")
        assert result["method"] == "cloud"
        assert result["success"] is True
        assert result["triggered_by"] == "manual"

    @pytest.mark.asyncio
    async def test_forced_http(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        async def fake_sync_memories(self, force_method="auto"):
            return {
                "method": "http",
                "success": True,
                "files_uploaded": [],
                "bytes_transferred": 0,
                "duration_seconds": 0.1,
                "upload_id": "upl-2",
                "error": None,
            }

        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", fake_sync_memories)

        result = await session_buddy_sync_to_akosha(method="http")
        assert result["method"] == "http"
        assert result["triggered_by"] == "manual"

    @pytest.mark.asyncio
    async def test_exception_returns_error_result(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        # Force sync to raise.
        async def boom(self, force_method="auto"):
            raise RuntimeError("adapter construction failed")

        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", boom)

        result = await session_buddy_sync_to_akosha(method="auto")
        assert result["method"] == "auto"
        assert result["success"] is False
        assert "adapter construction failed" in result["error"]
        assert result["triggered_by"] == "manual"

    @pytest.mark.asyncio
    async def test_fallback_disabled_overrides_config(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_settings = _fake_settings(akosha_enable_fallback=True)
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        captured_config: list = []

        async def fake_sync_memories(self, force_method="auto"):
            # Capture the config the HybridAkoshaSync was built with.
            captured_config.append(self.config.enable_fallback)
            return {
                "method": "cloud",
                "success": True,
                "files_uploaded": [],
                "bytes_transferred": 0,
                "duration_seconds": 0.1,
                "upload_id": "upl-3",
                "error": None,
            }

        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", fake_sync_memories)

        await session_buddy_sync_to_akosha(method="cloud", enable_fallback=False)
        # enable_fallback was True in settings, but sync_to_akosha
        # overrode it to False on the constructed config.
        assert captured_config == [False]

    @pytest.mark.asyncio
    async def test_credentials_survive_fallback_override(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The rebuilt config must keep the env-sourced credentials."""
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID", "env-access-key"
        )
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY", "env-secret-key"
        )
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        captured_config: list = []

        async def fake_sync_memories(self, force_method="auto"):
            captured_config.append(self.config)
            return {
                "method": "cloud",
                "success": True,
                "files_uploaded": [],
                "bytes_transferred": 0,
                "duration_seconds": 0.1,
                "upload_id": "upl-3",
                "error": None,
            }

        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", fake_sync_memories)

        await session_buddy_sync_to_akosha(method="cloud", enable_fallback=False)
        assert captured_config[0].cloud_access_key_id == "env-access-key"
        assert captured_config[0].cloud_secret_access_key == "env-secret-key"

    @pytest.mark.asyncio
    async def test_forced_cloud_propagates_to_sync(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        captured: list = []

        async def fake_sync_memories(self, force_method="auto"):
            captured.append(force_method)
            return {
                "method": "cloud",
                "success": True,
                "files_uploaded": [],
                "bytes_transferred": 0,
                "duration_seconds": 0.1,
                "upload_id": "upl-4",
                "error": None,
            }

        monkeypatch.setattr(HybridAkoshaSync, "sync_memories", fake_sync_memories)

        await session_buddy_sync_to_akosha(method="cloud")
        assert captured == ["cloud"]


# ---------------------------------------------------------------------------
# akosha_sync_status
# ---------------------------------------------------------------------------


class TestAkoshaSyncStatus:
    @pytest.mark.asyncio
    async def test_returns_expected_shape(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        result = await session_buddy_akosha_sync_status()
        assert result["cloud_configured"] is True
        assert result["system_id"] == "test-system"
        # The should_use_* helpers depend on internal config logic; we
        # only verify they're booleans (not their specific values).
        assert isinstance(result["should_use_cloud"], bool)
        assert isinstance(result["should_use_http"], bool)
        assert result["force_method"] == "auto"
        assert result["enable_fallback"] is True
        assert result["upload_on_session_end"] is True
        # Configuration sub-dict.
        cfg = result["configuration"]
        assert cfg["cloud_bucket"] == "my-bucket"
        assert cfg["cloud_endpoint"] == "https://s3.example.com"
        assert cfg["cloud_region"] == "us-east-1"
        assert cfg["system_id"] == "test-system"
        assert cfg["enable_compression"] is True
        assert cfg["enable_deduplication"] is True
        assert cfg["chunk_size_mb"] == 5
        assert cfg["upload_timeout_seconds"] == 300
        assert cfg["max_retries"] == 3
        assert cfg["retry_backoff_seconds"] == 2.0

    @pytest.mark.asyncio
    async def test_handles_missing_settings(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # All Akosha settings empty → cloud_configured = False.
        # New shape (Phase 3a): the akosha_* fields live under
        # ``settings.cloud_sync.<field>``; an empty ``cloud_sync`` is
        # enough for ``getattr(settings.cloud_sync, ..., default)`` to
        # return ``default`` for every read.
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: SimpleNamespace(cloud_sync=SimpleNamespace()),
        )

        result = await session_buddy_akosha_sync_status()
        assert result["cloud_configured"] is False
        assert result["configuration"]["cloud_bucket"] == ""

    @pytest.mark.asyncio
    async def test_status_does_not_leak_credentials(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The status payload must never carry the secret access key."""
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_ACCESS_KEY_ID", "env-access-key"
        )
        monkeypatch.setenv(
            "SESSION_BUDDY_CLOUD_SYNC__CLOUD_SECRET_ACCESS_KEY", "super-secret-key"
        )
        fake_settings = _fake_settings()
        monkeypatch.setattr(
            akosha_tools.settings_module,
            "get_settings",
            lambda: fake_settings,
        )

        result = await session_buddy_akosha_sync_status()
        assert "super-secret-key" not in str(result)
        assert "env-access-key" not in str(result)
        assert "cloud_secret_access_key" not in result["configuration"]


# ---------------------------------------------------------------------------
# register_akosha_tools
# ---------------------------------------------------------------------------


class TestRegister:
    def test_registers_both_tools(self) -> None:
        mcp = MagicMock()
        tool_calls: list[object] = []

        def tool_decorator():
            def decorator(fn):
                tool_calls.append(fn)
                return fn

            return decorator

        mcp.tool = tool_decorator
        register_akosha_tools(mcp)
        # Both tools registered.
        assert session_buddy_sync_to_akosha in tool_calls
        assert session_buddy_akosha_sync_status in tool_calls

    def test_module_exports(self) -> None:
        assert "session_buddy_akosha_sync_status" in akosha_tools.__all__
        assert "register_akosha_tools" in akosha_tools.__all__
        assert "session_buddy_sync_to_akosha" in akosha_tools.__all__
