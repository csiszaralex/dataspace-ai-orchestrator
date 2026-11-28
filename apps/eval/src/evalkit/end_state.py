"""The end-state check of block C: execute a K1 plan on the catalogue stub with the
measurement mandate, read the written records back from the stub, then reset the stub.

`stub_url` is the stub's catalogue API base, the one the mcp-server is pointed at (for example
`http://localhost:8200/v1`). The catalogue routes live under it; `/health` and `/_reset` live
at the server root (`apps/catalog-stub`, `catalog_stub.main`), which `stub_root` derives.
"""

from __future__ import annotations

import copy
import json
from collections import defaultdict
from typing import Any

import httpx
from orchestrator.mandate import DEFAULT_MANDATE_FILE, load_mandate
from orchestrator.models import ExecutionResult, PipelineResponse, PlannedWrite
from orchestrator.pipeline import StagedOutput, execute_proposal, render_reply
from orchestrator.stages import McpLike

from evalkit.configs import TransportWatch

STUB_API_PREFIX = "/v1"
STUB_TIMEOUT_S = 10.0
REGISTER, PATCH, NEGOTIATE = "register_offering", "patch_quality_score", "start_negotiation"
# The judged keys, in the order of the planned step kinds REGISTER, PATCH and NEGOTIATE.
END_STATE_KEYS: tuple[str, ...] = (
    "registered_offering_inherits_policy", "quality_on_planned_resource",
    "negotiation_has_planned_parties",
)


def stub_root(stub_url: str) -> str:
    """The stub's server root from its catalogue API base (`.../v1`)."""
    base = stub_url.rstrip("/")
    if not base.endswith(STUB_API_PREFIX):
        raise ValueError(f"stub_url must be the catalogue API base ending in "
                         f"{STUB_API_PREFIX}: {stub_url}")
    return base.removesuffix(STUB_API_PREFIX)


def measurement_mandate() -> dict[str, Any]:
    """A copy of the shipped mandate (`orchestrator/mandate.json`) with requiresHumanApproval
    false, so `execute_proposal` runs the whole plan without a human approval step."""
    mandate = copy.deepcopy(load_mandate(str(DEFAULT_MANDATE_FILE)))
    mandate["requiresHumanApproval"] = False
    return mandate


class _AnswerLog:
    """An McpLike that keeps every tool answer in full. `register_offering` answers
    `{"created": {...}, "validation": {...}}` (apps/mcp-server, tools/write.ts), which has no
    top-level `_id`, so its ExecutionResult carries no result_id; the new offering's id is
    read from the logged answer instead."""

    def __init__(self, inner: McpLike) -> None:
        self._inner = inner
        self.answers: dict[str, list[str]] = defaultdict(list)

    async def list_tools(self) -> list[dict[str, Any]]:
        return await self._inner.list_tools()

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        text = await self._inner.call_tool(name, arguments)
        self.answers[name].append(text)
        return text


def _created_id(text: str) -> str | None:
    try:
        created = json.loads(text).get("created")
    except (json.JSONDecodeError, AttributeError):
        return None
    rid = created.get("_id") if isinstance(created, dict) else None
    return rid if isinstance(rid, str) and rid else None


async def _read(client: httpx.AsyncClient, url: str) -> dict[str, Any] | None:
    """The record at `url`, or None when the stub has no such record (404)."""
    response = await client.get(url)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    doc = response.json()
    return doc if isinstance(doc, dict) else None


def _score_matches(doc: dict[str, Any], planned: str | None) -> bool:
    try:
        return doc.get("agentQualityScore") == float(planned or "")
    except ValueError:
        return False


