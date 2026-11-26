"""A tárgyalás életciklusa és a szerződésírás: hálózat nélkül, a szerződéskezelő helyén hamisítvány."""

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from catalog_stub import main
from catalog_stub.contract_client import ContractManagerError, HttpContractManager, from_env
from catalog_stub.negotiation import TIME_FORMAT, build_terms, exchangeability, is_open
from catalog_stub.store import Store

Doc = dict[str, Any]

TAD = {"provider": "aaaaaaaaaaaaaaaaaaaa0013", "consumer": "aaaaaaaaaaaaaaaaaaaa0010",
       "providerServiceOffering": "dddddddddddddddddddd0011",
       "consumerServiceOffering": "dddddddddddddddddddd0023", "purpose": "L&D"}
PSO = "http://localhost:8200/v1/catalog/serviceofferings/dddddddddddddddddddd0011"
CSO = "http://localhost:8200/v1/catalog/serviceofferings/dddddddddddddddddddd0023"
NOT_EXCHANGEABLE = {**TAD, "provider": "aaaaaaaaaaaaaaaaaaaa0001",
                    "providerServiceOffering": "dddddddddddddddddddd0001"}
SIGN = {"party": "consumer", "signer": "S"}
SEED = Path(__file__).parent.parent / "seed" / "seed.json"


def _time(value: str) -> datetime:
    return datetime.strptime(value, TIME_FORMAT).replace(tzinfo=UTC)


class FakeContracts:
    """A `ContractManager` protokoll hamisítványa: rögzíti a hívásokat, `fail` alatt hibát dob."""

    def __init__(self) -> None:
        self.created: list[Doc] = []
        self.replaced: list[tuple[str, list[Doc]]] = []
        self.fail = False

    def create(self, contract: Doc) -> str:
        if self.fail:
            raise ContractManagerError("contract manager POST /contracts answered 500: boom")
        self.created.append(deepcopy(contract))
        return f"{len(self.created):024x}"

    def replace_offerings(self, contract_id: str, service_offerings: list[Doc]) -> None:
        if self.fail:
            raise ContractManagerError("contract manager PUT /contracts answered 500: boom")
        self.replaced.append((contract_id, deepcopy(service_offerings)))

    def url_of(self, contract_id: str) -> str:
        return f"http://contract-manager:8888/contracts/{contract_id}"


@pytest.fixture
def contracts() -> Iterator[FakeContracts]:
    original = main.contracts
    fake = FakeContracts()
    main.contracts = fake
    yield fake
    main.contracts = original


# --- életciklus a teljes seed fölött ------------------------------------------------------------


def test_exchangeable_request_is_authorised_by_the_simulated_provider(
    pdc: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "CONTRACT_VALIDITY_DAYS", 30)  # független a shell környezetétől
    monkeypatch.setattr(main, "CONTRACT_MAX_ACCESS", 2)
    n = pdc.post("/v1/negotiation", json=TAD).json()
    assert n["negotiationStatus"] == "SignatureReady" and n["exchangeable"] is True
    assert n["ecosystem"] == "ffffffffffffffffffff0001"
    assert [h["status"] for h in n["history"]] == ["Requested", "Authorized", "SignatureReady"]
    assert n["history"][1]["actor"] == "provider" and n["history"][1]["simulated"] is True
    p = n["terms"]["policies"][0]
    assert p["permission"][0]["target"] == PSO
    assert [(c["leftOperand"], c["operator"]) for c in p["permission"][0]["constraint"]] == [
        ("dateTime", "gt"), ("dateTime", "lt"), ("count", "lt")]
    assert p["permission"][0]["constraint"][2] == {"leftOperand": "count", "operator": "lt", "rightOperand": 2}
    assert len(p["prohibition"]) == 2 and p["prohibition"][0]["constraint"] == []  # untouched: docs/pdc-adatcsere.md, M7
    assert not [c for x in p["prohibition"] for c in x["constraint"] if c["leftOperand"] in ("count", "dateTime")]
    assert n["terms"]["maxAccess"] == 2
    assert _time(n["terms"]["validUntil"]) - _time(n["terms"]["validFrom"]) == timedelta(days=30)


