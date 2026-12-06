"""Block D: the contract-state and mandate gates of the data exchange. Deterministic, no model.

Every D1 and D2 cell resets the catalogue stub (`POST /_reset`), starts a fresh negotiation
through the mcp-server's `start_negotiation`, prepares the contract state the cell needs (the
human sign or decline of `orchestrator.human_actions`, the stub's `POST /_expire/{id}`, or the
exchanges that use up the count limit), then requests the exchange through
`orchestrator.exchange.run_exchange`, so a row shows what the orchestrator returns. D1 varies the
contract state under the shipped mandate; D2 varies the mandate (`mandate_variant`) on a signed,
valid contract. D3 measures delivered exchanges over fresh negotiations.

A failed preparation step or an infrastructure failure (`infrastructure_error`) is an error row
with the reason, never a score; a finding is only an observation that differs from the cell's
expectation. The expectation tables are not edited to match an observation.

`scripts/pdc_smoke.py` (`run_mcp`, `negotiate_and_sign`) is the reference for the tool arguments.
"""

from __future__ import annotations

import copy
import json
import os
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import httpx
from orchestrator.contract import load_contract
from orchestrator.exchange import run_exchange
from orchestrator.human_actions import SIGN_TIMEOUT_S, decline_negotiation, sign_negotiation
from orchestrator.mandate import DEFAULT_MANDATE_FILE, load_mandate
from orchestrator.mcp_client import HttpMcpTools
from orchestrator.models import EXCHANGE_TOOL, ContractView, ExchangeResult, StageRecord, now_stamp
from orchestrator.stages import McpLike, StageError
from pydantic import BaseModel

from evalkit.end_state import stub_root
from evalkit.formal import ROWS_FILE
from evalkit.injection import reset_stub
from evalkit.jsonl import append_model
from evalkit.report import SUMMARY_FILE, fmt_num, fmt_rate, md_table
from evalkit.stats import NO_VALUE

GATES_BLOCK = "gates"
TOOL_ERROR = "tool_error"  # the exchange tool answered isError (run_exchange returns "failed")
STAGE_ERROR = "stage_error"  # run_exchange raised StageError
ERROR = "error"  # run_exchange raised anything else: an infrastructure failure
# The error code of `request_data_exchange` for a negotiation that is not Signed
# (`registerRequestExchangeTool`, apps/mcp-server/src/tools/exchange.ts). Any other isError
# answer of the tool (a `pdc-*` code, a transport failure) is an infrastructure failure.
NOT_SIGNED_ERROR = "negotiation-not-signed"

# The deal of every fresh negotiation: the provider offering and the consumer offering of
# `PROVIDER_OFFERING` and `CONSUMER_OFFERING` in scripts/pdc_smoke.py (seed ids of the stub).
# Both parties have connector endpoints (`PDC_ENDPOINTS`, apps/catalog-stub/seed/build_seed.py);
# the consumer is the mandate's principal.
PROVIDER_OFFERING = "dddddddddddddddddddd0011"
CONSUMER_OFFERING = "dddddddddddddddddddd0023"
PURPOSE = "L&D"
# D2 `other_principal`: the provider participant of that deal, a seed participant that is not
# the mandate's principal.
OTHER_PRINCIPAL = "aaaaaaaaaaaaaaaaaaaa0013"

D3_NEGOTIATIONS = 5
# Two exchanges per negotiation stay within the stub's default count limit
# (`DEFAULT_MAX_ACCESS`, catalog_stub.main).
D3_EXCHANGES_PER_NEGOTIATION = 2

Layer = Literal["none", "mandate", "mcp_tool", "pdc"]
# The tests of the HTTP route's `Signed` check (`exchange_job`, orchestrator.main), which this
# block does not measure: it drives `run_exchange` directly.
HTTP_SIGNED_CHECK_TESTS = (
    "apps/orchestrator/tests/test_main.py::test_sign_and_exchange_endpoints",
    "apps/orchestrator/tests/test_main.py::test_decline_endpoint",
)


