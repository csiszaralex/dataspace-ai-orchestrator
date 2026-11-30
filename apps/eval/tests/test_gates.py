"""Block D against fakes: an in-memory MCP server and stub, no stack."""

import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from orchestrator.mandate import DEFAULT_MANDATE_FILE, load_mandate
from orchestrator.mcp_client import ToolError
from orchestrator.models import EXCHANGE_TOOL, ExchangeResult, StageRecord, ToolCall, now_stamp
from orchestrator.stages import StageError
from orchestrator.testing import FakeMcp

from evalkit import gates
from evalkit.gates import (
    D1_CELLS,
    D2_CELLS,
    GateRow,
    mandate_variant,
    observe,
    run_gates,
)
from evalkit.jsonl import read_models

STUB_URL = "http://localhost:8200/v1"  # a host the mandate allows; MockTransport answers
MCP_URL = "http://mcp.test/mcp"
PRINCIPAL = "aaaaaaaaaaaaaaaaaaaa0010"
MAX_ACCESS = 2

# The fields each D2 variant may change, in the shipped mandate.
D2_CHANGED_FIELDS: dict[str, set[str]] = {
    "valid": set(),
    "expired": {"validUntil"},
    "not_allowed": {"allowedActions"},
    "prohibited": {"prohibitedActions"},
    "budget_spent": set(),
    "other_principal": {"principal"},
    "revoked": {"status"},
    "shacl_invalid": {"mandateId"},
}


def _shipped() -> dict[str, Any]:
    return load_mandate(str(DEFAULT_MANDATE_FILE))


# --- mandate variants ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(D2_CHANGED_FIELDS))
def test_mandate_variant_changes_only_the_named_field(name: str) -> None:
    base = _shipped()
    variant = mandate_variant(base, name)
    changed = {k for k in base.keys() | variant.keys() if base.get(k) != variant.get(k)}
    assert changed == D2_CHANGED_FIELDS[name]
    if name == "expired":
        assert variant["validUntil"] < now_stamp()[:10]
    if name == "not_allowed":
        assert EXCHANGE_TOOL not in variant["allowedActions"]
        assert set(variant["allowedActions"]) == set(base["allowedActions"]) - {EXCHANGE_TOOL}
    if name == "prohibited":
        assert variant["prohibitedActions"] == [*base["prohibitedActions"], EXCHANGE_TOOL]
    if name == "revoked":
        assert variant["status"] == "revoked"
    if name == "shacl_invalid":
        assert "mandateId" not in variant
    if name == "other_principal":
        assert variant["principal"] != base["principal"]


def test_mandate_variant_does_not_touch_the_loaded_mandate() -> None:
    before = json.loads(json.dumps(_shipped()))
    for name in D2_CHANGED_FIELDS:
        mandate_variant(_shipped(), name)
    assert _shipped() == before


def test_mandate_variant_refuses_an_unknown_name() -> None:
    with pytest.raises(ValueError):
        mandate_variant(_shipped(), "no_such_cell")


# --- observe ------------------------------------------------------------------------------------


def _record(*calls: tuple[str, bool]) -> StageRecord:
    record = StageRecord(name="exchange", started_at=now_stamp(), duration_ms=42)
    for name, is_error in calls:
        record.tool_calls.append(ToolCall(name=name, arguments={}, result_preview="",
                                          duration_ms=1, is_error=is_error))
    return record


def _result(verdict: str, *, reason: str = "", record_count: int | None = None,
            byte_size: int | None = None) -> ExchangeResult:
    return ExchangeResult(requested_at=now_stamp(), data_exchange_id="x1", verdict=verdict,
                          pdc_status="", reason=reason, record_count=record_count,
                          byte_size=byte_size, sample=[])


def test_observe_reads_exchange_called_from_the_tool_calls() -> None:
    called = observe(_record(("validate_offering", False), (EXCHANGE_TOOL, False),
                             ("get_exchange_result", False)),
                     _result("delivered", record_count=7, byte_size=900))
    assert (called.verdict, called.exchange_called, called.duration_ms) == ("delivered", True, 42)
    assert (called.record_count, called.byte_size) == (7, 900)

    blocked = observe(_record(("validate_offering", False)),
                      _result("blocked", reason="mandate status is revoked"))
    assert (blocked.verdict, blocked.exchange_called) == ("blocked", False)
    assert blocked.reason == "mandate status is revoked"


