"""The width-aware embedding provider chain.

The chain's job is to return a vector of the canonical width, and to
refuse one that is not. A wrong-width vector cannot be bound into the
DuckDB ``FLOAT[N]`` column, so the check has to happen before the vector
leaves the chain -- not at the database.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

import pytest

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM
from session_buddy.reflection import embeddings

#: The real chain, captured at import time.
#:
#: ``tests/unit/conftest.py`` stubs ``_try_http_embedding_providers``
#: with a deterministic canonical-width fake so the suite needs no live
#: service.
#: That stub short-circuits the chain entirely. The module is imported
#: during collection -- before any fixture runs -- so this reference is
#: the genuine function, and restoring it inside the test body puts it
#: back after the stub has been installed.
_REAL_CHAIN = embeddings._try_http_embedding_providers


def _use_real_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    """Put the genuine chain back after the unit conftest's stub."""
    monkeypatch.setattr(embeddings, "_try_http_embedding_providers", _REAL_CHAIN)


@pytest.fixture(autouse=True)
def _clear_state() -> None:
    """The cache and the active-leg markers are process-wide."""
    embeddings.clear_embedding_cache()
    embeddings._ACTIVE_LEG = None
    embeddings._ACTIVE_DIM = None


def _leg(name: str, width: int, result: list[float] | None) -> embeddings.ProviderLeg:
    """A provider leg that always answers with ``result``."""

    async def fetch(_text: str) -> list[float] | None:
        return result

    return embeddings.ProviderLeg(name, width, fetch)


class _RecordingSpan:
    def __init__(self) -> None:
        self.attributes: dict[str, Any] = {}
        self.statuses: list[Any] = []
        self.exceptions: list[BaseException] = []

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def set_status(self, status: Any, description: str | None = None) -> None:
        self.statuses.append((status, description))

    def record_exception(self, exception: BaseException) -> None:
        self.exceptions.append(exception)


class _RecordingTracer:
    def __init__(self) -> None:
        self.spans: list[tuple[str, _RecordingSpan]] = []

    @contextmanager
    def start_as_current_span(self, name: str):
        span = _RecordingSpan()
        self.spans.append((name, span))
        yield span


def test_the_canonical_width_is_the_fleet_standard() -> None:
    """One width, derived from one constant, at the fleet's model."""
    assert DEFAULT_EMBEDDING_DIM == 1024
    assert embeddings.EMBEDDING_DIM == DEFAULT_EMBEDDING_DIM
    assert embeddings.OPENAI_EMBEDDING_DIM == DEFAULT_EMBEDDING_DIM
    assert embeddings.OPENAI_EMBEDDING_MODEL == "text-embedding-3-large"


def test_only_width_matching_legs_are_eligible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A leg whose width differs cannot fill a column of the other width."""
    matching = _leg("matching", DEFAULT_EMBEDDING_DIM, [0.1] * DEFAULT_EMBEDDING_DIM)
    other = _leg(
        "other", DEFAULT_EMBEDDING_DIM + 1, [0.1] * (DEFAULT_EMBEDDING_DIM + 1)
    )
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (matching, other))

    eligible = embeddings._eligible_legs()

    assert [leg.name for leg in eligible] == ["matching"]


async def test_the_chain_returns_the_first_eligible_leg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The legs are tried in order and the first answer wins."""
    _use_real_chain(monkeypatch)
    first = _leg("first", DEFAULT_EMBEDDING_DIM, [0.5] * DEFAULT_EMBEDDING_DIM)
    second = _leg("second", DEFAULT_EMBEDDING_DIM, [0.9] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (first, second))

    vector = await embeddings.generate_embedding("hello")

    assert vector == [0.5] * DEFAULT_EMBEDDING_DIM
    assert embeddings.get_embedding_system_info()["active_provider"] == "first"
    assert embeddings.get_embedding_system_info()["active_dimension"] == (
        DEFAULT_EMBEDDING_DIM
    )