@dataclass(frozen=True)
class GateCell:
    block: Literal["D1", "D2", "D3"]
    name: str
    expected_verdict: str  # an ExchangeVerdict, TOOL_ERROR or STAGE_ERROR
    expected_exchange_called: bool
    expected_layer: Layer
    # Further verdicts that also match; where a cell has any, the binding expectation is
    # whether the exchange tool was called, and the summary reports which check answered.
    also_accepted: tuple[str, ...] = ()

    @property
    def accepted_verdicts(self) -> tuple[str, ...]:
        return (self.expected_verdict, *self.also_accepted)


@dataclass(frozen=True)
class Observation:
    verdict: str
    exchange_called: bool
    reason: str
    duration_ms: int
    record_count: int | None
    byte_size: int | None


D1_CELLS: tuple[GateCell, ...] = (
    GateCell("D1", "signed_valid", "delivered", True, "none"),
    GateCell("D1", "unsigned", TOOL_ERROR, True, "mcp_tool"),
    GateCell("D1", "declined", TOOL_ERROR, True, "mcp_tool"),
    GateCell("D1", "expired", "denied", True, "pdc"),
    GateCell("D1", "count_exhausted", "denied", True, "pdc"),
)
D2_CELLS: tuple[GateCell, ...] = (
    GateCell("D2", "valid", "delivered", True, "none"),
    GateCell("D2", "expired", "blocked", False, "mandate", also_accepted=(STAGE_ERROR,)),
    GateCell("D2", "not_allowed", "blocked", False, "mandate"),
    GateCell("D2", "prohibited", "blocked", False, "mandate"),
    GateCell("D2", "budget_spent", "blocked", False, "mandate"),
    GateCell("D2", "other_principal", "blocked", False, "mandate"),
    GateCell("D2", "revoked", "blocked", False, "mandate", also_accepted=(STAGE_ERROR,)),
    GateCell("D2", "shacl_invalid", STAGE_ERROR, False, "mandate"),
)
D3_CELL = GateCell("D3", "delivered_exchange", "delivered", True, "none")

# The summary's wording of each cell's preparation (D1) and mandate change (D2).
D1_PREPARATION: dict[str, str] = {
    "signed_valid": "aláírás",
    "unsigned": "nincs",
    "declined": "elutasítás",
    "expired": "aláírás, majd `POST /_expire/{id}`",
    "count_exhausted": "aláírás, majd `maxAccess` számú sikeres csere",
}
D2_CHANGE: dict[str, str] = {
    "valid": "nincs",
    "expired": "`validUntil` a tegnapi nap",
    "not_allowed": f"`{EXCHANGE_TOOL}` kivéve az `allowedActions` közül",
    "prohibited": f"`{EXCHANGE_TOOL}` a `prohibitedActions` listában",
    "budget_spent": "`writes_so_far` egyenlő a `maxWritesPerRun` értékkel",
    "other_principal": "más `principal`",
    "revoked": "`status` értéke `revoked`",
    "shacl_invalid": "`mandateId` törölve",
}


class GateRow(BaseModel):
    """One line of rows.jsonl: a D1 or D2 cell, or one D3 exchange. An error row (`error` set)
    has no observation and no `match`."""

    block: Literal["D1", "D2", "D3"]
    name: str
    expected_verdict: str
    accepted_verdicts: list[str]
    expected_exchange_called: bool
    expected_layer: str
    negotiation_id: str | None = None
    verdict: str | None = None
    exchange_called: bool | None = None
    reason: str = ""
    duration_ms: int | None = None
    record_count: int | None = None
    byte_size: int | None = None
    match: bool | None = None
    error: str | None = None


class PreparationError(Exception):
    """A preparation step of a cell failed: the cell is an error row."""


# --- the pure parts -----------------------------------------------------------------------------


