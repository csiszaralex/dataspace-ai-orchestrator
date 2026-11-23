import json

import httpx
import pytest

from orchestrator.human_actions import SignError, sign_negotiation

MANDATE = {"allowedCatalogueHosts": ["catalog-stub", "localhost"]}
STUB_URL = "http://catalog-stub:3000/v1"


def _client(requests: list[httpx.Request], status: int = 200,
            body: object | None = None) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status, json=body if body is not None else {"_id": "n1"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_sign_refuses_a_host_outside_the_mandate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALOG_API_URL", "https://api.visionstrust.com/v1")
    requests: list[httpx.Request] = []
    with pytest.raises(SignError, match=r"api\.visionstrust\.com"):
        await sign_negotiation("n1", "S", MANDATE, client=_client(requests))
    assert requests == []


async def test_sign_refuses_when_the_catalogue_url_is_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CATALOG_API_URL", raising=False)
    requests: list[httpx.Request] = []
    with pytest.raises(SignError, match="allowedCatalogueHosts"):
        await sign_negotiation("n1", "S", MANDATE, client=_client(requests))
    assert requests == []


async def test_sign_puts_party_and_signer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALOG_API_URL", STUB_URL)
    requests: list[httpx.Request] = []
    signed = {"_id": "n1", "negotiationStatus": "Signed"}
    result = await sign_negotiation("n1", "S", MANDATE, client=_client(requests, body=signed))
    assert result == signed
    assert len(requests) == 1 and requests[0].method == "PUT"
    assert str(requests[0].url) == f"{STUB_URL}/negotiation/n1/sign"
    assert json.loads(requests[0].content) == {"party": "consumer", "signer": "S"}


async def test_catalogue_refusal_carries_status_and_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CATALOG_API_URL", STUB_URL)
    body = {"message": "contract manager is not configured"}
    with pytest.raises(SignError) as exc:
        await sign_negotiation("n1", "S", MANDATE, client=_client([], status=503, body=body))
    assert exc.value.status == 503
    assert "503" in str(exc.value) and "contract manager is not configured" in str(exc.value)


async def test_network_error_carries_the_error_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALOG_API_URL", STUB_URL)

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    with pytest.raises(SignError) as exc:
        await sign_negotiation("n1", "S", MANDATE, client=client)
    assert exc.value.status == "ConnectError" and "connection refused" in str(exc.value)
