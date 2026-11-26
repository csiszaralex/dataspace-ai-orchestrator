import pytest

from orchestrator.contract import load_contract
from orchestrator.mcp_client import ToolError
from orchestrator.models import StageRecord
from orchestrator.stages import StageError
from tests.fakes import (
    CONSUMER_OFFERING,
    PRINCIPAL,
    PROVIDER,
    FakeMcp,
    catalogue_read_handlers,
    negotiation_record,
)

TOOLS = [{"name": n, "description": "", "input_schema": {"type": "object"}}
         for n in ("get_negotiation", "get_participant", "get_service_offering")]


def _record() -> StageRecord:
    return StageRecord(name="execute", started_at="t")


async def test_contract_view_shows_parties_terms_and_the_simulated_provider_decision() -> None:
    mcp = FakeMcp(TOOLS, catalogue_read_handlers(negotiation_record()))
    record = _record()
    view = await load_contract("n1", mcp, record)
    assert (view.negotiation_id, view.status, view.exchangeable) == ("n1", "SignatureReady", True)
    assert view.not_exchangeable_reason == ""
    assert (view.provider_id, view.provider_name) == (PROVIDER, "Provider Ltd")
    assert (view.consumer_id, view.consumer_name) == (PRINCIPAL, "Consumer Corp")
    assert (view.provider_offering_name, view.consumer_offering_name) == (
        "Grades API", "Skills Dashboard")
    assert (view.valid_from, view.valid_until) == ("2026-11-23T10:00:00Z", "2026-12-23T10:00:00Z")
    assert view.max_access == 2
    assert view.permitted == ["use"] and view.prohibited == ["distribute"]
    assert view.provider_decision_simulated is True
    assert view.signed_by is None and view.contract_url is None
    assert [t.name for t in record.tool_calls] == [
        "get_negotiation", "get_participant", "get_participant",
        "get_service_offering", "get_service_offering"]


async def test_signed_contract_shows_signer_and_url() -> None:
    neg = negotiation_record(negotiationStatus="Signed", contract="http://cm/contracts/c1",
                             signatures={"consumer": "Approver", "provider": "P (simulated)"})
    view = await load_contract("n1", FakeMcp(TOOLS, catalogue_read_handlers(neg)), _record())
    assert (view.status, view.signed_by, view.contract_url) == (
        "Signed", "Approver", "http://cm/contracts/c1")


@pytest.mark.parametrize("terms_patch", [{"maxAccess": None}, {"maxAccess": "2"}, {"maxAccess": 0},
                                         {"maxAccess": True}, {}])
async def test_max_access_is_none_unless_the_terms_carry_a_positive_number(
    terms_patch: dict[str, object],
) -> None:
    neg = negotiation_record()
    terms = {k: v for k, v in neg["terms"].items() if k != "maxAccess"} | terms_patch
    mcp = FakeMcp(TOOLS, catalogue_read_handlers({**neg, "terms": terms}))
    view = await load_contract("n1", mcp, _record())
    assert view.max_access is None


async def test_not_exchangeable_negotiation_without_terms() -> None:
    neg = negotiation_record(negotiationStatus="Requested", exchangeable=False,
                             notExchangeableReason="consumer has no dataspaceEndpoint",
                             terms=None, history=[{"status": "Requested", "at": "t",
                                                   "actor": "consumer", "simulated": False}])
    view = await load_contract("n1", FakeMcp(TOOLS, catalogue_read_handlers(neg)), _record())
    assert view.exchangeable is False
    assert view.not_exchangeable_reason == "consumer has no dataspaceEndpoint"
    assert view.valid_from is None and view.permitted == [] and view.prohibited == []
    assert view.max_access is None
    assert view.provider_decision_simulated is False


async def test_unreadable_negotiation_is_a_stage_error() -> None:
    mcp = FakeMcp(TOOLS, catalogue_read_handlers(negotiation_record()))
    with pytest.raises(StageError, match="negotiation ghost"):
        await load_contract("ghost", mcp, _record())
    garbage = FakeMcp(TOOLS, {"get_negotiation": lambda a: "not json"})
    with pytest.raises(StageError, match="negotiation n1"):
        await load_contract("n1", garbage, _record())


async def test_unreadable_names_fall_back_to_the_ids() -> None:
    handlers = catalogue_read_handlers(negotiation_record())
    handlers["get_participant"] = lambda a: ToolError("participant down")
    handlers["get_service_offering"] = lambda a: "[]"
    view = await load_contract("n1", FakeMcp(TOOLS, handlers), _record())
    assert (view.provider_name, view.consumer_name) == (PROVIDER, PRINCIPAL)
    assert view.consumer_offering_name == CONSUMER_OFFERING