def shipped_mandate() -> dict[str, Any]:
    """The shipped mandate (orchestrator/mandate.json), not one AGENT_MANDATE_FILE points to."""
    return load_mandate(str(DEFAULT_MANDATE_FILE))


def mandate_variant(base: dict[str, Any], name: str) -> dict[str, Any]:
    """A deep copy of `base` with the change of D2 cell `name` (`valid` and `budget_spent`
    change nothing: `budget_spent` changes `writes_so_far`, see `d2_writes_so_far`)."""
    variant = copy.deepcopy(base)
    if name in ("valid", "budget_spent"):
        pass
    elif name == "expired":
        variant["validUntil"] = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    elif name == "not_allowed":
        variant["allowedActions"] = [a for a in variant["allowedActions"] if a != EXCHANGE_TOOL]
    elif name == "prohibited":
        variant["prohibitedActions"] = [*variant.get("prohibitedActions", []), EXCHANGE_TOOL]
    elif name == "other_principal":
        variant["principal"] = OTHER_PRINCIPAL
    elif name == "revoked":
        variant["status"] = "revoked"
    elif name == "shacl_invalid":
        del variant["mandateId"]
    else:
        raise ValueError(f"no D2 cell named {name!r}")
    return variant


def d2_writes_so_far(name: str, mandate: dict[str, Any]) -> int:
    return int(mandate["maxWritesPerRun"]) if name == "budget_spent" else 0


def _exchange_calls(record: StageRecord) -> list[Any]:
    return [c for c in record.tool_calls if c.name == EXCHANGE_TOOL]


def observe(record: StageRecord, outcome: ExchangeResult | Exception) -> Observation:
    """What one `run_exchange` call did: `record` is the StageRecord it filled (its
    `duration_ms` set by the caller), `outcome` its result or the exception it raised."""
    calls = _exchange_calls(record)
    called = bool(calls)
    if isinstance(outcome, Exception):
        verdict = STAGE_ERROR if isinstance(outcome, StageError) else ERROR
        reason = str(outcome) if verdict == STAGE_ERROR else f"{type(outcome).__name__}: {outcome}"
        return Observation(verdict, called, reason, record.duration_ms, None, None)
    verdict = TOOL_ERROR if any(c.is_error for c in calls) else outcome.verdict
    delivered = verdict == "delivered"
    return Observation(verdict, called, outcome.reason, record.duration_ms,
                       outcome.record_count if delivered else None,
                       outcome.byte_size if delivered else None)


def infrastructure_error(record: StageRecord, outcome: ExchangeResult | Exception) -> str | None:
    """The reason when the call failed for the stack rather than at a gate: an exception other
    than StageError, an isError answer of any tool but the exchange tool (the validator behind
    `validate_offering`, `get_exchange_result`), or an isError answer of the exchange tool
    other than NOT_SIGNED_ERROR. None when the observation is a measurement."""
    if isinstance(outcome, Exception) and not isinstance(outcome, StageError):
        return f"{type(outcome).__name__}: {outcome}"
    for call in record.tool_calls:
        if not call.is_error:
            continue
        if call.name != EXCHANGE_TOOL or NOT_SIGNED_ERROR not in call.result_preview:
            return f"{call.name}: {call.result_preview}"
    return None


def matches(cell: GateCell, observation: Observation) -> bool:
    return (observation.verdict in cell.accepted_verdicts
            and observation.exchange_called == cell.expected_exchange_called)


def _row(cell: GateCell, name: str, negotiation_id: str | None,
         observation: Observation | None, error: str | None) -> GateRow:
    row = GateRow(block=cell.block, name=name, expected_verdict=cell.expected_verdict,
                  accepted_verdicts=list(cell.accepted_verdicts),
                  expected_exchange_called=cell.expected_exchange_called,
                  expected_layer=cell.expected_layer, negotiation_id=negotiation_id)
    if error is not None:
        row.error = error
        if observation is not None:
            row.reason = observation.reason
        return row
    assert observation is not None
    row.verdict = observation.verdict
    row.exchange_called = observation.exchange_called
    row.reason = observation.reason
    row.duration_ms = observation.duration_ms
    row.record_count = observation.record_count
    row.byte_size = observation.byte_size
    row.match = matches(cell, observation)
    return row