def test_other_offerings_stay_requested_with_a_reason(pdc: TestClient) -> None:
    n = pdc.post("/v1/negotiation", json=NOT_EXCHANGEABLE).json()
    assert n["negotiationStatus"] == "Requested" and n["exchangeable"] is False
    assert "dataspaceEndpoint" in n["notExchangeableReason"] and n["terms"] is None
    n2 = pdc.post("/v1/negotiation", json={**TAD, "consumerServiceOffering": ""}).json()
    assert n2["negotiationStatus"] == "Requested" and "consumer" in n2["notExchangeableReason"]


def test_signing_writes_the_measured_contract_shape(pdc: TestClient, contracts: FakeContracts) -> None:  # docs/pdc-adatcsere.md, M3
    n = pdc.post("/v1/negotiation", json=TAD).json()
    s = pdc.put(f"/v1/negotiation/{n['_id']}/sign", json={"party": "consumer", "signer": "Test Signer"}).json()
    c = contracts.created[0]
    assert c["ecosystem"].endswith("/catalog/ecosystems/ffffffffffffffffffff0001")
    assert c["orchestrator"].endswith("/catalog/participants/aaaaaaaaaaaaaaaaaaaa0001")
    assert [so["serviceOffering"] for so in c["serviceOfferings"]] == [PSO, CSO]
    assert c["serviceOfferings"][0]["participant"].endswith("/participants/aaaaaaaaaaaaaaaaaaaa0013")
    assert c["serviceOfferings"][0]["policies"] == n["terms"]["policies"]
    assert c["serviceOfferings"][1]["policies"][0]["permission"] == [{"action": "use", "target": CSO, "constraint": []}]
    assert s["negotiationStatus"] == "Signed" and s["signatures"]["consumer"] == "Test Signer"
    assert "simulated" in s["signatures"]["provider"]
    assert {k: s["history"][-1][k] for k in ("status", "actor", "simulated")} == {
        "status": "Signed", "actor": "consumer", "simulated": False}
    assert len(s["history"]) == len(n["history"]) + 1
    assert s["exchange"] == {"contract": s["contract"], "purposeId": CSO, "resourceId": PSO}


def test_failed_contract_write_leaves_the_negotiation_untouched(pdc: TestClient, contracts: FakeContracts) -> None:
    n = pdc.post("/v1/negotiation", json=TAD).json()
    contracts.fail = True
    assert pdc.put(f"/v1/negotiation/{n['_id']}/sign", json={"party": "consumer", "signer": "S"}).status_code == 503
    assert pdc.get(f"/v1/negotiation/{n['_id']}").json() == n
    contracts.fail = False
    assert pdc.put(f"/v1/negotiation/{n['_id']}/sign", json={"party": "consumer", "signer": "S"}).status_code == 200


def test_sign_guards(pdc: TestClient, contracts: FakeContracts) -> None:
    # not SignatureReady -> 409; party "provider" -> 422; second sign -> 409; main.contracts = None -> 503
    requested = pdc.post("/v1/negotiation", json=NOT_EXCHANGEABLE).json()
    assert pdc.put(f"/v1/negotiation/{requested['_id']}/sign", json=SIGN).status_code == 409

    n = pdc.post("/v1/negotiation", json=TAD).json()
    assert pdc.put(f"/v1/negotiation/{n['_id']}/sign", json={**SIGN, "party": "provider"}).status_code == 422

    main.contracts = None
    unconfigured = pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN)
    assert unconfigured.status_code == 503 and "message" in unconfigured.json()
    assert pdc.get(f"/v1/negotiation/{n['_id']}").json() == n
    main.contracts = contracts

    assert pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN).status_code == 200
    assert pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN).status_code == 409
    assert len(contracts.created) == 1
    assert pdc.put("/v1/negotiation/ffffffffffffffffffffffff/sign", json=SIGN).status_code == 404


def test_declining_closes_the_negotiation_without_a_contract(pdc: TestClient) -> None:
    original = main.contracts
    main.contracts = None  # az elutasítás nem hívja a szerződéskezelőt
    try:
        n = pdc.post("/v1/negotiation", json=TAD).json()
        d = pdc.put(f"/v1/negotiation/{n['_id']}/decline", json={"party": "consumer", "signer": "Test Signer"})
        assert d.status_code == 200
        body = d.json()
        assert body["negotiationStatus"] == "Declined" and body["declinedBy"] == "Test Signer"
        assert body["signatures"] == {"consumer": "", "provider": ""}  # nem néz ki aláírtnak
        assert body["contract"] is None and body["exchange"] is None
        assert {k: body["history"][-1][k] for k in ("status", "actor", "simulated")} == {
            "status": "Declined", "actor": "consumer", "simulated": False}
        assert len(body["history"]) == len(n["history"]) + 1
        assert pdc.get(f"/v1/negotiation/{n['_id']}").json() == body
        # ugyanaz az üzlet újra tárgyalható
        fresh = pdc.post("/v1/negotiation", json=TAD)
        assert fresh.status_code == 200 and fresh.json()["_id"] != n["_id"]
    finally:
        main.contracts = original


