"""MCP tools for Intelligence Engine - skill management and workflow suggestions.

This module provides MCP tools for:
- Listing LEARNED workflow patterns (H-6: previously named ``list_skills``)
- Invoking skills for workflow guidance
- Getting proactive improvement suggestions
- Managing skill lifecycle

H-6 rename (plan sec 11 H-6): the MCP tool previously named ``list_skills``
returned LEARNED workflow patterns with shape ``{name, success_rate,
invocations, ...}``. Phase 1 of bodai-skill-agent-distribution reclaims
the bare ``list_skills`` name for the new packaging-metadata shape
(``SkillMetadata`` per ``session_buddy/mcp/skill_schema.py``), so this
function is renamed to ``list_workflow_patterns``. The name= override
preserves the new naming-hygiene convention (per Phase 0 commit
``26fc27c``).
"""

from __future__ import annotations

import logging
import typing as t

from session_buddy.core.intelligence import IntelligenceEngine

logger = logging.getLogger(__name__)


def _get_mcp() -> t.Any:
    """Lazy loader for the FastMCP ``mcp`` instance.

    The eager ``from session_buddy.mcp.server import mcp`` at module load
    creates a circular import:

      session_buddy.mcp.server (line 25)
        → server_optimized (defines mcp at line 249, then imports session_buddy.tools at line 290)
        → session_buddy.tools.__init__
        → _alias_submodule("session_buddy.mcp.tools.intelligence.intelligence_tools")
        → this module
        → from session_buddy.mcp.server import mcp  ← ImportError

    Why attribute access on ``server`` alone fails: ``server.py:25`` does
    ``from ..server_optimized import mcp`` — a ``from`` import against
    ``server_optimized``, which is also partially loaded. Python rejects
    ``from X import Y`` against a partially-initialized module, so ``mcp``
    is never bound in ``server``'s namespace.

    But ``mcp`` IS bound in ``server_optimized``'s namespace (defined at
    line 249 BEFORE line 290 triggers the cycle). So we reach through to
    ``server_optimized`` directly — attribute access on a partially-loaded
    module is allowed.

    Each decorator call invokes ``_get_mcp()`` once. The underlying
    ``importlib`` lookup is O(1) after the first call, so the per-tool
    overhead is negligible.
    """
    from importlib import import_module

    server_optimized = import_module("session_buddy.server_optimized")
    return server_optimized.mcp


# Global intelligence engine instance (initialized at startup)
_intelligence_engine: IntelligenceEngine | None = None


def get_intelligence_engine() -> IntelligenceEngine:
    """Get or create global intelligence engine instance."""
    global _intelligence_engine
    if _intelligence_engine is None:
        _intelligence_engine = IntelligenceEngine()
    return _intelligence_engine


@_get_mcp().tool(name="session_buddy_list_workflow_patterns")
async def list_workflow_patterns(
    min_success_rate: float = 0.0, limit: int = 20
) -> dict[str, t.Any]:
    """List LEARNED workflow patterns available for workflow guidance.

    H-6 (plan sec 11): previously named ``list_skills``; renamed to
    ``list_workflow_patterns`` so the bare ``list_skills`` name can be
    reclaimed by Phase 1's packaging-metadata ``SkillMetadata`` shape.
    The name= override ``session_buddy_list_workflow_patterns``
    follows the Phase 0 naming-hygiene convention (commit 26fc27c).
    """
    engine = get_intelligence_engine()
    await engine.initialize()

    skills = await engine.list_skills(
        min_success_rate=min_success_rate,
        limit=limit,
    )

    return {
        "success": True,
        "count": len(skills),
        "skills": skills,
        "message": f"Found {len(skills)} skill(s) with success rate ≥ {min_success_rate:.0%}",
    }


@_get_mcp().tool()
async def session_buddy_get_skill_details(skill_name: str) -> dict[str, t.Any]:
    """Get detailed information about a specific skill."""
    engine = get_intelligence_engine()
    await engine.initialize()

    if skill_name not in engine.skill_library:
        return {
            "success": False,
            "error": f"Skill '{skill_name}' not found in library",
            "available_skills": list(engine.skill_library.keys()),
        }

    skill = engine.skill_library[skill_name]

    return {
        "success": True,
        "skill": {
            "id": skill.id,
            "name": skill.name,
            "description": skill.description,
            "success_rate": skill.success_rate,
            "invocations": skill.invocations,
            "created_at": skill.created_at.isoformat(),
            "last_used": skill.last_used.isoformat() if skill.last_used else "Never",
            "tags": skill.tags,
            "pattern": skill.pattern,
            "learned_from_sessions": skill.learned_from,
            "usage_count": len(skill.learned_from),
        },
    }


