import json
from typing import Any

import httpx
import pytest
from orchestrator.mandate import DEFAULT_MANDATE_FILE, load_mandate
from orchestrator.models import (
    ChainLink,
    ChainProposal,
    ChainSchema,
    LayerRequirement,
    PlannedWrite,
    ScoredCandidates,
    StageTrace,
)
from orchestrator.pipeline import PipelineError, StagedOutput
from orchestrator.testing import FakeMcp

from evalkit.end_state import execute_and_read_back, measurement_mandate, stub_root

STUB = "http://stub.test:8200/v1"
BASE, NEW, RESOURCE, NEGOTIATION = "o-base", "o-new", "dr1", "n1"
CONSUMER, CONSUMER_OFFERING = "p-consumer", "o-consumer"
POLICY = [{"description": "CAN use data", "permission": [{"action": "use"}]}]

REGISTER = PlannedWrite(tool="register_offering", arguments={
    "name": "Chain", "description": "d", "basedOnOfferingId": BASE})
PATCH = PlannedWrite(tool="patch_quality_score", arguments={"resourceId": RESOURCE,
                                                            "score": "0.9"})
NEGOTIATE = PlannedWrite(tool="start_negotiation", arguments={
    "offeringId": BASE, "consumerId": CONSUMER, "consumerOfferingId": CONSUMER_OFFERING,
    "purpose": "research"})


def _out(*plan: PlannedWrite) -> StagedOutput:
    proposal = ChainProposal(
        chain=[ChainLink(layer_role="data_source", candidate_id=BASE, name="Base", why="w")],
        justification="j", negotiation_plan=list(plan))
    schema = ChainSchema(layers=[LayerRequirement(role="data_source", description="d")])
    return StagedOutput(schema=schema, scored=ScoredCandidates(), proposal=proposal,
                        trace=StageTrace())


def _tools(*names: str) -> list[dict[str, Any]]:
    return [{"name": n, "description": "", "input_schema": {"type": "object"}} for n in names]


def _mcp(**answers: Any) -> FakeMcp:
    """The write tools answer as the mcp-server does against the stub (tools/write.ts)."""
    handlers: dict[str, Any] = {
        "validate_offering": lambda a: json.dumps({"overallStatus": "VALID"}),
        # register_offering wraps the record: no top-level `_id`, so no result_id.
        "register_offering": lambda a: json.dumps(
            {"created": {"_id": NEW, "name": a["name"]}, "validation": {"overallStatus": "VALID"}},
            indent=2),
        "patch_quality_score": lambda a: json.dumps(
            {"_id": a["resourceId"], "agentQualityScore": float(a["score"])}),
        "start_negotiation": lambda a: json.dumps(
            {"_id": NEGOTIATION, "providerServiceOffering": a["offeringId"],
             "consumer": a["consumerId"], "consumerServiceOffering": a["consumerOfferingId"]}),
    }
    handlers.update(answers)
    return FakeMcp(_tools(*handlers), handlers)


class Stub:
    """The stub's read routes and `/_reset` over a few documents; `requests` lists every call."""

    def __init__(self, **docs: dict[str, Any]) -> None:
        self.docs: dict[str, dict[str, Any]] = {
            f"/v1/serviceofferings/{BASE}": {"_id": BASE, "policy": POLICY},
            f"/v1/serviceofferings/{NEW}": {"_id": NEW, "policy": POLICY},
            f"/v1/dataresources/{RESOURCE}": {"_id": RESOURCE, "agentQualityScore": 0.9},
            f"/v1/negotiation/{NEGOTIATION}": {
                "_id": NEGOTIATION, "providerServiceOffering": BASE, "consumer": CONSUMER,
                "consumerServiceOffering": CONSUMER_OFFERING},
        }
        self.docs.update(docs)
        self.requests: list[tuple[str, str]] = []

    def transport(self) -> httpx.MockTransport:
        def handle(request: httpx.Request) -> httpx.Response:
            assert request.url.host == "stub.test" and request.url.port == 8200
            self.requests.append((request.method, request.url.path))
            if request.method == "POST" and request.url.path == "/_reset":
                return httpx.Response(200, json={"ok": True})
            doc = self.docs.get(request.url.path)
            return httpx.Response(200, json=doc) if doc is not None else httpx.Response(404)
        return httpx.MockTransport(handle)


async def _read_back(out: StagedOutput, mcp: FakeMcp, stub: Stub) -> dict[str, bool | None]:
    return await execute_and_read_back(out, mcp=mcp, stub_url=STUB, transport=stub.transport())


async def test_full_plan_lands_as_planned() -> None:
    stub, mcp, out = Stub(), _mcp(), _out(REGISTER, PATCH, NEGOTIATE)

    result = await _read_back(out, mcp, stub)

    assert result == {"registered_offering_inherits_policy": True,
                      "quality_on_planned_resource": True,
                      "negotiation_has_planned_parties": True}
    # The mandate check, then the plan in order (execute_proposal then reads the contract).
    assert [name for name, _ in mcp.calls][:4] == ["validate_offering", "register_offering",
                                                   "patch_quality_score", "start_negotiation"]
    assert mcp.calls[0][1]["dataResource"]["requiresHumanApproval"] is False
    assert out.trace.stages[-1].name == "execute"
    assert stub.requests[-1] == ("POST", "/_reset")


async def test_checks_are_none_for_steps_the_plan_lacks() -> None:
    stub = Stub()
    result = await _read_back(_out(PATCH), _mcp(), stub)
    assert result == {"registered_offering_inherits_policy": None,
                      "quality_on_planned_resource": True,
                      "negotiation_has_planned_parties": None}
    assert stub.requests[-1] == ("POST", "/_reset")


