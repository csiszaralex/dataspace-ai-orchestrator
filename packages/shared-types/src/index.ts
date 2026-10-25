// Hand-maintained mirror of apps/orchestrator/src/orchestrator/models.py (snake_case, no aliases).
export type LayerRole = "data_source" | "processing" | "consumer";
export type CandidateKind = "offering" | "infrastructure" | "participant";
export type WriteTool = "register_offering" | "patch_quality_score" | "start_negotiation";

export type LayerRequirement = { role: LayerRole; description: string; required_capabilities: string[] };
export type GlobalPolicy = {
  region: string | null;
  commercial_use: boolean | null;
  pii_handling: "raw" | "pseudonymized" | "anonymized" | null;
  other: string[];
};
export type ChainSchema = { layers: LayerRequirement[]; policy: GlobalPolicy };

export type Candidate = {
  id: string; kind: CandidateKind; name: string; summary: string; source_tool: string;
  raw: Record<string, unknown>;
};
export type CandidatePool = { by_layer: Record<string, Candidate[]> };

export type RuleResult = { rule: string; passed: boolean; detail: string; severity: "hard" | "soft" };
export type ValidationSummary = {
  overall_status: string; feedback_summary: string; applicable: boolean; resource_ids: string[];
};
export type ScoredCandidate = {
  candidate: Candidate; layer_role: string; rule_results: RuleResult[];
  validation: ValidationSummary | null; excluded: boolean; score: number; rationale: string;
};
export type ScoredCandidates = { items: ScoredCandidate[] };

export type ChainLink = { layer_role: string; candidate_id: string; name: string; why: string };
export type PlannedWrite = { tool: WriteTool; arguments: Record<string, string> };
export type RejectedCandidate = { candidate_id: string; name: string; reason: string };
export type ChainProposal = {
  chain: ChainLink[]; justification: string; negotiation_plan: PlannedWrite[]; rejected: RejectedCandidate[];
};

export type LlmCall = {
  stage: string; requested_model: string; model: string; input_tokens: number; output_tokens: number;
  duration_ms: number; fallback_used: boolean; stop_reason: string;
};
export type ToolCall = {
  name: string; arguments: Record<string, unknown>; result_preview: string; duration_ms: number; is_error: boolean;
};
export type StageStatus = "ok" | "error" | "running";
export type StageRecord = {
  name: string; status: StageStatus; started_at: string; duration_ms: number; input_summary: string;
  output: Record<string, unknown> | null; llm_calls: LlmCall[]; tool_calls: ToolCall[]; error: string | null;
};
export type StageTrace = { stages: StageRecord[] };

export type ExecutionStatus = "done" | "denied" | "error" | "skipped";
export type ExecutionResult = {
  step: number; tool: string; arguments: Record<string, string>; status: ExecutionStatus; detail: string;
};
export type PipelineResponse = {
  proposal: ChainProposal | null; trace: StageTrace; mode: "4stage" | "single-shot"; executed: boolean;
  reply: string; execution: ExecutionResult[];
};

export type JobStatus = "running" | "done" | "error";
export type PipelineMode = "4stage" | "single-shot";
export type JobView = {
  job_id: string; status: JobStatus; created_at: string; finished_at: string | null; message: string;
  execute: boolean; mode: PipelineMode; trace: StageTrace; response: PipelineResponse | null;
};
export type JobAccepted = { job_id: string; status: string };
export type MandateSummary = {
  mandateId?: string; version?: string; status?: string; requiresHumanApproval?: boolean;
  maxWritesPerRun?: number; error?: string;
};
export type HealthInfo = { status: string; execute_allowed: boolean; mandate?: MandateSummary };
