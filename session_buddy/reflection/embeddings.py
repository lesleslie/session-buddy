"""Embedding generation for semantic search via Oneiric's embedding chain.

The chain is Oneiric's ``EmbeddingService``, which probes its semantic legs in
order -- the fleet ``text-embedding-3-large`` OpenAI leg at the canonical
width, then Voyage AI, then a local llama.cpp server -- and serves the first
one that answers. Every leg that responds produces a vector at the canonical
width.

Width matters because the DuckDB embedding columns are fixed-size ARRAY
columns (``FLOAT[1024]``). A vector of the wrong width cannot be bound
into one, and the width cannot be negotiated at runtime -- DuckDB
refuses to widen an existing column ("Cannot cast array of size 4096 to
array of size 1024").

Two independent guards keep the chain honest. *Eligibility* skips a leg
whose declared width differs from the canonical dimension, without a
network call. *Validation* length-checks every vector that comes back,
which is the authoritative gate: a leg that lies about its width is
caught here rather than at the DuckDB bind. A real provider must be
reachable at startup: :func:`verify_provider_reachable` probes the
eligible legs and raises when none produces a valid vector -- there is no
mock fallback.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from oneiric.observability.embedding_contract import FLEET_EMBEDDING_MODEL

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM

logger = logging.getLogger(__name__)

# The provider's vector width. This must track the canonical dimension: the
# DuckDB ``FLOAT[N]`` columns and the adapter's ``embedding_dim`` are bound
# to it, and binding a wrong-width vector cannot be bound into a
# fixed-size ARRAY at all (see ``session_buddy.memory.embedding_dim``).
EMBEDDING_DIM = DEFAULT_EMBEDDING_DIM

#: Width of the fleet vectors served through the Oneiric embedding chain.
#: The model is Matryoshka-trained, so its ``dimensions`` parameter
#: shortens it to any width -- which is what lets the cloud leg match the
#: column whatever width the column happens to use. Bound to the canonical
#: constant so there is one source of truth for the width.
OPENAI_EMBEDDING_DIM = DEFAULT_EMBEDDING_DIM

EMBEDDING_PROVIDER = "openai"
OPENAI_EMBEDDING_MODEL = os.environ.get("OPENAI_EMBEDDING_MODEL", FLEET_EMBEDDING_MODEL)

#: The ranker's configured space. Today the ranker is the same model as
#: the index, but it is reported separately per the index-space/ranker
#: contract so it can change without touching the stored vectors.
RANKER_EMBEDDING_PROVIDER = EMBEDDING_PROVIDER
RANKER_EMBEDDING_MODEL = OPENAI_EMBEDDING_MODEL
RANKER_EMBEDDING_DIM = EMBEDDING_DIM


def _escape_space_component(value: str) -> str:
    """Percent-escape delimiters so space-id fields stay unambiguous."""
    return value.replace("%", "%25").replace(":", "%3A")


def _space_id(provider: str, model: str, dimensions: int) -> str:
    """Return the fleet space id: escaped ``provider:model:dimensions``."""
    escaped_provider = _escape_space_component(provider)
    escaped_model = _escape_space_component(model)
    return f"{escaped_provider}:{escaped_model}:{dimensions}"


#: An assignment in the operator credential store.
#:
#: The ``export`` keyword is optional. The store's convention includes it
#: -- shell rc files source the file, so its assignments are exported
#: -- and a parser that requires a bare ``KEY=value`` matches nothing
#: in it.
_ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _secret_from_store(name: str) -> str | None:
    """Read one key from the operator credential store.

    A launchd-spawned process inherits no interactive environment, so the
    credential has to come from ``~/.config/secrets.env`` when it is not
    already in the environment. Only the named key is read.

    The store's convention is ``export KEY=value`` -- shell rc files
    source it, so the assignments carry the ``export`` keyword. A parser
    that compares the raw left-hand side therefore never matches any
    key, and a launchd-spawned process silently finds nothing. The
    keyword is optional here so both spellings are accepted, the same
    way the rest of the fleet's store readers accept them.

    Args:
        name: The environment-variable name to look up.

    Returns:
        The value, or ``None`` when the store is unreadable or has no
        such key.
    """
    path = Path.home() / ".config" / "secrets.env"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = _ASSIGNMENT.match(stripped)
        if match is None or match.group(1) != name:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        return value or None
    return None


def _resolve_secret(*names: str) -> str | None:
    """Return the first of ``names`` that resolves to a non-empty value.

    The environment wins over the credential store: an operator who exports
    a value for this process means it.

    Args:
        *names: Candidate environment-variable names, in priority order.

    Returns:
        The value, or ``None`` when none of the names resolve.
    """
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    for name in names:
        value = _secret_from_store(name)
        if value:
            return value
    return None


def _oneiric_embedding_settings() -> Any:
    """Build Oneiric's embedding settings with the fleet credentials supplied.

    ``ONEIRIC__EMBEDDINGS__*`` environment variables win. When the prefixed
    keys are absent, the fleet's conventional ``OPENAI_API_KEY`` and
    ``VOYAGE_API_KEY`` (environment, then ``~/.config/secrets.env``) enable
    their legs, so the chain probes OpenAI, then Voyage, then llama.cpp.
    """
    from oneiric.observability.embedding_settings import EmbeddingSettings

    settings = EmbeddingSettings.from_env()
    updates: dict[str, str] = {}
    if settings.openai_enabled and not settings.openai_api_key:
        openai_key = _resolve_secret("OPENAI_API_KEY")
        if openai_key:
            updates["openai_api_key"] = openai_key
    if settings.voyage_enabled and not settings.voyage_api_key:
        voyage_key = _resolve_secret("VOYAGE_API_KEY")
        if voyage_key:
            updates["voyage_api_key"] = voyage_key
    if updates:
        settings = settings.model_copy(update=updates)
    return settings


# One Oneiric EmbeddingService per event loop: the service owns an async HTTP
# client bound to the loop that initialized it, and a standalone call site can
# spin its own loop.
_ONEIRIC_SERVICES: dict[asyncio.AbstractEventLoop, Any] = {}


async def _oneiric_service() -> Any:
    """Return this loop's initialized Oneiric ``EmbeddingService``."""
    loop = asyncio.get_running_loop()
    service = _ONEIRIC_SERVICES.get(loop)
    if service is not None:
        return service
    from oneiric.observability.embeddings import EmbeddingService

    service = EmbeddingService(settings=_oneiric_embedding_settings())
    await service.initialize()
    _ONEIRIC_SERVICES[loop] = service
    return service


