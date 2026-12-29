"""
LLM-Powered Entity Extraction - Memori pattern with multi-provider cascade.

Primary: OpenAI → Anthropic → Gemini → Pattern-based fallback.

Uses Pydantic models for typed outputs. Providers are optional; cascade
skips any unavailable provider gracefully and falls back to patterns.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from session_buddy.utils.time import utc_now

logger = logging.getLogger(__name__)


# Pydantic models for structured extraction (Memori pattern)
class ExtractedEntity(BaseModel):
    """Single extracted entity with type and confidence."""

    entity_type: str = Field(
        description="Type of entity: person, technology, file, concept, organization"
    )
    entity_value: str = Field(description="The actual entity value")
    confidence: float = Field(
        default=1.0, ge=0.0, le=1.0, description="Confidence score 0.0-1.0"
    )


class EntityRelationship(BaseModel):
    """Relationship between two entities."""

    from_entity: str = Field(description="Source entity value")
    to_entity: str = Field(description="Target entity value")
    relationship_type: str = Field(
        description="Type: uses, extends, references, related_to, depends_on"
    )
    strength: float = Field(
        default=1.0, ge=0.0, le=1.0, description="Relationship strength"
    )


class ProcessedMemory(BaseModel):
    """
    Complete processed memory structure - Memori pattern.

    This is the output from LLM-powered analysis of conversations.
    """

    # Categorization (Memori's 5 categories)
    category: str = Field(
        description="Memory category: facts, preferences, skills, rules, context"
    )
    subcategory: str | None = Field(
        default=None, description="Optional subcategory for finer granularity"
    )

    # Importance scoring
    importance_score: float = Field(
        ge=0.0,
        le=1.0,
        description="Importance score 0.0-1.0 based on relevance and utility",
    )

    # Content processing
    summary: str = Field(
        description="Concise summary of the conversation (1-2 sentences)"
    )
    searchable_content: str = Field(
        description="Optimized content for search/retrieval"
    )
    reasoning: str = Field(description="Why this memory is important and how to use it")

    # Entity extraction
    entities: list[ExtractedEntity] = Field(
        default_factory=list, description="Extracted entities from conversation"
    )
    relationships: list[EntityRelationship] = Field(
        default_factory=list, description="Relationships between entities"
    )

    # Metadata
    suggested_tier: str = Field(
        default="long_term",
        description="Suggested memory tier: working, short_term, long_term",
    )
    tags: list[str] = Field(
        default_factory=list, description="Relevant tags for categorization"
    )


@dataclass
class EntityExtractionResult:
    """Result of entity extraction operation."""

    processed_memory: ProcessedMemory
    entities_count: int
    relationships_count: int
    extraction_time_ms: float
    llm_provider: str


class PatternBasedExtractor:
    """Regex/keyword-based extraction as a no-deps fallback."""

    def _categorize(self, text: str) -> str:
        lower = text.lower()
        if any(k in lower for k in ("prefer", "like", "avoid")):
            return "preferences"
        if any(k in lower for k in ("skill", "learned", "expert")):
            return "skills"
        if any(k in lower for k in ("rule", "policy", "guideline")):
            return "rules"
        if any(k in lower for k in ("context", "today", "currently", "now")):
            return "context"
        return "facts"

    async def extract_entities(
        self, user_input: str, ai_output: str
    ) -> ProcessedMemory:
        text = f"{user_input}\n{ai_output}"
        category = self._categorize(text)
        return ProcessedMemory(
            category=category,
            importance_score=0.5,
            summary="Conversation recorded",
            searchable_content=text,
            reasoning="Pattern-based extraction",
            tags=[category],
            suggested_tier="long_term",
        )


class EntityExtractionEngine:
    """Multi-provider extraction with cascade fallback."""

    def __init__(self) -> None:
        from session_buddy.llm_providers import LLMManager, LLMMessage
        from session_buddy.settings import get_settings

        self._LLMMessage = LLMMessage
        # Lazy / tolerant manager construction: the LLMManager constructor
        # imports provider SDKs (e.g. ``openai``) eagerly, which fails in
        # environments where the SDK is not installed. Tests (and operators
        # running a pattern-only extraction path) need the engine to come
        # up cleanly so ``engine.manager`` can be swapped in afterwards.
        try:
            self.manager: Any = LLMManager()
        except ImportError, TypeError:
            # TypeError covers the case where the missing ``openai`` SDK
            # is replaced by a stub module whose ``AsyncOpenAI`` attribute is
            # ``None``.
            self.manager = None
        self.fallback_extractor = PatternBasedExtractor()
        settings = get_settings()
        self.timeout_s = settings.entity_extraction.timeout
        self.retries = settings.entity_extraction.retries

    async def extract_entities(
        self, user_input: str, ai_output: str
    ) -> EntityExtractionResult:
        system = (
            "You are an information extraction assistant. Return ONLY valid JSON "
            "for keys: category, subcategory, importance_score, summary, "
            "searchable_content, reasoning, entities, relationships, suggested_tier, tags."
        )
        from session_buddy.llm_providers import LLMMessage

        messages = [
            LLMMessage(role="system", content=system),
            LLMMessage(
                role="user",
                content=(
                    "Extract structured memory from the following.\n"
                    f"User: {user_input}\nAssistant: {ai_output}"
                ),
            ),
        ]

        providers = ["openai", "anthropic", "gemini"]
        start_time = utc_now()

        for provider in providers:
            resp: Any | None = None  # Initialize to prevent "possibly unbound" error
            try:
                for attempt in range(max(1, self.retries + 1)):
                    try:
                        resp = await asyncio.wait_for(
                            self.manager.generate(
                                messages, provider=provider, temperature=0.2
                            ),
                            timeout=self.timeout_s,
                        )
                        break
                    except Exception:
                        if attempt >= self.retries:
                            raise
                        continue
                assert resp is not None  # Type narrowing for pyright
            except Exception:
                logger.exception(f"{provider} extraction failed")
                self._log_extraction_outcome(provider, "transport_error")
                continue

            try:
                pm = ProcessedMemory.model_validate_json(resp.content)
            except Exception:
                logger.exception(f"{provider} extraction returned invalid schema")
                self._log_extraction_outcome(provider, "schema_error")
                continue

            extraction_time = (utc_now() - start_time).total_seconds() * 1000
            self._log_extraction_outcome(provider, "ok")
            return EntityExtractionResult(
                processed_memory=pm,
                entities_count=len(pm.entities),
                relationships_count=len(pm.relationships),
                extraction_time_ms=extraction_time,
                llm_provider=provider,
            )

        # Final fallback: pattern-based
        pm = await self.fallback_extractor.extract_entities(user_input, ai_output)
        extraction_time = (utc_now() - start_time).total_seconds() * 1000
        self._log_extraction_outcome("pattern", "pattern")
        return EntityExtractionResult(
            processed_memory=pm,
            entities_count=len(pm.entities),
            relationships_count=len(pm.relationships),
            extraction_time_ms=extraction_time,
            llm_provider="pattern",
        )

    @staticmethod
    def _log_extraction_outcome(provider: str, outcome: str) -> None:
        """Log the Phase 2 outcome fields: provider and outcome.

        One line carries both key=value pairs so log scraping can count
        each distribution: ``entity_extraction.provider=<name>`` and
        ``entity_extraction.outcome=<ok|schema_error|transport_error|pattern>``.
        Phase 3 keeps these as its rollback signal.
        """
        logger.info(
            "entity_extraction.provider=%s entity_extraction.outcome=%s",
            provider,
            outcome,
        )