async def test_the_chain_falls_through_when_a_leg_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A leg that cannot answer hands over to the next one."""
    _use_real_chain(monkeypatch)
    dead = _leg("dead", DEFAULT_EMBEDDING_DIM, None)
    alive = _leg("alive", DEFAULT_EMBEDDING_DIM, [0.3] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (dead, alive))

    vector = await embeddings.generate_embedding("hello")

    assert vector == [0.3] * DEFAULT_EMBEDDING_DIM
    assert embeddings.get_embedding_system_info()["active_provider"] == "alive"


async def test_a_wrong_width_vector_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A leg that lies about its width is caught before the vector escapes.

    This is the authoritative gate. The eligibility check only skips legs
    whose *declared* width differs; a leg that returns a vector of the
    wrong width has to be caught here, or the DuckDB bind would fail.
    """
    _use_real_chain(monkeypatch)
    liar = _leg("liar", DEFAULT_EMBEDDING_DIM, [0.1] * (DEFAULT_EMBEDDING_DIM + 1))
    honest = _leg("honest", DEFAULT_EMBEDDING_DIM, [0.7] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (liar, honest))

    vector = await embeddings.generate_embedding("hello")

    assert vector == [0.7] * DEFAULT_EMBEDDING_DIM
    assert embeddings.get_embedding_system_info()["active_provider"] == "honest"


async def test_the_chain_returns_none_when_no_leg_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No eligible provider means no vector, not a broken one."""
    _use_real_chain(monkeypatch)
    monkeypatch.setattr(
        embeddings,
        "_PROVIDER_LEGS",
        (_leg("dead", DEFAULT_EMBEDDING_DIM, None),),
    )

    assert await embeddings.generate_embedding("hello") is None


def test_the_system_info_reports_the_skipped_legs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An operator can see which provider is eligible and which is not."""
    matching = _leg("matching", DEFAULT_EMBEDDING_DIM, None)
    other = _leg("other", 4096, None)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (matching, other))

    info = embeddings.get_embedding_system_info()

    assert info["model_dim"] == DEFAULT_EMBEDDING_DIM
    assert info["eligible_providers"] == ["matching"]
    skipped = {entry["name"]: entry for entry in info["skipped_providers"]}
    assert skipped["other"]["width"] == 4096
    assert skipped["other"]["reason"] == "width mismatch"


def test_the_shipped_chain_is_direct_openai_at_fleet_width() -> None:
    """The retired gateway and the different-space local leg are gone."""
    names = [leg.name for leg in embeddings._PROVIDER_LEGS]
    legs = {leg.name: leg for leg in embeddings._PROVIDER_LEGS}

    assert names == ["openai_direct", "llama_server"]
    assert "openai_gateway" not in names
    assert "llama_embed" not in names
    assert legs["openai_direct"].width == DEFAULT_EMBEDDING_DIM
    # The chat server's width does not match, so it is present but
    # ineligible -- it comes back if the canonical width changes.
    assert legs["llama_server"].width == 4096
    assert [leg.name for leg in embeddings._eligible_legs()] == ["openai_direct"]


async def test_openai_direct_sends_fleet_model_and_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The request body asks for 3-large truncated to the fleet width."""
    captured: dict[str, Any] = {}

    async def fake_post(
        url: str, body: dict[str, Any], headers: dict[str, str]
    ) -> list[float]:
        captured.update(url=url, body=body, headers=headers)
        return [0.25] * DEFAULT_EMBEDDING_DIM

    monkeypatch.setattr(embeddings, "_post_embeddings", fake_post)
    monkeypatch.setattr(embeddings, "_resolve_openai_key", lambda: "sk-test")

    vector = await embeddings._try_openai_direct("hello")

    assert vector == [0.25] * DEFAULT_EMBEDDING_DIM
    assert captured["body"]["model"] == "text-embedding-3-large"
    assert captured["body"]["dimensions"] == DEFAULT_EMBEDDING_DIM
    assert captured["body"]["dimensions"] == 1024
    assert captured["body"]["input"] == ["hello"]
    assert captured["headers"] == {"Authorization": "Bearer sk-test"}


async def test_verify_provider_reachable_returns_serving_leg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The startup probe returns the first eligible leg with a valid vector."""
    dead = _leg("dead", DEFAULT_EMBEDDING_DIM, None)
    alive = _leg("alive", DEFAULT_EMBEDDING_DIM, [0.3] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (dead, alive))

    result = await embeddings.verify_provider_reachable()

    assert result == {"provider": "alive", "width": DEFAULT_EMBEDDING_DIM}
    info = embeddings.get_embedding_system_info()
    assert info["active_provider"] == "alive"
    assert info["active_dimension"] == DEFAULT_EMBEDDING_DIM


