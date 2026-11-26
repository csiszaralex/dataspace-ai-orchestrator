"""FastAPI stub: élő VisionsTrust olvasó alakok + OSS catalog-api író kontraktusok (README)."""

from __future__ import annotations

import os
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import contract_client
from .contract_client import ContractManager, ContractManagerError
from .live_defaults import OFFERING_DEFAULTS
from .negotiation import (
    build_terms,
    contract_body,
    exchangeability,
    is_open,
    stamp,
    with_window_end,
)
from .self_description import offering_sd, sd_url
from .store import Doc, Store

APP_DIR = Path(__file__).resolve().parent.parent.parent
SEED_FILE = Path(os.getenv("STUB_SEED_FILE", str(APP_DIR / "seed" / "seed.json")))
BASE_URL = os.getenv("STUB_BASE_URL", "http://localhost:8200/v1").rstrip("/")
DEFAULT_CONTRACT_VALIDITY_DAYS = 30
DEFAULT_MAX_ACCESS = 2


def parse_validity_days(raw: str | None) -> int:
    """Az időablak hossza napban: beállítatlanul vagy üresen `DEFAULT_CONTRACT_VALIDITY_DAYS`."""
    value = int(raw) if raw else DEFAULT_CONTRACT_VALIDITY_DAYS
    if value <= 0:
        raise ValueError(f"STUB_CONTRACT_VALIDITY_DAYS must be positive, got {value}")
    return value


CONTRACT_VALIDITY_DAYS = parse_validity_days(os.getenv("STUB_CONTRACT_VALIDITY_DAYS"))


def parse_max_access(raw: str | None) -> int | None:
    """A lekérésszám-korlát: beállítatlanul `DEFAULT_MAX_ACCESS`, üresen vagy 0-val nincs korlát."""
    if raw is None:
        return DEFAULT_MAX_ACCESS
    value = int(raw or "0")
    if value < 0:
        raise ValueError(f"STUB_CONTRACT_MAX_ACCESS must not be negative, got {value}")
    return value or None


CONTRACT_MAX_ACCESS = parse_max_access(os.getenv("STUB_CONTRACT_MAX_ACCESS"))

app = FastAPI(title="catalog-stub", version="0.1.0")
store = Store(SEED_FILE)
# A tesztek hamisítványt tesznek a helyére; `None`, ha a CONTRACT_MANAGER_URL üres.
contracts: ContractManager | None = contract_client.from_env()
# Az aláírás, az elutasítás és a lejáratás "ellenőrzés, írás, állapotváltás" lépéssora egyszerre
# egy szálon fut.
_contract_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(UTC)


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


def _conflict(message: str) -> JSONResponse:
    return JSONResponse(status_code=409, content={"message": message})


def _unavailable(message: str) -> JSONResponse:
    return JSONResponse(status_code=503, content={"message": message})


CONTRACTS_NOT_CONFIGURED = "contract manager is not configured (CONTRACT_MANAGER_URL is empty)"


# --- admin ----------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "records": store.counts()}


@app.post("/_reset")
async def reset() -> dict[str, Any]:
    store.reset()
    return {"ok": True, "records": store.counts()}


@app.post("/_expire/{negotiation_id}")
def expire(negotiation_id: str) -> Any:
    """Csak a demó és a füstteszt elutasítási esetéhez: a szerződés időablaka a múltban végződik."""
    with _contract_lock:
        neg = store.get("negotiations", negotiation_id)
        if neg is None:
            return _not_found("negotiation", negotiation_id)
        if neg.get("negotiationStatus") != "Signed":
            return _conflict(f"negotiation is {neg.get('negotiationStatus')}, not Signed")
        now = _now()
        valid_until = stamp(now - timedelta(hours=1))
        terms = {**neg["terms"], "validUntil": valid_until,
                 "policies": with_window_end(neg["terms"]["policies"], valid_until)}
        expired = {**neg, "terms": terms}
        try:
            _write_expired_window(expired)
        except ContractManagerError as e:
            return _unavailable(str(e))
        entry = _history_entry("Signed", "admin", now) | {"note": "expired for demo"}
        return store.patch("negotiations", negotiation_id, {
            "terms": terms, "history": [*neg["history"], entry],
        })


def _write_expired_window(expired: Doc) -> None:
    """A lejárt időablakot a meglévő szerződésbe írja (`PUT /contracts/{id}`).

    Mérve: `docs/pdc-adatcsere.md`, M3b."""
    if contracts is None:
        raise ContractManagerError(CONTRACTS_NOT_CONFIGURED)
    contract_id = str(expired["contract"]).rstrip("/").rsplit("/", 1)[-1]
    offerings = contract_body(expired, store, BASE_URL)["serviceOfferings"]
    contracts.replace_offerings(contract_id, offerings)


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


