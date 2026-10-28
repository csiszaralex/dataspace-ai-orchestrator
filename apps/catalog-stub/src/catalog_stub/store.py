"""In-memory katalógus-tároló: seed.json → gyűjtemények; get/list/insert/patch/search/reset.

Minden olvasás másolatot ad vissza, így a hívó nem tudja a tárolót megkerülve módosítani.
Az élő VisionsTrust keresési válaszát (`offers|organizations|projects|infrastructureServices`)
és a `?populated=true` populálást itt építjük, hogy a route-réteg vékony maradjon.
"""

from __future__ import annotations

import json
import secrets
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

COLLECTIONS = (
    "participants", "serviceofferings", "dataresources", "softwareresources",
    "infrastructureservices", "ecosystems", "globaldatatypes", "globalpurposes", "usecases",
    "negotiations",
)
Doc = dict[str, Any]
Docs = list[Doc]


def new_id() -> str:
    return secrets.token_hex(12)


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _page(items: Docs, limit: int, page: int) -> Doc:
    start = page * limit if limit > 0 else 0
    data = items[start:start + limit] if limit > 0 else items
    return {"limit": limit, "total": len(items), "page": page, "data": data}


def _text_of(doc: Doc) -> str:
    fields = ("name", "legalName", "description", "detailedDescription")
    parts = [str(doc.get(k, "")) for k in fields]
    parts += [str(k) for k in doc.get("keywords", []) if isinstance(doc.get("keywords"), list)]
    parts += [str(k) for k in doc.get("category", []) if isinstance(doc.get("category"), list)]
    return " ".join(parts).lower()


class Store:
    def __init__(self, seed_path: Path) -> None:
        self._seed_path = seed_path
        self._data: dict[str, dict[str, Doc]] = {}
        self.default_participant = ""
        self.reset()

    # --- lifecycle ---------------------------------------------------------------------

    def reset(self) -> None:
        with open(self._seed_path, encoding="utf-8") as fh:
            raw = json.load(fh)
        self._data = {c: {} for c in COLLECTIONS}
        for collection in COLLECTIONS:
            for doc in raw.get(collection, []):
                if not isinstance(doc, dict) or not isinstance(doc.get("_id"), str):
                    raise ValueError(f"seed {collection}: document without string _id")
                self._data[collection][doc["_id"]] = deepcopy(doc)
        self.default_participant = str(raw.get("defaultParticipant", ""))

    def counts(self) -> dict[str, int]:
        return {c: len(self._data[c]) for c in COLLECTIONS}

    # --- CRUD --------------------------------------------------------------------------

    def get(self, collection: str, id: str) -> Doc | None:
        doc = self._data[collection].get(id)
        return deepcopy(doc) if doc is not None else None

    def list(self, collection: str) -> Docs:
        return [deepcopy(d) for d in self._data[collection].values()]

    def insert(self, collection: str, doc: Doc) -> Doc:
        stored = deepcopy(doc)
        stored.setdefault("_id", new_id())
        stamp = now_iso()
        stored.setdefault("createdAt", stamp)
        stored["updatedAt"] = stamp
        stored.setdefault("__v", 0)
        self._data[collection][stored["_id"]] = stored
        return deepcopy(stored)

    def patch(self, collection: str, id: str, fields: Doc) -> Doc | None:
        doc = self._data[collection].get(id)
        if doc is None:
            return None
        for key, value in fields.items():
            if key != "_id":
                doc[key] = deepcopy(value)
        doc["updatedAt"] = now_iso()
        return deepcopy(doc)

    def find(self, collection: str, **where: Any) -> Docs:
        return [deepcopy(d) for d in self._data[collection].values()
                if all(d.get(k) == v for k, v in where.items())]

    # --- live-shape helpers --------------------------------------------------------------

    def populate_offering(self, doc: Doc) -> Doc:
        """`?populated=true`: providedBy → participant, dataResources/softwareResources → docs."""
        out = deepcopy(doc)
        provider = self.get("participants", str(doc.get("providedBy", "")))
        if provider is not None:
            out["providedBy"] = provider
            out["provider"] = provider
        data = (self.get("dataresources", i) for i in doc.get("dataResources", []))
        software = (self.get("softwareresources", i) for i in doc.get("softwareResources", []))
        out["dataResources"] = [r for r in data if r is not None]
        out["softwareResources"] = [r for r in software if r is not None]
        return out

    def with_provider(self, doc: Doc) -> Doc:
        out = deepcopy(doc)
        provider = self.get("participants", str(doc.get("providedBy", "")))
        if provider is not None:
            # élő keresési/infra válasz: a provider.associatedOrganisation csak az azonosító
            org = provider.get("associatedOrganisation")
            if isinstance(org, dict):
                provider["associatedOrganisation"] = org.get("_id", "")
            out["provider"] = provider
        return out

    def _organization(self, participant: Doc) -> Doc:
        """Live `organizations[].data[]` shape: the organisation card + its participant + offers."""
        org = participant.get("associatedOrganisation") or {}
        pid = participant["_id"]
        offers = [o for o in self.list("serviceofferings") if o.get("providedBy") == pid]
        infra = [o for o in self.list("infrastructureservices") if o.get("providedBy") == pid]
        ecosystems = [e for e in self.list("ecosystems")
                      if any(m.get("participant") == pid for m in e.get("participants", []))]
        return {
            "_id": org.get("_id", participant["_id"]),
            "description": org.get("description", ""),
            "logo": org.get("logo", "default.jpg"),
            "name": org.get("name", participant.get("legalName")),
            "createdAt": participant.get("createdAt", now_iso()),
            "participant": {**participant, "associatedOrganisation": org.get("_id", "")},
            "participantId": participant["_id"],
            "ecosystems": ecosystems, "ecosystemsCount": len(ecosystems),
            "offers": offers, "offersCount": len(offers),
            "infrastructureOffers": infra, "infrastructureOffersCount": len(infra),
        }

    def _with_orchestrator(self, ecosystem: Doc) -> Doc:
        """Live `projects[].data[]` carries the orchestrator participant as `provider`."""
        out = deepcopy(ecosystem)
        provider = self.get("participants", str(ecosystem.get("orchestrator", "")))
        if provider is not None:
            org = provider.get("associatedOrganisation")
            if isinstance(org, dict):
                provider["associatedOrganisation"] = org.get("_id", "")
            out["provider"] = provider
        return out

    def search(self, text: str, rubric: str, *, limit: int, page: int) -> Doc:
        tokens = text.lower().split()

        def hit(doc: Doc) -> bool:
            hay = _text_of(doc)
            return all(t in hay for t in tokens)

        offers = [self.with_provider(o) for o in self.list("serviceofferings")
                  if hit(o) and o.get("status", "published") == "published"]
        if rubric == "data":
            offers = [o for o in offers if o.get("dataResources")]
        elif rubric == "service":
            offers = [o for o in offers
                      if o.get("softwareResources") and not o.get("dataResources")]
        infra = [self.with_provider(o) for o in self.list("infrastructureservices") if hit(o)]
        orgs = [self._organization(p) for p in self.list("participants") if hit(p)]
        projects = [self._with_orchestrator(e) for e in self.list("ecosystems") if hit(e)]

        empty: Docs = []
        return {
            "offers": _page(offers if rubric in ("all", "data", "service") else empty, limit, page),
            "organizations": _page(
                orgs if rubric in ("all", "organization") else empty, limit, page
            ),
            "projects": _page(projects if rubric in ("all", "project") else empty, limit, page),
            "infrastructureServices": _page(
                infra if rubric in ("all", "infrastructure") else empty, limit, page
            ),
        }
