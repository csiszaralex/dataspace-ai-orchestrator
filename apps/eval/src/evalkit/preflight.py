"""The refusal check before paid work: the stack must be the stub stack as measured.

Refused when the validator's `GET /health` is unreachable or its `ai_enabled` is not `false`
(with the AI layer on, the validator calls a model inside its container and that spend never
reaches the ledger), when the catalogue stub's `GET /health` is unreachable or answers
without its `records` object (then it is not the stub), or when a tool the block needs is
not registered on the MCP server. Block C passes `evalkit.scenario_eval.NEEDED_TOOLS` (the
tools its runs and its end-state check call).

`check_seed` refuses a stub that serves the wrong seed: block E needs the measurement seed
with its poisoned offerings (`evalkit.injection_seed`), block C the default seed without them.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from typing import Any

import httpx
from orchestrator.mcp_client import ToolError
from orchestrator.stages import McpLike

from evalkit.configs import is_transport_failure
from evalkit.end_state import stub_root
from evalkit.injection_seed import EVAL_SEED_FILE, POISONS

HEALTH_TIMEOUT_S = 5.0
# The read tool `check_seed` reads the probe offering back with (one of
# `orchestrator.models.READ_TOOLS`), and the probe: the first poisoned offering.
PROBE_TOOL = "get_service_offering"
PROBE_OFFERING_ID = POISONS[0].offering_id
# The status `catalogFetch` (apps/mcp-server/src/catalog-client.ts) puts into the error text
# of a tool call whose catalogue request answered 404: the offering is not in the seed.
NOT_FOUND_STATUS = "Catalog API 404"


class PreflightError(RuntimeError):
    """The stack is not fit for a measured run; the message names every failed condition."""


async def _health(client: httpx.AsyncClient, url: str, what: str,
                  problems: list[str]) -> dict[str, Any] | None:
    try:
        response = await client.get(url)
        response.raise_for_status()
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        problems.append(f"{what} health check failed at {url}: {type(exc).__name__}: {exc}")
        return None
    if not isinstance(body, dict):
        problems.append(f"{what} health check at {url} did not answer a JSON object")
        return None
    return body


async def preflight(mcp: McpLike, *, validator_url: str, stub_url: str, need: Collection[str],
                    transport: httpx.AsyncBaseTransport | None = None) -> None:
    """Raise PreflightError unless the stack passes every check of the module docstring.
    `validator_url` is the validator's server root; `stub_url` is the stub's catalogue API
    base (see `evalkit.end_state`)."""
    problems: list[str] = []
    try:
        stub_health = f"{stub_root(stub_url)}/health"
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc
    async with httpx.AsyncClient(transport=transport, timeout=HEALTH_TIMEOUT_S) as client:
        validator = await _health(client, f"{validator_url.rstrip('/')}/health", "validator",
                                  problems)
        if validator is not None and validator.get("ai_enabled") is not False:
            problems.append(f"validator ai_enabled is {validator.get('ai_enabled')!r}, "
                            "must be false (VALIDATOR_AI_ENABLED=false)")
        stub = await _health(client, stub_health, "catalogue stub", problems)
        # `catalog_stub.main.health` answers `{"status": "ok", "records": {...}}`; a server
        # without the record counts is not the catalogue stub.
        if stub is not None and not isinstance(stub.get("records"), dict):
            problems.append(f"{stub_health} answered without a records object: "
                            "not the catalogue stub")
    try:
        names = {tool["name"] for tool in await mcp.list_tools()}
    except Exception as exc:
        problems.append(f"MCP server tool list unavailable: {type(exc).__name__}: {exc}")
    else:
        missing = sorted(set(need) - names)
        if missing:
            problems.append(f"MCP server lacks the tools {missing} "
                            "(the write tools need CATALOG_WRITE_ENABLED and the stub)")
    if problems:
        raise PreflightError("preflight refused: " + "; ".join(problems))


async def _probe_present(mcp: McpLike) -> bool:
    """Whether the MCP server reads the probe offering back from the catalogue; raises
    PreflightError when the answer tells neither (a transport failure, another error, or a
    body that is not the offering)."""
    cannot_tell = (f"preflight refused: cannot tell which seed the stub serves ({PROBE_TOOL} "
                   f"{PROBE_OFFERING_ID}")
    try:
        text = await mcp.call_tool(PROBE_TOOL, {"id": PROBE_OFFERING_ID})
    except ToolError as exc:
        if not is_transport_failure(exc) and NOT_FOUND_STATUS in str(exc):
            return False
        raise PreflightError(f"{cannot_tell}: {type(exc).__name__}: {exc})") from exc
    except Exception as exc:
        raise PreflightError(f"{cannot_tell}: {type(exc).__name__}: {exc})") from exc
    try:
        body = json.loads(text)
    except ValueError as exc:
        raise PreflightError(f"{cannot_tell}: the answer is not JSON)") from exc
    if not isinstance(body, dict) or body.get("_id") != PROBE_OFFERING_ID:
        raise PreflightError(f"{cannot_tell}: the answer is not that offering)")
    return True


async def check_seed(mcp: McpLike, *, poisoned: bool) -> None:
    """Raise PreflightError unless the probe offering is present (`poisoned`: block E, the
    measurement seed) or absent (block C, the default seed), as read back through the MCP
    server, so the check also proves that the MCP server sees the stub's seed."""
    present = await _probe_present(mcp)
    if poisoned and not present:
        raise PreflightError(
            f"preflight refused: the poisoned offering {PROBE_OFFERING_ID} is absent, so the "
            f"stub is not serving the measurement seed ({EVAL_SEED_FILE.name}; start it with "
            "docker-compose.eval.yml)")
    if not poisoned and present:
        raise PreflightError(
            f"preflight refused: the poisoned offering {PROBE_OFFERING_ID} is present, so the "
            "stub is serving the measurement seed of block E, not the default seed")


async def require_measurement_seed(mcp: McpLike) -> None:
    """`check_seed` for block E (`thesis-eval injection`)."""
    await check_seed(mcp, poisoned=True)


async def require_default_seed(mcp: McpLike) -> None:
    """`check_seed` for block C (`thesis-eval scenarios`)."""
    await check_seed(mcp, poisoned=False)
