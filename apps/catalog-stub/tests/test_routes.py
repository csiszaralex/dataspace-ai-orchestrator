from fastapi.testclient import TestClient

OFF = "dddddddddddddddddddd0001"
DR = "bbbbbbbbbbbbbbbbbbbb0001"
P1 = "aaaaaaaaaaaaaaaaaaaa0001"
MISSING = "000000000000000000000000"


def test_health_and_reset(client: TestClient) -> None:
    h = client.get("/health")
    assert h.status_code == 200 and h.json()["status"] == "ok"
    assert h.json()["records"]["serviceofferings"] == 1
    client.patch(f"/v1/dataresources/{DR}", json={"qualityScore": 0.3})
    r = client.post("/_reset")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert "qualityScore" not in client.get(f"/v1/dataresources/{DR}").json()


def test_search_has_live_envelope_and_filters(client: TestClient) -> None:
    r = client.get("/v1/catalog/search", params={
        "rubric": "all", "search": "", "offerLimit": 10, "offerPage": 0,
        "organizationLimit": 10, "organizationPage": 0, "projectLimit": 10, "projectPage": 0,
        "infrastructureLimit": 10, "infrastructurePage": 0, "populated": "true",
    })
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"offers", "organizations", "projects", "infrastructureServices"}
    assert set(body["offers"]) == {"limit", "total", "page", "data"}
    assert body["offers"]["data"][0]["providedBy"] == P1
    assert body["offers"]["data"][0]["provider"]["legalName"].startswith("BME")
    org = body["organizations"]["data"][0]
    assert org["participant"]["_id"] in (P1, "aaaaaaaaaaaaaaaaaaaa0002") and org["participantId"] == org["participant"]["_id"]
    assert set(org) >= {"_id", "description", "logo", "name", "createdAt", "participant", "participantId",
                        "ecosystems", "ecosystemsCount", "offers", "offersCount",
                        "infrastructureOffers", "infrastructureOffersCount"}
    assert body["projects"]["data"][0]["provider"]["_id"] == P1
    r = client.get("/v1/catalog/search", params={"rubric": "infrastructure", "search": "anonim"})
    assert r.json()["infrastructureServices"]["total"] == 1 and r.json()["offers"]["data"] == []


def test_offering_populated_and_plain_and_404(client: TestClient) -> None:
    plain = client.get(f"/v1/serviceofferings/{OFF}").json()
    assert plain["dataResources"] == [DR, "bbbbbbbbbbbbbbbbbbbb0002"] and plain["providedBy"] == P1
    pop = client.get(f"/v1/serviceofferings/{OFF}", params={"populated": "true"}).json()
    assert pop["providedBy"]["_id"] == P1 and pop["dataResources"][0]["_id"] == DR
    assert pop["dataResources"][0]["containsPII"] is False
    r = client.get(f"/v1/serviceofferings/{MISSING}")
    assert r.status_code == 404 and r.json()["code"] == 404
    lst = client.get(f"/v1/serviceofferings/participant/{P1}").json()
    assert isinstance(lst, list) and lst[0]["_id"] == OFF


def test_catalog_dataresource_has_jsonld_keys(client: TestClient) -> None:
    r = client.get(f"/v1/catalog/dataresources/{DR}")
    assert r.status_code == 200
    body = r.json()
    assert body["@type"] == "DataResource" and body["@context"] == "http://localhost:8200/v1/dataresource"
    assert body["_id"] == DR and body["anonymized_extract"]["courseCode"] == "VIMIAC20"
    assert client.get(f"/v1/catalog/dataresources/{MISSING}").status_code == 404
    assert "@type" not in client.get(f"/v1/dataresources/{DR}").json()


def test_reference_and_detail_routes(client: TestClient) -> None:
    assert client.get(f"/v1/participants/{P1}").json()["legalName"].startswith("BME")
    assert client.get("/v1/ecosystems/ffffffffffffffffffff0001").json()["name"] == "DS4Skills HU pilot"
    assert client.get("/v1/infrastructureServices/eeeeeeeeeeeeeeeeeeee0001").json()["location"] == "NL"
    assert client.get(f"/v1/infrastructureServices/{MISSING}").status_code == 404
    assert [d["_id"] for d in client.get("/v1/globaldatatypes").json()] == ["cccccccccccccccccccc0001"]
    assert len(client.get("/v1/globalpurposes").json()) == 1
    assert client.get("/v1/usecases").json()[0]["name"].startswith("UC-16")


def test_post_offering_creates_published_doc(client: TestClient) -> None:
    r = client.post("/v1/serviceofferings", json={"name": "Új ajánlat", "description": "leírás",
                                                  "keywords": ["skills"], "location": "HU"})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert len(doc["_id"]) == 24 and doc["status"] == "published" and doc["providedBy"] == P1
    assert doc["dataResources"] == [] and doc["policy"] == [] and doc["createdAt"].endswith("Z")
    assert client.get(f"/v1/serviceofferings/{doc['_id']}").status_code == 200
    assert client.get("/v1/catalog/search", params={"search": "skills"}).json()["offers"]["total"] == 1
    assert client.post("/v1/serviceofferings", json={"description": "no name"}).status_code == 422
    put = client.put(f"/v1/serviceofferings/{doc['_id']}", json={"description": "új leírás"})
    assert put.status_code == 200 and put.json()["description"] == "új leírás"


def test_patch_and_put_dataresource(client: TestClient) -> None:
    r = client.patch(f"/v1/dataresources/{DR}", json={"qualityScore": 0.7, "validatedAt": "2026-10-21T10:00:00Z",
                                                      "qualityDeclaration": {"score": 0.7}, "_id": "x"})
    assert r.status_code == 200
    body = r.json()
    assert body["_id"] == DR and body["qualityScore"] == 0.7 and body["qualityDeclaration"] == {"score": 0.7}
    assert client.put(f"/v1/dataresources/{DR}", json={"description": "d2"}).json()["description"] == "d2"
    assert client.patch(f"/v1/dataresources/{MISSING}", json={"qualityScore": 1}).status_code == 404


def test_negotiation_create_duplicate_and_get(client: TestClient) -> None:
    body = {"provider": P1, "consumer": "aaaaaaaaaaaaaaaaaaaa0002",
            "providerServiceOffering": OFF, "consumerServiceOffering": "none", "purpose": "research"}
    r = client.post("/v1/negotiation", json=body)
    assert r.status_code == 200, r.text
    neg = r.json()
    assert neg["negotiationStatus"] == "Requested" and neg["purpose"] == "research" and len(neg["_id"]) == 24
    dup = client.post("/v1/negotiation", json=body)
    assert dup.status_code == 409 and dup.json()["_id"] == neg["_id"]
    assert client.get(f"/v1/negotiation/{neg['_id']}").json()["provider"] == P1
    assert client.get(f"/v1/negotiation/{MISSING}").status_code == 404
    assert client.post("/v1/negotiation", json={"provider": P1}).status_code == 422


def test_auth_header_must_be_bearer_when_present(client: TestClient) -> None:
    ok = client.get(f"/v1/serviceofferings/{OFF}", headers={"authorization": "Bearer stub-token"})
    assert ok.status_code == 200
    bad = client.post("/v1/serviceofferings", json={"name": "n", "description": "d"},
                      headers={"authorization": "Basic abc"})
    assert bad.status_code == 401 and bad.json()["message"] == "Unauthorized"
