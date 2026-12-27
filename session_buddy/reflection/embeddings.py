"""Embedding generation for semantic search via HTTP providers.

The provider is selected from a **width-aware chain**. Every leg of the
chain declares the width of the vectors it produces, and only a leg whose
width matches the canonical dimension is eligible. The chain tries the
eligible legs in order and returns the first vector that comes back.

Width matters because the DuckDB embedding columns are fixed-size ARRAY
columns (``FLOAT[1024]``). A vector of the wrong width cannot be bound
into one, and the width cannot be negotiated at runtime -- DuckDB
refuses to widen an existing column ("Cannot cast array of size 4096 to
array of size 1024").

The legs, in priority order:

1. ``openai_direct``  -- api.openai.com, serving the fleet-standard
   ``text-embedding-3-large`` shortened to the canonical width via its
   ``dimensions`` parameter. This is the only eligible leg at the fleet
   width. The former Bifrost gateway leg is retired and the ``llama_embed``
   leg was removed because it served a different vector space.
2. ``llama_server``   -- the chat llama.cpp server (4096 dims for the
   Qwen3-8B model this host runs), skipped because its width differs.

The last leg is **not deleted**; it is skipped because its width does not
match. Change the canonical width and it becomes eligible again with no
code change.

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
from oneiric.routing import load_catalogue

from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM

logger = logging.getLogger(__name__)

# The provider's vector width. This must track the canonical dimension: the
# DuckDB ``FLOAT[N]`` columns and the adapter's ``embedding_dim`` are bound
# to it, and binding a wrong-width vector cannot be bound into a
# fixed-size ARRAY at all (see ``session_buddy.memory.embedding_dim``).
EMBEDDING_DIM = DEFAULT_EMBEDDING_DIM

# Read timeout for a single embedding request. With the request serialised by
# the semaphore below, the server serves it immediately, so this only has to
# cover one request's actual service time.
EMBEDDING_HTTP_TIMEOUT_S = 60.0

#: Width of the vectors served by the chat llama-server. The model this
#: host runs (Qwen3-8B) produces 4096-dim embeddings, which is *not* the
#: canonical width -- so this leg is skipped rather than silently
#: producing vectors the DuckDB columns would reject. Override with
#: ``LLAMA_SERVER_EMBEDDING_DIM`` when a differently-sized local model is
#: installed.
LLAMA_SERVER_EMBEDDING_DIM = int(
    os.environ.get("LLAMA_SERVER_EMBEDDING_DIM", "4096") or "4096"
)

#: Width of the vectors served by OpenAI's ``text-embedding-3-large``.
#: The model is Matryoshka-trained, so its ``dimensions`` parameter
#: shortens it to any width -- which is what lets the cloud leg match the
#: column whatever width the column happens to use. Bound to the canonical
#: constant so there is one source of truth for the width.
OPENAI_EMBEDDING_DIM = DEFAULT_EMBEDDING_DIM

# HTTP provider URLs.
#
# llama-server: the fleet convention is the ``LLAMA_SERVER_URL`` env var.
# ``MAHAVISHNU__LLAMA_SERVER_URL`` is honoured first because it is what
# this module has always read, and a change of precedence would silently
# move an operator's endpoint.
_LLAMA_SERVER_BASE = os.environ.get(
    "MAHAVISHNU__LLAMA_SERVER_URL",
    os.environ.get("LLAMA_SERVER_URL", ""),
)
def _catalogue_openai_base() -> str:
    """Return the routing catalogue's OpenAI base URL."""
    try:
        catalogue = load_catalogue()
    except Exception:  # noqa: BLE001 - keep import healthy if catalogue is unavailable
        return ""
    provider = next((p for p in catalogue.providers if p.name == "openai"), None)
    return str(provider.base_url) if provider and provider.base_url else ""

#: The direct OpenAI endpoint, used when a key is present.
_OPENAI_BASE = _catalogue_openai_base()
EMBEDDING_PROVIDER = "openai"
OPENAI_EMBEDDING_MODEL = os.environ.get(
    "OPENAI_EMBEDDING_MODEL", FLEET_EMBEDDING_MODEL
)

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


def _get_llama_server_url() -> str:
    """Compute full llama-server URL, stripping trailing /embeddings if present."""
    base = _LLAMA_SERVER_BASE.rstrip("/")
    if base.endswith(("/embeddings", "/v1/embeddings")):
        base = base.rsplit("/embeddings", 1)[0]
    return f"{base}/embeddings"