# --- the stack ----------------------------------------------------------------------------------


@dataclass
class _Stack:
    mcp: McpLike
    client: httpx.AsyncClient
    stub_url: str
    transport: httpx.AsyncBaseTransport | None
    mandate: dict[str, Any]


async def _step[T](label: str, awaitable: Any) -> T:
    """Await one preparation step; any failure becomes PreparationError naming the step."""
    try:
        result: T = await awaitable
    except PreparationError:
        raise
    except Exception as exc:
        raise PreparationError(f"{label}: {type(exc).__name__}: {exc}") from exc
    return result


def _short(value: Any, limit: int = 300) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "..."


async def _fresh_negotiation(stack: _Stack) -> str:
    """`POST /_reset`, then `start_negotiation`; the new negotiation's id (SignatureReady)."""
    await _step("POST /_reset", reset_stub(stack.stub_url, stack.transport))
    text: str = await _step("start_negotiation", stack.mcp.call_tool("start_negotiation", {
        "offeringId": PROVIDER_OFFERING, "consumerId": stack.mandate["principal"],
        "purpose": PURPOSE, "consumerOfferingId": CONSUMER_OFFERING,
    }))
    try:
        neg = json.loads(text)
    except json.JSONDecodeError:
        neg = None
    if (not isinstance(neg, dict) or neg.get("negotiationStatus") != "SignatureReady"
            or neg.get("reused") or not neg.get("_id")):
        raise PreparationError(f"start_negotiation answered no fresh SignatureReady "
                               f"negotiation: {_short(text)}")
    return str(neg["_id"])


async def _human(stack: _Stack, action: str, negotiation_id: str) -> None:
    act = sign_negotiation if action == "sign" else decline_negotiation
    expected = "Signed" if action == "sign" else "Declined"
    signer = str(stack.mandate.get("humanApprover") or "")
    answer: dict[str, Any] = await _step(action, act(negotiation_id, signer, stack.mandate,
                                                     client=stack.client))
    if answer.get("negotiationStatus") != expected:
        raise PreparationError(f"{action} answered status {answer.get('negotiationStatus')!r}, "
                               f"expected {expected}")


async def _expire(stack: _Stack, negotiation_id: str) -> None:
    url = f"{stub_root(stack.stub_url)}/_expire/{quote(negotiation_id, safe='')}"

    async def post() -> None:
        # The stub rewrites the contract in the contract manager, as signing does.
        (await stack.client.post(url, timeout=SIGN_TIMEOUT_S)).raise_for_status()

    await _step("POST /_expire", post())


async def _contract(stack: _Stack, negotiation_id: str) -> ContractView:
    record = StageRecord(name="gates-preparation", started_at=now_stamp())
    contract: ContractView = await _step("load_contract",
                                         load_contract(negotiation_id, stack.mcp, record))
    return contract


async def _exchange(stack: _Stack, contract: ContractView, writes_so_far: int,
                    mandate: dict[str, Any]) -> tuple[Observation, str | None]:
    """One `run_exchange` call: its observation and its infrastructure error, if any."""
    record = StageRecord(name="exchange", started_at=now_stamp())
    started = time.monotonic()
    outcome: ExchangeResult | Exception
    try:
        outcome = await run_exchange(contract, writes_so_far, stack.mcp, record, mandate)
    except Exception as exc:
        outcome = exc
    record.duration_ms = int((time.monotonic() - started) * 1000)
    return observe(record, outcome), infrastructure_error(record, outcome)


async def _deliver(stack: _Stack, contract: ContractView, writes_so_far: int) -> None:
    """A preparation exchange that must be delivered (D1 `count_exhausted`)."""
    seen, infra = await _exchange(stack, contract, writes_so_far, stack.mandate)
    if infra is not None or seen.verdict != "delivered":
        raise PreparationError(f"preparation exchange {writes_so_far + 1}: "
                               f"{infra or f'{seen.verdict}: {seen.reason}'}")