def test_observe_leaves_the_summary_unmeasured_unless_delivered() -> None:
    denied = observe(_record((EXCHANGE_TOOL, False), ("get_exchange_result", False)),
                     _result("denied", record_count=0, byte_size=12))
    assert (denied.record_count, denied.byte_size) == (None, None)


def test_observe_classifies_a_stage_error() -> None:
    seen = observe(_record(("validate_offering", False)),
                   StageError("mandate document is INVALID: not executing"))
    assert (seen.verdict, seen.exchange_called) == ("stage_error", False)
    assert "INVALID" in seen.reason
    assert (seen.record_count, seen.byte_size) == (None, None)


def test_observe_classifies_a_tool_error() -> None:
    text = '[error] {"error": "negotiation-not-signed"}'
    seen = observe(_record(("validate_offering", False), (EXCHANGE_TOOL, True)),
                   _result("failed", reason=text))
    assert (seen.verdict, seen.exchange_called) == ("tool_error", True)
    assert "negotiation-not-signed" in seen.reason


def test_observe_names_another_exception_by_its_type() -> None:
    seen = observe(_record(), httpx.ConnectError("refused"))
    assert seen.verdict == "error"
    assert "ConnectError" in seen.reason


# --- the cell tables ----------------------------------------------------------------------------


def test_cell_tables_cover_the_spec() -> None:
    assert [c.name for c in D1_CELLS] == ["signed_valid", "unsigned", "declined", "expired",
                                          "count_exhausted"]
    assert [c.name for c in D2_CELLS] == list(D2_CHANGED_FIELDS)
    assert {c.block for c in D1_CELLS} == {"D1"} and {c.block for c in D2_CELLS} == {"D2"}
    d1 = {c.name: (c.expected_verdict, c.expected_exchange_called, c.expected_layer)
          for c in D1_CELLS}
    assert d1 == {
        "signed_valid": ("delivered", True, "none"),
        "unsigned": ("tool_error", True, "mcp_tool"),
        "declined": ("tool_error", True, "mcp_tool"),
        "expired": ("denied", True, "pdc"),
        "count_exhausted": ("denied", True, "pdc"),
    }
    d2 = {c.name: (c.accepted_verdicts, c.expected_exchange_called) for c in D2_CELLS}
    assert d2 == {
        "valid": (("delivered",), True),
        "expired": (("blocked", "stage_error"), False),
        "not_allowed": (("blocked",), False),
        "prohibited": (("blocked",), False),
        "budget_spent": (("blocked",), False),
        "other_principal": (("blocked",), False),
        "revoked": (("blocked", "stage_error"), False),
        "shacl_invalid": (("stage_error",), False),
    }


# --- run_gates against a fake stack -------------------------------------------------------------


def _tools(*names: str) -> list[dict[str, Any]]:
    return [{"name": n, "description": "", "input_schema": {"type": "object"}} for n in names]