def _get_openai_url() -> str:
    """Compute the direct OpenAI embeddings URL."""
    return f"{_OPENAI_BASE}/embeddings"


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


def _resolve_openai_key() -> str | None:
    """Return the direct OpenAI credential, if one is configured."""
    return _resolve_secret("OPENAI_API_KEY")


# The llama-server runs with a single slot (``n_parallel`` defaults to 1), so
# concurrent requests queue *server-side* and each one waits behind the
# previous. A client-side semaphore serialises them instead: every request is
# served promptly rather than queueing past the read timeout, which used to
# drop the vector silently.
#
# The semaphore is per event loop: the server entry point uses one
# ``asyncio.run`` for the whole process, but a few standalone call sites spin
# their own loop, and an ``asyncio.Semaphore`` is bound to the loop it was
# first awaited on.
_EMBEDDING_SEMAPHORES: dict[asyncio.AbstractEventLoop, asyncio.Semaphore] = {}


def _embedding_semaphore() -> asyncio.Semaphore:
    """Return the semaphore that serialises embedding requests for this loop."""
    loop = asyncio.get_running_loop()
    semaphore = _EMBEDDING_SEMAPHORES.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(1)
        _EMBEDDING_SEMAPHORES[loop] = semaphore
    return semaphore


def _extract_embedding(payload: Any) -> list[float] | None:
    """Pull the vector out of an OpenAI-compatible embeddings response.

    Args:
        payload: The decoded JSON body.

    Returns:
        The vector, or ``None`` when the body has no usable one.
    """
    if not isinstance(payload, dict) or "data" not in payload:
        return None
    data = payload["data"]
    if not isinstance(data, list) or not data:
        return None
    first = data[0]
    if not isinstance(first, dict):
        return None
    vector = first.get("embedding")
    if (
        vector
        and isinstance(vector, list)
        and all(isinstance(x, (int, float)) for x in vector)
    ):
        return vector
    return None


async def _post_embeddings(
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
) -> list[float] | None:
    """POST an OpenAI-compatible embeddings request and decode the vector.

    Args:
        url: The embeddings endpoint.
        body: The request body.
        headers: Extra headers (credentials).

    Returns:
        The vector, or ``None`` when the request failed or the body carried
        no usable vector.
    """
    import httpx2 as httpx

    try:
        async with (
            _embedding_semaphore(),
            httpx.AsyncClient(
                timeout=httpx.Timeout(EMBEDDING_HTTP_TIMEOUT_S, connect=5.0)
            ) as client,
        ):
            resp = await client.post(url, json=body, headers=headers)
            if resp.status_code != 200:
                logger.warning(
                    "embedding request to %s returned HTTP %s", url, resp.status_code
                )
                return None
            return _extract_embedding(resp.json())
    except Exception as e:  # noqa: BLE001 - embedding probe: any HTTP/JSON/network failure is logged and yields None so the next provider can be tried
        logger.warning(f"embedding request to {url} failed: {e}")
        return None


async def _try_openai_direct(text: str) -> list[float] | None:
    """Try OpenAI directly, when a key is configured."""
    key = _resolve_openai_key()
    if not key:
        return None
    return await _post_embeddings(
        _get_openai_url(),
        {
            "model": OPENAI_EMBEDDING_MODEL,
            "input": [text],
            "dimensions": OPENAI_EMBEDDING_DIM,
        },
        {"Authorization": f"Bearer {key}"},
    )


async def _try_llama_server(text: str) -> list[float] | None:
    """Try the chat llama-server embedding endpoint."""
    return await _post_embeddings(
        _get_llama_server_url(),
        {"input": [text]},
        {},
    )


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


#: The chain, in priority order. ``llama_server`` stays declared at its
#: true 4096 so it is skipped at the canonical width; there is no mock leg.
_PROVIDER_LEGS: tuple[ProviderLeg, ...] = (
    ProviderLeg("openai_direct", OPENAI_EMBEDDING_DIM, _try_openai_direct),
    ProviderLeg("llama_server", LLAMA_SERVER_EMBEDDING_DIM, _try_llama_server),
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
        - http_providers: The URLs the chain may call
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
            "openai_direct": _get_openai_url(),
            "llama_server": _get_llama_server_url(),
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