class SignIn(BaseModel):
    party: Literal["consumer"]  # a szolgáltató aláírása szimulált, nem ezen az úton jön
    signer: str


def _history_entry(status: str, actor: str, at: datetime, *, simulated: bool = False) -> Doc:
    return {"status": status, "at": stamp(at), "actor": actor, "simulated": simulated}


@app.post("/v1/negotiation")
async def create_negotiation(body: NegotiationIn) -> Any:
    now = _now()
    same = store.find(
        "negotiations", provider=body.provider, consumer=body.consumer,
        providerServiceOffering=body.providerServiceOffering,
        consumerServiceOffering=body.consumerServiceOffering,
    )
    existing = [n for n in same if is_open(n, now)]
    if existing:
        return JSONResponse(status_code=409, content={
            "message": "negotiation already exists", "_id": existing[0]["_id"],
        })
    ok, reason, ecosystem = exchangeability(
        store, body.provider, body.consumer,
        body.providerServiceOffering, body.consumerServiceOffering,
    )
    doc = body.model_dump()
    doc.update({
        "negotiationStatus": "Requested", "signatures": {"consumer": "", "provider": ""},
        "contract": None, "exchangeable": ok, "notExchangeableReason": reason or None,
        "ecosystem": ecosystem, "terms": None,
        "history": [_history_entry("Requested", "consumer", now)], "exchange": None,
    })
    if ok:
        # A szolgáltató elfogadása szimulált: célt nem értékel, a közvetítő Policy lépcsője
        # ezt már ellenőrizte.
        offering = store.get("serviceofferings", body.providerServiceOffering) or {}
        target = sd_url(BASE_URL, "serviceofferings", body.providerServiceOffering)
        doc["terms"] = build_terms(
            offering, target, now, CONTRACT_VALIDITY_DAYS, CONTRACT_MAX_ACCESS
        )
        doc["history"] += [
            _history_entry("Authorized", "provider", now, simulated=True),
            _history_entry("SignatureReady", "catalogue", now),
        ]
        doc["negotiationStatus"] = "SignatureReady"
    return store.insert("negotiations", doc)


@app.get("/v1/negotiation/{id}")
async def negotiation(id: str) -> Any:
    return _doc_or_404("negotiations", id, "negotiation")


@app.put("/v1/negotiation/{id}/sign")
def sign_negotiation(id: str, body: SignIn) -> Any:
    # Szinkron route: a szerződéskezelő hívása szálon fut, az eseményhurok közben szabad marad.
    with _contract_lock:
        neg = store.get("negotiations", id)
        if neg is None:
            return _not_found("negotiation", id)
        if neg.get("negotiationStatus") != "SignatureReady":
            return _conflict(f"negotiation is {neg.get('negotiationStatus')}, not SignatureReady")
        if contracts is None:
            return _unavailable(CONTRACTS_NOT_CONFIGURED)
        # Előbb az írás, utána az állapotváltás: hibánál a tárolt tárgyalás változatlan.
        try:
            contract_url = contracts.url_of(contracts.create(contract_body(neg, store, BASE_URL)))
        except ContractManagerError as e:
            return _unavailable(str(e))
        provider = store.get("participants", neg["provider"]) or {}
        return store.patch("negotiations", id, {
            "negotiationStatus": "Signed",
            "signatures": {"consumer": body.signer,
                           "provider": f"{provider.get('legalName', neg['provider'])} (simulated)"},
            "history": [*neg["history"], _history_entry("Signed", "consumer", _now())],
            "contract": contract_url,
            "exchange": {
                "contract": contract_url,
                "purposeId": sd_url(BASE_URL, "serviceofferings", neg["consumerServiceOffering"]),
                "resourceId": sd_url(BASE_URL, "serviceofferings", neg["providerServiceOffering"]),
            },
        })


@app.put("/v1/negotiation/{id}/decline")
def decline_negotiation(id: str, body: SignIn) -> Any:
    """Az ember megtagadja az aláírást: szerződés nem jön létre, a szerződéskezelőt nem hívja.

    A `Declined` tárgyalás nem nyitott (`is_open`), így ugyanaz az üzlet újra tárgyalható.
    Az elutasító neve a `declinedBy` mezőbe kerül; a `signatures` üres marad, hogy a rekord
    ne nézzen ki aláírtnak."""
    with _contract_lock:
        neg = store.get("negotiations", id)
        if neg is None:
            return _not_found("negotiation", id)
        if neg.get("negotiationStatus") != "SignatureReady":
            return _conflict(f"negotiation is {neg.get('negotiationStatus')}, not SignatureReady")
        return store.patch("negotiations", id, {
            "negotiationStatus": "Declined",
            "declinedBy": body.signer,
            "history": [*neg["history"], _history_entry("Declined", "consumer", _now())],
        })
