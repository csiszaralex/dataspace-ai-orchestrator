"""A PDC-nek szóló önleírások tiszta függvényei (nincs tárolóelérés).

A PDC a katalógusból URL-eket követ (ajánlat → adat-/szoftverforrás, résztvevő), ezért az
URL-eket kizárólag az `sd_url` építi; a szerződés (contract) is ezt használja.
"""

from __future__ import annotations

from typing import Any, Literal

Doc = dict[str, Any]
Kind = Literal[
    "participants", "serviceofferings", "dataresources", "softwareresources", "ecosystems"
]


def sd_url(base_url: str, kind: Kind, id: str) -> str:
    return f"{base_url}/catalog/{kind}/{id}"


def offering_sd(doc: Doc, base_url: str) -> Doc:
    """Az ajánlat önleírása: az erőforrások és a szolgáltató id helyett `sd_url`."""
    data = [sd_url(base_url, "dataresources", i) for i in doc.get("dataResources", [])]
    software = [sd_url(base_url, "softwareresources", i) for i in doc.get("softwareResources", [])]
    return {
        **doc,
        "@context": f"{base_url}/serviceoffering",
        "@type": "ServiceOffering",
        "dataResources": data,
        "softwareResources": software,
        "providedBy": sd_url(base_url, "participants", str(doc.get("providedBy", ""))),
    }
