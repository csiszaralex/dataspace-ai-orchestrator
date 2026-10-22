import json

import httpx
import pytest

from validator.catalog_client import (
    CatalogClient,
    CatalogError,
    env_flag,
    extract_sample,
    is_stub_url,
    quality_score,
)
from validator.models import OverallStatus

RES = {"@type": "DataResource", "_id": "r1", "name": "N", "anonymized_extract": ""}


def _client(handler, **kw) -> CatalogClient:  # type: ignore[no-untyped-def]
    return CatalogClient(base_url="http://localhost:3000/v1", token="t",
                         transport=httpx.MockTransport(handler), **kw)


async def test_get_resource_uses_public_catalog_route_and_bearer() -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"] = str(req.url), req.headers.get("authorization")
        return httpx.Response(200, json=RES)

    res = await _client(handler).get_resource("r1")
    assert res["_id"] == "r1"
    assert seen["url"] == "http://localhost:3000/v1/catalog/dataresources/r1"
    assert seen["auth"] == "Bearer t"


async def test_get_resource_not_found_variants() -> None:
    no_id = lambda req: httpx.Response(200, json={"@type": "DataResource"})  # noqa: E731
    with pytest.raises(CatalogError) as exc:
        await _client(no_id).get_resource("missing")
    assert exc.value.status == 404
    http404 = lambda req: httpx.Response(404, text="nope")  # noqa: E731
    with pytest.raises(CatalogError) as exc2:
        await _client(http404).get_resource("missing")
    assert exc2.value.status == 404


async def test_get_resource_non_json_200_is_catalog_error() -> None:
    html = lambda req: httpx.Response(200, text="<html>oops</html>")  # noqa: E731
    with pytest.raises(CatalogError) as exc:
        await _client(html).get_resource("r1")
    assert exc.value.status == 200


async def test_get_resource_escapes_resource_id() -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["query"] = str(req.url), req.url.query
        return httpx.Response(200, json=RES)

    await _client(handler).get_resource("a/b?c")
    assert seen["url"].endswith("/catalog/dataresources/a%2Fb%3Fc") and seen["query"] == b""


async def test_get_resource_transport_error_is_catalog_error_without_status() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(CatalogError) as exc:
        await _client(handler).get_resource("r1")
    assert exc.value.status is None


def test_is_stub_url_and_can_write(monkeypatch: pytest.MonkeyPatch) -> None:
    assert is_stub_url("http://localhost:8200/v1") and is_stub_url("http://catalog-stub:8200/v1")
    assert is_stub_url("http://127.0.0.1:8200")
    assert not is_stub_url("https://api.visionstrust.com/v1")
    live = CatalogClient(base_url="https://api.visionstrust.com/v1", write_enabled=True)
    assert live.can_write() is False
    stub = CatalogClient(base_url="http://catalog-stub:8200/v1", write_enabled=True)
    assert stub.can_write() is True
    monkeypatch.setenv("CATALOG_WRITE_ENABLED", "true")
    monkeypatch.setenv("CATALOG_API_URL", "http://localhost:8200/v1")
    assert CatalogClient().can_write() is True
    monkeypatch.setenv("CATALOG_API_URL", "https://api.visionstrust.com/v1")
    assert CatalogClient().can_write() is False


async def test_patch_quality_is_noop_without_write_permission_and_patches_with() -> None:
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"ok": True})

    off = _client(handler, write_enabled=False)
    assert await off.patch_quality("r1", 0.7, "2026-10-08T00:00:00Z") is False
    assert calls == []
    on = _client(handler, write_enabled=True)
    assert await on.patch_quality("r1", 0.7, "2026-10-08T00:00:00Z") is True
    assert calls == [("PATCH", "http://localhost:3000/v1/dataresources/r1",
                      {"qualityScore": 0.7, "validatedAt": "2026-10-08T00:00:00Z"})]


def test_extract_sample_accepts_object_json_string_list_and_rejects_rest() -> None:
    assert extract_sample({"anonymized_extract": {"a": 1}}) == {"a": 1}
    assert extract_sample({"anonymized_extract": '{"a": 1}'}) == {"a": 1}
    assert extract_sample({"anonymized_extract": '[{"a": 1}, {"a": 2}]'}) == {"a": 1}
    assert extract_sample({"anonymized_extract": [{"a": 3}]}) == {"a": 3}
    assert extract_sample({"anonymized_extract": ""}) is None
    assert extract_sample({"anonymized_extract": "not json"}) is None
    assert extract_sample({"anonymized_extract": "[]"}) is None
    assert extract_sample({}) is None


def test_quality_score_mapping() -> None:
    assert quality_score(OverallStatus.VALID) == 1.0
    assert quality_score(OverallStatus.VALID_WITH_WARNING) == 0.7
    assert quality_score(OverallStatus.INVALID_MISSING_REQUIRED) == 0.3
    assert quality_score(OverallStatus.INVALID_SEMANTIC_MISMATCH) == 0.0
    assert quality_score(OverallStatus.INVALID_STRUCTURE) == 0.0
    assert quality_score(OverallStatus.NO_SAMPLE) is None


def test_env_flag_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    for value in ("1", "true", "TRUE", "Yes", "on"):
        monkeypatch.setenv("X_FLAG", value)
        assert env_flag("X_FLAG", False) is True
    for value in ("0", "false", ""):
        monkeypatch.setenv("X_FLAG", value)
        assert env_flag("X_FLAG", True) is False
    monkeypatch.delenv("X_FLAG")
    assert env_flag("X_FLAG", True) is True


async def test_get_offering_uses_populated_public_route() -> None:
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"_id": "o1", "name": "x"})

    doc = await _client(handler).get_offering("o 1")
    assert doc["_id"] == "o1"
    assert seen["url"] == "http://localhost:3000/v1/serviceofferings/o%201?populated=true"
    with pytest.raises(CatalogError) as exc:
        await _client(lambda req: httpx.Response(404, json={})).get_offering("nope")
    assert exc.value.status == 404