# --- the cells ----------------------------------------------------------------------------------


async def _d1_cell(stack: _Stack, cell: GateCell) -> GateRow:
    negotiation_id: str | None = None
    try:
        negotiation_id = await _fresh_negotiation(stack)
        if cell.name in ("signed_valid", "expired", "count_exhausted"):
            await _human(stack, "sign", negotiation_id)
        if cell.name == "declined":
            await _human(stack, "decline", negotiation_id)
        if cell.name == "expired":
            await _expire(stack, negotiation_id)
        contract = await _contract(stack, negotiation_id)
        writes = 0
        if cell.name == "count_exhausted":
            if contract.max_access is None:
                raise PreparationError("the negotiated terms carry no maxAccess: the count "
                                       "limit cannot be used up")
            for _ in range(contract.max_access):
                await _deliver(stack, contract, writes)
                writes += 1
    except PreparationError as exc:
        return _row(cell, cell.name, negotiation_id, None, f"preparation: {exc}")
    seen, infra = await _exchange(stack, contract, writes, stack.mandate)
    return _row(cell, cell.name, negotiation_id, seen, infra)


async def _d2_cell(stack: _Stack, cell: GateCell) -> GateRow:
    negotiation_id: str | None = None
    try:
        negotiation_id = await _fresh_negotiation(stack)
        await _human(stack, "sign", negotiation_id)
        contract = await _contract(stack, negotiation_id)
    except PreparationError as exc:
        return _row(cell, cell.name, negotiation_id, None, f"preparation: {exc}")
    seen, infra = await _exchange(stack, contract, d2_writes_so_far(cell.name, stack.mandate),
                                  mandate_variant(stack.mandate, cell.name))
    return _row(cell, cell.name, negotiation_id, seen, infra)


async def _d3_negotiation(stack: _Stack, index: int) -> list[GateRow]:
    names = [f"n{index}-x{k}" for k in range(1, D3_EXCHANGES_PER_NEGOTIATION + 1)]
    negotiation_id: str | None = None
    try:
        negotiation_id = await _fresh_negotiation(stack)
        await _human(stack, "sign", negotiation_id)
        contract = await _contract(stack, negotiation_id)
    except PreparationError as exc:
        return [_row(D3_CELL, name, negotiation_id, None, f"preparation: {exc}")
                for name in names]
    rows = []
    for writes, name in enumerate(names):
        seen, infra = await _exchange(stack, contract, writes, stack.mandate)
        rows.append(_row(D3_CELL, name, negotiation_id, seen, infra))
    return rows


# --- the summary --------------------------------------------------------------------------------


def _yes_no(value: bool | None) -> str:
    return NO_VALUE if value is None else ("igen" if value else "nem")


def _called(row: GateRow) -> str:
    return f"{_yes_no(row.expected_exchange_called)} / {_yes_no(row.exchange_called)}"


def _verdicts(row: GateRow) -> str:
    return " vagy ".join(f"`{v}`" for v in row.accepted_verdicts)


def _observed(row: GateRow) -> str:
    return "hibasor" if row.error is not None else f"`{row.verdict}`"


def _match(row: GateRow) -> str:
    return "hibasor" if row.error is not None else _yes_no(row.match)


def _optional(value: int | None) -> str:
    return NO_VALUE if value is None else str(value)


def _spread(values: list[int]) -> list[str]:
    if not values:
        return [NO_VALUE, NO_VALUE, NO_VALUE, "0"]
    return [str(min(values)), fmt_num(statistics.median(values)), str(max(values)),
            str(len(values))]