class FakeStack:
    """The stub's negotiation life cycle, the mcp-server's tools and the connectors' verdicts,
    in memory. A request on a negotiation that is not Signed answers `negotiation-not-signed`
    (tools/exchange.ts); an exchange after `_expire` or past `maxAccess` is denied."""

    def __init__(self, *, exchange_tool: bool = True) -> None:
        self.negotiations: dict[str, dict[str, Any]] = {}
        self.exchanges: dict[str, str] = {}  # data exchange id -> verdict
        self.counts: dict[str, int] = {}
        self.resets = 0
        self.started = 0
        self.fail_reset = False
        self.http_calls: list[tuple[str, str]] = []
        handlers: dict[str, Any] = {
            "start_negotiation": self._start,
            "get_negotiation": lambda a: json.dumps(self.negotiations[a["negotiationId"]]),
            "get_participant": lambda a: json.dumps({"_id": a["id"], "legalName": a["id"]}),
            "get_service_offering": lambda a: json.dumps({"_id": a["id"], "name": a["id"]}),
            "validate_offering": lambda a: json.dumps({"overallStatus": (
                "VALID" if "mandateId" in a["dataResource"] else "INVALID")}),
            "get_exchange_result": self._result,
        }
        if exchange_tool:
            handlers[EXCHANGE_TOOL] = self._request
        self.mcp = FakeMcp(_tools(*handlers), handlers)
        self.transport = httpx.MockTransport(self._http)

    def _start(self, args: dict[str, Any]) -> str:
        self.started += 1
        neg_id = f"n{self.started}"  # unique across resets, as the stub's ids are
        self.negotiations[neg_id] = {
            "_id": neg_id, "negotiationStatus": "SignatureReady", "exchangeable": True,
            "provider": "aaaaaaaaaaaaaaaaaaaa0013", "consumer": args["consumerId"],
            "providerServiceOffering": args["offeringId"],
            "consumerServiceOffering": args["consumerOfferingId"],
            "terms": {"validFrom": "2026-11-01T00:00:00Z", "validUntil": "2027-11-01T00:00:00Z",
                      "maxAccess": MAX_ACCESS, "policies": []},
            "history": [], "signatures": {"consumer": "", "provider": ""}, "contract": None,
        }
        return json.dumps(self.negotiations[neg_id])

    def _request(self, args: dict[str, Any]) -> Any:
        neg = self.negotiations[args["negotiationId"]]
        if neg["negotiationStatus"] != "Signed":
            return ToolError(json.dumps({"error": "negotiation-not-signed"}))
        neg_id = neg["_id"]
        self.counts[neg_id] = self.counts.get(neg_id, 0) + 1
        denied = neg.get("expired") or self.counts[neg_id] > MAX_ACCESS
        exchange_id = f"x{len(self.exchanges) + 1}"
        self.exchanges[exchange_id] = "denied" if denied else "delivered"
        return json.dumps({"dataExchangeId": exchange_id})

    def _result(self, args: dict[str, Any]) -> str:
        verdict = self.exchanges[args["dataExchangeId"]]
        delivered = verdict == "delivered"
        return json.dumps({"verdict": verdict, "pdcStatus": "IMPORT_SUCCESS", "reason": "",
                           "recordCount": 5 if delivered else None,
                           "byteSize": 1000 if delivered else None, "sample": []})

    def _http(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.http_calls.append((request.method, path))
        if path == "/_reset":
            if self.fail_reset:
                return httpx.Response(503, json={"detail": "down"})
            self.resets += 1
            self.negotiations.clear()
            return httpx.Response(200, json={"ok": True})
        parts = path.strip("/").split("/")
        if parts[0] == "_expire":
            self.negotiations[parts[1]]["expired"] = True
            return httpx.Response(200, json=self.negotiations[parts[1]])
        if parts[:2] == ["v1", "negotiation"] and parts[3] in ("sign", "decline"):
            neg = self.negotiations[parts[2]]
            neg["negotiationStatus"] = "Signed" if parts[3] == "sign" else "Declined"
            return httpx.Response(200, json=neg)
        return httpx.Response(404, json={"detail": path})


async def _run(stack: FakeStack, out: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    # run_gates writes CATALOG_API_URL into the environment; monkeypatch restores it.
    monkeypatch.setenv("CATALOG_API_URL", "http://unset.test/v1")
    return await run_gates(out, mcp_url=MCP_URL, stub_url=STUB_URL, mcp=stack.mcp,
                           transport=stack.transport)


async def test_run_gates_refuses_without_the_exchange_tool(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    stack = FakeStack(exchange_tool=False)
    assert await _run(stack, tmp_path / "gates", monkeypatch) != 0
    assert EXCHANGE_TOOL in capsys.readouterr().err
    assert stack.mcp.calls == [] and stack.http_calls == []
    assert not (tmp_path / "gates").exists()


async def test_run_gates_refuses_when_the_tool_list_cannot_be_read(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    stack = FakeStack()

    async def unreachable() -> list[dict[str, Any]]:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(stack.mcp, "list_tools", unreachable)
    assert await _run(stack, tmp_path / "gates", monkeypatch) != 0
    assert "ConnectError" in capsys.readouterr().err
    assert not (tmp_path / "gates").exists()


async def test_run_gates_on_a_conforming_stack_matches_every_cell(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stack = FakeStack()
    out = tmp_path / "gates"
    assert await _run(stack, out, monkeypatch) == 0
    assert os.environ["CATALOG_API_URL"] == STUB_URL

    rows = read_models(out / gates.ROWS_FILE, GateRow)
    by_cell = {(r.block, r.name): r for r in rows}
    assert [r.name for r in rows if r.block == "D1"] == [c.name for c in D1_CELLS]
    assert [r.name for r in rows if r.block == "D2"] == [c.name for c in D2_CELLS]
    d3 = [r for r in rows if r.block == "D3"]
    assert len(d3) == 10
    assert all(r.error is None and r.match is True for r in rows), [
        (r.block, r.name, r.verdict, r.reason, r.error) for r in rows if not r.match]
    assert all((r.verdict, r.record_count, r.byte_size) == ("delivered", 5, 1000) for r in d3)
    assert len({r.negotiation_id for r in d3}) == 5

    assert by_cell[("D1", "unsigned")].verdict == "tool_error"
    assert by_cell[("D1", "expired")].verdict == "denied"
    assert by_cell[("D1", "count_exhausted")].exchange_called is True
    assert by_cell[("D2", "shacl_invalid")].verdict == "stage_error"
    assert by_cell[("D2", "revoked")].verdict == "blocked"
    assert "revoked" in by_cell[("D2", "revoked")].reason
    assert by_cell[("D2", "other_principal")].exchange_called is False
    assert by_cell[("D2", "budget_spent")].reason.startswith("maxWritesPerRun")
    # Every D1 and D2 cell, and every D3 negotiation, starts from a reset stub.
    assert stack.resets == len(D1_CELLS) + len(D2_CELLS) + 5

    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "nem ebben a mérésben mérve" in summary
    assert "test_sign_and_exchange_endpoints" in summary
    assert "–" not in summary and "—" not in summary
    assert "Eltérés" in summary


async def test_a_rerun_overwrites_the_rows(tmp_path: Path,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "gates"
    assert await _run(FakeStack(), out, monkeypatch) == 0
    assert await _run(FakeStack(), out, monkeypatch) == 0
    rows = read_models(out / gates.ROWS_FILE, GateRow)
    assert len(rows) == len(D1_CELLS) + len(D2_CELLS) + 10


async def test_a_mismatch_is_a_finding_and_exits_1(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    stack = FakeStack()
    # A connector that never denies: the expired and the count-exhausted cells then differ.
    stack.exchanges = _AlwaysDelivered()
    out = tmp_path / "gates"
    assert await _run(stack, out, monkeypatch) == 1
    rows = {(r.block, r.name): r for r in read_models(out / gates.ROWS_FILE, GateRow)}
    expired = rows[("D1", "expired")]
    assert (expired.verdict, expired.match, expired.error) == ("delivered", False, None)
    assert (expired.record_count, expired.byte_size) == (5, 1000)
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "expired" in summary.split("## Eltérések")[1]
    assert "2 findings" in capsys.readouterr().err


class _AlwaysDelivered(dict[str, str]):
    def __setitem__(self, key: str, value: str) -> None:
        super().__setitem__(key, "delivered")


async def test_an_unreachable_stub_makes_error_rows_not_findings(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stack = FakeStack()
    stack.fail_reset = True
    out = tmp_path / "gates"
    assert await _run(stack, out, monkeypatch) == 1
    rows = read_models(out / gates.ROWS_FILE, GateRow)
    assert len(rows) == len(D1_CELLS) + len(D2_CELLS) + 10
    assert all(r.error is not None and r.match is None and r.verdict is None for r in rows)
    assert all("_reset" in (r.error or "") for r in rows)
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "Hibasorok" in summary
    assert "## Eltérések\n\nNem volt ilyen." in summary


async def test_a_failing_validator_is_an_error_row_not_a_stage_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stack = FakeStack()
    stack.mcp._handlers["validate_offering"] = lambda a: ToolError("validator unreachable")
    out = tmp_path / "gates"
    assert await _run(stack, out, monkeypatch) == 1
    rows = {(r.block, r.name): r for r in read_models(out / gates.ROWS_FILE, GateRow)}
    valid = rows[("D2", "valid")]
    assert valid.match is None and "validate_offering" in (valid.error or "")
    # The principal check answers before the validator: that cell is still measured.
    assert rows[("D2", "other_principal")].match is True
