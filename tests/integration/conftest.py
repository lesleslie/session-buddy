"""Integration-test fixtures.

Embedding providers are stubbed for every integration test so no test ever
reaches a live OpenAI endpoint or depends on operator credentials. The
deterministic vector is the same bag-of-features shape the unit-test stub
uses, so shared words and n-grams produce meaningful cosine similarities.
"""

from __future__ import annotations

import hashlib
from collections import Counter

import pytest

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM


def _deterministic_embedding(
    text: str, width: int = DEFAULT_EMBEDDING_DIM
) -> list[float]:
    """Return a deterministic, non-trivial vector of ``width`` dims."""
    import re

    normalized = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
    if not normalized:
        return [0.0] * width

    features: list[str] = []
    for token in normalized.split():
        features.append(f"w:{token}")
        for i in range(len(token) - 2):
            features.append(f"n:{token[i : i + 3]}")
    feature_counts = Counter(features)

    vec = [0.0] * width
    for feat, count in feature_counts.items():
        digest = hashlib.sha256(feat.encode("utf-8")).digest()
        for i in range(8):
            offset = (digest[i % 32] + i) % width
            sign = 1.0 if digest[(i + 16) % 32] % 2 == 0 else -1.0
            vec[offset] += sign * float(count)
    return vec


@pytest.fixture(autouse=True)
def _stub_integration_embedding_provider(monkeypatch: pytest.MonkeyPatch):
    """Route all integration embedding generation to a local stub."""
    from session_buddy.reflection import embeddings as embeddings_module
    from session_buddy.reflection.embeddings import clear_embedding_cache

    async def fake_try(text: str, width: int | None = None) -> list[float]:
        target = DEFAULT_EMBEDDING_DIM if width is None else width
        return _deterministic_embedding(text, target)

    async def fake_fetch(text: str) -> list[float]:
        return _deterministic_embedding(text, DEFAULT_EMBEDDING_DIM)

    monkeypatch.setattr(embeddings_module, "_try_http_embedding_providers", fake_try)
    # Stub the provider-chain legs themselves so the hard startup gate
    # (``verify_provider_reachable`` -> ``_probe_eligible_legs`` ->
    # ``leg.fetch``) never calls a live OpenAI/llama endpoint. The shipped
    # width split is preserved so ``skipped_providers`` keeps its shape;
    # failure-path tests override ``_PROVIDER_LEGS`` inside the test body.
    monkeypatch.setattr(
        embeddings_module,
        "_PROVIDER_LEGS",
        (
            embeddings_module.ProviderLeg(
                "openai_direct", DEFAULT_EMBEDDING_DIM, fake_fetch
            ),
            embeddings_module.ProviderLeg(
                "llama_server",
                embeddings_module.LLAMA_SERVER_EMBEDDING_DIM,
                fake_fetch,
            ),
        ),
    )

    from session_buddy.mcp.embedding_feed import reset_embedding_feed_state

    clear_embedding_cache()
    reset_embedding_feed_state()
    yield
    clear_embedding_cache()
    reset_embedding_feed_state()
