"""Execute stage (DS4Skills UC-16): the approved steps of the Compose stage's
negotiation_plan are carried out through the mcp-server's write tools — only after the mandate
document was formally validated (validator, ds4s:AgentMandate) and each action passed the
deterministic mandate check. Nothing here can reach the live catalogue: the write tools exist
only when the mcp-server runs against the stub."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from .logging_config import get_logger, truncate
from .mandate import check_write
from .models import WRITE_TOOLS, ChainProposal, ExecutionResult, StageRecord
from .stages import McpLike, StageError, call_recorded

log = get_logger("orchestrator.execute")

MANDATE_PROFILE = "ds4s:AgentMandate"


class ExecutionOutput(BaseModel):
    results: list[ExecutionResult] = Field(default_factory=list)


async def _assert_mandate_valid(mandate: dict[str, Any], mcp: McpLike, record: StageRecord) -> None:
    text, is_error = await call_recorded(
        "validate_offering", {"dataResource": mandate, "profile": MANDATE_PROFILE}, mcp, record,
    )
    if is_error:
        raise StageError(f"mandate could not be validated: {text}")
    try:
        status = str(json.loads(text)["overallStatus"])
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise StageError(f"mandate could not be validated: unparseable result ({exc})") from exc
    if status not in ("VALID", "VALID_WITH_WARNING"):
        raise StageError(f"mandate document is {status}: not executing")


async def run_execute(
    proposal: ChainProposal, approved: set[int] | None, mcp: McpLike, record: StageRecord,
    mandate: dict[str, Any],
) -> ExecutionOutput:
    plan = proposal.negotiation_plan
    record.input_summary = (f"{len(plan)} planned writes; approved: "
                            f"{'all' if approved is None else sorted(approved)}")
    available = {t["name"] for t in await mcp.list_tools()}
    missing = {w.tool for w in plan if w.tool in WRITE_TOOLS} - available
    if missing:
        raise StageError(f"write tools unavailable: {sorted(missing)} "
                         "(CATALOG_WRITE_ENABLED=false or non-stub catalogue)")
    await _assert_mandate_valid(mandate, mcp, record)

    results: list[ExecutionResult] = []
    writes = 0
    for i, write in enumerate(plan):
        if approved is not None and i not in approved:
            results.append(ExecutionResult(step=i, tool=write.tool, arguments=write.arguments,
                                           status="skipped",
                                           detail="not approved by the human approver"))
            continue
        decision = check_write(mandate, write.tool, writes)
        if not decision.allowed:
            results.append(ExecutionResult(step=i, tool=write.tool, arguments=write.arguments,
                                           status="denied", detail=decision.reason))
            continue
        text, is_error = await call_recorded(write.tool, dict(write.arguments), mcp, record)
        writes += 1
        results.append(ExecutionResult(step=i, tool=write.tool, arguments=write.arguments,
                                       status="error" if is_error else "done",
                                       detail=truncate(text, 300)))
    log.info("execute: %s", [(r.step, r.status) for r in results])
    return ExecutionOutput(results=results)
