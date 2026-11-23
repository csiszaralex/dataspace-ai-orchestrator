"""Layer 3: semantic assessment with Claude (Sonnet 5.5 by default).

The model sees the record, the profile's rdfs:comment and the SHACL violations, and returns a
structured AiAssessment via `client.beta.messages.parse`. It never overrides the SHACL verdict
(the aggregator only downgrades VALID -> VALID_WITH_WARNING above WARNING_CONFIDENCE). Any
failure (API error, missing credentials, invalid structured output, truncation) is returned
as an error string, never raised: validation must stay available when the AI is not.
"""

from __future__ import annotations

import json
import os
from typing import Any, Protocol

from anthropic import AsyncAnthropic
from pydantic import BaseModel, Field

from ..logging_config import get_logger
from ..models import AiAssessment, ShaclViolation

log = get_logger("validator.ai")

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 1500

SYSTEM = """You are the semantic layer of a data-space domain validator. A JSON record was \
checked against a domain profile (an ontology class with SHACL shapes). Decide whether the \
record is REALLY an instance of that profile by meaning, not just by field names: a weather \
record with the right keys is not a course grade. Use the profile description and the SHACL \
violations. Give a confidence between 0 and 1 for your is_semantic_match verdict, a one-sentence \
rationale, and up to 5 concrete suggestions a data provider could act on to make the record fit \
the profile (empty list if nothing to improve). Write rationale and suggestions in the language \
of the profile description (Hungarian if it is Hungarian)."""


class AiAssessmentDraft(BaseModel):
    """LLM-facing output schema (no numeric bounds: structured-output JSON-schema limits)."""

    is_semantic_match: bool
    confidence: float = Field(description="0.0-1.0 confidence in is_semantic_match.")
    rationale: str
    suggestions: list[str] = Field(description="Concrete, provider-actionable fixes; max 5.")


class AiLike(Protocol):
    async def assess(
        self, payload: dict[str, Any], profile: str, profile_comment: str,
        violations: list[ShaclViolation],
    ) -> tuple[AiAssessment | None, str | None]: ...


class AiLayer:
    def __init__(self, client: AsyncAnthropic | None = None, model: str | None = None) -> None:
        self._client: Any = client or AsyncAnthropic(timeout=60.0, max_retries=1)
        self.model = model or os.getenv("VALIDATOR_AI_MODEL", DEFAULT_MODEL)

    @staticmethod
    def _user_message(
        payload: dict[str, Any], profile: str, comment: str, violations: list[ShaclViolation]
    ) -> str:
        return json.dumps(
            {
                "profile": profile,
                "profile_description": comment,
                "shacl_violations": [v.model_dump(by_alias=True) for v in violations],
                "record": payload,
            },
            ensure_ascii=False,
        )

    async def assess(
        self, payload: dict[str, Any], profile: str, profile_comment: str,
        violations: list[ShaclViolation],
    ) -> tuple[AiAssessment | None, str | None]:
        try:
            response = await self._client.beta.messages.parse(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM,
                messages=[{"role": "user", "content":
                           self._user_message(payload, profile, profile_comment, violations)}],
                output_format=AiAssessmentDraft,
            )
        except Exception as exc:
            log.warning("ai: %s: %s", type(exc).__name__, exc)
            return None, f"{type(exc).__name__}: {exc}"
        stop = getattr(response, "stop_reason", None)
        if stop != "end_turn":
            log.warning("ai: stop_reason=%s", stop)
            return None, f"stop_reason={stop}"
        draft = getattr(response, "parsed_output", None)
        if draft is None:
            return None, "no structured output"
        return AiAssessment(
            is_semantic_match=draft.is_semantic_match,
            confidence=min(1.0, max(0.0, draft.confidence)),
            rationale=draft.rationale,
            suggestions=list(draft.suggestions)[:5],
        ), None