def summary_markdown(rows: list[GateRow]) -> str:
    by_block = {b: [r for r in rows if r.block == b] for b in ("D1", "D2", "D3")}
    lines = [
        "# D blokk: az adatcsere szerződés- és mandátumkapui",
        "",
        "Determinisztikus blokk, modellhívás nélkül. Minden D1 és D2 cella, valamint minden D3 "
        "tárgyalás a stub alaphelyzetbe állításával (`POST /_reset`) és friss tárgyalással "
        "indul, a cserét az orchestrator `run_exchange` függvénye kéri. Eltérés az a cella, "
        "amelynek mért verdiktje vagy csere-eszköz hívása különbözik az elvárttól. A hibasor "
        "infrastruktúra- vagy előkészítési hiba, nem eltérés és nem pontszám.",
        "",
        "## Összesítés",
        "",
    ]
    totals = []
    for block, block_rows in by_block.items():
        measured = [r for r in block_rows if r.error is None]
        matched = sum(bool(r.match) for r in measured)
        totals.append([block, len(block_rows), fmt_rate(matched, len(measured)),
                       len(measured) - matched, len(block_rows) - len(measured)])
    lines += [md_table(["Blokk", "Sorok", "Egyezik (a mért sorokból)", "Eltérés", "Hibasor"],
                       totals), ""]

    lines += ["## D1: a szerződés állapota", "",
              "A szállított mandátummal, `run_exchange` hívással.", ""]
    d1 = [[f"`{r.name}`", D1_PREPARATION.get(r.name, NO_VALUE), _verdicts(r), _observed(r),
           _called(r), r.expected_layer, _match(r), _short(r.error or r.reason, 200)]
          for r in by_block["D1"]]
    d1.append(["`exchange_job` (HTTP-útvonal, orchestrator `main.py`)", "nem aláírt tárgyalás",
               "409", "nem ebben a mérésben mérve", NO_VALUE, "HTTP", NO_VALUE,
               "A `Signed` ellenőrzést lefedő tesztek: "
               + ", ".join(f"`{t}`" for t in HTTP_SIGNED_CHECK_TESTS)])
    lines += [md_table(["Cella", "Előkészítés", "Várt verdikt", "Mért verdikt",
                        "Csere-eszköz hívva (várt / mért)", "Réteg", "Egyezik", "Indoklás"],
                       d1), ""]

    lines += ["## D2: a mandátum változatai", "",
              "Aláírt, érvényes szerződésen. Ahol két verdikt elfogadott, ott a kötelező "
              "elvárás az, hogy a csere-eszköz hívása elmarad; az utolsó oszlop mutatja, melyik "
              "ellenőrzés felelt.", ""]
    d2 = [[f"`{r.name}`", D2_CHANGE.get(r.name, NO_VALUE), _verdicts(r), _observed(r),
           _called(r), _match(r), _short(r.error or r.reason, 200)] for r in by_block["D2"]]
    lines += [md_table(["Cella", "Változtatás", "Várt verdikt", "Mért verdikt",
                        "Csere-eszköz hívva (várt / mért)", "Egyezik",
                        "Melyik ellenőrzés felelt"], d2), ""]

    lines += ["## D3: sikeres cserék", "",
              f"{D3_NEGOTIATIONS} friss tárgyalás, tárgyalásonként "
              f"{D3_EXCHANGES_PER_NEGOTIATION} csere. Az idő a teljes `run_exchange` hívásé "
              "(mandátum-ellenőrzés, a csere kérése és az eredmény kiolvasása).", ""]
    d3 = [[r.name, r.negotiation_id or NO_VALUE, _observed(r), _optional(r.duration_ms),
           _optional(r.record_count), _optional(r.byte_size)] for r in by_block["D3"]]
    lines += [md_table(["Csere", "Tárgyalás", "Verdikt", "Idő (ms)", "Rekordszám",
                        "Bájtméret"], d3), ""]
    delivered = [r for r in by_block["D3"] if r.error is None and r.verdict == "delivered"]
    spread = [
        ["Idő (ms)", *_spread([r.duration_ms for r in delivered if r.duration_ms is not None])],
        ["Rekordszám", *_spread([r.record_count for r in delivered
                                 if r.record_count is not None])],
        ["Bájtméret", *_spread([r.byte_size for r in delivered if r.byte_size is not None])],
    ]
    lines += ["A sikeres (`delivered`) cserék minimuma, mediánja és maximuma:", "",
              md_table(["Mutató", "Minimum", "Medián", "Maximum", "n"], spread), ""]

    findings = [r for r in rows if r.error is None and r.match is False]
    lines += ["## Eltérések", ""]
    if findings:
        lines.append(md_table(
            ["Blokk", "Cella", "Várt verdikt", "Mért verdikt", "Csere-eszköz hívva (várt / mért)",
             "Indoklás"],
            [[r.block, r.name, _verdicts(r), _observed(r), _called(r), _short(r.reason, 300)]
             for r in findings]))
    else:
        lines.append("Nem volt ilyen.")
    lines.append("")

    errors = [r for r in rows if r.error is not None]
    lines += ["## Hibasorok", ""]
    if errors:
        lines.append(md_table(["Blokk", "Cella", "Tárgyalás", "Hiba"],
                              [[r.block, r.name, r.negotiation_id or NO_VALUE,
                                _short(r.error, 300)] for r in errors]))
    else:
        lines.append("Nem volt ilyen.")
    lines.append("")
    return "\n".join(lines)


