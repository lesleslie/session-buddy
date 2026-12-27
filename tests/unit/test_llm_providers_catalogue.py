"""Catalogue-driven provider settings for LLMManager.

Plan #9 Task 18: ``LLMManager._build_chain`` carries no in-code provider
table and takes no routing from the retired Bifrost router. It builds its
``LLMSettings`` from the Oneiric routing catalogue: only enabled providers
that speak ``Surface.OPENAI``, with their catalogue ``base_url``,
``api_key_env``, ``models`` and ``task_routing``.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from oneiric.adapters.llm import LLMSettings
from oneiric.routing import Catalogue, ProviderSpec, Surface

from session_buddy.llm_providers import (
    LLMManager,
    _catalogue_openai_provider_settings,
)


def _catalogue() -> Catalogue:
    return Catalogue(
        providers=(
            ProviderSpec(
                name="minimax-anthropic",
                wire_format=Surface.ANTHROPIC,
                base_url="https://minimax.test/anthropic",
                api_key_env="MINIMAX_API_KEY",
                models={"deep": "model-a"},
            ),
            ProviderSpec(
                name="minimax-openai",
                wire_format=Surface.OPENAI,
                base_url="https://minimax.test/v1",
                api_key_env="MINIMAX_API_KEY",
                models={"deep": "model-a"},
                task_routing={"chat": "model-a"},
            ),
            ProviderSpec(
                name="openai",
                wire_format=Surface.OPENAI,
                base_url="https://openai.test/v1",
                api_key_env="OPENAI_API_KEY",
                models={"fallback": "model-b"},
            ),
            ProviderSpec(
                name="disabled-openai",
                enabled=False,
                wire_format=Surface.OPENAI,
                base_url="https://disabled.test/v1",
                api_key_env="DISABLED_API_KEY",
            ),
        ),
        fallback_chain=("minimax-anthropic", "minimax-openai", "openai"),
    )


def test_settings_select_only_enabled_openai_providers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("session_buddy.llm_providers.load_catalogue", _catalogue)

    providers, chain = _catalogue_openai_provider_settings()

    assert chain == ["minimax-openai", "openai"]
    assert set(providers) == {"minimax-openai", "openai"}
    minimax = providers["minimax-openai"]
    assert minimax["base_url"] == "https://minimax.test/v1"
    assert minimax["api_key_env"] == "MINIMAX_API_KEY"
    assert minimax["api_key"] == "${MINIMAX_API_KEY}"
    assert minimax["models"] == {"deep": "model-a"}
    assert minimax["task_routing"] == {"chat": "model-a"}
    assert providers["openai"]["base_url"] == "https://openai.test/v1"
    assert providers["openai"]["api_key_env"] == "OPENAI_API_KEY"


def test_settings_follow_catalogue_fallback_chain_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    catalogue = Catalogue(
        providers=(
            ProviderSpec(
                name="first-openai",
                wire_format=Surface.OPENAI,
                base_url="https://first.test/v1",
                api_key_env="FIRST_API_KEY",
            ),
            ProviderSpec(
                name="second-openai",
                wire_format=Surface.OPENAI,
                base_url="https://second.test/v1",
                api_key_env="SECOND_API_KEY",
            ),
        ),
        fallback_chain=("second-openai", "first-openai"),
    )
    monkeypatch.setattr("session_buddy.llm_providers.load_catalogue", lambda: catalogue)

    providers, chain = _catalogue_openai_provider_settings()

    assert chain == ["second-openai", "first-openai"]
    assert list(providers) == ["second-openai", "first-openai"]


def test_settings_resolve_catalogue_api_key_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("session_buddy.llm_providers.load_catalogue", _catalogue)
    monkeypatch.setenv("MINIMAX_API_KEY", "test-minimax-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    providers, chain = _catalogue_openai_provider_settings()
    settings = LLMSettings(providers=providers, fallback_chain=chain)

    enabled = settings.get_enabled_providers()
    assert [provider.name for provider in enabled] == ["minimax-openai"]


def test_manager_builds_chain_from_catalogue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, LLMSettings] = {}

    def fake_from_settings(settings: LLMSettings) -> MagicMock:
        captured["settings"] = settings
        return MagicMock()

    monkeypatch.setattr("session_buddy.llm_providers.load_catalogue", _catalogue)
    with patch(
        "session_buddy.llm_providers.FallbackChainAdapter.from_settings",
        fake_from_settings,
    ):
        LLMManager()

    settings = captured["settings"]
    assert isinstance(settings, LLMSettings)
    assert settings.fallback_chain == ["minimax-openai", "openai"]
    assert settings.providers["minimax-openai"]["base_url"] == (
        "https://minimax.test/v1"
    )
