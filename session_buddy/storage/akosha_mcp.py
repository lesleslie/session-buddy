"""Shared Akosha MCP endpoint and tool-call helpers.

Akosha mounts its stateful MCP streamable-HTTP listener at ``/mcp`` (SSE
responses by default) and registers two memory-ingestion tools:
``akosha_store_memory`` and ``akosha_batch_store_memories``. Both
Session-Buddy push paths (the HTTP sync method and the legacy ``sync.py``
importer) must use a real MCP session: ``initialize``,
``notifications/initialized`` and the ``mcp-session-id`` header, then parse
either SSE or JSON tool results. :class:`AkoshaMCPClient` wraps
``CommonMCPClient`` so that lifecycle is shared and cannot drift.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from types import TracebackType
from typing import Any, Self

import httpx2 as httpx
from mcp.shared.exceptions import MCPError
from mcp_common.clients import CommonMCPClient, MCPClientError
from mcp_common.exceptions import MCPServerError

logger = logging.getLogger(__name__)

#: Failures close can raise after a failed connect: the MCP session is left
#: half-entered, so ``aclose`` surfaces ``CancelledError``/``AssertionError``
#: alongside transport errors (Mahavishnu ``_AKOSHA_CLOSE_ERRORS`` precedent).
_AKOSHA_CLOSE_ERRORS: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    AssertionError,
    MCPError,
    MCPServerError,
    httpx.HTTPError,
    OSError,
    RuntimeError,
    ExceptionGroup,
    BaseExceptionGroup,
)

#: Default Akosha MCP endpoint (Akosha mounts ``/mcp`` only).
AKOSHA_DEFAULT_MCP_URL = "http://localhost:8682/mcp"

#: Environment override for the Akosha MCP endpoint. May be a bare base URL
#: (``http://host:8682``) or the full ``/mcp`` endpoint.
AKOSHA_URL_ENV = "AKOSHA_URL"

#: Registered Akosha MCP tools in the memory-store family.
AKOSHA_STORE_MEMORY_TOOL = "akosha_store_memory"
AKOSHA_BATCH_STORE_MEMORIES_TOOL = "akosha_batch_store_memories"


def resolve_akosha_mcp_url() -> str:
    """Resolve the Akosha MCP endpoint from ``AKOSHA_URL`` or the default.

    Normalizes a bare base URL or a legacy ``/mcp/v1`` path to the mounted
    ``/mcp`` endpoint. This never consults ``config.cloud_endpoint``: that
    value is the Cloudflare R2 S3 endpoint, a different service.
    """
    raw = os.getenv(AKOSHA_URL_ENV, "").strip()
    url = (raw or AKOSHA_DEFAULT_MCP_URL).rstrip("/")
    if url.endswith("/mcp/v1"):
        url = url[: -len("/v1")]
    if not url.endswith("/mcp"):
        url = f"{url}/mcp"
    return url


def build_mcp_tools_call(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Build a JSON-RPC 2.0 ``tools/call`` request payload.

    Kept for protocol-level tests and diagnostics. Live calls go through
    :class:`AkoshaMCPClient` because Akosha requires an MCP session
    handshake before accepting a tool call.
    """
    return {
        "jsonrpc": "2.0",
        "id": request_id or uuid.uuid4().hex,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments,
        },
    }


class _AkoshaMCPTransport(CommonMCPClient):
    """CommonMCPClient with an explicit timeout-bounded HTTP client.

    Upstream ``CommonMCPClient`` only injects an ``httpx2.AsyncClient`` (and
    its timeout) when a bearer token is configured. Akosha is unauthenticated
    locally, so override session setup to always pass one; otherwise
    ``upload_timeout_seconds`` is ignored by the streamable-HTTP transport.
    """

    def __init__(
        self,
        base_url: str,
        http_client: httpx.AsyncClient,
        *,
        timeout: float,
    ) -> None:
        super().__init__(base_url=base_url, timeout=timeout)
        self._http_client = http_client

    async def _ensure_session(self) -> None:
        if self._session is not None:
            return

        from mcp.client.session import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        self._transport_context = streamable_http_client(
            self.base_url,
            http_client=self._http_client,
            terminate_on_close=True,
        )
        rs, ws = await self._transport_context.__aenter__()
        self._session = ClientSession(rs, ws)
        await self._session.__aenter__()
        await self._session.initialize()