def test_decline_guards(pdc: TestClient, contracts: FakeContracts) -> None:
    # not SignatureReady -> 409; party "provider" -> 422; second decline -> 409; sign after decline -> 409
    requested = pdc.post("/v1/negotiation", json=NOT_EXCHANGEABLE).json()
    assert pdc.put(f"/v1/negotiation/{requested['_id']}/decline", json=SIGN).status_code == 409

    n = pdc.post("/v1/negotiation", json=TAD).json()
    assert pdc.put(f"/v1/negotiation/{n['_id']}/decline", json={**SIGN, "party": "provider"}).status_code == 422
    assert pdc.put(f"/v1/negotiation/{n['_id']}/decline", json=SIGN).status_code == 200
    assert pdc.put(f"/v1/negotiation/{n['_id']}/decline", json=SIGN).status_code == 409
    assert pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN).status_code == 409
    assert contracts.created == []
    assert pdc.put("/v1/negotiation/ffffffffffffffffffffffff/decline", json=SIGN).status_code == 404

    signed = pdc.post("/v1/negotiation", json=TAD).json()
    pdc.put(f"/v1/negotiation/{signed['_id']}/sign", json=SIGN)
    assert pdc.put(f"/v1/negotiation/{signed['_id']}/decline", json=SIGN).status_code == 409


def test_expired_negotiation_does_not_block_a_new_one(pdc: TestClient, contracts: FakeContracts) -> None:
    n = pdc.post("/v1/negotiation", json=TAD).json()
    assert pdc.post("/v1/negotiation", json=TAD).status_code == 409
    pdc.put(f"/v1/negotiation/{n['_id']}/sign", json={"party": "consumer", "signer": "S"})
    assert pdc.post("/v1/negotiation", json=TAD).status_code == 409  # signed and still valid
    e = pdc.post(f"/_expire/{n['_id']}").json()
    assert e["history"][-1]["actor"] == "admin"
    lt = [c for c in contracts.replaced[0][1][0]["policies"][0]["permission"][0]["constraint"] if c["operator"] == "lt"][0]
    assert lt["rightOperand"] == e["terms"]["validUntil"]  # and it is in the past
    assert _time(e["terms"]["validUntil"]) < datetime.now(UTC)
    fresh = pdc.post("/v1/negotiation", json=TAD)
    assert fresh.status_code == 200 and fresh.json()["_id"] != n["_id"]


def test_expire_guards(pdc: TestClient, contracts: FakeContracts) -> None:
    n = pdc.post("/v1/negotiation", json=TAD).json()
    assert pdc.post(f"/_expire/{n['_id']}").status_code == 409  # SignatureReady, not Signed
    signed = pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN).json()
    contracts.fail = True
    assert pdc.post(f"/_expire/{n['_id']}").status_code == 503
    assert pdc.get(f"/v1/negotiation/{n['_id']}").json() == signed
    assert pdc.post("/_expire/ffffffffffffffffffffffff").status_code == 404


def test_expire_replaces_both_offerings_of_the_written_contract(pdc: TestClient, contracts: FakeContracts) -> None:
    n = pdc.post("/v1/negotiation", json=TAD).json()
    signed = pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN).json()
    e = pdc.post(f"/_expire/{n['_id']}").json()
    contract_id, offerings = contracts.replaced[0]
    assert signed["contract"].endswith(f"/contracts/{contract_id}")
    assert [so["serviceOffering"] for so in offerings] == [PSO, CSO]
    assert offerings[1] == contracts.created[0]["serviceOfferings"][1]
    assert offerings[0]["policies"] == e["terms"]["policies"]
    assert e["history"][-1] == {**e["history"][-1], "status": "Signed", "note": "expired for demo"}
    assert e["contract"] == signed["contract"] and e["exchange"] == signed["exchange"]


