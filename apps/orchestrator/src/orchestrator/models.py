"""Typed contracts of the 4-stage pipeline.

Two families live here:
- the pipeline models (ChainSchema, CandidatePool, ScoredCandidates, ChainProposal,
  StageTrace, PipelineResponse) — what the stages exchange and what the API returns;
- the LLM-facing *Draft models — what we ask Claude to emit via structured outputs.
  Drafts deliberately avoid dict fields and numeric constraints (JSON-schema limits of
  structured outputs); stage code converts them into the pipeline models.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

LayerRole = Literal["data_source", "processing", "consumer"]
CandidateKind = Literal["offering", "infrastructure", "participant"]
WriteTool = Literal["register_offering", "patch_quality_score", "start_negotiation"]
WRITE_TOOLS: frozenset[str] = frozenset(
    {"register_offering", "patch_quality_score", "start_negotiation"}
)
# Requested by the orchestrator after a human signed the contract; the model never plans it.
EXCHANGE_TOOL = "request_data_exchange"
# The name of the StageRecord of a single-shot run (the agent's own record and the job's).
SINGLE_SHOT_RECORD = "single-shot"
# The mcp-server's catalogue read tools: an allowlist, so a tool the server adds later
# (a write tool, or a negotiation or exchange tool) is offered to no model until it is
# added here on purpose. The Search stage offers exactly these; the single-shot agent
# offers these plus `ping` and `validate_offering` (`agent.SINGLE_SHOT_TOOLS`).
READ_TOOLS: frozenset[str] = frozenset(
    {
        "search_catalog", "get_service_offering", "get_participant",
        "list_participant_offerings", "get_ecosystem", "get_infrastructure_service",
        "list_global_datatypes", "list_global_purposes", "list_usecases",
    }
)
TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def now_stamp() -> str:
    """The current UTC time in the form of every timestamp field of these models."""
    return datetime.now(UTC).strftime(TIMESTAMP_FORMAT)


# --- Stage 1: Decompose ---------------------------------------------------------------


class LayerRequirement(BaseModel):
    role: LayerRole
    description: str
    required_capabilities: list[str] = Field(default_factory=list)


class GlobalPolicy(BaseModel):
    region: str | None = None
    commercial_use: bool | None = None
    pii_handling: Literal["raw", "pseudonymized", "anonymized"] | None = None
    other: list[str] = Field(default_factory=list)


class ChainSchema(BaseModel):
    layers: list[LayerRequirement]
    policy: GlobalPolicy = Field(default_factory=GlobalPolicy)


# --- Stage 2: Search ------------------------------------------------------------------


class Candidate(BaseModel):
    id: str
    kind: CandidateKind
    name: str
    summary: str
    source_tool: str
    raw: dict[str, Any] = Field(default_factory=dict)


class CandidatePool(BaseModel):
    by_layer: dict[str, list[Candidate]] = Field(default_factory=dict)


class CandidateDraft(BaseModel):
    """LLM-facing: one candidate as the Search model names it."""

    id: str = Field(description="The catalog _id exactly as returned by a tool.")
    name: str
    summary: str = Field(description="1-2 sentences: why it fits this layer.")


class LayerCandidates(BaseModel):
    """LLM-facing: Search output for one layer."""

    candidates: list[CandidateDraft]


# --- Stage 3: Policy ------------------------------------------------------------------


class RuleResult(BaseModel):
    rule: str
    passed: bool
    detail: str
    severity: Literal["hard", "soft"] = "hard"


class ValidationSummary(BaseModel):
    overall_status: str
    feedback_summary: str
    applicable: bool = False
    resource_ids: list[str] = Field(default_factory=list)


class ScoredCandidate(BaseModel):
    candidate: Candidate
    layer_role: str
    rule_results: list[RuleResult] = Field(default_factory=list)
    validation: ValidationSummary | None = None
    excluded: bool = False
    score: float = Field(ge=0.0, le=1.0)
    rationale: str


class ScoredCandidates(BaseModel):
    items: list[ScoredCandidate] = Field(default_factory=list)


class RankedItem(BaseModel):
    """LLM-facing: Policy ranking of one non-excluded candidate."""

    candidate_id: str
    score: float = Field(description="0.0-1.0, higher is better.")
    rationale: str


class PolicyRanking(BaseModel):
    items: list[RankedItem]


# --- Stage 4: Compose -----------------------------------------------------------------


class ChainLink(BaseModel):
    layer_role: str
    candidate_id: str
    name: str
    why: str


class PlannedWrite(BaseModel):
    tool: WriteTool
    arguments: dict[str, str] = Field(default_factory=dict)


class RejectedCandidate(BaseModel):
    candidate_id: str
    name: str
    reason: str


class ChainProposal(BaseModel):
    chain: list[ChainLink]
    justification: str
    negotiation_plan: list[PlannedWrite] = Field(default_factory=list)
    rejected: list[RejectedCandidate] = Field(default_factory=list)


class PlannedArgument(BaseModel):
    key: str
    value: str


class PlannedWriteDraft(BaseModel):
    tool: WriteTool
    arguments: list[PlannedArgument]


class ChainProposalDraft(BaseModel):
    """LLM-facing: Compose output; converted to ChainProposal by the stage."""

    chain: list[ChainLink]
    justification: str
    negotiation_plan: list[PlannedWriteDraft]
    rejected: list[RejectedCandidate]


# --- Trace ----------------------------------------------------------------------------


class LlmCall(BaseModel):
    stage: str
    requested_model: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    duration_ms: int
    fallback_used: bool
    stop_reason: str


class ToolCall(BaseModel):
    name: str
    arguments: dict[str, Any]
    result_preview: str
    duration_ms: int
    is_error: bool


class StageRecord(BaseModel):
    name: str
    status: Literal["ok", "error", "running"] = "running"
    started_at: str
    duration_ms: int = 0
    input_summary: str = ""
    output: dict[str, Any] | None = None
    llm_calls: list[LlmCall] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    error: str | None = None


class StageTrace(BaseModel):
    stages: list[StageRecord] = Field(default_factory=list)


# --- Execution + jobs -----------------------------------------------------------------


class ExecutionResult(BaseModel):
    step: int
    tool: str
    arguments: dict[str, str] = Field(default_factory=dict)
    status: Literal["done", "denied", "error", "skipped"]
    detail: str
    result_id: str | None = None  # `_id` of the record the write tool answered with


class ContractView(BaseModel):
    """The negotiation as the human sees it before and after signing."""

    negotiation_id: str
    status: str
    exchangeable: bool
    not_exchangeable_reason: str
    provider_id: str
    provider_name: str
    consumer_id: str
    consumer_name: str
    provider_offering_name: str
    consumer_offering_name: str
    valid_from: str | None
    valid_until: str | None
    max_access: int | None  # at most this many exchanges; None: no count limit in the terms
    permitted: list[str]
    prohibited: list[str]
    provider_decision_simulated: bool
    signed_by: str | None
    contract_url: str | None


# The verdicts get_exchange_result returns (`verdictOf`, apps/mcp-server/src/pdc-client.ts).
ExchangeToolVerdict = Literal["delivered", "denied", "failed", "pending"]
# "blocked": refused before anything was sent (principal or mandate check).
ExchangeVerdict = Literal[ExchangeToolVerdict, "blocked"]


class ExchangeResult(BaseModel):
    requested_at: str
    data_exchange_id: str | None
    verdict: ExchangeVerdict
    pdc_status: str
    reason: str
    record_count: int | None
    byte_size: int | None
    sample: list[dict[str, Any]]


JobStatus = Literal["running", "done", "error"]


class PipelineResponse(BaseModel):
    proposal: ChainProposal | None
    trace: StageTrace
    mode: Literal["4stage", "single-shot"]
    executed: bool
    reply: str
    execution: list[ExecutionResult] = Field(default_factory=list)
    contract: ContractView | None = None
    exchanges: list[ExchangeResult] = Field(default_factory=list)


class JobView(BaseModel):
    job_id: str
    status: JobStatus
    created_at: str
    finished_at: str | None
    message: str
    execute: bool
    mode: Literal["4stage", "single-shot"] = "4stage"
    trace: StageTrace
    response: PipelineResponse | None