async def _try_oneiric(text: str) -> list[float] | None:
    """Embed through Oneiric's ``EmbeddingService`` chain."""
    service = await _oneiric_service()
    vector = await service.encode(text)
    return [float(value) for value in vector]


@dataclass(frozen=True)
class ProviderLeg:
    """One provider in the chain.

    Attributes:
        name: Identifier used in logs and in the system-info report.
        width: The width of the vectors this leg produces.
        fetch: Coroutine that requests a vector, or ``None`` on failure.
    """

    name: str
    width: int
    fetch: Callable[[str], Awaitable[list[float] | None]]


#: The chain, in priority order. Oneiric's ``EmbeddingService`` owns the
#: provider legs (OpenAI -> Voyage -> llama.cpp); there is no mock leg.
_PROVIDER_LEGS: tuple[ProviderLeg, ...] = (
    ProviderLeg("oneiric", OPENAI_EMBEDDING_DIM, _try_oneiric),
)

#: The leg that served the last vector. Reported by
#: :func:`get_embedding_system_info` so an operator can see which provider
#: is actually answering.
_ACTIVE_LEG: str | None = None

#: The width of the vector served by the active leg, when known.
_ACTIVE_DIM: int | None = None


# ---------------------------------------------------------------------------
# OpenTelemetry tracing (no-op when OpenTelemetry is not configured)
# ---------------------------------------------------------------------------

_TRACER: Any | None = None
_TRACER_RESOLVED = False