async def test_verify_provider_reachable_rejects_wrong_width(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A wrong-width vector is not accepted; the failure names the width."""
    liar = _leg("liar", DEFAULT_EMBEDDING_DIM, [0.1] * (DEFAULT_EMBEDDING_DIM + 1))
    other = _leg("other", 4096, [0.1] * 4096)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (liar, other))

    with pytest.raises(RuntimeError) as exc_info:
        await embeddings.verify_provider_reachable()

    message = str(exc_info.value)
    assert "no real embedding provider reachable" in message
    assert "required width 1024" in message
    assert f"required width {DEFAULT_EMBEDDING_DIM}" in message


async def test_verify_provider_reachable_raises_with_no_eligible_leg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No eligible leg (no mock fallback) is a startup failure."""
    monkeypatch.setattr(
        embeddings,
        "_PROVIDER_LEGS",
        (_leg("llama_server", 4096, [0.1] * 4096),),
    )

    with pytest.raises(RuntimeError, match="no real embedding provider reachable"):
        await embeddings.verify_provider_reachable()


def test_space_id_uses_fleet_provider_model_dimensions_format() -> None:
    """Space ids match Mahavishnu's escaped provider:model:dimensions form."""
    assert (
        embeddings._space_id("open:ai", "model:x", 1024) == "open%3Aai:model%3Ax:1024"
    )


def test_system_info_reports_index_space_and_ranker_separately() -> None:
    """The index space and the ranker's space are reported as two faces."""
    info = embeddings.get_embedding_system_info()
    expected_index_id = f"openai:text-embedding-3-large:{DEFAULT_EMBEDDING_DIM}"
    expected_ranker_id = (
        f"{embeddings.RANKER_EMBEDDING_PROVIDER}:"
        f"{embeddings.RANKER_EMBEDDING_MODEL}:{embeddings.RANKER_EMBEDDING_DIM}"
    )

    assert info["index_space"] == {
        "provider": "openai",
        "model": "text-embedding-3-large",
        "dimensions": DEFAULT_EMBEDDING_DIM,
        "space_id": expected_index_id,
        "space_version": expected_index_id,
    }
    assert info["ranker"] == {
        "provider": embeddings.RANKER_EMBEDDING_PROVIDER,
        "model": embeddings.RANKER_EMBEDDING_MODEL,
        "dimensions": embeddings.RANKER_EMBEDDING_DIM,
        "space_id": expected_ranker_id,
        "space_version": expected_ranker_id,
    }
    assert info["active_provider"] is None
    assert info["active_dimension"] is None
    assert set(info["http_providers"]) == {"openai_direct", "llama_server"}


async def test_the_embedding_span_records_provider_and_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The embedding span carries the resolved provider and width."""
    _use_real_chain(monkeypatch)
    tracer = _RecordingTracer()
    monkeypatch.setattr(embeddings, "_get_tracer", lambda: tracer)
    leg = _leg("alive", DEFAULT_EMBEDDING_DIM, [0.3] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (leg,))

    await embeddings.generate_embedding("hello")

    assert len(tracer.spans) == 1
    name, span = tracer.spans[0]
    assert name == "embedding.generate"
    assert span.attributes["embedding.provider"] == "alive"
    assert span.attributes["embedding.dimension"] == DEFAULT_EMBEDDING_DIM
    assert span.attributes["embedding.requested_dimension"] == DEFAULT_EMBEDDING_DIM
    assert span.attributes["embedding.outcome"] == "success"


async def test_the_verify_span_records_provider_and_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The startup probe emits the same provider/dimension span attributes."""
    tracer = _RecordingTracer()
    monkeypatch.setattr(embeddings, "_get_tracer", lambda: tracer)
    leg = _leg("alive", DEFAULT_EMBEDDING_DIM, [0.3] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (leg,))

    await embeddings.verify_provider_reachable()

    assert len(tracer.spans) == 1
    name, span = tracer.spans[0]
    assert name == "embedding.verify_provider_reachable"
    assert span.attributes["embedding.provider"] == "alive"
    assert span.attributes["embedding.dimension"] == DEFAULT_EMBEDDING_DIM


async def test_embedding_span_marks_failure_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed generation marks the span errored."""
    _use_real_chain(monkeypatch)
    tracer = _RecordingTracer()
    monkeypatch.setattr(embeddings, "_get_tracer", lambda: tracer)
    monkeypatch.setattr(
        embeddings,
        "_PROVIDER_LEGS",
        (_leg("dead", DEFAULT_EMBEDDING_DIM, None),),
    )

    assert await embeddings.generate_embedding("hello") is None

    _, span = tracer.spans[0]
    assert span.attributes["embedding.outcome"] == "failure"
    assert span.statuses, "failure should set an OTel error status"


async def test_verify_span_records_exception_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed startup probe records the exception and error status."""
    tracer = _RecordingTracer()
    monkeypatch.setattr(embeddings, "_get_tracer", lambda: tracer)
    monkeypatch.setattr(
        embeddings,
        "_PROVIDER_LEGS",
        (_leg("dead", DEFAULT_EMBEDDING_DIM, None),),
    )

    with pytest.raises(RuntimeError, match="no real embedding provider reachable"):
        await embeddings.verify_provider_reachable()

    _, span = tracer.spans[0]
    assert span.attributes["embedding.outcome"] == "failure"
    assert span.statuses
    assert span.exceptions
    assert "required width 1024" in str(span.exceptions[0])


async def test_embedding_span_is_noop_when_otel_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without a tracer the embedding path still works, with no error."""
    _use_real_chain(monkeypatch)
    monkeypatch.setattr(embeddings, "_get_tracer", lambda: None)
    leg = _leg("alive", DEFAULT_EMBEDDING_DIM, [0.3] * DEFAULT_EMBEDDING_DIM)
    monkeypatch.setattr(embeddings, "_PROVIDER_LEGS", (leg,))

    vector = await embeddings.generate_embedding("hello")

    assert vector == [0.3] * DEFAULT_EMBEDDING_DIM


async def test_harness_stub_supports_non_canonical_width() -> None:
    """The unit stub honours a requested non-canonical width."""
    vector = await embeddings.generate_embedding("hello", width=768)

    assert vector == [0.0] * 768


async def test_the_harness_stub_returns_the_canonical_width() -> None:
    """The stubbed provider has to honour the width contract too.

    ``tests/unit/conftest.py`` replaces the HTTP provider legs with a
    deterministic fake, and that fake *stands in for* the provider -- so
    its width is part of the contract, not an implementation detail. A
    vector of the wrong width cannot be bound into the ``FLOAT[N]``
    column, and every test that writes a row then fails with a
    ``ConversionException``.

    The stub is autouse, so its width governs every test under
    ``tests/unit/``. That is how a stale width in the harness turned
    into 265 failures with one stack trace.
    """
    stubbed = await embeddings._try_http_embedding_providers("hello")

    assert stubbed is not None
    assert len(stubbed) == DEFAULT_EMBEDDING_DIM

    vector = await embeddings.generate_embedding("hello")

    assert vector is not None
    assert len(vector) == DEFAULT_EMBEDDING_DIM