def _reset_task_cancellation(task: asyncio.Task[Any] | None, baseline: int) -> None:
    """Drop only the cancellation count added by an anyio connect unwind."""
    if task is None:
        return
    while task.cancelling() > baseline:
        task.uncancel()


def _is_anyio_cancel_scope_unwind(exc: asyncio.CancelledError) -> bool:
    """Whether a CancelledError came from an anyio cancel-scope unwind."""
    current: BaseException | None = exc
    while isinstance(current, asyncio.CancelledError):
        if (
            current.args
            and isinstance(current.args[0], str)
            and current.args[0].startswith("Cancelled via cancel scope ")
        ):
            return True
        if isinstance(current.__context__, asyncio.CancelledError):
            current = current.__context__
            continue
        return False
    return False


class AkoshaMCPClient:
    """Session-holding MCP streamable-HTTP client for Akosha tool calls.

    Wraps :class:`mcp_common.clients.CommonMCPClient`, which opens the
    session with the official ``mcp.client.streamable_http`` transport
    (``initialize`` + ``initialized`` notification + ``mcp-session-id``)
    and handles SSE/JSON responses. Failed connects are cleaned up and
    translated into ``MCPClientError`` so callers see a normal outage.
    """

    def __init__(self, akosha_url: str, *, timeout: float = 30.0) -> None:
        self.akosha_url = akosha_url
        self.timeout = timeout
        self.http_client = httpx.AsyncClient(timeout=httpx.Timeout(timeout))
        self._client = _AkoshaMCPTransport(
            akosha_url, self.http_client, timeout=timeout
        )
        self._entered = False
        self._task: asyncio.Task[Any] | None = None
        self._cancel_baseline = 0

    async def _cleanup_transport(
        self,
        task: asyncio.Task[Any] | None,
        baseline: int,
    ) -> None:
        """Close a half-entered MCP session without poisoning the caller task.

        A failed anyio connect can leave both the session and streamable-HTTP
        task groups half-entered. ``aclose`` then cancels the caller task again
        before the transport scope is exited; retry while clearing that
        internal cancellation count and tolerate close failures.
        """
        for attempt in range(3):
            try:
                await self._client.aclose()
                break
            except _AKOSHA_CLOSE_ERRORS as exc:
                logger.debug("Akosha MCP close attempt %s failed: %s", attempt + 1, exc)
                _reset_task_cancellation(task, baseline)
        else:
            logger.warning("Akosha MCP client cleanup did not complete cleanly")
        _reset_task_cancellation(task, baseline)
        try:
            await self.http_client.aclose()
        except _AKOSHA_CLOSE_ERRORS as exc:
            logger.debug("Akosha MCP HTTP client close failed: %s", exc)
            _reset_task_cancellation(task, baseline)

    async def __aenter__(self) -> Self:
        task = asyncio.current_task()
        baseline = task.cancelling() if task is not None else 0
        try:
            await self._client.__aenter__()
        except BaseException as exc:
            is_anyio_unwind = isinstance(
                exc, asyncio.CancelledError
            ) and _is_anyio_cancel_scope_unwind(exc)
            await self._cleanup_transport(task, baseline)
            if isinstance(exc, asyncio.CancelledError) and not is_anyio_unwind:
                raise
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            if isinstance(exc, MCPClientError):
                raise
            raise MCPClientError(f"Akosha MCP connection failed: {exc}") from exc
        self._entered = True
        self._task = task
        self._cancel_baseline = baseline
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        task = asyncio.current_task()
        baseline = (
            self._cancel_baseline
            if task is self._task
            else (task.cancelling() if task is not None else 0)
        )
        await self._cleanup_transport(task, baseline)
        self._entered = False
        self._task = None

    async def call_tool(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        """Call an Akosha MCP tool and return its unwrapped dictionary."""
        task = asyncio.current_task()
        baseline = task.cancelling() if task is not None else 0
        try:
            result = await self._client.call_tool(
                tool_name, arguments, timeout=self.timeout
            )
        except asyncio.CancelledError as exc:
            if not _is_anyio_cancel_scope_unwind(exc):
                raise
            _reset_task_cancellation(task, baseline)
            raise MCPClientError(f"Akosha MCP call failed: {exc}") from exc
        except BaseExceptionGroup as exc:
            raise MCPClientError(f"Akosha MCP call failed: {exc}") from exc
        return unwrap_mcp_tool_result(result)


async def call_akosha_mcp_tool(
    akosha_url: str,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Call one Akosha MCP tool over a fresh streamable-HTTP session."""
    async with AkoshaMCPClient(akosha_url, timeout=timeout) as client:
        return await client.call_tool(tool_name, arguments)


def _get_content_items(result: Any) -> list[Any]:
    if isinstance(result, dict):
        content = result.get("content")
    else:
        content = getattr(result, "content", None)
    return content if isinstance(content, list) else []


def _get_first_text(content: list[Any]) -> str | None:
    if not content:
        return None
    first = content[0]
    if isinstance(first, dict):
        text = first.get("text")
    else:
        text = getattr(first, "text", None)
    return text if isinstance(text, str) and text else None


def _is_error_result(result: Any) -> bool:
    if isinstance(result, dict):
        return bool(result.get("isError") or result.get("is_error"))
    is_error = getattr(result, "is_error", None)
    if is_error is not None:
        return bool(is_error)
    return bool(getattr(result, "isError", False))


def _get_structured_result(result: Any) -> Any:
    if isinstance(result, dict):
        structured = result.get("structuredContent")
        if structured is None:
            structured = result.get("structured_content")
        return structured
    if hasattr(result, "structured_content"):
        return getattr(result, "structured_content", None)
    return getattr(result, "structuredContent", None)


def unwrap_mcp_tool_result(result: Any) -> dict[str, Any]:
    """Unwrap an MCP ``tools/call`` result into the tool's dictionary return.

    Accepts FastMCP/MCP SDK ``CallToolResult`` objects (``content`` or
    ``structured_content``) as well as dict-shaped JSON-RPC fixtures.
    ``isError`` is checked before content parsing so error results cannot
    masquerade as success-shaped dictionaries.
    """
    if result is None:
        return {}

    content = _get_content_items(result)
    text = _get_first_text(content)
    if _is_error_result(result):
        error = text or "Akosha MCP tool returned an error"
        structured = _get_structured_result(result)
        if isinstance(structured, dict) and structured.get("error"):
            error = str(structured["error"])
        return {"status": "failed", "error": error}

    structured = _get_structured_result(result)
    if isinstance(structured, dict):
        return structured

    if text:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError, TypeError:
            return {"status": "failed", "error": text}
        if isinstance(parsed, dict):
            return parsed
        return {
            "status": "failed",
            "error": (
                f"Unexpected Akosha MCP tool payload type: {type(parsed).__name__}"
            ),
        }

    if isinstance(result, dict):
        return result
    return {}


__all__ = [
    "AKOSHA_BATCH_STORE_MEMORIES_TOOL",
    "AKOSHA_DEFAULT_MCP_URL",
    "AKOSHA_STORE_MEMORY_TOOL",
    "AKOSHA_URL_ENV",
    "AkoshaMCPClient",
    "build_mcp_tools_call",
    "call_akosha_mcp_tool",
    "resolve_akosha_mcp_url",
    "unwrap_mcp_tool_result",
]
