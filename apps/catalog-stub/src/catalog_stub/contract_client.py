"""A szerződéskezelő (Prometheus-X contract-manager) kliense: a stub egyetlen kimenő írása.

A route-ok csak a `ContractManager` protokollt ismerik, így a tesztek hálózat nélkül egy
hamisítványt tesznek a helyére (`main.contracts`). A hibaüzenet a HTTP-státuszt és a válasz
rövid kivonatát viszi, a katalóguskulcsot és a kérés fejléceit soha.
"""

from __future__ import annotations

import json
import os
from typing import Any, Protocol

import httpx

Doc = dict[str, Any]

CATALOG_KEY_HEADER = "x-ptx-catalog-key"
EXCERPT = 200


class ContractManagerError(Exception):
    """A szerződéskezelő nem érhető el, vagy nem 2xx választ adott."""


class ContractManager(Protocol):
    def create(self, contract: Doc) -> str: ...

    def replace_offerings(self, contract_id: str, service_offerings: list[Doc]) -> None: ...

    def url_of(self, contract_id: str) -> str: ...


class HttpContractManager:
    def __init__(
        self,
        base_url: str,
        catalog_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._catalog_key = catalog_key
        self._transport = transport
        self._timeout = timeout

    def create(self, contract: Doc) -> str:
        body = self._request("POST", "/contracts", {"contract": contract})
        contract_id = body.get("_id") if isinstance(body, dict) else None
        if not isinstance(contract_id, str) or not contract_id:
            raise ContractManagerError(
                f"contract manager POST /contracts answered without an _id: {_excerpt(body)}"
            )
        return contract_id

    def replace_offerings(self, contract_id: str, service_offerings: list[Doc]) -> None:
        self._request("PUT", f"/contracts/{contract_id}", {"serviceOfferings": service_offerings})

    def url_of(self, contract_id: str) -> str:
        return f"{self._base_url}/contracts/{contract_id}"

    def _request(self, method: str, path: str, body: Doc) -> Any:
        # A szerződéskezelő pontosan "application/json" Content-Type-ot fogad el (charset nélkül).
        headers = {"Content-Type": "application/json", CATALOG_KEY_HEADER: self._catalog_key}
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout) as client:
                resp = client.request(
                    method, self._base_url + path, content=json.dumps(body), headers=headers
                )
        except httpx.HTTPError as e:
            raise ContractManagerError(
                f"contract manager {method} {path} unreachable: {type(e).__name__}: {e}"
            ) from None
        try:
            parsed: Any = resp.json()
        except ValueError:
            parsed = resp.text
        if not resp.is_success:
            raise ContractManagerError(
                f"contract manager {method} {path} answered {resp.status_code}: {_excerpt(parsed)}"
            )
        return parsed


def _excerpt(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= EXCERPT else text[:EXCERPT] + "..."


def from_env() -> ContractManager | None:
    """`None`, ha a `CONTRACT_MANAGER_URL` üres: ekkor az aláírás 503-mal válaszol."""
    base_url = os.getenv("CONTRACT_MANAGER_URL", "")
    if not base_url:
        return None
    return HttpContractManager(base_url, os.getenv("CONTRACT_CATALOG_KEY", ""))
