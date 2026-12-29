"""Akosha sync MCP tools.

This module provides MCP tools for manually triggering memory synchronization
with Akosha, supporting both cloud and HTTP sync methods.

Example:
    >>> await sync_to_akosha()
    {'method': 'cloud', 'success': True, ...}

    >>> await sync_to_akosha(method='http')
    {'method': 'http', 'success': True, ...}
"""

from __future__ import annotations

from typing import Any, Literal

import session_buddy.settings as settings_module
from session_buddy.storage.akosha_config import AkoshaSyncConfig
from session_buddy.storage.akosha_sync import HybridAkoshaSync
from session_buddy.utils.error_management import _get_logger

logger = _get_logger()


async def session_buddy_sync_to_akosha(
    method: Literal["auto", "cloud", "http"] = "auto",
    enable_fallback: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Sync memories to Akosha using the configured method.

    This tool uploads Session-Buddy memories to Akosha using the specified
    sync method. The default "auto" mode uses cloud sync when cloud is
    configured; HTTP is for dev environments without cloud and is never a
    fallback for a failed cloud upload.

    Args:
        method: Sync method to use
            - "auto": Cloud when configured, otherwise HTTP
            - "cloud": Force cloud sync only (fails if unavailable)
            - "http": Force HTTP sync only (dev/testing)
        enable_fallback: Deprecated compatibility flag; cloud failures do not
            fall back to HTTP
        dry_run: Rehearse the push against the live Akosha receiver with the
            store tools' ``dry_run=True``. Returns a preview and
            ``would_write`` count without writing rows or advancing sync state.
            Only the HTTP receiver path supports this.

    Returns:
        Sync result dictionary with:
            - method: str - Method used ("cloud" or "http")
            - success: bool - Whether sync succeeded
            - files_uploaded: list[str] - Uploaded file paths
            - bytes_transferred: int - Total bytes transferred
            - duration_seconds: float - Upload duration
            - upload_id: str - Unique upload identifier
            - error: str | None - Error message if failed

    Examples:
        >>> # Auto: cloud when configured, otherwise HTTP
        >>> await session_buddy_sync_to_akosha()
        {'method': 'cloud', 'success': True, ...}

        >>> # Force HTTP (dev/testing)
        >>> await session_buddy_sync_to_akosha(method="http")
        {'method': 'http', 'success': True, ...}

        >>> # Force cloud (fails loudly if it cannot upload)
        >>> await session_buddy_sync_to_akosha(method="cloud")
        {'method': 'cloud', 'success': True, ...}
    """
    try:
        # Load settings
        settings = settings_module.get_settings()

        # Create Akosha configuration
        config = AkoshaSyncConfig.from_settings(settings)

        # Override fallback if specified
        if not enable_fallback:
            config = AkoshaSyncConfig(
                cloud_bucket=config.cloud_bucket,
                cloud_endpoint=config.cloud_endpoint,
                cloud_region=config.cloud_region,
                cloud_access_key_id=config.cloud_access_key_id,
                cloud_secret_access_key=config.cloud_secret_access_key,
                system_id=config.system_id,
                upload_on_session_end=config.upload_on_session_end,
                enable_fallback=False,  # Override
                force_method=config.force_method,
                upload_timeout_seconds=config.upload_timeout_seconds,
                max_retries=config.max_retries,
                retry_backoff_seconds=config.retry_backoff_seconds,
                enable_compression=config.enable_compression,
                enable_deduplication=config.enable_deduplication,
                chunk_size_mb=config.chunk_size_mb,
            )

        # Create hybrid sync orchestrator
        sync = HybridAkoshaSync(config)

        # Perform sync
        logger.info(f"Manual sync triggered: method={method}, dry_run={dry_run}")
        if dry_run:
            result = await sync.sync_memories(force_method=method, dry_run=True)
        else:
            result = await sync.sync_memories(force_method=method)

        # Add metadata
        result["triggered_by"] = "manual"

        return result

    except Exception as e:
        logger.exception("Akasha sync failed")

        return {
            "method": method,
            "success": False,
            "error": str(e),
            "triggered_by": "manual",
        }


async def session_buddy_akosha_sync_status() -> dict[str, Any]:
    """Get Akosha sync configuration and status.

    Returns:
        Status dictionary with:
            - cloud_configured: bool - Whether cloud sync is configured
            - system_id: str - Resolved system ID
            - should_use_cloud: bool - Whether cloud sync will be used
            - should_use_http: bool - Whether HTTP sync will be used
            - force_method: str - Forced method setting
            - enable_fallback: bool - Deprecated compatibility setting
            - upload_on_session_end: bool - Auto-upload setting
            - configuration: dict - Full configuration details

    Example:
        >>> await session_buddy_akosha_sync_status()
        {
            'cloud_configured': True,
            'system_id': 'macbook-pro-les',
            'should_use_cloud': True,
            'should_use_http': False,
            'force_method': 'auto',
            'enable_fallback': True,
            'upload_on_session_end': True,
            'configuration': {...}
        }
    """
    settings = settings_module.get_settings()
    config = AkoshaSyncConfig.from_settings(settings)

    return {
        "cloud_configured": config.cloud_configured,
        "system_id": config.system_id_resolved,
        "should_use_cloud": config.should_use_cloud,
        "should_use_http": config.should_use_http,
        "force_method": config.force_method,
        "enable_fallback": config.enable_fallback,
        "upload_on_session_end": config.upload_on_session_end,
        "configuration": {
            "cloud_bucket": config.cloud_bucket,
            "cloud_endpoint": config.cloud_endpoint,
            "cloud_region": config.cloud_region,
            "system_id": config.system_id,
            "enable_compression": config.enable_compression,
            "enable_deduplication": config.enable_deduplication,
            "chunk_size_mb": config.chunk_size_mb,
            "upload_timeout_seconds": config.upload_timeout_seconds,
            "max_retries": config.max_retries,
            "retry_backoff_seconds": config.retry_backoff_seconds,
        },
    }


def register_akosha_tools(mcp_instance: Any) -> None:
    """Register Akosha sync tools with MCP server.

    Args:
        mcp_instance: FastMCP server instance

    Example:
        >>> from session_buddy.mcp.server import mcp
        >>> register_akosha_tools(mcp)
    """
    # Register tools using the mcp instance
    mcp_instance.tool()(session_buddy_sync_to_akosha)
    mcp_instance.tool()(session_buddy_akosha_sync_status)

    logger.info("Akosha sync tools registered")


__all__ = [
    "register_akosha_tools",
    "session_buddy_akosha_sync_status",
    "session_buddy_sync_to_akosha",
]
