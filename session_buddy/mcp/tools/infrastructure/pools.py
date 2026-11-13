"""MCP tools for Session-Buddy worker pool management.

This module exposes pool management functionality through the MCP protocol
for remote control and monitoring of worker pools.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from session_buddy.pools import get_pool_manager

if TYPE_CHECKING:
    from mcp_common.fastmcp import FastMCP

logger = logging.getLogger(__name__)


async def pool_create(
    pool_id: str | None = None,
    *,
    backend: str = "placeholder",
    model: str | None = None,
    reflect_tasks: bool = False,
) -> dict[str, Any]:
    """Create a new worker pool with exactly 3 workers.

    Args:
        pool_id: Optional pool identifier (auto-generated if not provided).
        backend: Backend strategy name (``"placeholder"`` or ``"llm"``).
        model: Optional default model name forwarded to the LLM backend.
        reflect_tasks: When True, every completed task writes a
            session-buddy reflection tagged ``pool-task``.

    Returns:
        Dictionary with pool status and information

    Example:
        >>> pool_create("my_pool")
        {
            "pool_id": "my_pool",
            "status": "running",
            "workers_count": 3,
            "queue_size": 0
        }
    """
    manager = await get_pool_manager()

    pool = await manager.create_pool(
        pool_id=pool_id,
        backend=backend,
        model=model,
        reflect_tasks=reflect_tasks,
    )
    status = pool.get_status()

    logger.info(f"Created pool {pool.pool_id} backend={backend}")

    return {
        "success": True,
        "pool_id": pool.pool_id,
        "status": "running" if status["running"] else "stopped",
        "workers_count": status["workers_count"],
        "queue_size": status["queue_size"],
        "created_at": status["created_at"],
        "metadata": pool.pool_metadata,
    }


async def pool_execute(
    pool_id: str,
    prompt: str,
    context: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Execute a task on a specific pool.

    Args:
        pool_id: Pool identifier
        prompt: Task prompt/instruction
        context: Optional execution context (model, system, ...)
        timeout: Maximum time to wait for result (seconds)

    Returns:
        Dictionary with execution result, including the backend name.

    Example:
        >>> pool_execute("my_pool", "Write Python code", timeout=30.0)
        {
            "success": True,
            "pool_id": "my_pool",
            "worker_id": "my_pool-worker-1",
            "result": {...},
            "backend": "placeholder"
        }
    """
    manager = await get_pool_manager()

    try:
        pool = await manager.get_pool(pool_id)
        if pool is None:
            return {"success": False, "error": f"Pool {pool_id} not found"}
        result = await pool.execute(prompt=prompt, context=context, timeout=timeout)

        logger.info(f"Executed task on pool {pool_id}")

        return {
            "success": True,
            "pool_id": pool_id,
            "worker_id": result.get("worker_id"),
            "result": result,
            "backend": pool.backend_name,
        }
    except Exception as e:
        logger.exception(f"Failed to execute task on pool {pool_id}")
        return {
            "success": False,
            "pool_id": pool_id,
            "error": str(e),
        }


def _normalize_batch_result(result: Any) -> dict[str, Any]:
    """Convert a single batch item to ``{status, output, error}``.

    ``WorkerPool.execute_batch`` returns either the task result (any type)
    or an Exception (from ``asyncio.gather(return_exceptions=True)``).
    For exceptions, status="failed"; for non-dict results, status="completed"
    with output=str(result); for dict results, status="completed" with
    output=result (passthrough) and error=result.get("error").
    """
    if isinstance(result, BaseException):
        return {"status": "failed", "output": None, "error": str(result)}
    if isinstance(result, dict):
        return {
            "status": "completed" if not result.get("error") else "failed",
            "output": result,
            "error": result.get("error"),
        }
    return {"status": "completed", "output": result, "error": None}


