"""Integration contract for the embedding startup gate's provider stub.

``tests/integration/conftest.py`` stubs the provider-chain legs so the
lifespan's hard startup gate never reaches a live OpenAI/llama endpoint.
These tests pin that the stub makes the gate succeed by default while an
explicit in-test override can still exercise the failure path.
"""

from __future__ import annotations

import pytest

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM
from session_buddy.reflection import embeddings


async def test_stubbed_provider_chain_lets_gate_succeed() -> None:
    """The integration conftest's fake legs satisfy the startup gate."""
    result = await embeddings.verify_provider_reachable()

    assert result["provider"] == "openai_direct"
    assert result["width"] == DEFAULT_EMBEDDING_DIM


async def test_failure_override_still_reports_required_width(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A test can override the legs to prove the gate still fails closed."""

    async def dead_fetch(_text: str) -> list[float] | None:
        return None

    monkeypatch.setattr(
        embeddings,
        "_PROVIDER_LEGS",
        (embeddings.ProviderLeg("openai_direct", DEFAULT_EMBEDDING_DIM, dead_fetch),),
    )

    with pytest.raises(RuntimeError) as exc_info:
        await embeddings.verify_provider_reachable()

    message = str(exc_info.value)
    assert "no real embedding provider reachable" in message
    assert "required width 1024" in message
