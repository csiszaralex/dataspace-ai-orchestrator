"""FastAPI stub: élő VisionsTrust olvasó alakok + OSS catalog-api író kontraktusok (README)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .live_defaults import OFFERING_DEFAULTS
from .self_description import offering_sd
from .store import Store

APP_DIR = Path(__file__).resolve().parent.parent.parent
SEED_FILE = Path(os.getenv("STUB_SEED_FILE", str(APP_DIR / "seed" / "seed.json")))
BASE_URL = os.getenv("STUB_BASE_URL", "http://localhost:8200/v1").rstrip("/")

app = FastAPI(title="catalog-stub", version="0.1.0")
store = Store(SEED_FILE)


@app.middleware("http")
async def _bearer_only(request: Request, call_next):  # type: ignore[no-untyped-def]
    auth = request.headers.get("authorization")
    if auth is not None and not auth.startswith("Bearer "):
        return JSONResponse(status_code=401, content={"message": "Unauthorized"})
    return await call_next(request)


def _not_found(what: str, id: str) -> JSONResponse:
    return JSONResponse(status_code=404, content={
        "code": 404, "errorMsg": "resource not found", "message": f"{what} {id} not found",
    })


def _doc_or_404(collection: str, id: str, what: str) -> Any:
    doc = store.get(collection, id)
    return doc if doc is not None else _not_found(what, id)


# --- admin ----------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "records": store.counts()}


@app.post("/_reset")
async def reset() -> dict[str, Any]:
    store.reset()
    return {"ok": True, "records": store.counts()}


# --- read (live VisionsTrust shapes) -------------------------------------------------------


@app.get("/v1/catalog/search")
async def search(
    search: str = "", rubric: str = "all",
    offerLimit: int = 10, offerPage: int = 0,  # noqa: N803 - live query names
    organizationLimit: int = 10, organizationPage: int = 0,  # noqa: N803
    projectLimit: int = 10, projectPage: int = 0,  # noqa: N803
    infrastructureLimit: int = 10, infrastructurePage: int = 0,  # noqa: N803
    populated: str | None = Query(default=None),
) -> dict[str, Any]:
    if rubric not in ("all", "data", "service", "infrastructure", "project", "organization"):
        raise HTTPException(status_code=422, detail=f"unknown rubric: {rubric}")
    result = store.search(search, rubric, limit=offerLimit, page=offerPage)
    # per-rubric paging: recompute the three non-offer pages with their own limit/page
    orgs = store.search(search, rubric, limit=organizationLimit, page=organizationPage)
    projects = store.search(search, rubric, limit=projectLimit, page=projectPage)
    infra = store.search(search, rubric, limit=infrastructureLimit, page=infrastructurePage)
    result["organizations"] = orgs["organizations"]
    result["projects"] = projects["projects"]
    result["infrastructureServices"] = infra["infrastructureServices"]
    return result


@app.get("/v1/serviceofferings/participant/{participant_id}")
async def offerings_of_participant(participant_id: str) -> list[dict[str, Any]]:
    return store.find("serviceofferings", providedBy=participant_id)


@app.get("/v1/serviceofferings/{id}")
async def offering(id: str, populated: str | None = None) -> Any:
    doc = store.get("serviceofferings", id)
    if doc is None:
        return _not_found("serviceoffering", id)
    return store.populate_offering(doc) if populated == "true" else store.with_provider(doc)


@app.get("/v1/participants/{id}")
async def participant(id: str, populated: str | None = None) -> Any:
    return _doc_or_404("participants", id, "participant")


@app.get("/v1/ecosystems/{id}")
async def ecosystem(id: str, withOfferings: str | None = None) -> Any:  # noqa: N803
    return _doc_or_404("ecosystems", id, "ecosystem")


@app.get("/v1/infrastructureServices/{id}")
async def infrastructure_service(id: str) -> Any:
    doc = store.get("infrastructureservices", id)
    if doc is None:
        return _not_found("infrastructureService", id)
    out = store.with_provider(doc)
    if "provider" in out:  # az élő részlet-válaszban a providedBy populált résztvevő
        out["providedBy"] = out["provider"]
    return out


@app.get("/v1/globaldatatypes")
async def global_datatypes() -> list[dict[str, Any]]:
    return store.list("globaldatatypes")


@app.get("/v1/globalpurposes")
async def global_purposes() -> list[dict[str, Any]]:
    return store.list("globalpurposes")


@app.get("/v1/usecases")
async def usecases() -> list[dict[str, Any]]:
    return store.list("usecases")


@app.get("/v1/catalog/dataresources/{id}")
async def catalog_dataresource(id: str) -> Any:
    doc = store.get("dataresources", id)
    if doc is None:
        return _not_found("dataresource", id)
    return {"@context": f"{BASE_URL}/dataresource", "@type": "DataResource", **doc}


# --- PDC-nek szóló önleírások és résztvevő-ellenőrzés (README) -------------------------------


def _sd_or_404(collection: str, id: str, what: str, kind: str) -> Any:
    doc = store.get(collection, id)
    if doc is None:
        return _not_found(what, id)
    return {"@context": f"{BASE_URL}/{kind.lower()}", "@type": kind, **doc}


@app.get("/v1/catalog/participants/{id}")
async def catalog_participant(id: str) -> Any:
    return _sd_or_404("participants", id, "participant", "Participant")


@app.get("/v1/catalog/serviceofferings/{id}")
async def catalog_offering(id: str) -> Any:
    doc = store.get("serviceofferings", id)
    return offering_sd(doc, BASE_URL) if doc is not None else _not_found("serviceoffering", id)


@app.get("/v1/catalog/softwareresources/{id}")
async def catalog_softwareresource(id: str) -> Any:
    return _sd_or_404("softwareresources", id, "softwareresource", "SoftwareResource")


@app.get("/v1/catalog/ecosystems/{id}")
async def catalog_ecosystem(id: str) -> Any:
    return _sd_or_404("ecosystems", id, "ecosystem", "Ecosystem")


@app.post("/v1/participants/check")
async def participants_check(body: dict[str, Any]) -> Any:
    # Hitelesítés nincs: az `appKey`-t és az Authorization fejlécet a stub figyelmen kívül hagyja.
    endpoint = body.get("endpoint")
    if isinstance(endpoint, str) and endpoint:
        for doc in store.list("participants"):
            if doc.get("dataspaceEndpoint") == endpoint:
                return {"dataspaceConnectorRegistered": True, "participant": doc}
    return _not_found("participant with endpoint", str(endpoint))


@app.get("/v1/dataresources/{id}")
async def dataresource(id: str) -> Any:
    return _doc_or_404("dataresources", id, "dataresource")


# --- write (OSS catalog-api contracts + the data resource PATCH) ---------------------------


class OfferingIn(BaseModel):
    name: str
    description: str
    providedBy: str | None = None  # noqa: N815 - catalogue field names
    aggregationOf: list[str] = Field(default_factory=list)  # noqa: N815
    policy: list[dict[str, Any]] = Field(default_factory=list)
    termsAndConditions: str = ""  # noqa: N815
    dataProtectionRegime: list[str] = Field(default_factory=list)  # noqa: N815
    dataAccountExport: list[dict[str, Any]] = Field(default_factory=list)  # noqa: N815
    location: str = ""
    keywords: list[str] = Field(default_factory=list)
    dataResources: list[str] = Field(default_factory=list)  # noqa: N815
    softwareResources: list[str] = Field(default_factory=list)  # noqa: N815
    category: list[str] = Field(default_factory=list)
    detailedDescription: str = ""  # noqa: N815


class NegotiationIn(BaseModel):
    provider: str
    consumer: str
    providerServiceOffering: str  # noqa: N815
    consumerServiceOffering: str  # noqa: N815
    purpose: str = ""


@app.post("/v1/serviceofferings", status_code=201)
async def create_offering(body: OfferingIn) -> dict[str, Any]:
    doc = {
        **OFFERING_DEFAULTS, **body.model_dump(),
        "providedBy": body.providedBy or store.default_participant,
        "dependsOn": [], "userInteraction": False, "archived": False,
        "visible": True, "status": "published",
    }
    return store.insert("serviceofferings", doc)


@app.put("/v1/serviceofferings/{id}")
async def update_offering(id: str, body: dict[str, Any]) -> Any:
    doc = store.patch("serviceofferings", id, body)
    return doc if doc is not None else _not_found("serviceoffering", id)


@app.patch("/v1/dataresources/{id}")
@app.put("/v1/dataresources/{id}")
async def update_dataresource(id: str, body: dict[str, Any]) -> Any:
    doc = store.patch("dataresources", id, body)
    return doc if doc is not None else _not_found("dataresource", id)


@app.post("/v1/negotiation")
async def create_negotiation(body: NegotiationIn) -> Any:
    existing = store.find(
        "negotiations", provider=body.provider, consumer=body.consumer,
        providerServiceOffering=body.providerServiceOffering,
        consumerServiceOffering=body.consumerServiceOffering,
    )
    if existing:
        return JSONResponse(status_code=409, content={
            "message": "negotiation already exists", "_id": existing[0]["_id"],
        })
    doc = body.model_dump()
    doc.update({"negotiationStatus": "Requested", "signatures": {"consumer": "", "provider": ""},
                "contract": None})
    return store.insert("negotiations", doc)


@app.get("/v1/negotiation/{id}")
async def negotiation(id: str) -> Any:
    return _doc_or_404("negotiations", id, "negotiation")