async def pool_execute_batch(
    pool_id: str,
    prompts: list[str],
    context: dict[str, Any] | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Execute multiple tasks in parallel on a pool.

    Args:
        pool_id: Pool identifier
        prompts: List of task prompts
        context: Optional shared execution context
        timeout: Maximum time to wait for each result (seconds)

    Returns:
        Dictionary with batch execution results

    Example:
        >>> pool_execute_batch("my_pool", ["Task 1", "Task 2", "Task 3"])
        {
            "success": True,
            "pool_id": "my_pool",
            "results_count": 3,
            "results": [...]
        }
    """
    manager = await get_pool_manager()

    try:
        pool = await manager.get_pool(pool_id)
        if not pool:
            raise ValueError(f"Pool {pool_id} not found")

        results = await pool.execute_batch(
            prompts=prompts,
            context=context,
            timeout=timeout,
        )

        logger.info(f"Executed batch of {len(prompts)} tasks on pool {pool_id}")

        return {
            "success": True,
            "pool_id": pool_id,
            "results_count": len(results),
            "results": [_normalize_batch_result(r) for r in results],
        }
    except Exception as e:
        logger.exception(f"Failed to execute batch on pool {pool_id}")
        return {
            "success": False,
            "pool_id": pool_id,
            "error": str(e),
        }


async def pool_route_task(
    prompt: str,
    context: dict[str, Any] | None = None,
    selector: str = "least_loaded",
    timeout: float | None = None,
) -> dict[str, Any]:
    """Route task to best available pool using specified strategy.

    Args:
        prompt: Task prompt/instruction
        context: Optional execution context
        selector: Pool selection strategy (least_loaded, round_robin, random)
        timeout: Maximum time to wait for result (seconds)

    Returns:
        Dictionary with routed execution result

    Example:
        >>> pool_route_task("Write tests", selector="least_loaded")
        {
            "success": True,
            "pool_id": "pool_abc123",
            "strategy": "least_loaded",
            "result": {...}
        }
    """
    manager = await get_pool_manager()

    try:
        pool_id, result = await manager.route_task(
            prompt=prompt,
            context=context,
            selector=selector,
            timeout=timeout,
        )

        logger.info(f"Routed task to pool {pool_id} using {selector} strategy")

        return {
            "success": True,
            "pool_id": pool_id,
            "strategy": selector,
            "result": result,
        }
    except Exception as e:
        logger.exception("Failed to route task")
        return {
            "success": False,
            "error": str(e),
        }


async def pool_list() -> dict[str, Any]:
    """List all worker pools.

    Returns:
        Dictionary with list of pools and their status

    Example:
        >>> pool_list()
        {
            "success": True,
            "pools_count": 2,
            "pools": [
                {"pool_id": "pool_1", "running": true, "workers_count": 3},
                {"pool_id": "pool_2", "running": true, "workers_count": 3}
            ]
        }
    """
    manager = await get_pool_manager()

    pools = await manager.list_pools()

    return {
        "success": True,
        "pools_count": len(pools),
        "pools": pools,
    }


async def pool_status(pool_id: str) -> dict[str, Any]:
    """Get detailed status of a specific pool.

    Args:
        pool_id: Pool identifier

    Returns:
        Dictionary with pool status and worker details

    Example:
        >>> pool_status("my_pool")
        {
            "success": True,
            "pool_id": "my_pool",
            "running": true,
            "workers": [...],
            "tasks_submitted": 10,
            "tasks_completed": 8
        }
    """
    manager = await get_pool_manager()

    try:
        pool = await manager.get_pool(pool_id)
        if not pool:
            raise ValueError(f"Pool {pool_id} not found")

        status = pool.get_status()

        return {
            "success": True,
            "pool_id": pool_id,
            "status": status,
        }
    except Exception as e:
        logger.exception(f"Failed to get status for pool {pool_id}")
        return {
            "success": False,
            "pool_id": pool_id,
            "error": str(e),
        }


async def pool_health(pool_id: str | None = None) -> dict[str, Any]:
    """Get health status of pools.

    Args:
        pool_id: Optional pool identifier. If not provided, returns health for all pools.

    Returns:
        Dictionary with health status

    Example:
        >>> pool_health("my_pool")
        {
            "success": True,
            "pool_id": "my_pool",
            "status": "healthy",
            "workers_healthy": 3,
            "workers_total": 3
        }
    """
    manager = await get_pool_manager()

    try:
        if pool_id:
            # Get health for specific pool
            pool = await manager.get_pool(pool_id)
            if not pool:
                raise ValueError(f"Pool {pool_id} not found")

            health = await pool.health_check()

            return {
                "success": True,
                "pool_id": pool_id,
                "health": health,
            }
        else:
            # Get health for all pools
            health = await manager.get_health_status()

            return {
                "success": True,
                "health": health,
            }
    except Exception as e:
        logger.exception("Failed to get health status")
        return {
            "success": False,
            "error": str(e),
        }


async def pool_delete(pool_id: str, timeout: float = 5.0) -> dict[str, Any]:
    """Delete a worker pool.

    Args:
        pool_id: Pool identifier
        timeout: Maximum time to wait for pool shutdown (seconds)

    Returns:
        Dictionary with deletion result

    Example:
        >>> pool_delete("my_pool")
        {
            "success": True,
            "pool_id": "my_pool",
            "deleted": true
        }
    """
    manager = await get_pool_manager()

    try:
        deleted = await manager.delete_pool(pool_id, timeout=timeout)

        logger.info(f"Deleted pool {pool_id}: {deleted}")

        return {
            "success": True,
            "pool_id": pool_id,
            "deleted": deleted,
        }
    except Exception as e:
        logger.exception(f"Failed to delete pool {pool_id}")
        return {
            "success": False,
            "pool_id": pool_id,
            "error": str(e),
        }


async def pool_manager_status() -> dict[str, Any]:
    """Get status of the pool manager.

    Returns:
        Dictionary with pool manager status

    Example:
        >>> pool_manager_status()
        {
            "success": True,
            "running": true,
            "pools_total": 2,
            "pools_healthy": 2
        }
    """
    manager = await get_pool_manager()

    health = await manager.get_health_status()

    return {
        "success": True,
        "manager_running": manager.running,
        "health": health,
    }


def _register_pool_execution_tools(mcp: FastMCP) -> None:
    """Register pool task execution tools (structured output)."""

    @mcp.tool()
    async def session_buddy_create_pool(
        pool_id: str | None = None,
        *,
        backend: str = "placeholder",
        model: str | None = None,
        reflect_tasks: bool = False,
    ) -> dict[str, Any]:
        """Create a new worker pool with exactly 3 workers.

        Args:
            pool_id: Optional pool identifier (auto-generated if not provided).
            backend: Backend strategy name (``"placeholder"`` or ``"llm"``).
            model: Optional default model name forwarded to the LLM backend.
            reflect_tasks: When True, every completed task writes a
                session-buddy reflection tagged ``pool-task``.
        """
        return await pool_create(
            pool_id=pool_id,
            backend=backend,
            model=model,
            reflect_tasks=reflect_tasks,
        )

    @mcp.tool()
    async def session_buddy_execute_on_pool(
        pool_id: str,
        prompt: str,
        context: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Execute a task on a specific pool."""
        return await pool_execute(
            pool_id=pool_id,
            prompt=prompt,
            context=context,
            timeout=timeout,
        )

    @mcp.tool()
    async def session_buddy_execute_batch_on_pool(
        pool_id: str,
        prompts: list[str],
        context: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Execute multiple tasks in parallel on a pool."""
        return await pool_execute_batch(
            pool_id=pool_id,
            prompts=prompts,
            context=context,
            timeout=timeout,
        )

    @mcp.tool()
    async def session_buddy_route_to_pool(
        prompt: str,
        context: dict[str, Any] | None = None,
        selector: str = "least_loaded",
        timeout: float | None = None,
    ) -> dict[str, Any]:
        """Route task to best available pool using specified strategy."""
        return await pool_route_task(
            prompt=prompt,
            context=context,
            selector=selector,
            timeout=timeout,
        )


def _register_pool_monitoring_tools(mcp: FastMCP) -> None:
    """Register pool monitoring and status tools (structured output)."""

    @mcp.tool()
    async def session_buddy_list_pools() -> dict[str, Any]:
        """List all worker pools."""
        return await pool_list()

    @mcp.tool()
    async def session_buddy_get_pool_status(pool_id: str) -> dict[str, Any]:
        """Get detailed status of a specific pool."""
        return await pool_status(pool_id)

    @mcp.tool()
    async def session_buddy_check_pool_health(
        pool_id: str | None = None,
    ) -> dict[str, Any]:
        """Get health status of pools."""
        return await pool_health(pool_id)


def _register_pool_management_tools(mcp: FastMCP) -> None:
    """Register pool lifecycle management tools (structured output)."""

    @mcp.tool()
    async def session_buddy_delete_pool(
        pool_id: str, timeout: float = 5.0
    ) -> dict[str, Any]:
        """Delete a worker pool."""
        return await pool_delete(pool_id, timeout)

    @mcp.tool()
    async def session_buddy_get_pool_manager_status() -> dict[str, Any]:
        """Get status of the pool manager."""
        return await pool_manager_status()


def register_pool_tools(mcp: FastMCP) -> None:
    """Register all worker pool management tools.

    Note: This function has high complexity due to nested tool registration pattern.
    Each tool is simple and follows a consistent structure, so the complexity is acceptable.
    """
    _register_pool_execution_tools(mcp)
    _register_pool_monitoring_tools(mcp)
    _register_pool_management_tools(mcp)
