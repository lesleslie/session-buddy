"""End-to-end health-enrichment contract for Session-Buddy.

Phase 1.3 of ``docs/plans/2026-10-09-mcp-health-check-enrichment.md``
(plan §5 task 6). The test pins three contracts:

1. The ``mcp__session-buddy__get_health()`` MCP tool returns the
   canonical ``HealthSnapshot`` envelope (status, checks, reason_codes)
   from ``mcp_common.health.aggregator``.
2. The MCP tool and the ``GET /health`` HTTP route agree on
   feed-state on every call (REQ-HC-003 — disagreement is a bug).
3. Both surfaces return 200 when every feed is healthy, 503 when
   any feed reports a degraded or failed state (REQ-HC-002).

The test lives at the project-root path
``tests/integration/test_health_e2e.py``. The existing flat-layout
test at ``tests/integration/test_health_aggregator_endpoint.py`` is
unaffected.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

    from mcp_common.health.feed import HealthFeedState


def _json_body(response: Any) -> dict[str, object]:
    """Decode a Starlette ``JSONResponse.body`` into a dict."""
    raw = response.body
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return json.loads(bytes(raw))
    if isinstance(raw, str):
        return json.loads(raw)
    if isinstance(raw, dict):
        return raw
    msg = f"unrecognised response body type: {type(raw)!r}"
    raise TypeError(msg)


def _install_signer_snapshot(
    *,
    cycles_total: int,
    errors_total: int,
    ingester_running: bool = True,
) -> Any:
    """Install a synthetic SignerFeedState on the module singleton.

    Bypasses :func:`init_signer_feed_state` (which writes to disk)
    so the test stays hermetic.
    """
    import session_buddy.mcp.signer_feed as signer_feed_mod
    from session_buddy.mcp.signer_feed import SignerFeedState
    from session_buddy.skills_signer import (
        SkillsSigner,
        build_pubkey_manifest,
        generate_keypair,
    )

    keypair = generate_keypair()
    signer = SkillsSigner.from_keypair(keypair)
    state = SignerFeedState(
        manifest=build_pubkey_manifest(keypair),
        signer=signer,
    )
    state.cycles_total = cycles_total
    state.errors_total = errors_total
    state.last_updated_timestamp = 1_000_000.0
    state.last_error_at = None
    signer_feed_mod._signer_feed_state = state
    return state


def _install_publisher_snapshot(
    *,
    cycles_total: int,
    errors_total: int,
    enabled: bool = True,
    init_ok: bool = True,
    entities_count: int = 1,
) -> Any:
    """Install a synthetic BodaiEventsPublisher-shaped mock on tasks_events._publisher.

    The mock is built with ``spec=BodaiEventsPublisher`` so attribute
    names that don't exist on the real class are rejected at setattr
    time. The two attributes the ``/health`` handler reads directly
    are ``enabled`` and ``_init_ok``; the four-feed ``entities_count``,
    ``last_updated_timestamp``, ``cycles_total``, ``errors_total``
    attributes are the wire-level data the snapshot surfaces.
    """
    import session_buddy.mcp.tools.tasks_events as tasks_events_mod
    from session_buddy.mcp.events.bodai_events_publisher import (
        BodaiEventsPublisher,
    )

    publisher = MagicMock(spec=BodaiEventsPublisher)
    publisher.entities_count = entities_count
    publisher.cycles_total = cycles_total
    publisher.errors_total = errors_total
    publisher.last_updated_timestamp = 1_000_000.0
    publisher.enabled = enabled
    publisher._init_ok = init_ok
    tasks_events_mod._publisher = publisher
    return publisher


def _clear_signer() -> None:
    """Reset the signer singleton (test cleanup)."""
    import session_buddy.mcp.signer_feed as signer_feed_mod

    signer_feed_mod._signer_feed_state = None


def _clear_publisher() -> None:
    """Reset the bodai_events publisher slot (test cleanup)."""
    import session_buddy.mcp.tools.tasks_events as tasks_events_mod

    tasks_events_mod._publisher = None


def _install_embedding_snapshot() -> Any:
    """Install a healthy EmbeddingFeedState on the module singleton.

    The pre-existing tests here pin the signer and bodai_events feeds; a
    healthy embedding feed keeps the three-feed aggregate localize-able to
    those feeds. Embedding-specific failure cases live in the dedicated
    embedding health test module.
    """
    import session_buddy.mcp.embedding_feed as embedding_feed_mod
    from session_buddy.mcp.embedding_feed import EmbeddingFeedState
    from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM
    from session_buddy.reflection.embeddings import get_embedding_system_info

    state = EmbeddingFeedState(
        info=get_embedding_system_info(),
        reachable=True,
        provider="test_stub",
        width=DEFAULT_EMBEDDING_DIM,
    )
    state.record_cycle()
    embedding_feed_mod._embedding_feed_state = state
    return state


def _clear_embedding() -> None:
    """Reset the embedding feed singleton (test cleanup)."""
    from session_buddy.mcp.embedding_feed import reset_embedding_feed_state

    reset_embedding_feed_state()


@pytest.fixture(autouse=True)
def _reset_singletons() -> Generator[None, None, None]:
    """Each test starts with deterministic feed slots."""
    _clear_signer()
    _clear_publisher()
    _clear_embedding()
    _install_embedding_snapshot()
    yield
    _clear_signer()
    _clear_publisher()
    _clear_embedding()


@pytest.fixture()
def halflife() -> Generator[int, None, None]:
    """Pin the halflife to 60s for the test suite.

    The Phase 1.3 default is 60s; the env-var override
    (``HEALTH_FEED_HALFLIFE_SECONDS``) still wins if set. The test
    asserts the override path, not the default, because the
    contract is "per-adopter override to 60s per this plan".
    """
    prior = os.environ.pop("HEALTH_FEED_HALFLIFE_SECONDS", None)
    os.environ["HEALTH_FEED_HALFLIFE_SECONDS"] = "60"
    try:
        yield 60
    finally:
        if prior is None:
            os.environ.pop("HEALTH_FEED_HALFLIFE_SECONDS", None)
        else:
            os.environ["HEALTH_FEED_HALFLIFE_SECONDS"] = prior


class TestGetHealthTool:
    """The new ``mcp__session-buddy__get_health()`` tool.

    Routes through :func:`_build_health_snapshot` and returns the
    canonical ``HealthSnapshot`` envelope from
    ``mcp_common.health.aggregator``.
    """

    async def test_returns_canonical_envelope_when_all_feeds_healthy(
        self,
        halflife: int,
    ) -> None:
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        body = await so.get_health()
        assert body["status"] == "healthy"
        assert body["service"] == "session-buddy"
        assert body["status_code"] == 200

        checks = body["checks"]
        assert isinstance(checks, dict)
        assert "skills_signer" in checks
        assert "bodai_events" in checks

        # Per-feed check shape mirrors what the HTTP route emits.
        signer_check = checks["skills_signer"]
        assert signer_check["status"] == "healthy"
        assert signer_check["ok"] is True
        assert signer_check["cycles_total"] == 10
        assert signer_check["errors_total"] == 0

        publisher_check = checks["bodai_events"]
        assert publisher_check["status"] == "healthy"
        assert publisher_check["ok"] is True
        assert publisher_check["cycles_total"] == 10

    async def test_returns_503_on_degraded_when_publisher_failing(
        self,
        halflife: int,
    ) -> None:
        """Per plan §5 task 6: 503 when a stub feed reports broken state.

        A broken ingester is modelled by ``enabled=True`` but
        ``_init_ok=False`` (transport never came up) with
        ``entities_count=0``. The ``/health`` handler reads
        ``ingester_running = enabled and _init_ok``; that boolean
        drives the aggregator's ``is_healthy`` predicate, which
        returns FAILED for a dead producer with no data. The
        synthetic ``status_code`` on the body is 503.
        """
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        # Transport never came up: _init_ok=False, no entities,
        # never cycled → FAILED via the "producer dead and no data"
        # branch in ``is_healthy`` (``mcp_common.health.feed``).
        _install_publisher_snapshot(
            cycles_total=0,
            errors_total=0,
            entities_count=0,
            enabled=True,
            init_ok=False,
        )

        body = await so.get_health()
        assert body["status"] in ("degraded", "failed")
        assert body["status_code"] == 503

        publisher_check = body["checks"]["bodai_events"]
        assert publisher_check["ok"] is False
        assert publisher_check["status"] in ("degraded", "failed")

    async def test_returns_failed_when_signer_lifespan_not_run(
        self,
        halflife: int,
    ) -> None:
        """When the signer singleton is None, the feed reports FAILED."""
        from session_buddy import server_optimized as so

        # _reset_singletons already cleared the signer; install a
        # healthy publisher so the only failing feed is the signer.
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        body = await so.get_health()
        assert body["status"] == "failed"
        assert body["status_code"] == 503
        assert body["checks"]["skills_signer"]["ok"] is False
        assert body["checks"]["skills_signer"].get("error") == (
            "not initialized; awaiting lifespan"
        )

    async def test_envelope_matches_canonical_health_snapshot(
        self,
        halflife: int,
    ) -> None:
        """The body shape matches the canonical HealthSnapshot from mcp-common.

        Per ``mcp-common/mcp_common/health/aggregator.py:33-46``, the
        canonical envelope is::

            {
                "status": StatusValue,
                "checks": {feed_name: {status, healthy, reason_codes}},
                "reason_codes": list[ReasonCode],
            }

        Session-Buddy extends the envelope with the legacy
        ``key_count``/``pubkeys`` manifest fields (Phase 1.5) and
        the ``_aggregate`` summary; both additions are documented
        in the plan and predate Phase 1.3.
        """
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        body = await so.get_health()
        assert body["status"] in ("healthy", "warming_up", "degraded", "failed")
        assert isinstance(body["checks"], dict)
        assert "skills_signer" in body["checks"]
        assert "bodai_events" in body["checks"]

        # Reason codes are always a list of strings (StatusValue
        # members are str-Enum so ``.value`` is the JSON string).
        aggregate = body["checks"]["_aggregate"]
        assert isinstance(aggregate["reason_codes"], list)
        for code in aggregate["reason_codes"]:
            assert isinstance(code, str)
        # The halflife round-trips through ``_aggregate`` so the
        # operator can see which window the verdict was computed
        # against.
        assert aggregate["halflife_seconds"] == halflife


class TestGetHealthMatchesHttpRoute:
    """REQ-HC-003: ``get_health()`` MCP tool and ``/health`` HTTP route agree.

    Both surfaces call :func:`_build_health_snapshot` and translate
    the canonical ``StatusValue`` to the same wire code. The two
    responses are byte-for-byte equal modulo the synthetic
    ``status_code`` field that the MCP tool appends.
    """

    async def test_agree_on_healthy_state(self, halflife: int) -> None:
        from starlette.responses import JSONResponse

        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        tool_body = await so.get_health()
        tool_status_code = tool_body.pop("status_code")

        # Re-run the route handler in-process. We do not need the
        # request object (the handler ignores it) but the signature
        # requires one.
        route_response: JSONResponse = await so.health_check(request=None)
        route_body = _json_body(route_response)

        # The tool_annotations feed stamps each probe with its own
        # ``last_updated_timestamp``; drop it so the two snapshots taken
        # microseconds apart compare on feed state.
        for surface in (tool_body, route_body):
            surface["checks"]["tool_annotations"].pop("last_updated_timestamp", None)

        # The HTTP body omits the synthetic status_code field; the
        # MCP body carries it. After popping, the dicts must match.
        assert tool_body == route_body
        assert tool_status_code == route_response.status_code
        assert tool_status_code == 200

    async def test_agree_on_failed_state(self, halflife: int) -> None:
        from session_buddy import server_optimized as so

        # Signer singleton stays None (autouse fixture clears it);
        # publisher is healthy so the only failure is the signer.
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        tool_body = await so.get_health()
        tool_status_code = tool_body.pop("status_code")

        route_response = await so.health_check(request=None)
        route_body = _json_body(route_response)

        for surface in (tool_body, route_body):
            surface["checks"]["tool_annotations"].pop("last_updated_timestamp", None)

        assert tool_body == route_body
        assert tool_status_code == route_response.status_code
        assert tool_status_code == 503
        assert tool_body["status"] == "failed"


class TestHealthFeedHalflifeOverride:
    """The halflife is operator-tunable via ``HEALTH_FEED_HALFLIFE_SECONDS``."""

    async def test_halflife_from_env_propagates_to_aggregate(
        self,
    ) -> None:
        prior = os.environ.pop("HEALTH_FEED_HALFLIFE_SECONDS", None)
        os.environ["HEALTH_FEED_HALFLIFE_SECONDS"] = "120"
        try:
            from session_buddy import server_optimized as so

            _install_signer_snapshot(cycles_total=10, errors_total=0)
            _install_publisher_snapshot(cycles_total=10, errors_total=0)

            body = await so.get_health()
            assert body["checks"]["_aggregate"]["halflife_seconds"] == 120
        finally:
            if prior is None:
                os.environ.pop("HEALTH_FEED_HALFLIFE_SECONDS", None)
            else:
                os.environ["HEALTH_FEED_HALFLIFE_SECONDS"] = prior

    async def test_default_halflife_is_60s(self) -> None:
        """The Phase 1.3 default is 60s (overrides mcp-common's 300s)."""
        prior = os.environ.pop("HEALTH_FEED_HALFLIFE_SECONDS", None)
        try:
            from session_buddy import server_optimized as so

            assert so.DEFAULT_HEALTH_FEED_HALFLIFE_SECONDS == 60

            _install_signer_snapshot(cycles_total=10, errors_total=0)
            _install_publisher_snapshot(cycles_total=10, errors_total=0)

            body = await so.get_health()
            assert body["checks"]["_aggregate"]["halflife_seconds"] == 60
        finally:
            if prior is not None:
                os.environ["HEALTH_FEED_HALFLIFE_SECONDS"] = prior


_ANNOTATION_HINTS: dict[str, bool] = {
    "read_only_hint": True,
    "destructive_hint": False,
    "idempotent_hint": True,
    "open_world_hint": False,
}


def _served_tool(name: str, *, annotated: bool) -> Any:
    """A tool object as ``tools/list`` carries it, annotated or bare."""
    annotations = SimpleNamespace(**_ANNOTATION_HINTS) if annotated else None
    return SimpleNamespace(name=name, annotations=annotations)


def _stable_feed(check: dict[str, Any]) -> dict[str, Any]:
    """Drop the point-in-time timestamp so two calls can be compared."""
    return {
        key: value for key, value in check.items() if key != "last_updated_timestamp"
    }


class TestToolAnnotationsHealthFeed:
    """The ``tool_annotations`` feed (mcp-common 0.41.0, REQ-FLEETMEM-004)."""

    async def test_healthy_when_every_tool_is_annotated(
        self, halflife: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """All served tools annotated → healthy entry with full coverage."""
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        async def _list_tools(*_args: Any, **_kwargs: Any) -> list[Any]:
            return [
                _served_tool("session_buddy_get_health", annotated=True),
                _served_tool("session_buddy_list_sessions", annotated=True),
            ]

        monkeypatch.setattr(so.mcp, "list_tools", _list_tools)

        body = await so.get_health()
        check = body["checks"]["tool_annotations"]

        assert check["status"] == "healthy"
        assert check["ok"] is True
        assert check["healthy"] is True
        assert check["annotated_count"] == check["total_count"] == 2
        assert check["missing_count"] == 0
        assert check["reason_codes"] == []
        assert check["feed"] == "tool_annotations"
        assert check["source"] == (
            "mcp_common.health.tool_annotations.collect_tool_annotations_health"
        )
        for field in (
            "entities_count",
            "last_updated_timestamp",
            "cycles_total",
            "errors_total",
        ):
            assert field in check
        assert body["status"] == "healthy"
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is True

    async def test_degraded_when_a_tool_is_unannotated(
        self, halflife: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """One unannotated tool → degraded entry with a non-zero missing count."""
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        async def _list_tools(*_args: Any, **_kwargs: Any) -> list[Any]:
            return [
                _served_tool("session_buddy_get_health", annotated=True),
                _served_tool("session_buddy_unannotated", annotated=False),
            ]

        monkeypatch.setattr(so.mcp, "list_tools", _list_tools)

        body = await so.get_health()
        check = body["checks"]["tool_annotations"]

        assert check["ok"] is False
        assert check["status"] == "degraded"
        assert check["healthy"] is False
        assert check["missing_count"] == 1
        assert check["missing_count"] > 0
        assert check["annotated_count"] == 1
        assert check["total_count"] == 2
        assert check["reason_codes"]
        assert check["errors_total"] == 1
        assert body["status"] == "degraded"
        assert body["status_code"] == 503
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is False
        assert body["checks"]["_aggregate"]["status"] == "degraded"

    async def test_listing_failure_degrades_entry_without_breaking_health(
        self, halflife: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A tools/list failure records degraded instead of raising."""
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        async def _failing_list_tools(*_args: Any, **_kwargs: Any) -> list[Any]:
            msg = "tools/list unavailable"
            raise RuntimeError(msg)

        monkeypatch.setattr(so.mcp, "list_tools", _failing_list_tools)

        body = await so.get_health()
        check = body["checks"]["tool_annotations"]

        assert check["ok"] is False
        assert check["status"] == "degraded"
        assert check["healthy"] is False
        assert check["reason_codes"] == ["tool_listing_failed"]
        assert check["feed"] == "tool_annotations"
        assert check["source"]
        assert body["status_code"] == 503

    async def test_missing_annotation_increments_counter(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The ``mcp_common.tool.annotation_missing`` counter records misses."""
        from session_buddy import server_optimized as so
        from session_buddy.mcp.metrics import get_metrics

        async def _list_tools(*_args: Any, **_kwargs: Any) -> list[Any]:
            return [_served_tool("session_buddy_unannotated", annotated=False)]

        monkeypatch.setattr(so.mcp, "list_tools", _list_tools)
        registry = get_metrics().registry
        labels = {"repo": "session-buddy"}
        before = (
            registry.get_sample_value(
                "mcp_common_tool_annotation_missing_total", labels
            )
            or 0.0
        )

        await so._tool_annotations_check(so.mcp)

        after = registry.get_sample_value(
            "mcp_common_tool_annotation_missing_total", labels
        )
        assert after is not None
        assert after > before

    async def test_entry_agrees_between_http_and_mcp(
        self, halflife: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """An unannotated tool degrades both surfaces identically."""
        from session_buddy import server_optimized as so

        _install_signer_snapshot(cycles_total=10, errors_total=0)
        _install_publisher_snapshot(cycles_total=10, errors_total=0)

        async def _list_tools(*_args: Any, **_kwargs: Any) -> list[Any]:
            return [_served_tool("session_buddy_unannotated", annotated=False)]

        monkeypatch.setattr(so.mcp, "list_tools", _list_tools)

        tool_body = await so.get_health()
        tool_status_code = tool_body.pop("status_code")
        route_response = await so.health_check(request=None)
        route_body = _json_body(route_response)

        http_check = route_body["checks"]["tool_annotations"]
        mcp_check = tool_body["checks"]["tool_annotations"]
        assert http_check["status"] == "degraded"
        assert http_check["missing_count"] > 0
        assert http_check["reason_codes"]
        assert _stable_feed(mcp_check) == _stable_feed(http_check)
        assert tool_status_code == route_response.status_code == 503
        assert tool_body["status"] == route_body["status"]