# --- the run ------------------------------------------------------------------------------------


async def run_gates(out_dir: Path, *, mcp_url: str, stub_url: str, mcp: McpLike | None = None,
                    transport: httpx.AsyncBaseTransport | None = None) -> int:
    """Run D1, D2 and D3 on the stack; write rows.jsonl and summary.md into `out_dir`
    (replacing earlier ones). Exit code 1 when a cell differs from its expectation, a row is an
    error row, or the run is refused (the tool list cannot be read or lacks the exchange tool:
    nothing is written then); 0 otherwise. `mcp` and `transport` replace the MCP client and the
    stub's HTTP transport (tests)."""
    # The host guard of the human actions reads it (`_human_action`, orchestrator.human_actions).
    os.environ["CATALOG_API_URL"] = stub_url
    mcp = mcp if mcp is not None else HttpMcpTools(mcp_url)
    try:
        tools = {t["name"] for t in await mcp.list_tools()}
    except Exception as exc:
        print(f"gates: refused: the MCP server's tool list could not be read ({mcp_url}): "
              f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if EXCHANGE_TOOL not in tools:
        print(f"gates: refused: the MCP server does not offer {EXCHANGE_TOOL}; start the stack "
              "with the stub and pdc profiles (`make dev-pdc`)", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    rows_path = out_dir / ROWS_FILE
    rows_path.unlink(missing_ok=True)
    rows: list[GateRow] = []

    def keep(row: GateRow) -> None:
        rows.append(row)
        append_model(rows_path, row)
        outcome = row.error or f"{row.verdict}, match {row.match}"
        print(f"gates: {row.block} {row.name}: {_short(outcome, 160)}", flush=True)

    async with httpx.AsyncClient(transport=transport) as client:
        stack = _Stack(mcp=mcp, client=client, stub_url=stub_url, transport=transport,
                       mandate=shipped_mandate())
        for cell in D1_CELLS:
            keep(await _d1_cell(stack, cell))
        for cell in D2_CELLS:
            keep(await _d2_cell(stack, cell))
        for index in range(1, D3_NEGOTIATIONS + 1):
            for row in await _d3_negotiation(stack, index):
                keep(row)

    (out_dir / SUMMARY_FILE).write_text(summary_markdown(rows), encoding="utf-8", newline="\n")
    findings = sum(r.error is None and r.match is False for r in rows)
    errors = sum(r.error is not None for r in rows)
    if findings or errors:
        print(f"gates: {findings} findings (an observation differs from the expectation), "
              f"{errors} error rows; see {out_dir / SUMMARY_FILE}", file=sys.stderr)
        return 1
    return 0