@_get_mcp().tool()
async def session_buddy_invoke_skill(
    skill_name: str, context: dict[str, t.Any] | None = None
) -> dict[str, t.Any]:
    """Invoke a learned skill to get workflow guidance."""
    engine = get_intelligence_engine()
    await engine.initialize()

    result = await engine.invoke_skill(
        skill_name=skill_name,
        context=context or {},
    )

    if result["success"]:
        # Add helpful metadata
        result["message"] = (
            f"Skill '{skill_name}' invoked successfully. "
            f"See suggested actions below for workflow guidance."
        )

    return result


@_get_mcp().tool()
async def session_buddy_suggest_improvements(
    current_session: dict[str, t.Any] | None = None,
) -> dict[str, t.Any]:
    """Get proactive workflow improvement suggestions based on learned skills."""
    engine = get_intelligence_engine()
    await engine.initialize()

    suggestions = await engine.suggest_workflow_improvements(
        current_session=current_session or {}
    )

    if not suggestions:
        return {
            "success": True,
            "found_suggestions": False,
            "suggestions": [],
            "message": (
                "No relevant suggestions found. "
                "As you complete more sessions, the system will learn patterns "
                "and provide proactive guidance."
            ),
        }

    return {
        "success": True,
        "found_suggestions": True,
        "count": len(suggestions),
        "suggestions": [
            {
                "skill_name": s.skill_name,
                "description": s.description,
                "success_rate": s.success_rate,
                "relevance": s.relevance,
                "suggested_actions": s.suggested_actions,
                "rationale": s.rationale,
            }
            for s in suggestions
        ],
        "message": f"Found {len(suggestions)} relevant suggestion(s) based on learned patterns.",
    }


@_get_mcp().tool()
async def session_buddy_trigger_learning(
    checkpoint_data: dict[str, t.Any],
) -> dict[str, t.Any]:
    """Manually trigger learning from a checkpoint."""
    engine = get_intelligence_engine()
    await engine.initialize()

    quality_score = checkpoint_data.get("quality_score", 0)

    if quality_score < 75:
        return {
            "success": True,
            "triggered_learning": False,
            "skills_created": [],
            "message": (
                f"Quality score ({quality_score:.0f}/100) below threshold (75). "
                "Learning only triggered for quality checkpoints ≥75."
            ),
        }

    skill_ids = await engine.learn_from_checkpoint(checkpoint_data)

    if not skill_ids:
        return {
            "success": True,
            "triggered_learning": True,
            "skills_created": [],
            "message": (
                "Learning triggered, but no new skills created. "
                "Patterns need to appear in 3+ sessions to consolidate into skills."
            ),
        }

    return {
        "success": True,
        "triggered_learning": True,
        "skills_created": skill_ids,
        "count": len(skill_ids),
        "message": f"Learning successful! Created/updated {len(skill_ids)} skill(s).",
    }


@_get_mcp().tool()
async def session_buddy_get_intelligence_stats() -> dict[str, t.Any]:
    """Get statistics about the intelligence system."""
    engine = get_intelligence_engine()
    await engine.initialize()

    total_skills = len(engine.skill_library)

    if total_skills == 0:
        return {
            "success": True,
            "total_skills": 0,
            "average_success_rate": 0.0,
            "most_invoked_skills": [],
            "message": "No skills learned yet. System learns from high-quality checkpoints.",
        }

    # Calculate average success rate
    avg_success_rate = (
        sum(skill.success_rate for skill in engine.skill_library.values())
        / total_skills
    )

    # Find most invoked skills
    most_invoked = sorted(
        engine.skill_library.values(),
        key=lambda s: s.invocations,
        reverse=True,
    )[:5]

    return {
        "success": True,
        "total_skills": total_skills,
        "average_success_rate": avg_success_rate,
        "most_invoked_skills": [
            {
                "name": skill.name,
                "invocations": skill.invocations,
                "success_rate": skill.success_rate,
                "last_used": skill.last_used.isoformat()
                if skill.last_used
                else "Never",
            }
            for skill in most_invoked
        ],
        "message": f"Intelligence system has learned {total_skills} skill(s) from past sessions.",
    }


@_get_mcp().tool()
async def session_buddy_capture_successful_pattern(
    pattern_type: str,
    project_id: str,
    context: dict[str, t.Any],
    solution: dict[str, t.Any],
    outcome_score: float,
    tags: list[str] | None = None,
) -> dict[str, t.Any]:
    """Capture a successful pattern for cross-project reuse."""
    engine = get_intelligence_engine()
    await engine.initialize()

    # Validate outcome score range
    if not 0.0 <= outcome_score <= 1.0:
        return {
            "success": False,
            "error": "outcome_score must be between 0.0 and 1.0",
            "received": outcome_score,
        }

    # Validate pattern type
    valid_types = ["solution", "workaround", "optimization"]
    if pattern_type not in valid_types:
        return {
            "success": False,
            "error": f"pattern_type must be one of {valid_types}",
            "received": pattern_type,
        }

    try:
        pattern_id = await engine.capture_successful_pattern(
            pattern_type=pattern_type,
            project_id=project_id,
            context=context,
            solution=solution,
            outcome_score=outcome_score,
            tags=tags,
        )

        return {
            "success": True,
            "pattern_id": pattern_id,
            "message": (
                f"Pattern '{pattern_id}' captured successfully. "
                f"This solution can now be discovered by other projects "
                f"facing similar issues."
            ),
            "pattern_type": pattern_type,
            "project_id": project_id,
            "outcome_score": outcome_score,
        }
    except Exception as e:
        logger.exception("Failed to capture pattern")
        return {
            "success": False,
            "error": f"Failed to capture pattern: {e}",
        }