class _NoOpSpan:
    """Stand-in span used when OpenTelemetry is unavailable or unconfigured."""

    def set_attribute(self, key: str, value: Any) -> None:
        """Ignore an attribute write."""
        del key, value

    def set_status(self, status: Any, description: str | None = None) -> None:
        """Ignore a status write."""
        del status, description

    def record_exception(self, exception: BaseException) -> None:
        """Ignore an exception record."""
        del exception


def _mark_span_error(span: Any, exc: BaseException | None = None) -> None:
    """Mark an embedding span as failed, recording the exception if any."""
    span.set_attribute("embedding.outcome", "failure")
    if exc is not None:
        span.record_exception(exc)
    try:
        from opentelemetry.trace import Status, StatusCode
    except ImportError, AttributeError:
        return
    if exc is not None:
        span.set_status(Status(StatusCode.ERROR, str(exc)))
    else:
        span.set_status(Status(StatusCode.ERROR))


def _get_tracer() -> Any | None:
    """Lazily return the OpenTelemetry tracer, or ``None`` when unavailable."""
    global _TRACER, _TRACER_RESOLVED
    if not _TRACER_RESOLVED:
        _TRACER_RESOLVED = True
        try:
            from opentelemetry import trace

            _TRACER = trace.get_tracer(__name__)
        except ImportError, AttributeError:
            _TRACER = None
    return _TRACER


@contextmanager
def _embedding_span(name: str, *, requested_width: int) -> Generator[Any]:
    """Open an embedding span, or a no-op span when OTel is unavailable."""
    tracer = _get_tracer()
    if tracer is None:
        span: Any = _NoOpSpan()
        span.set_attribute("embedding.requested_dimension", requested_width)
        yield span
        return
    with tracer.start_as_current_span(name) as span:
        span.set_attribute("embedding.requested_dimension", requested_width)
        yield span


def _eligible_legs(width: int | None = None) -> list[ProviderLeg]:
    """The legs whose declared width matches the requested dimension.

    A leg whose width differs cannot produce a vector the DuckDB columns
    would accept, so it is skipped without a network call.

    Args:
        width: The width wanted. Defaults to the canonical dimension.

    Returns:
        The eligible legs, in chain order.
    """
    target = EMBEDDING_DIM if width is None else width
    return [leg for leg in _PROVIDER_LEGS if leg.width == target]


async def _probe_eligible_legs(
    text: str, target: int
) -> tuple[ProviderLeg, list[float]] | None:
    """Try the eligible legs in order and return the first valid vector."""
    for leg in _eligible_legs(target):
        try:
            vector = await leg.fetch(text)
        except Exception:
            # A failing leg yields to the next one.
            logger.exception("embedding provider %s raised; trying next", leg.name)
            continue
        if vector is None:
            continue
        if len(vector) != target:
            logger.warning(
                "provider %s returned %d dims, expected %d -- rejecting it",
                leg.name,
                len(vector),
                target,
            )
            continue
        return leg, vector
    return None


async def _try_http_embedding_providers(
    text: str, *, width: int | None = None
) -> list[float] | None:
    """Try the eligible providers in order, return an embedding or None.

    Each leg's vector is validated against the requested width before it
    is accepted. That check is authoritative: a leg that declares the
    wrong width is caught here rather than at the DuckDB bind.

    Args:
        text: The text to embed.
        width: The width wanted. Defaults to the canonical dimension.

    Returns:
        A vector of the requested width, or ``None`` when no leg produced
        one.
    """
    global _ACTIVE_LEG, _ACTIVE_DIM

    target = EMBEDDING_DIM if width is None else width
    with _embedding_span("embedding.generate", requested_width=target) as span:
        found = await _probe_eligible_legs(text, target)
        if found is None:
            _mark_span_error(span)
            return None
        leg, vector = found
        _ACTIVE_LEG = leg.name
        _ACTIVE_DIM = len(vector)
        span.set_attribute("embedding.provider", leg.name)
        span.set_attribute("embedding.dimension", len(vector))
        span.set_attribute("embedding.outcome", "success")
        return vector


