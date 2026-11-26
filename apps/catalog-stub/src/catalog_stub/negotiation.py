"""A tárgyalás életciklusának tiszta függvényei: cserélhetőség, feltételek, szerződéstörzs.

Az órát és a környezetet nem olvassák: a "most" időpontot és az érvényességi napokat a
route-réteg (`main.py`) adja át, így a tesztek alvás nélkül ellenőrizhetik az időablakot.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any

from .self_description import sd_url
from .store import Doc, Store

OPEN_STATUSES = ("Requested", "Authorized", "SignatureReady")
# A PDC ebben az alakban értékeli a `dateTime` megkötést (mérve: `docs/pdc-adatcsere.md`, M5).
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
TARGET_PLACEHOLDER = "@{target}"
CONSUMER_POLICY_DESCRIPTION = "CAN use data without any restrictions"


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(TIME_FORMAT)


def parse_stamp(value: str) -> datetime:
    return datetime.strptime(value, TIME_FORMAT).replace(tzinfo=UTC)


def is_open(neg: Doc, now: datetime) -> bool:
    """Nyitott: a három előzetes állapot egyike, vagy `Signed` még érvényes szerződéssel."""
    status = neg.get("negotiationStatus")
    if status in OPEN_STATUSES:
        return True
    terms = neg.get("terms")
    if status != "Signed" or not isinstance(terms, dict):
        return False
    try:
        valid_until = parse_stamp(str(terms.get("validUntil")))
    except ValueError:
        return False  # olvashatatlan lejárat: nem blokkolja az új tárgyalást
    return valid_until > now


# --- cserélhetőség ------------------------------------------------------------------------------


def _is_rest(resource: Doc | None) -> bool:
    representation = resource.get("representation") if resource else None
    return isinstance(representation, dict) and representation.get("type") == "REST"


def _use_permissions(policy_block: Doc) -> list[Doc]:
    return [p for p in policy_block.get("permission", []) if p.get("action") == "use"]


def _has_use_permission(offering: Doc) -> bool:
    return any(_use_permissions(el.get("policy") or {}) for el in offering.get("policy", []))


def _ecosystem_of(store: Store, provider: str, consumer: str) -> str | None:
    for ecosystem in store.list("ecosystems"):
        members = {m.get("participant") for m in ecosystem.get("participants", [])}
        if provider in members and consumer in members:
            return str(ecosystem["_id"])
    return None


def exchangeability(
    store: Store, provider: str, consumer: str, provider_offering: str, consumer_offering: str
) -> tuple[bool, str, str | None]:
    """Az öt feltétel sorrendben (`apps/catalog-stub/README.md`, „A tárgyalás életciklusa”); az
    első hiányzó feltétel indokát adja vissza.

    Ismeretlen résztvevő vagy ajánlat a megfelelő feltétel hiányának számít.
    """
    for role, participant_id in (("provider", provider), ("consumer", consumer)):
        participant = store.get("participants", participant_id)
        if not participant or not participant.get("dataspaceEndpoint"):
            return False, f"{role} has no dataspaceEndpoint", None

    offering = store.get("serviceofferings", provider_offering)
    data = [store.get("dataresources", i) for i in (offering or {}).get("dataResources", [])]
    if offering is None or not data or not all(_is_rest(r) for r in data):
        return False, "provider offering missing or without REST data resources", None

    wanted = store.get("serviceofferings", consumer_offering) if consumer_offering else None
    software_ids = (wanted or {}).get("softwareResources", [])
    software = [store.get("softwareresources", i) for i in software_ids]
    if wanted is None or not any(_is_rest(r) for r in software):
        return False, "consumer offering missing or without a REST software resource", None

    if not _has_use_permission(offering):
        return False, "provider offering policy has no use permission", None

    ecosystem = _ecosystem_of(store, provider, consumer)
    if ecosystem is None:
        return False, "no ecosystem has both provider and consumer as participants", None
    return True, "", ecosystem


# --- feltételek és szerződés --------------------------------------------------------------------


def _with_target(value: Any, target_url: str) -> Any:
    if isinstance(value, dict):
        return {k: _with_target(v, target_url) for k, v in value.items()}
    if isinstance(value, list):
        return [_with_target(v, target_url) for v in value]
    return target_url if value == TARGET_PLACEHOLDER else value


def _first_description(element: Doc) -> str:
    description = element.get("description")
    if isinstance(description, list) and description:
        first = description[0]
        return str(first.get("@value", "")) if isinstance(first, dict) else str(first)
    return str(description or "")


def count_constraint(max_access: int) -> Doc:
    """A lekérésszám-korlát a Prometheus-X `rule-access-4` („Count”, „MUST not use data for more
    than n times”) szabály alakjában, `@{value}` helyén a korláttal. Forrás: a
    Prometheus-X-association/reference-models repó `src/references/rules/rule-access-4.json`
    fájlja (a `main` ágon, a weben olvasva):
    `{"leftOperand": "count", "operator": "lt", "rightOperand": "@{value}"}`.

    A szolgáltató PDC a `count` értékét a saját belső végpontjáról kéri, szerződésenként és
    ajánlatonként: a kulcs a szerződés URL-je és a PEP célerőforrásának utolsó útvonal-eleme, nálunk
    az ajánlat URL-jéé (dataspace-connector, `pepVerification`), és a fogyasztói import sikeres
    hívása után eggyel növeli (`triggerGenericFlow`, `processLeftOperands`). A kódból levezetve:
    `count < max_access` mellett pontosan `max_access` csere megy át, a következőt elutasítja.
    """
    return {"leftOperand": "count", "operator": "lt", "rightOperand": max_access}


def build_terms(
    offering: Doc, target_url: str, valid_from: datetime, days: int, max_access: int | None
) -> Doc:
    """A szerződésbe kerülő ODRL: minden `use` engedély a két `dateTime` megkötéssel
    (mérve: `docs/pdc-adatcsere.md`, M5 és M7), és ha `max_access` szám, a lekérésszám-korláttal
    (`count_constraint`). A korlát a szimulált szolgáltató feltétele."""
    start = stamp(valid_from)
    end = stamp(valid_from + timedelta(days=days))
    policies: list[Doc] = []
    for element in offering.get("policy", []):
        block = _with_target(deepcopy(element.get("policy") or {}), target_url)
        for permission in _use_permissions(block):
            permission["constraint"] = [
                *permission.get("constraint", []),
                {"leftOperand": "dateTime", "operator": "gt", "rightOperand": start},
                {"leftOperand": "dateTime", "operator": "lt", "rightOperand": end},
                *([count_constraint(max_access)] if max_access is not None else []),
            ]
        # A blokk saját `description` kulcsa nem írhatja felül az elem első leírását.
        policies.append({**block, "description": _first_description(element)})
    return {"validFrom": start, "validUntil": end, "maxAccess": max_access, "policies": policies}


def with_window_end(policies: list[Doc], valid_until: str) -> list[Doc]:
    """Másolat, amelyben minden `use` engedély `lt` `dateTime` megkötése `valid_until`; a többi
    megkötés (a lekérésszám-korlát is) változatlan."""
    out = deepcopy(policies)
    for policy in out:
        for permission in _use_permissions(policy):
            for c in permission.get("constraint", []):
                if c.get("leftOperand") == "dateTime" and c.get("operator") == "lt":
                    c["rightOperand"] = valid_until
    return out


def contract_body(neg: Doc, store: Store, base_url: str) -> Doc:
    """A szerződéskezelőnek küldött `contract` objektum (mért alak: `docs/pdc-adatcsere.md`, M3)."""
    ecosystem = store.get("ecosystems", str(neg["ecosystem"])) or {}
    consumer_offering = sd_url(base_url, "serviceofferings", neg["consumerServiceOffering"])
    return {
        "ecosystem": sd_url(base_url, "ecosystems", str(neg["ecosystem"])),
        "orchestrator": sd_url(base_url, "participants", str(ecosystem.get("orchestrator", ""))),
        "serviceOfferings": [
            {
                "participant": sd_url(base_url, "participants", neg["provider"]),
                "serviceOffering": sd_url(
                    base_url, "serviceofferings", neg["providerServiceOffering"]
                ),
                "policies": deepcopy(neg["terms"]["policies"]),
            },
            {
                "participant": sd_url(base_url, "participants", neg["consumer"]),
                "serviceOffering": consumer_offering,
                "policies": [
                    {
                        "description": CONSUMER_POLICY_DESCRIPTION,
                        "permission": [
                            {"action": "use", "target": consumer_offering, "constraint": []}
                        ],
                    }
                ],
            },
        ],
    }
