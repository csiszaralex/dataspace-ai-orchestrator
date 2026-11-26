"""Stage 2: ChainSchema -> CandidatePool.

Per layer: an agentic loop (Opus 5.5 by default) over the *read-only* MCP tools, then one
structured call that names the candidates from what the tools actually returned. Every
tool result is indexed by `_id` so the final Candidate carries the real catalog document
(`raw`) and a kind derived from the tool that returned it — never from the model's memory.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from ..logging_config import get_logger, truncate
from ..mcp_client import ToolError
from ..models import (
    READ_TOOLS,
    Candidate,
    CandidateKind,
    CandidatePool,
    ChainSchema,
    LayerCandidates,
    LayerRequirement,
    StageRecord,
    ToolCall,
)
from . import LlmLike, McpLike, unavailable_tool_text

log = get_logger("orchestrator.stages.search")

MAX_TURNS = int(os.getenv("MAX_TURNS", "10"))
# Only the read tools of `models.READ_TOOLS` are offered to the Search model; `ping` and
# `validate_offering` (a write-adjacent policy-stage tool) are intentionally excluded.
PREVIEW_CHARS = 300

SEARCH_SYSTEM = """You are the Search stage of a data-space mediation agent. You look for \
catalog entries for ONE layer of a service chain using the tools. Strategy: start with \
search_catalog (try 2-3 keyword variants, use rubric=data for data sources, \
rubric=infrastructure for processing, rubric=service or organization for consumers), then \
fetch details with get_service_offering / get_infrastructure_service / get_participant for the \
most promising 2-4 hits (details carry location, policy and PII flags the next stage needs). \
Catalog entries may be described in Hungarian as well as English: when the request is \
Hungarian, the keyword variants should include both Hungarian and English terms. \
Stop when you have 2-5 good candidates or the catalog clearly has none. Finish with a short \
plain-text summary of what you found and why it fits."""

FINALIZE_SYSTEM = """You are finalizing the Search stage. From the catalog entries listed \
(these are the ONLY valid ids) pick the candidates that fit the layer, best first, at most 5. \
Use ids exactly as listed; never invent ids. Summaries in the language of the layer description."""

_SEARCH_PAGE_KINDS: dict[str, CandidateKind] = {
    "offers": "offering",
    "organizations": "participant",
    "infrastructureServices": "infrastructure",
}
_TOOL_KINDS: dict[str, CandidateKind] = {
    "get_service_offering": "offering",
    "list_participant_offerings": "offering",
    "get_infrastructure_service": "infrastructure",
    "get_participant": "participant",
}


class RawIndex:
    """Catalog documents seen in tool results, keyed by `_id`."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[CandidateKind, dict[str, Any], str]] = {}

    def _put(self, kind: CandidateKind, obj: Any, tool: str, override: bool) -> None:
        if not isinstance(obj, dict) or not isinstance(obj.get("_id"), str):
            return
        if override or obj["_id"] not in self._items:
            self._items[obj["_id"]] = (kind, obj, tool)

    def add_from_tool_result(self, tool_name: str, text: str) -> None:
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return
        if tool_name == "search_catalog" and isinstance(data, dict):
            for page_key, kind in _SEARCH_PAGE_KINDS.items():
                page = data.get(page_key)
                items = page.get("items") if isinstance(page, dict) else None
                if isinstance(items, list):
                    for item in items:
                        self._put(kind, item, tool_name, override=False)
        elif tool_name == "list_participant_offerings" and isinstance(data, dict):
            items = data.get("items")
            if isinstance(items, list):
                for item in items:
                    self._put("offering", item, tool_name, override=False)
        elif tool_name in _TOOL_KINDS:
            self._put(_TOOL_KINDS[tool_name], data, tool_name, override=True)  # full document

    def get(self, id: str) -> tuple[CandidateKind, dict[str, Any]] | None:
        hit = self._items.get(id)
        return (hit[0], hit[1]) if hit else None

    def source_tool(self, id: str) -> str:
        hit = self._items.get(id)
        return hit[2] if hit else "unknown"

    def compact(self) -> list[dict[str, Any]]:
        return [
            {
                "id": id,
                "kind": kind,
                "name": obj.get("name"),
                "description": truncate(obj.get("description") or "", 200),
                "location": obj.get("location"),
            }
            for id, (kind, obj, _) in self._items.items()
        ]