async def verify_provider_reachable(*, width: int | None = None) -> dict[str, Any]:
    """Probe the eligible provider legs and return the serving leg + width.

    The startup gate: it asks every real, width-eligible leg for a probe
    vector and accepts the first one whose length matches the required
    width. A wrong-width vector is rejected; no mock fallback exists.

    Args:
        width: Required width. Defaults to the canonical dimension.

    Returns:
        Mapping with ``provider`` (the serving leg's name) and ``width``.

    Raises:
        RuntimeError: No eligible provider produced a valid vector.
    """
    global _ACTIVE_LEG, _ACTIVE_DIM

    target = EMBEDDING_DIM if width is None else width
    probe_text = "session-buddy embedding provider reachability probe"
    span_name = "embedding.verify_provider_reachable"
    with _embedding_span(span_name, requested_width=target) as span:
        found = await _probe_eligible_legs(probe_text, target)
        if found is None:
            span.set_attribute("embedding.provider", "none")
            span.set_attribute("embedding.dimension", 0)
            msg = f"no real embedding provider reachable; required width {target}"
            error = RuntimeError(msg)
            _mark_span_error(span, error)
            raise error
        leg, vector = found
        _ACTIVE_LEG = leg.name
        _ACTIVE_DIM = len(vector)
        span.set_attribute("embedding.provider", leg.name)
        span.set_attribute("embedding.dimension", len(vector))
        span.set_attribute("embedding.outcome", "success")
        return {"provider": leg.name, "width": len(vector)}


# Thread-safe embedding cache (simple dict + lock).
#
# The key includes the width: the chain can serve more than one width
# (a caller may ask for the width of a column that is being migrated),
# and a vector of the wrong width is not interchangeable with one of
# the right width.
_embedding_cache: dict[tuple[str, int], list[float]] = {}
_embedding_cache_lock = __import__("threading").RLock()


def _embedding_cache_get(text: str, width: int | None = None) -> list[float] | None:
    """Get embedding from cache.

    Args:
        text: Input text
        width: The width the caller wants. Defaults to the canonical
            dimension.

    Returns:
        Cached embedding or None if not found
    """
    target = EMBEDDING_DIM if width is None else width
    with _embedding_cache_lock:
        return _embedding_cache.get((text, target))


def _embedding_cache_put(
    text: str, embedding: list[float], width: int | None = None
) -> None:
    """Store embedding in cache."""
    target = EMBEDDING_DIM if width is None else width
    with _embedding_cache_lock:
        _embedding_cache[(text, target)] = embedding
        # Simple eviction: if cache too large, remove oldest 10%
        if len(_embedding_cache) > 1024:
            oldest = list(_embedding_cache.keys())[: int(len(_embedding_cache) * 0.1)]
            for k in oldest:
                del _embedding_cache[k]


async def generate_embedding(text: str, width: int | None = None) -> list[float] | None:
    """Generate embedding for text asynchronously via HTTP providers.

    Tries the width-eligible legs of the provider chain in order and
    returns the first vector of the requested width. Results are cached.

    Args:
        text: Input text to embed
        width: The width wanted. Defaults to the canonical dimension.
            Callers that write into a DuckDB column should pass the
            width of that column -- the schema is the authority on what
            fits, and it may differ from the constant while a database
            is being migrated.

    Returns:
        Float vector of the requested width, or None if all eligible
        providers fail

    Example:
        >>> embedding = await generate_embedding("Hello world")
        >>> if embedding:
        ...     print(f"Generated {len(embedding)}-dimensional vector")
    """
    # Check cache first
    target = EMBEDDING_DIM if width is None else width
    cached = _embedding_cache_get(text, target)
    if cached is not None:
        return cached

    # Try the provider chain.
    #
    # The canonical width is the overwhelmingly common case, and it is
    # called with the single-argument form on purpose: that is the
    # signature the provider stubs in the test suite replace, and
    # changing the arity would silently bypass them.
    if target == EMBEDDING_DIM:
        result = await _try_http_embedding_providers(text)
    else:
        result = await _try_http_embedding_providers(text, width=target)
    if result is not None:
        _embedding_cache_put(text, result, target)
        return result

    return None