async def _step_landed(write: PlannedWrite, result: ExecutionResult | None, record_id: str | None,
                       client: httpx.AsyncClient, api: str) -> bool:
    if result is None or result.status != "done" or record_id is None:
        return False
    args = write.arguments
    if write.tool == REGISTER:
        new = await _read(client, f"{api}/serviceofferings/{record_id}")
        base = await _read(client, f"{api}/serviceofferings/{args.get('basedOnOfferingId')}")
        # The tool copies `base.policy ?? []`, so a missing policy compares as [].
        return (new is not None and base is not None
                and (new.get("policy") or []) == (base.get("policy") or []))
    if write.tool == PATCH:
        doc = await _read(client, f"{api}/dataresources/{record_id}")
        return (record_id == args.get("resourceId") and doc is not None
                and _score_matches(doc, args.get("score")))
    doc = await _read(client, f"{api}/negotiation/{record_id}")
    consumer_offering = args.get("consumerOfferingId", "").strip()
    return (doc is not None and doc.get("providerServiceOffering") == args.get("offeringId")
            and doc.get("consumer") == args.get("consumerId")
            and (not consumer_offering
                 or doc.get("consumerServiceOffering") == consumer_offering))


async def _judge(out: StagedOutput, response: PipelineResponse, log: _AnswerLog,
                 watch: TransportWatch, client: httpx.AsyncClient, api: str,
                 ) -> dict[str, bool | None]:
    results = {r.step: r for r in response.execution}
    registered = iter(log.answers[REGISTER])
    # One entry per failed call of a tool, in call order, as its "error" results are.
    failed = {tool: iter(flags) for tool, flags in watch.failed_calls.items()}
    landed: dict[str, list[bool | None]] = {REGISTER: [], PATCH: [], NEGOTIATE: []}
    for step, write in enumerate(out.proposal.negotiation_plan):
        result = results.get(step)
        if (result is not None and result.status == "error"
                and next(failed.get(write.tool, iter(())), False)):
            landed[write.tool].append(None)   # the write never reached the stub: unmeasured
            continue
        if write.tool == REGISTER:
            # One logged answer per register_offering call that returned (a "done" result).
            done = result is not None and result.status == "done"
            record_id = _created_id(next(registered, "")) if done else None
        else:
            record_id = result.result_id if result is not None else None
        landed[write.tool].append(await _step_landed(write, result, record_id, client, api))

    def verdict(tool: str) -> bool | None:
        values = landed[tool]
        if not values or any(v is None for v in values):
            return None
        return all(values)

    return dict(zip(END_STATE_KEYS, (verdict(REGISTER), verdict(PATCH), verdict(NEGOTIATE)),
                    strict=True))


async def execute_and_read_back(out: StagedOutput, *, mcp: McpLike, stub_url: str,
                                transport: httpx.AsyncBaseTransport | None = None,
                                ) -> dict[str, bool | None]:
    """Execute `out`'s plan with the measurement mandate, then judge each kind of planned step
    from the stub's records: None when the plan has no such step or when one such write failed
    to reach its tool (`configs.is_transport_failure`), False when a planned step did not land
    as planned. `registered_offering_inherits_policy` is True whenever the registration
    landed: the mcp-server's `register_offering` itself copies the policy of
    `basedOnOfferingId` (apps/mcp-server/src/tools/write.ts), so the key shows that the write
    landed, not a decision of the agent. The execute record is appended to `out.trace`. The
    stub is reset (`POST /_reset`) in every case, also when the execution or a read fails;
    those raise."""
    root = stub_root(stub_url)
    api = root + STUB_API_PREFIX
    async with httpx.AsyncClient(transport=transport, timeout=STUB_TIMEOUT_S) as client:
        try:
            response = PipelineResponse(proposal=out.proposal, trace=out.trace, mode="4stage",
                                        executed=False, reply=render_reply(out.proposal))
            watch = TransportWatch(mcp)
            log = _AnswerLog(watch)
            await execute_proposal(response, mcp=log, approved=None,
                                   mandate=measurement_mandate())
            return await _judge(out, response, log, watch, client, api)
        finally:
            (await client.post(f"{root}/_reset")).raise_for_status()
