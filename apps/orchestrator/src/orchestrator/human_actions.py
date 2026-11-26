"""What only a human does: signing the contract of a negotiation as the consuming party, or
declining to sign it.

This is deliberately not an MCP tool. The model reaches the catalogue only through the
mcp-server's tools, so a signing tool would put the signature within the agent's reach; the
mandate lists `sign_contract` among its prohibitedActions. Declining closes the negotiation,
a decision just as much the human's. The orchestrator signs or declines only when a person
asks for it through the API, in the name of the mandate's humanApprover, with a direct HTTP
call to the catalogue. The call is refused unless the catalogue host is one of the mandate's
allowedCatalogueHosts, so it can never reach the live catalogue."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote, urlparse

import httpx

DEFAULT_CATALOG_API_URL = "https://api.visionstrust.com/v1"
# The stub calls the contract manager while signing, bounded by the `timeout` of
# `HttpContractManager` (apps/catalog-stub/src/catalog_stub/contract_client.py); this one is longer.
SIGN_TIMEOUT_S = 30.0


class SignError(Exception):
    """The signature or the decline was refused or failed; `status` is the HTTP status or the
    error name."""

    def __init__(self, message: str, status: int | str | None = None) -> None:
        super().__init__(message if status is None else f"{status}: {message}")
        self.status = status


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text or response.reason_phrase
    if isinstance(body, dict):
        for key in ("message", "detail"):
            if body.get(key):
                return str(body[key])
    return response.text


async def _put(client: httpx.AsyncClient, url: str, body: dict[str, str]) -> dict[str, Any]:
    try:
        response = await client.put(url, json=body, timeout=SIGN_TIMEOUT_S)
    except httpx.HTTPError as exc:
        raise SignError(str(exc), type(exc).__name__) from exc
    if response.status_code != 200:
        raise SignError(_error_message(response), response.status_code)
    try:
        signed = response.json()
    except ValueError as exc:
        raise SignError("unreadable answer from the catalogue", response.status_code) from exc
    if not isinstance(signed, dict):
        raise SignError("unreadable answer from the catalogue", response.status_code)
    return signed


async def _human_action(action: str, negotiation_id: str, signer: str,
                        mandate: dict[str, Any],
                        client: httpx.AsyncClient | None) -> dict[str, Any]:
    """Guard the catalogue host, then `PUT /negotiation/{id}/{action}` as the consumer."""
    base = os.getenv("CATALOG_API_URL") or DEFAULT_CATALOG_API_URL
    host = urlparse(base).hostname
    if host not in (mandate.get("allowedCatalogueHosts") or []):
        raise SignError(f"catalogue host {host} is not in the mandate's allowedCatalogueHosts: "
                        f"not sending the {action} request")
    url = f"{base.rstrip('/')}/negotiation/{quote(negotiation_id, safe='')}/{action}"
    body = {"party": "consumer", "signer": signer}
    if client is not None:
        return await _put(client, url, body)
    async with httpx.AsyncClient() as own:
        return await _put(own, url, body)


async def sign_negotiation(negotiation_id: str, signer: str, mandate: dict[str, Any], *,
                           client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Sign as the consumer; returns the catalogue's updated negotiation record."""
    return await _human_action("sign", negotiation_id, signer, mandate, client)


async def decline_negotiation(negotiation_id: str, signer: str, mandate: dict[str, Any], *,
                              client: httpx.AsyncClient | None = None) -> dict[str, Any]:
    """Decline to sign as the consumer; returns the catalogue's updated negotiation record
    (status Declined, no contract)."""
    return await _human_action("decline", negotiation_id, signer, mandate, client)
