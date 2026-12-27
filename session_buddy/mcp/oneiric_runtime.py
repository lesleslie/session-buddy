"""Phase 3 runtime-fact push helper for Session-Buddy.

SB has NO engine-adapter enum (no ``list_adapters`` analog). It exposes
domain adapters (knowledge_graph, reflection, serverless_storage,
session_storage) and a single LLM provider slot. So we push one fact for
the component itself — canonical id ``component/session-buddy/session-buddy``
— to Oneiric with the configuration snapshot that operators care about:

- LLM provider: default + fallback chain
- Storage backend: DuckDB (SB's only built-in store; "postgres" tag only
  appears if a non-default storage provider is configured — SB does not
  expose one today, but the capability tag is reserved for future use)
- bodai_events: stream + consumer_group + enabled
- Network: http_port (8678) + websocket_port (8677)

Transport is mcp-common's ``CommonMCPClient`` (streamable-HTTP MCP) carrying
a per-component bearer token resolved by ``resolve_service_token``. NO direct
oneiric imports — that would re-introduce the resolver chain that Phase 1/2
spent effort decoupling.

Fail-soft on push failure. Oneiric unavailability MUST NOT block SB
boot — the push is wrapped in ``asyncio.create_task`` and protected by
an explicit except per error channel plus a last-resort guard.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from mcp.shared.exceptions import MCPError
from mcp_common.auth.exceptions import (
    LocalTokenFilePermissionError,
    LocalTokenNotFoundError,
)
from mcp_common.auth.local_token import resolve_service_token
from mcp_common.clients import CommonMCPClient, MCPClientError, tool_result_payload

from session_buddy.utils.logging import get_session_logger

logger = get_session_logger()

ONEIRIC_MCP_URL = "http://127.0.0.1:8681/mcp"
ONEIRIC_PUSH_TIMEOUT_SECONDS = 5.0
ONEIRIC_REPORT_TOOL = "oneiric_report_runtime"
#: Default SB WebSocket port (mirrors the CLI settings default); the
#: Oneiric-shaped ``SessionBuddySettings`` does not declare the field.
DEFAULT_WEBSOCKET_PORT = 8677

DOMAIN = "component"
FACT_KEY = "session-buddy"
CALLER_COMPONENT = "session-buddy"


def _build_capabilities(settings: Any) -> list[str]:
    """Derive capability tags from the loaded SB configuration.

    Returns a list of ``"subsystem:detail"`` tags that Oneiric's
    health/registry feeds surface. Tags are deterministic so the
    contract is testable — no random ordering, no set-vs-list drift.
    """
    capabilities: list[str] = [
        f"llm:{settings.llm.default_provider}",
    ]
    for provider in settings.llm.fallback_providers or ():
        capabilities.append(f"llm:fallback:{provider}")
    capabilities.append("storage:duckdb")
    if settings.bodai_events.enabled:
        capabilities.extend(
            (
                "events:bodai_events",
                f"events:bodai_stream:{settings.bodai_events.stream}",
                f"events:bodai_group:{settings.bodai_events.consumer_group}",
            ),
        )
    websocket_port = getattr(settings, "websocket_port", DEFAULT_WEBSOCKET_PORT)
    capabilities.extend(
        (
            f"http:{settings.http_port}",
            f"ws:{websocket_port}",
        ),
    )
    return capabilities


def _build_runtime_facts(settings: Any) -> dict[str, Any]:
    """Assemble the runtime_facts payload mirrored on the Oneiric side.

    Matches the shape ``oneiric_report_runtime`` expects under
    ``arguments.runtime_facts``. ``generated_at_unix`` lets the Oneiric
    aggregator distinguish duplicate pushes (the reconfigure watcher in
    Mahavishnu uses this; SB pushes once at boot so the value is
    informational, not load-bearing).
    """
    websocket_port = getattr(settings, "websocket_port", DEFAULT_WEBSOCKET_PORT)
    return {
        "enabled": True,
        "features": _build_capabilities(settings),
        "type": "service",
        "source": "session_buddy.mcp.oneiric_runtime",
        "generated_at_unix": time.time(),
        "config": {
            "llm": {
                "default_provider": settings.llm.default_provider,
                "fallback_providers": list(
                    settings.llm.fallback_providers or (),
                ),
            },
            "storage": {"backend": "duckdb"},
            "bodai_events": {
                "enabled": settings.bodai_events.enabled,
                "stream": settings.bodai_events.stream,
                "consumer_group": settings.bodai_events.consumer_group,
            },
            "network": {
                "http_port": settings.http_port,
                "websocket_port": websocket_port,
            },
        },
    }


def _log_push_failure(error: object) -> None:
    """Log a failed push. Never names the token or the request headers."""
    logger.warning(
        f"runtime-push component={CALLER_COMPONENT} "
        f"adapter={FACT_KEY} status=fail error={error!s}",
    )


async def report_runtime_to_oneiric() -> None:
    """Snapshot SB config and push a single fact to Oneiric.

    No-op (logged) if Oneiric is unreachable. Fail-soft, so a Oneiric
    outage cannot block SB's MCP handshake.
    """
    try:
        from session_buddy.settings import get_settings

        settings = get_settings()
        runtime_facts = _build_runtime_facts(settings)
        token = await asyncio.to_thread(resolve_service_token, CALLER_COMPONENT)
        async with CommonMCPClient(
            ONEIRIC_MCP_URL,
            timeout=ONEIRIC_PUSH_TIMEOUT_SECONDS,
            token=token,
        ) as client:
            result = await client.call_tool(
                ONEIRIC_REPORT_TOOL,
                {
                    "domain": DOMAIN,
                    "key": FACT_KEY,
                    "provider": FACT_KEY,
                    "runtime_facts": runtime_facts,
                    "caller_component": CALLER_COMPONENT,
                },
                timeout=ONEIRIC_PUSH_TIMEOUT_SECONDS,
            )
            ok, _payload = tool_result_payload(result)
        if not ok:
            # An auth rejection arrives as an HTTP 200 body with ``isError``
            # (or ``success: false``), not as an exception. The payload is
            # deliberately not logged.
            _log_push_failure(f"{ONEIRIC_REPORT_TOOL} rejected the report")
            return
    except (
        LocalTokenNotFoundError,
        LocalTokenFilePermissionError,
        MCPError,
        # Covers MCPClientTimeoutError, MCPClientHTTPError and
        # MCPClientConnectionError.
        MCPClientError,
        # Loopback guard: a bearer token is never attached off-loopback.
        ValueError,
    ) as exc:
        _log_push_failure(exc)
        return
    except Exception as exc:  # noqa: BLE001 — background_task: push failure must never block boot
        # Last resort for anything outside the channels above (a settings
        # snapshot that cannot be built, an uninitialized session): the CLI
        # runs this helper before it starts the server, so nothing may escape.
        _log_push_failure(exc)
        return
    logger.info(
        f"runtime-push component={CALLER_COMPONENT} adapter={FACT_KEY} status=ok",
    )
