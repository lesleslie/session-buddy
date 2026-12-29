"""Tests for the hard embedding startup gate and embedding health feed.

Covers fleet standard §3.5:
- ``session_lifecycle`` calls ``verify_provider_reachable()`` pre-yield and
  aborts startup on failure (deliberate exception to the surrounding
  swallow-everything pattern), with an actionable message naming the
  required width.
- ``/health`` includes an ``embedding`` feed alongside ``skills_signer``
  and ``bodai_events``, reports the index space and ranker separately,
  and surfaces missing/failed providers as failures rather than a green
  empty feed.
- The embedding-system info MCP tool is registered and returns the same
  index-space/ranker shape.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from session_buddy import server_optimized as so
from session_buddy.mcp import embedding_feed as embedding_feed_mod
from session_buddy.mcp.embedding_feed import (
    EmbeddingFeedState,
    get_embedding_feed_state,
    init_embedding_feed_state,
    record_embedding_gate_failure,
    reset_embedding_feed_state,
)
from session_buddy.memory.embedding_dim import DEFAULT_EMBEDDING_DIM


def _fake_system_info() -> dict[str, Any]:
    """A system-info report with a ranker in a distinct space from the index."""
    return {
        "available": True,
        "initialized": True,
        "model_dim": DEFAULT_EMBEDDING_DIM,
        "cache_size": 0,
        "active_provider": "openai_direct",
        "active_dimension": DEFAULT_EMBEDDING_DIM,
        "index_space": {
            "provider": "openai",
            "model": "text-embedding-3-large",
            "dimensions": DEFAULT_EMBEDDING_DIM,
            "space_id": f"openai:text-embedding-3-large:{DEFAULT_EMBEDDING_DIM}",
            "space_version": f"openai:text-embedding-3-large:{DEFAULT_EMBEDDING_DIM}",
        },
        "ranker": {
            "provider": "hosted",
            "model": "cross-encoder-v1",
            "dimensions": DEFAULT_EMBEDDING_DIM,
            "space_id": f"hosted:cross-encoder-v1:{DEFAULT_EMBEDDING_DIM}",
            "space_version": f"hosted:cross-encoder-v1:{DEFAULT_EMBEDDING_DIM}",
        },
        "eligible_providers": ["openai_direct"],
        "skipped_providers": [
            {"name": "llama_server", "width": 4096, "reason": "width mismatch"}
        ],
        "http_providers": {
            "openai_direct": "https://api.openai.com/v1/embeddings",
            "llama_server": "http://localhost:8081/v1/embeddings",
        },
    }


@pytest.fixture(autouse=True)
def _fake_embedding_info(monkeypatch: pytest.MonkeyPatch):
    """Keep every embedding info read deterministic and network-free."""
    monkeypatch.setattr(
        embedding_feed_mod,
        "get_embedding_system_info",
        lambda: _fake_system_info(),
    )
    reset_embedding_feed_state()
    yield
    reset_embedding_feed_state()


def _install_signer_healthy() -> None:
    """Install a healthy signer feed state without touching disk."""
    import session_buddy.mcp.signer_feed as signer_feed_mod
    from session_buddy.mcp.signer_feed import SignerFeedState
    from session_buddy.skills_signer import (
        SkillsSigner,
        build_pubkey_manifest,
        generate_keypair,
    )

    keypair = generate_keypair()
    state = SignerFeedState(
        manifest=build_pubkey_manifest(keypair),
        signer=SkillsSigner.from_keypair(keypair),
    )
    state.record_cycle()
    signer_feed_mod._signer_feed_state = state


def _install_publisher_healthy() -> None:
    """Install a healthy bodai_events publisher-shaped mock."""
    from session_buddy.mcp.events.bodai_events_publisher import (
        BodaiEventsPublisher,
    )
    from session_buddy.mcp.tools import tasks_events

    publisher = MagicMock(spec=BodaiEventsPublisher)
    publisher.entities_count = 1
    publisher.cycles_total = 1
    publisher.errors_total = 0
    publisher.last_updated_timestamp = 1_000_000.0
    publisher.enabled = True
    publisher._init_ok = True
    tasks_events._publisher = publisher


def _clear_signers_and_publisher() -> None:
    """Reset the other feed singletons."""
    import session_buddy.mcp.signer_feed as signer_feed_mod
    from session_buddy.mcp.tools import tasks_events

    signer_feed_mod._signer_feed_state = None
    tasks_events._publisher = None


def _install_healthy_embedding() -> EmbeddingFeedState:
    """Install a reachable embedding feed state and return it."""
    state = EmbeddingFeedState(
        info=_fake_system_info(),
        reachable=True,
        provider="openai_direct",
        width=DEFAULT_EMBEDDING_DIM,
    )
    state.record_cycle()
    embedding_feed_mod._embedding_feed_state = state
    return state


class TestEmbeddingFeedState:
    """Direct state transitions for the lifespan-owned embedding feed."""

    def test_init_reports_healthy_with_separate_index_and_ranker(self) -> None:
        state = init_embedding_feed_state(
            provider="openai_direct", width=DEFAULT_EMBEDDING_DIM
        )

        assert state.reachable is True
        assert state.is_ok() is True
        assert state.cycles_total == 1
        assert state.errors_total == 0
        payload = state.as_dict()
        assert payload["ok"] is True
        assert payload["active_provider"] == "openai_direct"
        assert payload["active_dimension"] == DEFAULT_EMBEDDING_DIM
        assert payload["index_space"]["model"] == "text-embedding-3-large"
        assert payload["ranker"]["model"] == "cross-encoder-v1"
        assert payload["index_space"]["space_id"] != payload["ranker"]["space_id"]
        assert payload["skipped_providers"][0]["name"] == "llama_server"

    def test_init_rejects_wrong_width(self) -> None:
        state = init_embedding_feed_state(provider="openai_direct", width=768)

        assert state.reachable is False
        assert state.is_ok() is False
        assert state.errors_total == 1
        assert state.last_error is not None
        assert "required width 1024" in state.last_error

    def test_gate_failure_records_unreachable_state(self) -> None:
        state = record_embedding_gate_failure(
            "no real embedding provider reachable; required width 1024"
        )

        assert get_embedding_feed_state() is state
        assert state.reachable is False
        assert state.is_ok() is False
        assert state.errors_total == 1
        assert state.last_error == (
            "no real embedding provider reachable; required width 1024"
        )


class TestEmbeddingHealthFeed:
    """/health surfaces healthy, degraded, failed, and missing embedding feeds."""

    def setup_method(self) -> None:
        _clear_signers_and_publisher()
        _install_signer_healthy()
        _install_publisher_healthy()

    def teardown_method(self) -> None:
        _clear_signers_and_publisher()
        reset_embedding_feed_state()

    async def test_healthy_embedding_feed_reports_healthy_rollup(self) -> None:
        _install_healthy_embedding()

        body = await so.get_health()

        assert body["status"] == "healthy"
        assert body["status_code"] == 200
        embedding = body["checks"]["embedding"]
        assert embedding["ok"] is True
        assert embedding["status"] == "healthy"
        assert embedding["entities_count"] == 1
        assert embedding["last_updated_timestamp"] is not None
        assert embedding["cycles_total"] == 1
        assert embedding["errors_total"] == 0
        assert embedding["index_space"]["space_id"] == (
            f"openai:text-embedding-3-large:{DEFAULT_EMBEDDING_DIM}"
        )
        assert embedding["ranker"]["space_id"] == (
            f"hosted:cross-encoder-v1:{DEFAULT_EMBEDDING_DIM}"
        )
        assert embedding["active_provider"] == "openai_direct"
        assert embedding["active_dimension"] == DEFAULT_EMBEDDING_DIM
        assert embedding["skipped_providers"] == [
            {"name": "llama_server", "width": 4096, "reason": "width mismatch"}
        ]
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is True

    async def test_recent_embedding_error_reports_degraded(self) -> None:
        state = _install_healthy_embedding()
        state.record_error("embedding request failed")

        body = await so.get_health()

        embedding = body["checks"]["embedding"]
        assert embedding["ok"] is False
        assert embedding["status"] == "degraded"
        assert embedding["errors_total"] == 1
        assert body["status"] == "degraded"
        assert body["status_code"] == 503
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is False

    async def test_failed_gate_reports_failed_embedding_feed(self) -> None:
        record_embedding_gate_failure(
            "no real embedding provider reachable; required width 1024"
        )

        body = await so.get_health()

        embedding = body["checks"]["embedding"]
        assert embedding["ok"] is False
        assert embedding["status"] == "failed"
        assert embedding["entities_count"] == 0
        assert embedding["reachable"] is False
        assert "no real embedding provider reachable" in embedding["error"]
        assert body["status"] == "failed"
        assert body["status_code"] == 503
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is False

    async def test_missing_embedding_state_is_not_a_green_empty_feed(self) -> None:
        body = await so.get_health()

        embedding = body["checks"]["embedding"]
        assert embedding["ok"] is False
        assert embedding["status"] == "failed"
        assert embedding["entities_count"] == 0
        assert embedding["error"] == "not initialized; awaiting lifespan"
        assert embedding["reachable"] is False
        assert body["status"] == "failed"
        assert body["status_code"] == 503
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is False

    async def test_http_health_route_matches_tool_rollup(self) -> None:
        body = await so.get_health()
        tool_status_code = body.pop("status_code")
        route_response = await so.health_check(None)

        import json

        route_body = json.loads(route_response.body)
        assert tool_status_code == route_response.status_code == 503
        # The tool_annotations feed stamps each probe with its own
        # timestamp; drop it so the two snapshots compare on feed state.
        for surface in (body, route_body):
            surface["checks"]["tool_annotations"].pop("last_updated_timestamp", None)
        assert body == route_body


class TestStartupGateLifespan:
    """``session_lifecycle`` runs the embedding gate before yielding."""

    @pytest.fixture
    def stubbed_lifespan(self, monkeypatch: pytest.MonkeyPatch, tmp_path):
        """Drive the lifespan with every non-gate side effect stubbed."""
        monkeypatch.chdir(tmp_path)

        from session_buddy import settings as settings_mod
        from session_buddy.mcp.events.bodai_events_publisher import (
            BodaiEventsPublisher,
        )

        class _StubBodaiEvents:
            stream = "bodai:events"
            consumer_group = "bodai-default"
            enabled = False

        class _StubTaskMetadata:
            enabled = False
            path = tmp_path / "tasks_metadata.sqlite"

        class _StubSession:
            auto_checkpoint_interval = 0
            midpoint_commit_interval_s = 0
            midpoint_commits_enabled = False
            midpoint_commit_min_quality_delta = 10

        class _StubSettings:
            bodai_events = _StubBodaiEvents()
            task_metadata = _StubTaskMetadata()
            session = _StubSession()

        monkeypatch.setattr(settings_mod, "get_settings", lambda: _StubSettings())

        fake_publisher = MagicMock(spec=BodaiEventsPublisher)
        fake_publisher.entities_count = 0
        fake_publisher.cycles_total = 0
        fake_publisher.errors_total = 0
        fake_publisher.last_updated_timestamp = None
        fake_publisher.enabled = False
        fake_publisher._init_ok = True
        fake_publisher.init = AsyncMock(return_value=None)
        fake_publisher.publish_heartbeat = AsyncMock(return_value=None)
        monkeypatch.setattr(
            "session_buddy.mcp.events.bodai_events_publisher.BodaiEventsPublisher",
            lambda **_kwargs: fake_publisher,
        )

        monkeypatch.setattr(
            "session_buddy.mcp.signer_feed.init_signer_feed_state",
            _install_signer_healthy,
        )
        monkeypatch.setattr(
            so,
            "lifecycle_manager",
            MagicMock(
                drain_pending_markers=AsyncMock(),
                end_session=AsyncMock(return_value={"success": True}),
            ),
        )
        monkeypatch.setattr(so, "is_git_repository", lambda _path: False)
        monkeypatch.setattr(so, "_delayed_session_init", AsyncMock())
        monkeypatch.setattr(so, "_report_runtime_to_oneiric", AsyncMock())

        async def _no_loop(_settings):
            return None

        monkeypatch.setattr(
            "session_buddy.mcp.autocheckpoint_lifespan.start_autocheckpoint_loop",
            _no_loop,
        )

        original_publisher = so_tasks_events()._publisher
        try:
            yield
        finally:
            so_tasks_events()._publisher = original_publisher
            _clear_signers_and_publisher()

    async def test_gate_success_initializes_feed_before_yield(
        self, stubbed_lifespan: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from session_buddy.reflection import embeddings

        verify = AsyncMock(
            return_value={
                "provider": "openai_direct",
                "width": DEFAULT_EMBEDDING_DIM,
            }
        )
        monkeypatch.setattr(embeddings, "verify_provider_reachable", verify)

        reached_yield = False
        async with so.session_lifecycle(MagicMock()):
            reached_yield = True
            state = get_embedding_feed_state()
            assert state is not None
            assert state.reachable is True
            assert state.provider == "openai_direct"
            assert state.width == DEFAULT_EMBEDDING_DIM
            assert state.is_ok() is True
            assert state.cycles_total == 1

        await asyncio.sleep(0)
        assert reached_yield is True
        verify.assert_awaited_once_with()

    async def test_gate_failure_aborts_before_yield_and_names_width(
        self, stubbed_lifespan: None, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from session_buddy.reflection import embeddings

        monkeypatch.setattr(
            embeddings,
            "verify_provider_reachable",
            AsyncMock(side_effect=RuntimeError("connection refused")),
        )

        reached_yield = False
        with pytest.raises(RuntimeError) as exc_info:
            async with so.session_lifecycle(MagicMock()):
                reached_yield = True

        assert reached_yield is False
        message = str(exc_info.value)
        assert "no real embedding provider reachable" in message
        assert f"required width {DEFAULT_EMBEDDING_DIM}" in message
        assert "required width 1024" in message

        state = get_embedding_feed_state()
        assert state is not None
        assert state.reachable is False
        assert state.errors_total == 1

        body = await so._build_health_snapshot()
        assert body["checks"]["embedding"]["status"] == "failed"
        assert body["checks"]["_aggregate"]["data_feeds_ok"] is False
        assert body["status"] == "failed"


def so_tasks_events():
    """Import the tasks_events module (kept local to avoid import cycles)."""
    from session_buddy.mcp.tools import tasks_events

    return tasks_events


class _RecordingMCP:
    """Minimal MCP stand-in that records registered tool callables."""

    def __init__(self) -> None:
        self.tools: dict[str, Callable[..., Any]] = {}

    def tool(self, *_args: object, **_kwargs: object):
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.tools[fn.__name__] = fn
            return fn

        return decorator


class TestEmbeddingSystemInfoTool:
    """The MCP tool is registered and returns the index/ranker report."""

    async def test_tool_registered_and_returns_separate_index_and_ranker(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from session_buddy.mcp.tools import embedding_tools

        monkeypatch.setattr(
            embedding_tools,
            "get_embedding_system_info",
            lambda: _fake_system_info(),
        )
        server = _RecordingMCP()
        embedding_tools.register_embedding_tools(server)

        assert "session_buddy_get_embedding_system_info" in server.tools
        result = await server.tools["session_buddy_get_embedding_system_info"]()

        assert result["index_space"]["model"] == "text-embedding-3-large"
        assert result["ranker"]["model"] == "cross-encoder-v1"
        assert result["index_space"]["space_id"] != result["ranker"]["space_id"]
        assert result["active_provider"] == "openai_direct"
        assert result["active_dimension"] == DEFAULT_EMBEDDING_DIM
        assert result["skipped_providers"][0]["name"] == "llama_server"
