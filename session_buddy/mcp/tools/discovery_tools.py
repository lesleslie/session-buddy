"""Tool discovery meta-tool for session-buddy.

Provides a ``discover_tools(query)`` tool that lets Claude search
unloaded tool descriptions.  This registry is always available so
Claude can find tools that were not loaded by the active profile.

The ``ALL_TOOLS_REGISTRY`` dict is intentionally kept as a plain
in-memory mapping (not scraped from the live ``mcp`` instance) so
it stays constant regardless of which profile is active.
"""

from __future__ import annotations

import logging
import operator
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Comprehensive registry of every tool session-buddy *could* register,
# keyed by the public tool name with a one-line description.
#
# NOTE: Keep this in sync when adding or renaming tools.
# ---------------------------------------------------------------------------

ALL_TOOLS_REGISTRY: dict[str, str] = {
    # -- Health (MANDATORY) --
    "session_buddy_health_check": "Deep health check of all subsystems.",
    "get_health_status": "Detailed health status with per-component breakdown.",
    "session_buddy_server_info": "Server version and configuration info.",
    # -- Session lifecycle --
    "session_buddy_start": "Initialize Claude session with setup and automation.",
    "session_buddy_end": "End Claude session with cleanup and learning capture.",
    "session_buddy_status": "Get current session status and project context.",
    "session_buddy_checkpoint": "Mid-session quality checkpoint with analysis.",
    "session_buddy_session_welcome": "Display session connection info.",
    "session_buddy_preserve_current_context": "Preserve context before interruption.",
    "session_buddy_pre_compact_sync": "Sync state before context compaction.",
    "session_buddy_store_conversation_checkpoint": "Store a conversation checkpoint from session context.",
    "session_buddy_create_session_context": "Create a reusable session context snapshot.",
    "session_buddy_restore_session_context": "Restore a previously saved session context.",
    # -- Search --
    "session_buddy_quick_search": "Fast semantic search across reflections.",
    "quick_search_validated": "Validated semantic search with type checking.",
    "session_buddy_search_conversations": "Search conversations by semantic similarity.",
    "session_buddy_search_summary": "Search and summarize matching reflections.",
    "session_buddy_progressive_search": "Multi-tier progressive search with early stopping.",
    "session_buddy_search_by_concept": "Search reflections by concept.",
    "search_by_concept_validated": "Validated concept search.",
    "session_buddy_search_by_file": "Search reflections by file path.",
    "search_by_file_validated": "Validated file-based search.",
    "session_buddy_search_by_source": "Cross-tool memory search by source_type and project.",
    "session_buddy_memory_lineage": "Return the provenance chain for a memory (source_type, source_ref, model, extracted_at).",
    "session_buddy_session_learning_report": "Per-session summary: memories created, reinforced, contradicted, or linked.",
    "optimize_search_results": "Optimize and re-rank an existing search-results payload for a token budget.",
    "session_buddy__optimize_search_results": "Private alias of optimize_search_results; prefers public name in profiles.",
    "session_buddy_peer_context": "Return peer context (representation_text + recent memories); ACL peer_models:read.",
    "session_buddy_update_peer_model": "Trigger a peer-model update (heuristic or LLM-driven); ACL peer_models:write.",
    "session_buddy_causal_chain": "BFS-walk the causal graph from start_id (cycle-safe, max_depth-capped, LLM-free).",
    "session_buddy_distill_skills_now": "Run the distill skills pipeline; quality floor importance_score >= 0.7 (LLM Cost Ceiling 100/wk).",
    "session_buddy_search_distilled_skills": "Search distill skills by problem / approach / because; ranks by importance_score DESC.",
    "session_buddy_distilled_skill_health": "Staleness report for distill skills; flags those not reinforced within threshold_days (default 90).",
    "session_buddy_search_code": "Search code patterns in reflections.",
    "search_code_patterns": "Search for code patterns with regex support.",
    "session_buddy_search_errors": "Search for error patterns.",
    "session_buddy_search_temporal": "Search by time expression.",
    "session_buddy_get_more_results": "Get additional search results.",
    "search_regex": "Regex-based search across reflections.",
    # -- Hooks --
    "session_buddy_list_hooks": "List all registered hooks.",
    "session_buddy_enable_hook": "Enable a specific hook.",
    "session_buddy_disable_hook": "Disable a specific hook.",
    # -- Conversation --
    "session_buddy_store_conversation": "Store a conversation with embedding support.",
    "session_buddy_get_conversation_statistics": "Get statistics about stored conversations.",
    # -- Extraction --
    "session_buddy_extract_entities_from_context": "Extract named entities from text context.",
    "extract_and_store_memory": "Extract and store memories from text.",
    "session_buddy_extract_and_store_memory_tool": "Extract memories from text with auto-categorization.",
    # -- Knowledge graph --
    "session_buddy_create_entity": "Create a knowledge graph entity.",
    "session_buddy_create_relation": "Create a relation between entities.",
    "session_buddy_search_entities": "Search knowledge graph entities.",
    "session_buddy_get_entity_relationships": "Get relationships for an entity.",
    "session_buddy_get_knowledge_graph_stats": "Knowledge graph statistics.",
    "session_buddy_batch_create_entities": "Bulk create entities.",
    "session_buddy_discover_relationships": "Auto-discover relationships between entities.",
    "session_buddy_discover_transitive_relationships": "Find transitive connections.",
    "session_buddy_find_path": "Find shortest path between entities.",
    "find_usages": "Find all usages of an entity.",
    "session_buddy_add_observation": "Add an observation to an entity.",
    "session_buddy_analyze_graph_connectivity": "Analyze knowledge graph connectivity.",
    "session_buddy_get_relationship_confidence_stats": "Confidence score distribution for relations.",
    "session_buddy_extract_pattern_relationships": "Extract patterns from relationships.",
    # -- Phase 3 knowledge graph --
    "trigger_migration": "Trigger knowledge graph data migration.",
    "migration_status": "Check migration progress and status.",
    "rollback_migration": "Rollback a failed migration.",
    # -- Cache --
    "session_buddy_clear_query_cache": "Clear the search query cache.",
    "session_buddy_invalidate_cache": "Invalidate specific cache entries.",
    "session_buddy_query_cache_stats": "Get cache hit/miss statistics.",
    "session_buddy_optimize_cache": "Optimize cache for current usage patterns.",
    "reset_cache": "Reset cache to empty state.",
    "session_buddy_warm_cache": "Pre-populate cache with common queries.",
    "query_rewrite_stats": "Statistics on query rewrites.",
    # -- Intent detection --
    "session_buddy_detect_intent": "Detect user intent from natural language.",
    "session_buddy_list_supported_intents": "List all supported intent categories.",
    "session_buddy_get_intent_suggestions": "Suggest likely intents for a query.",
    "process_natural_language_input": "Route natural language to correct tool.",
    "initialize_intent_detector": "(Re)initialize the intent detection model.",
    # -- Crackerjack integration --
    "session_buddy_crackerjack_help": "Show Crackerjack help and available commands.",
    "session_buddy_crackerjack_run": "Run a Crackerjack quality check command.",
    "session_buddy_crackerjack_health_check": "Check Crackerjack server health.",
    "session_buddy_crackerjack_history": "View Crackerjack execution history.",
    "session_buddy_crackerjack_metrics": "Get Crackerjack quality metrics.",
    "session_buddy_crackerjack_patterns": "Analyze quality patterns with Crackerjack.",
    "session_buddy_crackerjack_quality_trends": "View quality trends over time.",
    "session_buddy_execute_crackerjack_command": "Execute an arbitrary Crackerjack command.",
    # -- Feature flags --
    "session_buddy_feature_flags_status": "Show all feature flags and their states.",
    # -- Monitoring --
    "session_buddy_get_prometheus_metrics": "Export metrics in Prometheus text format.",
    "session_buddy_list_session_metrics": "List available session metrics.",
    "session_buddy_get_metrics_summary": "Summary statistics of session metrics.",
    "session_buddy_get_real_time_metrics": "Real-time system metrics snapshot.",
    "session_buddy_quality_monitor": "Run quality monitoring checks.",
    "session_buddy_start_app_monitoring": "Start application performance monitoring.",
    "session_buddy_stop_app_monitoring": "Stop application monitoring.",
    "session_buddy_start_interruption_monitoring": "Monitor for workflow interruptions.",
    "session_buddy_stop_interruption_monitoring": "Stop interruption monitoring.",
    "session_buddy_get_interruption_history": "History of workflow interruptions.",
    "session_buddy_get_activity_summary": "Summary of recent activity.",
    "session_buddy_detect_anomalies": "Detect anomalies in session data.",
    "session_buddy_query_similar_errors": "Find similar errors across sessions.",
    "session_buddy_get_crackerjack_quality_metrics": "Quality metrics from Crackerjack.",
    "session_buddy_get_crackerjack_results_history": "History of Crackerjack quality results.",
    "pycharm_health": "PyCharm IDE health check.",
    "resolve_reflection_database": "Resolve reflection database state.",
    "session_buddy_configure_tiers": "Configure storage tiers for data.",
    "session_buddy_tier_stats": "Statistics for storage tiers.",
    # -- Access log --
    "session_buddy_access_log_stats": "Statistics from the access log.",
    # -- Bottleneck analysis --
    "session_buddy_detect_quality_bottlenecks": "Detect quality bottlenecks in workflow.",
    "session_buddy_detect_session_pattern_bottlenecks": "Find session pattern bottlenecks.",
    "session_buddy_detect_velocity_bottlenecks": "Identify development velocity bottlenecks.",
    "session_buddy_get_bottleneck_insights": "Get actionable bottleneck insights.",
    # -- Session analytics --
    "session_buddy_get_session_analytics": "Comprehensive session analytics.",
    "session_buddy_get_session_streaks": "Development streak statistics.",
    "session_buddy_get_session_length_distribution": "Session duration distribution.",
    "session_buddy_get_productivity_insights": "Productivity analysis and insights.",
    "session_buddy_get_temporal_patterns": "Temporal development patterns.",
    "session_buddy_get_activity_correlations": "Correlations between activities.",
    # -- Workflow metrics --
    "session_buddy_get_workflow_metrics": "Workflow execution metrics.",
    "session_buddy_get_causal_chain": "Causal chain analysis for failures.",
    "session_buddy_get_error_hotspots": "Identify error hotspots in code.",
    # -- Memory health --
    "session_buddy_get_reflection_health": "Health check for the reflection database.",
    "session_buddy_reflection_stats": "Reflection database statistics.",
    "session_buddy_store_reflection": "Store an insight or reflection.",
    "store_reflection_validated": "Store with type validation.",
    "session_buddy_export_markdown": "Export a reflection as a Markdown (or HTML) document with YAML frontmatter.",
    "session_buddy_lint_memory": "Lint a reflection for OWASP memory-guard false-negatives (homoglyphs, base64 payloads).",
    "session_buddy_vote_on_reflection": "Upvote/downvote a reflection for relevance.",
    "session_buddy_reset_reflection_database": "Reset the reflection database.",
    "session_buddy_delete_reflection": "Delete a single reflection by ID.",
    "session_buddy_deduplicate_content": "Find and remove duplicate reflections.",
    "session_buddy_deduplication_stats": "Statistics on duplicate content.",
    "session_buddy_find_duplicates": "Find duplicate entries in the database.",
    # -- Phase 4 skills analytics --
    "session_buddy_list_workflow_patterns": "List LEARNED workflow patterns (renamed from list_skills per H-6).",
    "session_buddy_get_skill_details": "Detailed information about a specific skill.",
    "session_buddy_get_skill_dependencies": "Skill dependency graph.",
    "session_buddy_get_skill_trend": "Usage trend for a skill over time.",
    "session_buddy_invoke_skill": "Invoke a registered skill.",
    "session_buddy_rollout_plan": "Plan a skill rollout strategy.",
    # -- Conscious agent --
    "session_buddy_start_conscious_agent": "Start the conscious agent monitoring loop.",
    "session_buddy_stop_conscious_agent": "Stop the conscious agent.",
    "session_buddy_force_conscious_analysis": "Force an immediate conscious analysis pass.",
    # -- Migration --
    "session_buddy_track_session_start": "Record session start for migration tracking.",
    "session_buddy_track_session_end": "Record session end for migration tracking.",
    "session_buddy_trigger_learning": "Trigger a learning cycle from session data.",
    # -- Pools --
    "session_buddy_create_pool": "Create a new worker pool.",
    "session_buddy_delete_pool": "Delete a worker pool.",
    "session_buddy_execute_on_pool": "Execute a task on a specific pool.",
    "session_buddy_execute_batch_on_pool": "Execute batch tasks on a pool.",
    "session_buddy_route_to_pool": "Auto-route task to best available pool.",
    "session_buddy_list_pools": "List all worker pools.",
    "pool_list": "List pools (alias).",
    "pool_create": "Create pool (alias).",
    "pool_delete": "Delete pool (alias).",
    "pool_execute": "Execute on pool (alias).",
    "pool_execute_batch": "Batch execute on pool (alias).",
    "pool_health": "Check pool health (alias).",
    "pool_manager_status": "Pool manager status.",
    "pool_route_task": "Route task to pool (alias).",
    "pool_status": "Get pool status (alias).",
    "session_buddy_check_pool_health": "Health check for all pools.",
    "session_buddy_get_pool_status": "Status of a specific pool.",
    "session_buddy_get_pool_manager_status": "Overall pool manager status.",
    # -- Serverless sessions --
    "session_buddy_create_serverless_session": "Create a serverless execution session.",
    "session_buddy_delete_serverless_session": "Delete a serverless session.",
    "session_buddy_update_serverless_session": "Update serverless session state.",
    "session_buddy_get_serverless_session": "Get serverless session details.",
    "session_buddy_list_serverless_sessions": "List all serverless sessions.",
    "session_buddy_cleanup_serverless_sessions": "Clean up expired serverless sessions.",
    "session_buddy_configure_serverless_storage": "Configure storage backend for serverless.",
    # -- Team tools --
    "session_buddy_create_team": "Create a development team.",
    "session_buddy_get_team_statistics": "Team performance statistics.",
    "session_buddy_search_team_knowledge": "Search across team knowledge bases.",
    # -- LLM tools --
    "session_buddy_configure_llm_provider": "Configure an LLM provider connection.",
    "session_buddy_chat_with_llm": "Chat with a configured LLM.",
    "session_buddy_generate_with_llm": "Generate content using an LLM.",
    "session_buddy_list_llm_providers": "List configured LLM providers.",
    "session_buddy_generate_embeddings": "Generate embeddings for text.",
    "session_buddy_get_intelligence_stats": "LLM intelligence subsystem statistics.",
    # -- Prompt tools --
    "rewrite_query": "Rewrite a search query for better results.",
    "session_buddy_get_cleanup_recommendations": "Get cleanup recommendations for prompts.",
    "session_buddy_suggest_improvements": "Suggest prompt improvements.",
    "session_buddy_sync_claude_qwen_config": "Sync Claude/Qwen configuration.",
    # -- Code graph (subscribers) --
    "code_get_symbol_graph": "Get symbol graph for a codebase.",
    "code_search_symbols": "Search for symbols in code.",
    "code_list_projects": "List indexed code projects.",
    "code_ingest_file": "Ingest a file into the code graph.",
    "code_ingest_directory": "Ingest a directory into the code graph.",
    "get_symbol_info": "Get detailed info for a symbol.",
    "session_buddy_search_similar_patterns": "Search for similar code patterns.",
    # -- Code analysis (tree-sitter) --
    "get_file_problems": "Get problems/issues for a file.",
    "get_ide_diagnostics": "Get IDE diagnostic information.",
    "session_buddy_get_active_files": "List currently active files in session.",
    "session_buddy_get_context_insights": "Get insights from current context.",
    "session_buddy_get_collaborative_recommendations": "Get team collaborative recommendations.",
    "session_buddy_fingerprint_search": "Search by code fingerprint.",
    "session_buddy_capture_successful_pattern": "Capture a successful code pattern.",
    "session_buddy_rate_pattern_outcome": "Rate the outcome of an applied pattern.",
    "session_buddy_record_fix_success": "Record a successful fix for learning.",
    "session_buddy_get_community_baselines": "Get community baselines for quality.",
    "session_buddy_apply_pattern": "Apply a learned pattern to code.",
    "analyze_history": "Analyze development history for patterns.",
    # -- Admin shell tracking --
    # (tools registered by register_admin_shell_tracking_tools)
    # -- Akosha integration --
    "session_buddy_sync_to_akosha": "Sync session data to Akosha for cross-system intelligence.",
    "session_buddy_akosha_sync_status": "Check Akosha sync status.",
    "get_evolution_engine": "Get category evolution engine status.",
    "session_buddy_evolve_categories": "Trigger category evolution cycle.",
    "session_buddy_assign_memory_subcategory": "Assign subcategory to a memory.",
    "session_buddy_get_subcategories": "List subcategories for a category.",
    "session_buddy_category_stats": "Statistics for memory categories.",
    # -- Collaboration --
    "store_execution_result": "Store a tool execution result for collaboration.",
}


async def discover_tools(query: str) -> dict[str, Any]:
    """Search for available MCP tools by name or capability."""
    query_lower = query.lower().strip()
    if not query_lower:
        return {
            "found": 0,
            "tools": [],
            "hint": "Provide a search query to discover available tools.",
        }

    results = [
        {"name": tool_name, "description": description}
        for tool_name, description in ALL_TOOLS_REGISTRY.items()
        if query_lower in tool_name.lower() or query_lower in description.lower()
    ]

    results.sort(key=operator.itemgetter("name"))

    logger.debug("discover_tools query=%r matched=%d", query_lower, len(results))

    return {
        "found": len(results),
        "tools": results[:25],
        "hint": ("Set SESSION_BUDDY_TOOL_PROFILE=full and restart to enable all tools.")
        if results
        else "No matching tools found. Try broader search terms.",
    }


def register_discovery_tools(mcp: Any) -> None:
    """Register the tool discovery meta-tool.

    This tool is always registered regardless of the active profile so
    that Claude can discover tools that were not loaded.

    Args:
        mcp: The FastMCP server instance.
    """
    mcp.tool()(discover_tools)
