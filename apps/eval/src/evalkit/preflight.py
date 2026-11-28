"""The refusal check before paid work: the stack must be the stub stack as measured.

Refused when the validator's `GET /health` is unreachable or its `ai_enabled` is not `false`
(with the AI layer on, the validator calls a model inside its container and that spend never
reaches the ledger), when the catalogue stub's `GET /health` is unreachable or answers
without its `records` object (then it is not the stub), or when a tool the block needs is
not registered on the MCP server. Block C passes `evalkit.scenario_eval.NEEDED_TOOLS` (the
tools its runs and its end-state check call).
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

import httpx
from orchestrator.stages import McpLike

from evalkit.end_state import stub_root

HEALTH_TIMEOUT_S = 5.0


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