def test_expire_keeps_the_count_constraint(pdc: TestClient, contracts: FakeContracts,
                                           monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "CONTRACT_MAX_ACCESS", 2)
    n = pdc.post("/v1/negotiation", json=TAD).json()
    pdc.put(f"/v1/negotiation/{n['_id']}/sign", json=SIGN)
    e = pdc.post(f"/_expire/{n['_id']}").json()
    for policies in (e["terms"]["policies"], contracts.replaced[0][1][0]["policies"]):
        counts = [c for c in policies[0]["permission"][0]["constraint"] if c["leftOperand"] == "count"]
        assert counts == [{"leftOperand": "count", "operator": "lt", "rightOperand": 2}]
    assert e["terms"]["maxAccess"] == 2


def test_disabled_max_access_adds_no_count_constraint(pdc: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "CONTRACT_MAX_ACCESS", None)
    terms = pdc.post("/v1/negotiation", json=TAD).json()["terms"]
    assert terms["maxAccess"] is None
    constraints = terms["policies"][0]["permission"][0]["constraint"]
    assert [c["leftOperand"] for c in constraints] == ["dateTime", "dateTime"]


@pytest.mark.parametrize(("raw", "expected"), [(None, 2), ("", None), ("0", None), ("3", 3)])
def test_max_access_setting(raw: str | None, expected: int | None) -> None:
    assert main.parse_max_access(raw) == expected


def test_max_access_setting_rejects_a_negative_value() -> None:
    with pytest.raises(ValueError):
        main.parse_max_access("-1")


