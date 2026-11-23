"""A PDC-nek szóló önleírások (teljes seed): ajánlat → URL-listák, reprezentációk, résztvevő-ellenőrzés."""

from fastapi.testclient import TestClient

B = "http://localhost:8200/v1/catalog"


def test_offering_links_its_resources_by_url(pdc: TestClient) -> None:  # docs/pdc-adatcsere.md, F2
    sd = pdc.get("/v1/catalog/serviceofferings/dddddddddddddddddddd0011").json()
    assert sd["dataResources"] == [f"{B}/dataresources/bbbbbbbbbbbbbbbbbbbb0011"]
    assert sd["providedBy"] == f"{B}/participants/aaaaaaaaaaaaaaaaaaaa0013"
    consumer = pdc.get("/v1/catalog/serviceofferings/dddddddddddddddddddd0023").json()
    assert consumer["softwareResources"] == [f"{B}/softwareresources/999999999999999999990003"]


def test_every_linked_url_resolves(pdc: TestClient) -> None:
    for oid in ("dddddddddddddddddddd0011", "dddddddddddddddddddd0023"):
        sd = pdc.get(f"/v1/catalog/serviceofferings/{oid}").json()
        for url in [sd["providedBy"], *sd["dataResources"], *sd["softwareResources"]]:
            assert pdc.get(url.removeprefix("http://localhost:8200")).status_code == 200, url


def test_representations_and_pii_flags(pdc: TestClient) -> None:  # docs/pdc-adatcsere.md, F2, F4, M2
    data = pdc.get("/v1/catalog/dataresources/bbbbbbbbbbbbbbbbbbbb0011").json()
    assert data["representation"] == {"resourceID": "bbbbbbbbbbbbbbbbbbbb0011",
        "url": "http://tad-api:8400/v1/courses?lang=hu", "type": "REST", "method": "none", "credential": ""}
    assert data["containsPII"] is False
    soft = pdc.get("/v1/catalog/softwareresources/999999999999999999990003").json()
    assert soft["representation"]["url"] == "http://consumer-inbox:8500/inbox"
    assert soft["representation"]["type"] == "REST" and soft["usePII"] is False


def test_participant_check_matches_by_endpoint(pdc: TestClient) -> None:  # docs/pdc-adatcsere.md, F1
    ok = pdc.post("/v1/participants/check", json={"appKey": "k", "endpoint": "http://provider-pdc:3333/"},
                  headers={"Authorization": "Bearer t"})
    assert ok.status_code == 200 and ok.json()["dataspaceConnectorRegistered"] is True
    assert ok.json()["participant"]["_id"] == "aaaaaaaaaaaaaaaaaaaa0013"
    assert pdc.post("/v1/participants/check", json={"appKey": "k", "endpoint": "http://nobody:1/"}).status_code == 404


def test_participant_check_without_endpoint_is_404(pdc: TestClient) -> None:
    assert pdc.post("/v1/participants/check", json={"appKey": "k"}).status_code == 404
    assert pdc.post("/v1/participants/check", json={"endpoint": 5}).status_code == 404
    assert pdc.post("/v1/participants/check", json={"endpoint": ""}).status_code == 404


def test_unknown_ids_are_404(pdc: TestClient) -> None:
    for kind in ("participants", "serviceofferings", "softwareresources", "ecosystems"):
        assert pdc.get(f"/v1/catalog/{kind}/000000000000000000000000").status_code == 404