def clear_embedding_cache() -> None:
    """Clear the embedding cache."""
    with _embedding_cache_lock:
        _embedding_cache.clear()
    logger.info("Embedding cache cleared")


def get_embedding_system_info() -> dict[str, Any]:
    """Get information about the embedding system.

    Reports the index space and the ranker's space separately, per the
    index-space/ranker contract: the index space describes the stored
    vectors, while the ranker is a separately configurable leg.

    Returns:
        Dict with keys:
        - available: Always True (HTTP providers handle failures gracefully)
        - initialized: Always True (HTTP is stateless)
        - model_dim: Embedding dimension (``EMBEDDING_DIM``)
        - cache_size: Current cache size
        - active_provider: The leg that served the last vector, if any
        - active_dimension: The width of the last served vector, if any
        - index_space: ``provider``, ``model``, ``dimensions``,
          ``space_id`` and ``space_version`` of the stored vector space;
          the id uses the fleet ``provider:model:dimensions`` format
        - ranker: ``provider``, ``model``, ``dimensions``, ``space_id``
          and ``space_version`` of the ranker's space
        - eligible_providers: The legs whose width matches the canonical
          dimension, in chain order
        - skipped_providers: The legs that were skipped, with the reason
        - http_providers: The provider chain behind each leg
    """
    with _embedding_cache_lock:
        cache_size = len(_embedding_cache)
    eligible = _eligible_legs()
    eligible_names = {leg.name for leg in eligible}
    index_space_id = _space_id(
        EMBEDDING_PROVIDER, OPENAI_EMBEDDING_MODEL, EMBEDDING_DIM
    )
    ranker_space_id = _space_id(
        RANKER_EMBEDDING_PROVIDER,
        RANKER_EMBEDDING_MODEL,
        RANKER_EMBEDDING_DIM,
    )
    return {
        "available": True,
        "initialized": True,
        "model_dim": EMBEDDING_DIM,
        "cache_size": cache_size,
        "active_provider": _ACTIVE_LEG,
        "active_dimension": _ACTIVE_DIM,
        "index_space": {
            "provider": EMBEDDING_PROVIDER,
            "model": OPENAI_EMBEDDING_MODEL,
            "dimensions": EMBEDDING_DIM,
            "space_id": index_space_id,
            "space_version": index_space_id,
        },
        "ranker": {
            "provider": RANKER_EMBEDDING_PROVIDER,
            "model": RANKER_EMBEDDING_MODEL,
            "dimensions": RANKER_EMBEDDING_DIM,
            "space_id": ranker_space_id,
            "space_version": ranker_space_id,
        },
        "eligible_providers": [leg.name for leg in eligible],
        "skipped_providers": [
            {"name": leg.name, "width": leg.width, "reason": "width mismatch"}
            for leg in _PROVIDER_LEGS
            if leg.name not in eligible_names
        ],
        "http_providers": {
            "oneiric": "oneiric.observability.embeddings.EmbeddingService",
        },
    }


# Backward-compatibility exports -- ONNX is removed
# These were removed in Phase 5 but are kept as no-op stubs for any
# code that imports them. Remove them when you find usages.
def initialize_embedding_system(
    model_dir: str | None = None,
    allow_download: bool = False,
) -> None:
    """No-op. ONNX embedding removed in Phase 5.

    HTTP providers handle embeddings.
    Kept for backward compatibility -- safe to ignore.
    """
    logger.debug("initialize_embedding_system: ONNX removed, HTTP providers used")


__all__ = [
    "EMBEDDING_DIM",
    "OPENAI_EMBEDDING_DIM",
    "OPENAI_EMBEDDING_MODEL",
    "ProviderLeg",
    "clear_embedding_cache",
    "generate_embedding",
    "get_embedding_system_info",
    "initialize_embedding_system",  # backward compat
    "verify_provider_reachable",
]