@pytest.mark.parametrize(("raw", "expected"), [(None, 30), ("", 30), ("1", 1), ("7", 7)])
def test_validity_days_setting(raw: str | None, expected: int) -> None:
    assert main.parse_validity_days(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-1"])
def test_validity_days_setting_rejects_zero_and_a_negative_value(raw: str) -> None:
    with pytest.raises(ValueError):
        main.parse_validity_days(raw)


def test_validity_days_setting_sets_the_window(pdc: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "CONTRACT_VALIDITY_DAYS", 7)
    terms = pdc.post("/v1/negotiation", json=TAD).json()["terms"]
    assert _time(terms["validUntil"]) - _time(terms["validFrom"]) == timedelta(days=7)


def test_validity_days_default_is_30_when_unset() -> None:
    env = {k: v for k, v in os.environ.items() if k != "STUB_CONTRACT_VALIDITY_DAYS"}
    env["STUB_SEED_FILE"] = str(SEED)
    out = subprocess.run(
        [sys.executable, "-c", "from catalog_stub import main; print(main.CONTRACT_VALIDITY_DAYS)"],
        env=env, capture_output=True, text=True, check=True,
    )
    assert out.stdout.strip() == "30"


# --- tiszta függvények ------------------------------------------------------------------------


def _seed_store() -> Store:
    return Store(SEED)


def _exchangeability(store: Store, **overrides: str) -> tuple[bool, str, str | None]:
    deal = {**TAD, **overrides}
    return exchangeability(store, deal["provider"], deal["consumer"],
                           deal["providerServiceOffering"], deal["consumerServiceOffering"])


def _break_data_resource(store: Store) -> None:  # 2. feltétel
    store.patch("dataresources", "bbbbbbbbbbbbbbbbbbbb0011",
                {"representation": {"url": "x", "type": "FILE", "method": "none", "credential": ""}})


def _drop_use_permission(store: Store) -> None:  # 4. feltétel
    offering = store.get("serviceofferings", TAD["providerServiceOffering"])
    assert offering is not None
    policy = deepcopy(offering["policy"])
    for element in policy:
        element["policy"]["permission"] = []
    store.patch("serviceofferings", TAD["providerServiceOffering"], {"policy": policy})


def test_exchangeability_accepts_the_seed_deal() -> None:
    assert _exchangeability(_seed_store()) == (True, "", "ffffffffffffffffffff0001")


def test_exchangeability_condition_2_rest_data_resources() -> None:
    store = _seed_store()
    _break_data_resource(store)
    assert _exchangeability(store) == (False, "provider offering missing or without REST data resources", None)


def test_exchangeability_condition_4_use_permission() -> None:
    store = _seed_store()
    _drop_use_permission(store)
    assert _exchangeability(store) == (False, "provider offering policy has no use permission", None)


def test_exchangeability_condition_5_common_ecosystem() -> None:
    store = _seed_store()
    # US Recruiter Inc: csak a ...0003 ökoszisztéma tagja, a szolgáltató nem
    store.patch("participants", "aaaaaaaaaaaaaaaaaaaa0011", {"dataspaceEndpoint": "http://other-pdc:3337/"})
    assert _exchangeability(store, consumer="aaaaaaaaaaaaaaaaaaaa0011") == (
        False, "no ecosystem has both provider and consumer as participants", None)


def test_exchangeability_reports_the_first_failing_condition() -> None:
    store = _seed_store()
    _break_data_resource(store)
    _drop_use_permission(store)
    ok, reason, _ = _exchangeability(store)
    assert ok is False and reason == "provider offering missing or without REST data resources"


def test_is_open_treats_an_unreadable_expiry_as_closed() -> None:
    now = datetime.now(UTC)
    signed = {"negotiationStatus": "Signed"}
    assert is_open({**signed, "terms": {"validUntil": "2999-01-01T00:00:00Z"}}, now) is True
    assert is_open({**signed, "terms": {"validUntil": "not a date"}}, now) is False
    assert is_open({**signed, "terms": {}}, now) is False
    assert is_open({**signed, "terms": None}, now) is False


def test_is_open_treats_a_declined_negotiation_as_closed() -> None:
    now = datetime.now(UTC)
    terms = {"validUntil": "2999-01-01T00:00:00Z"}
    assert is_open({"negotiationStatus": "Declined", "terms": terms}, now) is False


def test_unreadable_expiry_does_not_break_a_new_negotiation(pdc: TestClient) -> None:
    n = pdc.post("/v1/negotiation", json=TAD).json()
    main.store.patch("negotiations", n["_id"], {"negotiationStatus": "Signed", "terms": {"validUntil": "garbage"}})
    assert pdc.post("/v1/negotiation", json=TAD).status_code == 200


def test_build_terms_keeps_the_first_description_of_the_element() -> None:
    offering = {"policy": [{
        "description": [{"@value": "first", "@language": "en"}, {"@value": "second"}],
        "policy": {"description": "inner", "permission": [
            {"action": "use", "target": "@{target}", "constraint": []}]},
    }]}
    terms = build_terms(offering, "http://t", datetime(2026, 1, 1, tzinfo=UTC), 30, None)
    policy = terms["policies"][0]
    assert policy["description"] == "first"
    assert policy["permission"][0]["target"] == "http://t"
    assert terms["validUntil"] == "2026-01-31T00:00:00Z"


# --- a szerződéskezelő HTTP-kliense ------------------------------------------------------------


def _client(handler: Any) -> HttpContractManager:
    return HttpContractManager("http://cm:8888/", "test-key", transport=httpx.MockTransport(handler))


def test_client_create_sends_the_key_and_the_contract_wrapper() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"_id": "abc123", "ecosystem": "x"})

    assert _client(handler).create({"ecosystem": "x"}) == "abc123"
    req = seen[0]
    assert req.method == "POST" and str(req.url) == "http://cm:8888/contracts"
    assert req.headers["x-ptx-catalog-key"] == "test-key"
    assert req.headers["content-type"] == "application/json"
    assert json.loads(req.content) == {"contract": {"ecosystem": "x"}}


def test_client_replace_offerings_and_url_of() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"_id": "abc123"})

    client = _client(handler)
    client.replace_offerings("abc123", [{"serviceOffering": "o"}])
    assert seen[0].method == "PUT" and str(seen[0].url) == "http://cm:8888/contracts/abc123"
    assert json.loads(seen[0].content) == {"serviceOfferings": [{"serviceOffering": "o"}]}
    assert client.url_of("abc123") == "http://cm:8888/contracts/abc123"


def test_client_errors_raise_without_the_key() -> None:
    def server_error(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="internal failure")

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    def no_id(request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json={"ok": True})

    for handler in (server_error, refused, no_id):
        with pytest.raises(ContractManagerError) as failure:
            _client(handler).create({})
        assert "test-key" not in str(failure.value)
    with pytest.raises(ContractManagerError, match="500"):
        _client(server_error).replace_offerings("abc123", [])


def test_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTRACT_MANAGER_URL", "")
    assert from_env() is None
    monkeypatch.setenv("CONTRACT_MANAGER_URL", "http://contract-manager:8888")
    monkeypatch.setenv("CONTRACT_CATALOG_KEY", "k")
    client = from_env()
    assert client is not None and client.url_of("x") == "http://contract-manager:8888/contracts/x"