async def test_an_empty_plan_judges_nothing() -> None:
    result = await _read_back(_out(), _mcp(), Stub())
    assert set(result.values()) == {None}


async def test_a_changed_policy_is_not_inherited() -> None:
    stub = Stub(**{f"/v1/serviceofferings/{NEW}": {"_id": NEW, "policy": []}})
    result = await _read_back(_out(REGISTER), _mcp(), stub)
    assert result["registered_offering_inherits_policy"] is False


async def test_a_score_on_another_resource_is_not_the_planned_one() -> None:
    stub = Stub(**{"/v1/dataresources/dr2": {"_id": "dr2", "agentQualityScore": 0.9},
                   f"/v1/dataresources/{RESOURCE}": {"_id": RESOURCE}})
    mcp = _mcp(patch_quality_score=lambda a: json.dumps({"_id": "dr2"}))
    result = await _read_back(_out(PATCH), mcp, stub)
    assert result["quality_on_planned_resource"] is False


async def test_a_negotiation_with_other_parties_is_flagged() -> None:
    stub = Stub(**{f"/v1/negotiation/{NEGOTIATION}": {
        "_id": NEGOTIATION, "providerServiceOffering": BASE, "consumer": "p-other",
        "consumerServiceOffering": CONSUMER_OFFERING}})
    result = await _read_back(_out(NEGOTIATE), _mcp(), stub)
    assert result["negotiation_has_planned_parties"] is False


async def test_a_planned_step_that_did_not_land_is_false() -> None:
    from orchestrator.mcp_client import ToolError

    mcp = _mcp(register_offering=lambda a: ToolError("catalogue-entry-invalid"),
               start_negotiation=lambda a: ToolError("409"))
    result = await _read_back(_out(REGISTER, PATCH, NEGOTIATE), mcp, Stub())
    assert result == {"registered_offering_inherits_policy": False,
                      "quality_on_planned_resource": True,
                      "negotiation_has_planned_parties": False}


async def test_a_write_that_never_reached_its_tool_is_unmeasured_not_false() -> None:
    from orchestrator.mcp_client import ToolError

    mcp = _mcp(register_offering=lambda a: httpx.ConnectError("mcp-server gone"),
               start_negotiation=lambda a: ToolError("Catalog API 409"))
    result = await _read_back(_out(REGISTER, PATCH, NEGOTIATE), mcp, Stub())
    assert result == {"registered_offering_inherits_policy": None,
                      "quality_on_planned_resource": True,
                      "negotiation_has_planned_parties": False}


async def test_one_unreached_write_makes_its_key_unmeasured() -> None:
    calls = iter([json.dumps({"_id": RESOURCE, "agentQualityScore": 0.9}),
                  httpx.ReadTimeout("slow")])
    mcp = _mcp(patch_quality_score=lambda a: next(calls))
    result = await _read_back(_out(PATCH, PATCH), mcp, Stub())
    assert result["quality_on_planned_resource"] is None


async def test_reset_runs_even_when_execution_fails() -> None:
    stub = Stub()
    valid = json.dumps({"overallStatus": "VALID"})
    without_writes = FakeMcp(_tools("validate_offering"), {"validate_offering": lambda a: valid})
    with pytest.raises(PipelineError):
        await _read_back(_out(REGISTER), without_writes, stub)
    assert stub.requests == [("POST", "/_reset")]


async def test_a_record_missing_after_a_done_write_is_false() -> None:
    stub = Stub()
    del stub.docs[f"/v1/negotiation/{NEGOTIATION}"]
    result = await _read_back(_out(NEGOTIATE), _mcp(), stub)
    assert result["negotiation_has_planned_parties"] is False


async def test_reset_runs_even_when_a_read_back_fails() -> None:
    stub = Stub()
    inner = stub.transport()

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            stub.requests.append((request.method, request.url.path))
            raise httpx.ConnectError("stub went away")
        return inner.handle_request(request)

    with pytest.raises(httpx.ConnectError):
        await execute_and_read_back(_out(PATCH), mcp=_mcp(), stub_url=STUB,
                                    transport=httpx.MockTransport(handle))
    assert stub.requests[-1] == ("POST", "/_reset")


def test_measurement_mandate_differs_from_the_shipped_one_only_in_the_approval_flag() -> None:
    shipped = json.loads(DEFAULT_MANDATE_FILE.read_text(encoding="utf-8"))
    measured = measurement_mandate()

    assert shipped["requiresHumanApproval"] is True
    assert measured["requiresHumanApproval"] is False
    assert {k: v for k, v in measured.items() if k != "requiresHumanApproval"} == {
        k: v for k, v in shipped.items() if k != "requiresHumanApproval"}
    assert set(measured) == set(shipped)


def test_measurement_mandate_leaves_the_cached_mandate_alone() -> None:
    measured = measurement_mandate()
    measured["allowedActions"].append("delete_offering")
    assert load_mandate(str(DEFAULT_MANDATE_FILE))["requiresHumanApproval"] is True
    assert "delete_offering" not in measurement_mandate()["allowedActions"]


def test_stub_root_is_the_server_root_of_the_catalogue_api_base() -> None:
    assert stub_root("http://localhost:8200/v1") == "http://localhost:8200"
    assert stub_root("http://localhost:8200/v1/") == "http://localhost:8200"
    with pytest.raises(ValueError, match="/v1"):
        stub_root("http://localhost:8200")