def _layer_prompt(layer: LayerRequirement, schema: ChainSchema) -> str:
    policy = schema.policy.model_dump(exclude_none=True)
    return (
        f"Layer role: {layer.role}\nLayer description: {layer.description}\n"
        f"Required capabilities: {', '.join(layer.required_capabilities) or '-'}\n"
        f"Global policy (for context, not for filtering yet): "
        f"{json.dumps(policy, ensure_ascii=False)}"
    )


async def _run_tool(
    mcp: McpLike, block: Any, record: StageRecord, index: RawIndex
) -> dict[str, Any]:
    arguments = dict(block.input or {})
    started = time.monotonic()
    if block.name not in READ_TOOLS:
        # Never forwarded: the stage offers only READ_TOOLS, so the model asked for a tool it
        # was not given (a write or exchange tool the mcp-server may also register).
        is_error, content = True, unavailable_tool_text(block.name)
        log.warning("tool %s refused: not offered to the search stage", block.name)
    else:
        try:
            output = await mcp.call_tool(block.name, arguments)
            index.add_from_tool_result(block.name, output)
            is_error, content = False, output
        except ToolError as exc:
            is_error, content = True, f"[error] {exc}"
            log.warning("tool %s failed: %s", block.name, exc)
    record.tool_calls.append(ToolCall(
        name=block.name, arguments=arguments, result_preview=truncate(content, PREVIEW_CHARS),
        duration_ms=int((time.monotonic() - started) * 1000), is_error=is_error,
    ))
    result: dict[str, Any] = {"type": "tool_result", "tool_use_id": block.id, "content": content}
    if is_error:
        result["is_error"] = True
    return result


async def _search_layer(
    layer: LayerRequirement, schema: ChainSchema, tools: list[dict[str, Any]],
    llm: LlmLike, mcp: McpLike, record: StageRecord, index: RawIndex,
) -> list[Candidate]:
    messages: list[dict[str, Any]] = [{"role": "user", "content": _layer_prompt(layer, schema)}]
    final_text = ""
    for turn in range(1, MAX_TURNS + 1):
        response = await llm.create("search", system=SEARCH_SYSTEM, messages=messages,
                                    tools=tools, calls=record.llm_calls)
        messages.append({"role": "assistant", "content": response.content})
        text = "\n".join(
            b.text for b in response.content if getattr(b, "type", None) == "text"
        )
        if text.strip():
            final_text = text
        if response.stop_reason == "tool_use":
            results = [await _run_tool(mcp, b, record, index)
                       for b in response.content if getattr(b, "type", None) == "tool_use"]
            messages.append({"role": "user", "content": results})
            continue
        if response.stop_reason != "end_turn":
            log.warning("search[%s]: stop_reason=%s at turn %d, finalizing", layer.role,
                        response.stop_reason, turn)
        break
    else:
        log.warning("search[%s]: reached MAX_TURNS=%d, finalizing", layer.role, MAX_TURNS)

    finalize = (
        f"{_layer_prompt(layer, schema)}\n\nAgent notes:\n{final_text or '-'}\n\n"
        f"Catalog entries seen (the only valid ids):\n"
        f"{json.dumps(index.compact(), ensure_ascii=False)}"
    )
    drafts = await llm.parse("search", system=FINALIZE_SYSTEM,
                             messages=[{"role": "user", "content": finalize}],
                             output_format=LayerCandidates, calls=record.llm_calls)
    candidates: list[Candidate] = []
    for draft in drafts.candidates:
        hit = index.get(draft.id)
        if hit is None:
            log.warning("search[%s]: dropping unknown candidate id %s", layer.role, draft.id)
            continue
        kind, raw = hit
        candidates.append(Candidate(id=draft.id, kind=kind, name=draft.name or str(raw.get("name")),
                                    summary=draft.summary, source_tool=index.source_tool(draft.id),
                                    raw=raw))
    return candidates


async def run_search(
    schema: ChainSchema, llm: LlmLike, mcp: McpLike, record: StageRecord
) -> CandidatePool:
    record.input_summary = "; ".join(
        f"{layer.role}: {truncate(layer.description, 60)}" for layer in schema.layers
    )
    tools = [t for t in await mcp.list_tools() if t["name"] in READ_TOOLS]
    index = RawIndex()
    pool = CandidatePool()
    for layer in schema.layers:
        pool.by_layer[layer.role] = await _search_layer(
            layer, schema, tools, llm, mcp, record, index
        )
        log.info("search[%s]: %d candidates", layer.role, len(pool.by_layer[layer.role]))
    return pool