@_get_mcp().tool()
async def session_buddy_search_similar_patterns(
    current_context: dict[str, t.Any],
    pattern_type: str | None = None,
    threshold: float = 0.75,
    limit: int = 10,
) -> dict[str, t.Any]:
    """Search for patterns similar to the current context."""
    engine = get_intelligence_engine()
    await engine.initialize()

    # Validate threshold range
    if not 0.0 <= threshold <= 1.0:
        return {
            "success": False,
            "error": "threshold must be between 0.0 and 1.0",
            "received": threshold,
        }

    # Validate limit
    if limit < 1 or limit > 50:
        return {
            "success": False,
            "error": "limit must be between 1 and 50",
            "received": limit,
        }

    try:
        patterns = await engine.search_similar_patterns(
            current_context=current_context,
            pattern_type=pattern_type,
            threshold=threshold,
            limit=limit,
        )

        if not patterns:
            return {
                "success": True,
                "found_patterns": False,
                "patterns": [],
                "message": (
                    f"No similar patterns found with similarity ≥ {threshold:.0%}. "
                    f"Try lowering the threshold or capture more patterns."
                ),
            }

        return {
            "success": True,
            "found_patterns": True,
            "count": len(patterns),
            "patterns": patterns,
            "message": (
                f"Found {len(patterns)} pattern(s) with similarity ≥ {threshold:.0%}. "
                f"Review the suggested solutions and consider applying relevant patterns."
            ),
        }
    except Exception as e:
        logger.exception("Failed to search patterns")
        return {
            "success": False,
            "error": f"Failed to search patterns: {e}",
        }


@_get_mcp().tool()
async def session_buddy_apply_pattern(
    pattern_id: str,
    applied_to_project: str,
    applied_context: dict[str, t.Any],
) -> dict[str, t.Any]:
    """Record a pattern application for tracking and learning."""
    engine = get_intelligence_engine()
    await engine.initialize()

    # Check if pattern exists
    patterns = await engine.search_similar_patterns(
        current_context={},  # Empty search to get all patterns
        threshold=0.0,
        limit=1000,
    )

    pattern_exists = any(p["id"] == pattern_id for p in patterns)

    if not pattern_exists:
        return {
            "success": False,
            "error": f"Pattern '{pattern_id}' not found",
            "hint": "Use session_buddy_search_similar_patterns() to find valid pattern IDs",
        }

    try:
        application_id = await engine.apply_pattern(
            pattern_id=pattern_id,
            applied_to_project=applied_to_project,
            applied_context=applied_context,
        )

        return {
            "success": True,
            "application_id": application_id,
            "message": (
                f"Pattern application recorded. Use rate_pattern_outcome() "
                f"with application_id '{application_id}' to provide feedback on "
                f"whether this pattern worked in the new context."
            ),
            "pattern_id": pattern_id,
            "applied_to_project": applied_to_project,
            "next_step": f"Call rate_pattern_outcome('{application_id}', outcome, feedback) "
            f"after evaluating the pattern's effectiveness",
        }
    except Exception as e:
        logger.exception("Failed to apply pattern")
        return {
            "success": False,
            "error": f"Failed to apply pattern: {e}",
        }


@_get_mcp().tool()
async def session_buddy_rate_pattern_outcome(
    application_id: str,
    outcome: str,
    feedback: str | None = None,
) -> dict[str, t.Any]:
    """Rate the outcome of a pattern application."""
    engine = get_intelligence_engine()
    await engine.initialize()

    # Validate outcome
    valid_outcomes = ["success", "partial", "failure"]
    if outcome not in valid_outcomes:
        return {
            "success": False,
            "error": f"outcome must be one of {valid_outcomes}",
            "received": outcome,
        }

    try:
        await engine.rate_pattern_outcome(
            application_id=application_id,
            outcome=outcome,
            feedback=feedback,
        )

        # Get updated pattern info
        # Note: We'd need to query the pattern table to get updated stats,
        # but for now just confirm the rating was recorded

        return {
            "success": True,
            "application_id": application_id,
            "outcome": outcome,
            "message": (
                f"Pattern outcome rated as '{outcome}'. "
                f"This feedback improves future pattern recommendations "
                f"and helps other projects avoid unsuccessful patterns."
            ),
            "feedback_recorded": feedback is not None,
        }
    except Exception as e:
        logger.exception("Failed to rate outcome")
        return {
            "success": False,
            "error": f"Failed to rate outcome: {e}",
        }
