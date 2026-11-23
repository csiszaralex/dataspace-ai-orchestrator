"""Determinisztikus seed-generátor. Futtatás: `uv run python seed/build_seed.py` (felülírja a
seed.json-t); a tests/test_seed.py ellenőrzi, hogy a commitolt seed.json a generátor kimenete.

Tartalom (DS4Skills-rulebook szerint): 13 résztvevő, 11 oktatási/egyéb adatforrás
anonimizált mintával (3 helyes edu, 1 helyes enrollment, 1 helyes PII, 3 hiányos/hibás, 1 idegen
domain, 1 minta nélkül, 1 helyes tárgyleírás a BME VIK tárgykatalógusból), 11 data-offering, 4 infra (2 EU, 2 nem EU), 4 consumer-offering,
3 ökoszisztéma, szótárak. A policy-k DS4Skills-alakúak: PTX-boríték + ODRL-szabályok +
`usageTerms` (CAT-03 minimum) + `ruleRefs` (w3id rule-IRI-k).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

TS = "2026-10-01T10:00:00.000Z"
RULE = "https://w3id.org/ds4skills/rule/"
ACTION = "https://w3id.org/ds4skills/action/"
LEFT = "https://w3id.org/ds4skills/leftOperand/"


# A két PDC (Prometheus-X Dataspace Connector) címe, résztvevő-sorszám szerint. A PDC a saját beállított
# `endpoint`-ját sztring-egyenlőséggel (záró perjellel együtt) veti össze a résztvevő
# `dataspaceEndpoint`-jával, ezért ezeknek karakterre egyezniük kell az `infra/pdc` PDC-konfigurációjával.
PDC_ENDPOINTS = {13: "http://provider-pdc:3333/", 10: "http://consumer-pdc:3335/"}
# A provider PDC a TAD-címről GET-tel olvas (`type: "REST"`), a consumer PDC az inbox-címre POST-ol.
# Mindkét szolgáltatás a compose-hálón belül érhető el ezen a néven.
TAD_REPRESENTATION_URL = "http://tad-api:8400/v1/courses?lang=hu"
INBOX_REPRESENTATION_URL = "http://consumer-inbox:8500/inbox"


def _representation(resource_id: str, url: str) -> dict[str, str]:
    return {"resourceID": resource_id, "url": url, "type": "REST", "method": "none", "credential": ""}


def pid(n: int) -> str:
    return f"aaaaaaaaaaaaaaaaaaaa{n:04d}"


def drid(n: int) -> str:
    return f"bbbbbbbbbbbbbbbbbbbb{n:04d}"


def oid(n: int) -> str:
    return f"dddddddddddddddddddd{n:04d}"


def iid(n: int) -> str:
    return f"eeeeeeeeeeeeeeeeeeee{n:04d}"


def eid(n: int) -> str:
    return f"ffffffffffffffffffff{n:04d}"


def sid(n: int) -> str:
    return f"99999999999999999999{n:04d}"


def vid(group: int, n: int) -> str:
    return f"cccccccccccccccccccc{group:02d}{n:02d}"


# --- participants ----------------------------------------------------------------------------

PARTICIPANTS = [
    # n, legalName, country, description, role flags (provider, user, interop)
    (1, "BME Oktatási Igazgatóság", "HU", "Egyetemi tanulmányi adatszolgáltató (kurzusjegyek, beiratkozás)", (True, False, False)),
    (2, "Université de Lorraine", "FR", "Francia egyetem, tanulási és készségadatok szolgáltatója", (True, False, False)),
    (3, "Skillsoft Analytics GmbH", "DE", "Tanulói profilok és készség-analitika szolgáltató", (True, False, False)),
    (4, "Anonymizer EU B.V.", "NL", "k-anonimizálás és pszeudonimizálás oktatási rekordokra", (False, False, True)),
    (5, "EduCloud Processing Ltd", "IE", "Pszeudonimizálás és formátum-konverzió EU-s felhőben", (False, False, True)),
    (6, "AggregateIQ Inc", "US", "Aggregációs és statisztikai szolgáltatás (USA)", (False, False, True)),
    (7, "DataLake Mumbai Pvt", "IN", "Adattó és aggregáló infrastruktúra (India)", (False, False, True)),
    (8, "TalentModel AI GmbH", "DE", "Készségmodell-tanító kereskedelmi szolgáltató", (False, True, False)),
    (9, "OpenSkills Research Lab", "FR", "Nonprofit kutatólabor tanulási analitikához", (False, True, False)),
    (10, "UpskillCorp L&D Kft", "HU", "Vállalati képzési (L&D) csapat, belső upskilling irányítópult", (False, True, False)),
    (11, "US Recruiter Inc", "US", "Toborzó és jelölt-illesztő szolgáltatás (USA, kereskedelmi)", (False, True, False)),
    (12, "Weather Analytics Zrt", "HU", "Meteorológiai szenzoradatok szolgáltatója (nem oktatási)", (True, False, False)),
    (13, "BME VIK", "HU", "A BME Villamosmérnöki és Informatikai Kar tantárgyi adatlapjai (tárgykatalógus)", (True, False, False)),
]


# Az ökoszisztéma-tag szerepe a résztvevő provider jelzőjéből adódik.
DATA_PROVIDERS = {n for n, *_, (provider, _user, _interop) in PARTICIPANTS if provider}


def participant(n: int, name: str, cc: str, desc: str, flags: tuple[bool, bool, bool]) -> dict[str, Any]:
    provider, user, interop = flags
    org = PARTICIPANT_DEFAULTS["associatedOrganisation"]
    return {
        **PARTICIPANT_DEFAULTS,
        "_id": pid(n), "legalName": name, "createdAt": TS, "updatedAt": TS, "__v": 0,
        "dataspaceEndpoint": PDC_ENDPOINTS.get(n, ""),
        "legalPerson": {**PARTICIPANT_DEFAULTS["legalPerson"], "registrationNumber": f"{cc}-{n:03d}",
                        "headquartersAddress": {"countryCode": cc}, "legalAddress": {"countryCode": cc}},
        "associatedOrganisation": {
            **org, "_id": f"aaaaaaaaaaaaaaaaaaaa1{n:03d}", "name": name, "description": desc,
            "logo": "default.jpg", "schema_version": "3.1.0",
            "selfDescription": {**org["selfDescription"], "hasLegallyBindingName": name, "hasJurisdiction": cc},
            "checks": {**org["checks"], "isDataProvider": provider, "isDataUser": user,
                       "isInteropService": interop, "isBrowsable": True},
            "createdAt": TS, "updatedAt": TS, "__v": 0,
        },
    }


# --- policies (DS4Skills-shaped, PTX envelope) -------------------------------------------------

def _odrl_context() -> dict[str, Any]:
    return {"xsd": "http://www.w3.org/2001/XMLSchema#",
            "description": {"@id": "https://schema.org/description", "@container": "@language"}}


def _terms(*, purpose: list[str], roles: list[str], retention: int, onward: str, training: str,
           commercial: bool, geography: str) -> dict[str, Any]:
    return {"purpose": purpose, "permittedRoles": roles, "retentionDays": retention,
            "onwardSharing": onward, "aiTraining": training, "commercialUse": commercial,
            "attribution": True, "geography": geography, "revocation": "on-request",
            "deletionOnExit": True, "auditability": True}


NO_TRAINING = {"action": ACTION + "trainAIModel", "target": "@{target}",
               "constraint": [{"leftOperand": LEFT + "trainingPermissionStatus",
                               "operator": "isNoneOf", "rightOperand": ["explicitly-allowed"]}]}


def policy(uid: str, name: str, text: str, *, permission: list[dict[str, Any]],
           prohibition: list[dict[str, Any]], terms: dict[str, Any] | None,
           rules: list[str]) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "@context": _odrl_context(), "@id": f"http://catalog-stub:8200/v1/policies/{uid}",
        "title": {"@type": "xsd/string", "@value": name},      # live envelope key
        "uid": uid, "name": name, "version": "1.0",
        "description": [{"@value": text, "@language": "en"}],
        "policy": {"permission": permission, "prohibition": prohibition, "obligation": []},
        "requestedFields": ["target"],
        "ruleRefs": [RULE + r for r in rules],
    }
    if terms is not None:
        entry["usageTerms"] = terms
    return entry


USE = {"action": "use", "target": "@{target}", "constraint": []}
NO_COMMERCIAL = {"action": "commercialize", "target": "@{target}", "constraint": []}

POL_OPEN = policy("open-use", "Open use incl. commercial and AI training",
                  "CAN use, commercialise and train AI models; attribution required",
                  permission=[USE, {"action": ACTION + "trainAIModel", "target": "@{target}",
                                    "constraint": [{"leftOperand": LEFT + "trainingPermissionStatus",
                                                    "operator": "eq", "rightOperand": "explicitly-allowed"}]}],
                  prohibition=[],
                  terms=_terms(purpose=["research", "learning-analytics", "model-training"],
                               roles=["data-consumer-data-user", "ai-provider"], retention=730,
                               onward="allowed", training="explicitly-allowed", commercial=True,
                               geography="EU"),
                  rules=["DS4S-CAT-03/obligation-1", "DS4S-POL-02/obligation-1", "DS4S-PD-11/permission-1"])

POL_NONCOMMERCIAL = policy("non-commercial", "Non-commercial use, no AI training",
                           "CAN use for research and L&D; CANNOT commercialise; no AI training by default",
                           permission=[USE], prohibition=[NO_COMMERCIAL, NO_TRAINING],
                           terms=_terms(purpose=["research", "learning-analytics"],
                                        roles=["data-consumer-data-user"], retention=365,
                                        onward="prohibited", training="prohibited", commercial=False,
                                        geography="EU"),
                           rules=["DS4S-CAT-03/obligation-1", "DS4S-POL-02/obligation-1",
                                  "DS4S-PD-11/prohibition-1"])

POL_RESEARCH = policy("research-only", "Research only, EU, pseudonymised",
                      "CAN use for research only; CANNOT commercialise or train models; EU only",
                      permission=[{"action": "use", "target": "@{target}",
                                   "constraint": [{"leftOperand": "purpose", "operator": "isAnyOf",
                                                   "rightOperand": ["research"]}]}],
                      prohibition=[NO_COMMERCIAL, NO_TRAINING],
                      terms=_terms(purpose=["research"], roles=["data-consumer-data-user"],
                                   retention=180, onward="prohibited", training="prohibited",
                                   commercial=False, geography="EU"),
                      rules=["DS4S-CAT-03/obligation-1", "DS4S-PD-04/obligation-1",
                             "DS4S-PD-11/prohibition-1"])

# live-like: PTX envelope without usageTerms (CAT-03 non-compliant -> ds4s:UsageConditions INVALID)
POL_LEGACY = policy("legacy-no-restriction", "No Restriction", "CAN use data without any restrictions",
                    permission=[USE], prohibition=[], terms=None, rules=[])


# --- data resources + offerings -----------------------------------------------------------------

EXTRACT_GRADE_OK = {"courseCode": "VIMIAC20", "courseName": "Automated Software Engineering",
                    "credits": 5, "term": "2026/27/1", "finalGrade": 5}
EXTRACT_GRADE_FR = [{"courseCode": "INFO-L3-04", "courseName": "Bases de données", "credits": 6,
                     "term": "2025/26/2", "finalGrade": 4},
                    {"courseCode": "INFO-L3-05", "courseName": "Réseaux", "credits": 6,
                     "term": "2025/26/2", "finalGrade": 3}]
EXTRACT_ENROLL_OK = {"studentPseudonym": "stu_7f3a9c21", "courseCode": "VIMIAC20",
                     "term": "2026/27/1", "status": "enrolled"}
EXTRACT_GRADE_NO_CODE = {"courseName": "Adatbázisok", "credits": 5, "term": "2025/26/1", "finalGrade": 4}
EXTRACT_ENROLL_BAD = {"studentPseudonym": "stu_11aa22bb", "courseCode": "DE-ML-101", "status": "Enrolled"}
EXTRACT_PII_RAW = {"subjectId": "anna.kovacs@example.org", "name": "Kovács Anna",
                   "containsDirectIdentifiers": True, "legalBasis": "marketing",
                   "dataCategories": "learning-history", "retentionDays": 365}
EXTRACT_WEATHER = {"stationId": "BP-01", "temperatureC": 21.5, "humidity": 48, "observedAt": "2026-09-30T12:00:00Z"}
EXTRACT_PII_OK = {"subjectId": "3f9a0c1e7b2d4a6f9c8e1b2d3f4a5c6e", "containsDirectIdentifiers": False,
                  "legalBasis": "consent", "dataCategories": "learning-history", "retentionDays": 365}
EXTRACT_GRADE_BAD_CREDITS = {"courseCode": "VIMIAB00", "courseName": "Hálózatok", "credits": 45,
                             "term": "2026/27/1", "finalGrade": 2}

# A BME VIK tárgykatalógus (portal.vik.bme.hu) egy rekordja: a `tad_scraper.record.to_course_record` +
# `course_record_json` állította elő az `apps/tad-scraper/data/subjects.json`-ból (VIMIAC04 tárgy,
# hu nyelv, 2026-11-10-i adat). A két app nem függ egymástól, ezért ez másolt konstans; a
# tests/test_seed.py egyezteti az `apps/validator/tests/fixtures/course_description_valid.json`-nal.
EXTRACT_COURSE_OK = {
    "courseCode": "VIMIAC04",
    "courseName": "Integrációs és ellenőrzési technikák",
    "language": "hu",
    "credits": 4,
    "department": "MIT",
    "programmes": [
        "bsc"
    ],
    "requirementCode": "2/1/0/v",
    "objectives": "A tárgy célja, hogy áttekintést adjon a különböző információ integrációs rendszerekről, bemutassa az ilyen rendszerek fejlesztésének és ellenőrzésének technológiáit. Áttekintjük az adatok, dokumentumok, weben elérhető források integrációjának lehetséges megközelítéseit, virtuális és materializált integráció módszereit, alkalmazási területeit. A tárgy foglalkozik a szemantikai és strukturális heterogenitás problémáival, a feloldáshoz szükséges technológiákkal. Részletesen vizsgáljuk a szemantikus web koncepcióban javasolt megközelítési módokat és technológiákat.\nA tárgy az ellenőrzési folyamat áttekintésével és a tipikus fejlesztési fázisokhoz kapcsolódó ellenőrzési szempontok és technológiák bemutatásával folytatódik. Az ellenőrzési feladatok elemzése során foglalkozunk a specifikáció és tervek statikus ellenőrzésével, a komponensek dinamikus ellenőrzésével, valamint integrációjuk tesztelésével. A tárgy a rendszertesztelés módszereinek áttekintésével zárul.\nA tantárgyat sikeresen teljesítő hallgató képes lesz:",
    "syllabus": "Előadások:\n1. Információ integrációs megközelítések. Az információ integrálás módszerei: mediátor/integrátor megközelítés bemutatása. Virtuális és materializált információ integrációs megközelítések előnyei, hátrányai.\n2. Jelenleg elérhető internetes kereső rendszerek technológiái, képességei, hiányosságai. Interneten elérhető információk integrálása. Szemantikus web koncepció lényege, technológiái.\n3. Szemantikus web technológiák és alkalmazásaik (RDF, RDFS, SKOS). A LinkedData megközelítés.\n4. Modell alapú integráció szemantikus web technológiákkal (OWL, ontológiák alkalmazása).\n5. Virtuális adatintegráció technikái, logika alapú információ integráció (következtetések szerepe, datalog).\n6. Virtuális integrációt támogató mediátorok felépítése, lekérdezések megfogalmazása, lefordítása, optimalizálása, futtatása\n7. A materializált integráció előnyei és problémái (adattárház rendszerek /kitekintés/), adatok tárolása és lekérdezése adattárház rendszerekben.\n8. Ellenőrzési technológiák szerepe, az ellenőrzési folyamat áttekintése: Tipikus fejlesztési fázisok, kapcsolódó ellenőrzési szempontok és technológiák. Folytonos integráció.\n9. Követelmények és specifikáció ellenőrzése: Adat-, interfész- és viselkedés specifikáció tesztelhetőségének ellenőrzése. Specifikáció példák alapján.\n10. Forráskód statikus ellenőrzés: kódolási irányelvek (szakterületi és nyelvi ajánlások), kód felülvizsgálat (informális és formális), statikus analízis technikák és eszközök.\n11. Komponensek dinamikus ellenőrzése: komponenstesztek jellegzetességei és ajánlásai, tesztelési minták, komponensek izolált tesztelése.\n12. A specifikáció és struktúra alapú teszt tervezés módszerei: teszt adatok kiválasztása ekvivalencia partíciók és határértékek analízisével. Teszt minőségi mértékszámok használata.\n13. Komponens- és adatintegráció ellenőrzése: Inkrementális tesztelési módszerek. Tesztelési szintek. Tesztautomatizálási módszerek. Rendszertesztelés jellegzetességei.\n14. Teszt adatok származtatása: szakterületi ontológia és metamodell felhasználása, alkalmazás web 2.0 szolgáltatásokra. Teszt adatok és konfigurációk generálása.\nGyakorlatok (6db 2 órás alkalom):\n1. RDF adatbázisok építése, modellek lekérdezése (SPARQL )\n2. Információ integráció (RDF adatbázisok felhasználásával)\n3. Információ integráció ontológiai modelljének létrehozása (Protege, OWL))\n4. Folytonos integrációs keretrendszerek (GitHub, Travis)\n5. Kód statikus ellenőrzése (SonarQube)\n6. Komponens szintű tesztek készítése és izolált futtatása (JUnit, Mockito)",
    "learningOutcomes": [
        "magas szintű, koncepcionális információ integrációs modellek megalkotására",
        "elosztott, heterogén információforrások feltárására és az elérhető információ kinyerésére",
        "alkalmazni alapvető szemantikus web technológiákat",
        "bemutatni, hogy a fejlesztés folyamán mely ellenőrzési technikák alkalmazása javasolt,",
        "alkalmazni statikus ellenőrző eszközöket forráskód átvizsgálására,",
        "komponensteszteket készíteni egyszerűbb teszttervezési technikák alkalmazásával."
    ],
    "prerequisiteCodes": [
        "VIMIA370"
    ],
    "totalHours": 120,
    "lastModified": "2026-09-24",
    "sourceUrl": "https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/hu/"
}

# n, name, description, producedBy, country, containsPII, category, extract, keywords, policy, expected
DATA: list[tuple[Any, ...]] = [
    (1, "BME kurzusjegyek (anonimizált)", "Anonimizált kurzusjegy-rekordok félévenként; grades, learning records", 1, "HU", False, 1, EXTRACT_GRADE_OK, ["grades", "learning records", "kurzusjegy", "education"], POL_NONCOMMERCIAL, ("edu:CourseGradeRecord", "VALID")),
    (2, "UL course grades 2025/26", "Course grade records (anonymised) from Université de Lorraine; grades, skills", 2, "FR", False, 1, EXTRACT_GRADE_FR, ["grades", "course", "skills", "learning records"], POL_OPEN, ("edu:CourseGradeRecord", "VALID")),
    (3, "BME beiratkozási rekordok", "Pszeudonim beiratkozási (enrollment) rekordok tárgykóddal és státusszal", 1, "HU", False, 2, EXTRACT_ENROLL_OK, ["enrollment", "beiratkozás", "learning records"], POL_NONCOMMERCIAL, ("edu:EnrollmentRecord", "VALID")),
    (4, "Legacy grades export", "Régi jegy-export tárgykód nélkül; grades (legacy format)", 2, "FR", False, 1, EXTRACT_GRADE_NO_CODE, ["grades", "legacy", "learning records"], POL_NONCOMMERCIAL, ("edu:CourseGradeRecord", "INVALID_MISSING_REQUIRED")),
    (5, "Enrollment feed (draft)", "Beiratkozási feed félév nélkül, hibás státusz-értékkel; enrollment", 3, "DE", False, 2, EXTRACT_ENROLL_BAD, ["enrollment", "draft", "learning records"], POL_LEGACY, ("edu:EnrollmentRecord", "INVALID_MISSING_REQUIRED")),
    (6, "Learner profiles (raw)", "Nyers tanulói profilok közvetlen azonosítókkal; learner profiles, personal data", 3, "DE", True, 4, EXTRACT_PII_RAW, ["learner profiles", "personal data", "skills"], POL_RESEARCH, ("pii:PersonalDataRecord", "INVALID_MISSING_REQUIRED")),
    (7, "Weather sensors Budapest", "Meteorológiai szenzoradatok (nem oktatási); weather, sensors", 12, "HU", False, 3, EXTRACT_WEATHER, ["weather", "sensors", "meteorology"], POL_RESEARCH, ("auto", "INVALID_SEMANTIC_MISMATCH")),
    (8, "Skills taxonomy (no sample)", "Készség-taxonómia minta nélkül; skills taxonomy", 1, "HU", False, 3, "", ["skills", "taxonomy", "esco"], POL_NONCOMMERCIAL, ("auto", "NO_SAMPLE")),
    (9, "Pseudonymised learner histories", "Pszeudonim tanulási előzmények GDPR-jogalappal; learning history, skills, personal data", 2, "FR", False, 4, EXTRACT_PII_OK, ["learning history", "skills", "pseudonymised", "personal data"], POL_OPEN, ("pii:PersonalDataRecord", "VALID")),
    (10, "Grades with out-of-range credits", "Kurzusjegyek hibás kreditértékkel; grades", 1, "HU", False, 1, EXTRACT_GRADE_BAD_CREDITS, ["grades", "credits", "learning records"], POL_NONCOMMERCIAL, ("edu:CourseGradeRecord", "INVALID_MISSING_REQUIRED")),
    (11, "BME VIK tárgykatalógus", "A BME VIK tantárgyi adatlapjai: tárgyleírás, tematika, előtanulmány; course catalogue with course description, syllabus, prerequisites", 13, "HU", False, 5, EXTRACT_COURSE_OK, ["tantárgy", "tárgyleírás", "tematika", "előtanulmány", "course catalogue", "course description", "syllabus", "prerequisites", "curriculum", "education"], POL_NONCOMMERCIAL, ("edu:CourseDescription", "VALID")),
]

# Soronkénti felülírások a `dataresource()` alapértékeihez (license CC-BY-NC-4.0, entries 0/1200).
# A 11. sor `entries` értéke a magyar tárgyleírás-rekordok száma, azaz az
# `apps/tad-scraper/data/meta.json` `counts.with_datasheet` értéke; a tests/test_seed.py egyezteti.
DATA_OVERRIDES: dict[int, dict[str, Any]] = {
    11: {"license": ["unspecified (public university portal)"], "entries": 1492},
}


# --- defaults DERIVED from the live samples (catalog_stub.live_defaults) --------------------------
# Every key the live catalogue returned on 2026-10-21 (seed/live/*.json) is present with the live
# "empty" value of its type; the rows below only override what differs. This is what keeps the
# stub's documents shaped like the real catalogue (test_live_parity.py enforces it).

from catalog_stub.live_defaults import OFFERING_DEFAULTS, defaults_from, load_sample  # noqa: E402

_LIVE_OFFERING = load_sample("serviceoffering_populated.json")
_LIVE_SEARCH = load_sample("search.json")


def _merge_missing(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """`extra` kulcsait pótolja a `base`-ben (rekurzívan); ütköző típusnál a `base` marad."""
    out = dict(base)
    for key, value in extra.items():
        if key not in out:
            out[key] = value
        elif isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _merge_missing(out[key], value)
    return out


# A résztvevő az élő minták három helyén eltérő kulcskészletű (ajánlat-részlet, infra-részlet,
# keresés/organizations): az üres alap ezek uniója.
PARTICIPANT_DEFAULTS = defaults_from(_LIVE_OFFERING["providedBy"], schema_version="1")
for _sample in (load_sample("infrastructureservice.json")["providedBy"],
                _LIVE_SEARCH["organizations"]["data"][0]["participant"]):
    PARTICIPANT_DEFAULTS = _merge_missing(PARTICIPANT_DEFAULTS, defaults_from(_sample))
PARTICIPANT_DEFAULTS["did"] = None
DATARESOURCE_DEFAULTS = {**defaults_from(load_sample("catalog_dataresource.json")),
                         **defaults_from(_LIVE_OFFERING["dataResources"][0]), "schema_version": "1"}
INFRA_DEFAULTS = defaults_from(load_sample("infrastructureservice.json"), status="published",
                               visible=True, currency="EUR", billingPeriod="One shot",
                               schema_version="1.2.0")
ECOSYSTEM_DEFAULTS = defaults_from(_LIVE_SEARCH["projects"]["data"][0], status="published",
                                   schema_version="1.1.0")


def dataresource(row: tuple[Any, ...]) -> dict[str, Any]:
    n, name, desc, prod, cc, pii, cat, extract, _kw, _pol, _exp = row
    return {
        **DATARESOURCE_DEFAULTS,
        "_id": drid(n), "name": name, "description": desc, "producedBy": pid(prod), "createdAt": TS, "updatedAt": TS, "__v": 0,
        "copyrightOwnedBy": [pid(prod)], "license": ["CC-BY-NC-4.0"], "policy": [],
        "containsPII": pii, "anonymized_extract": extract,
        "category": vid(1, cat), "country_or_region": cc, "entries": 0 if extract == "" else 1200,
        **DATA_OVERRIDES.get(n, {}),
        **({"representation": _representation(drid(n), TAD_REPRESENTATION_URL)} if n == 11 else {}),
    }


def data_offering(row: tuple[Any, ...]) -> dict[str, Any]:
    n, name, desc, prod, cc, pii, cat, _extract, kw, pol, _exp = row
    return {
        **OFFERING_DEFAULTS,
        "_id": oid(n), "name": name, "description": desc, "createdAt": TS, "updatedAt": TS, "__v": 0,
        "detailedDescription": f"<p>{desc}</p>", "providedBy": pid(prod),
        "policy": [] if n == 4 else [pol],            # O04: no policy attached (CAT-11 violation)
        "termsAndConditions": "https://catalog-stub/terms/v1", "dataProtectionRegime": ["GDPR"],
        "location": cc, "keywords": kw, "dataResources": [drid(n)], "softwareResources": [],
        "containsPII": pii,
        "category": [["learning experience", "enrollment", "skills", "personal data", "course catalogue"][cat - 1]],
    }


# --- infrastructure, consumers, ecosystems, vocabularies ----------------------------------------

INFRA_OPEN_IDS = (1, 2)  # EU processors with open use; the US/IN ones stay non-commercial

INFRA = [
    (1, "Anonymizer EU", "k-anonimizálás és pszeudonimizálás oktatási rekordokra; anonymization, pseudonymization", 4, "NL", ["anonymization", "pseudonymization", "k-anonymity"], "Data Transformation"),
    (2, "EduCloud pseudonymisation", "Pszeudonimizálás és xAPI/Caliper formátum-konverzió EU-s felhőben; pseudonymization, format conversion", 5, "IE", ["pseudonymization", "format conversion", "xapi"], "Data Transformation"),
    (3, "AggregateIQ aggregation", "Statisztikai aggregálás és kohorsz-elemzés (USA-ban futó szolgáltatás); aggregation", 6, "US", ["aggregation", "statistics", "cohort"], "Data Aggregation"),
    (4, "DataLake Mumbai", "Adattó és aggregáló infrastruktúra Indiában; data lake, aggregation", 7, "IN", ["data lake", "aggregation", "storage"], "Data Aggregation"),
]


def infra(row: tuple[Any, ...]) -> dict[str, Any]:
    n, name, desc, prov, cc, kw, cat = row
    return {
        **INFRA_DEFAULTS,
        "_id": iid(n), "name": name, "description": desc, "detailedDescription": f"<p>{desc}</p>",
        "createdAt": TS, "updatedAt": TS, "__v": 0,
        "providedBy": pid(prov), "policy": [POL_OPEN if n in INFRA_OPEN_IDS else POL_NONCOMMERCIAL],
        "dataProtectionRegime": ["GDPR"] if cc in ("NL", "IE") else [],
        "location": cc, "keywords": kw, "dataResources": [], "softwareResources": [sid(10 + n)],
        "input": {"format": "JSON", "description": "rekordlista", "size": "1 MB", "snippet": "[{...}]"},
        "output": {"format": "JSON", "description": "feldolgozott rekordlista", "snippet": "[{...}]"},
        "processingTime": "60 s", "category": [cat],
    }


def infra_software(row: tuple[Any, ...]) -> dict[str, Any]:
    """The live infrastructure services aggregate one SoftwareResource each."""
    n, name, desc, prov, cc, _kw, _cat = row
    return {"_id": sid(10 + n), "name": f"{name} engine", "description": desc, "providedBy": pid(prov),
            "aggregationOf": [], "copyrightOwnedBy": [pid(prov)], "license": ["proprietary"],
            "policy": [], "category": "data-processing", "locationAddress": [{"countryCode": cc}],
            "users_clients": 3, "isAPI": True, "usePII": False, "schema_version": "1.1.0",
            "b2cDescription": [], "jurisdiction": cc, "createdAt": TS, "updatedAt": TS, "__v": 0}


CONSUMERS = [
    (1, "TalentModel skills-model training", "Készségmodell tanítása tanulási rekordokból (kereskedelmi); model training, skills", 8, "DE", ["model training", "skills", "commercial"], True),
    (2, "OpenSkills research analytics", "Nonprofit tanulási analitika kutatási célra; research, learning analytics", 9, "FR", ["research", "learning analytics", "non-commercial"], False),
    (3, "UpskillCorp L&D dashboard", "Belső upskilling irányítópult vállalati L&D csapatnak; dashboard, upskilling, L&D", 10, "HU", ["dashboard", "upskilling", "L&D", "learning analytics"], False),
    (4, "US Recruiter candidate matching", "Jelölt-illesztés toborzáshoz (USA, kereskedelmi); recruitment, matching", 11, "US", ["recruitment", "matching", "commercial"], True),
]


def software(row: tuple[Any, ...]) -> dict[str, Any]:
    n, name, desc, prov, cc, _kw, _commercial = row
    return {"_id": sid(n), "name": f"{name} service", "description": desc, "providedBy": pid(prov),
            "aggregationOf": [], "copyrightOwnedBy": [pid(prov)], "license": ["proprietary"],
            "policy": [], "category": "analytics", "locationAddress": [{"countryCode": cc}],
            "users_clients": 10, "isAPI": True, "usePII": False, "schema_version": "1.1.0",
            "createdAt": TS, "updatedAt": TS, "__v": 0,
            **({"representation": _representation(sid(n), INBOX_REPRESENTATION_URL)} if n == 3 else {})}


def consumer_offering(row: tuple[Any, ...]) -> dict[str, Any]:
    n, name, desc, prov, cc, kw, commercial = row
    return {
        **OFFERING_DEFAULTS,
        "_id": oid(20 + n), "name": name, "description": desc, "detailedDescription": f"<p>{desc}</p>",
        "createdAt": TS, "updatedAt": TS, "__v": 0,
        "providedBy": pid(prov), "policy": [POL_OPEN if commercial else POL_NONCOMMERCIAL],
        "termsAndConditions": "https://catalog-stub/terms/v1", "dataProtectionRegime": ["GDPR"] if cc != "US" else [],
        "location": cc, "keywords": kw, "dataResources": [], "softwareResources": [sid(n)],
        "purpose": "commercial" if commercial else "research", "category": ["learning analytics"],
    }


ECOSYSTEMS = [
    (1, "DS4Skills HU pilot", "Magyar oktatási adattér-pilot: BME, BME VIK, Anonymizer EU, UpskillCorp", 1, "HU", [1, 4, 10, 13], ["learning experience", "enrollment"]),
    (2, "EU Learning Analytics", "EU-s tanulási analitika ökoszisztéma", 2, "EU", [2, 5, 9], ["learning experience", "skills"]),
    (3, "Global talent exchange", "Globális toborzási és készség-csere ökoszisztéma", 11, "WORLD", [11, 6, 7, 8], ["skills", "personal data"]),
]


def ecosystem(row: tuple[Any, ...]) -> dict[str, Any]:
    n, name, desc, orch, loc, members, data = row
    return {
        **ECOSYSTEM_DEFAULTS,
        "_id": eid(n), "name": name, "description": desc, "detailedDescription": f"<p>{desc}</p>",
        "createdAt": TS, "updatedAt": TS, "__v": 0,
        "orchestrator": pid(orch), "administrator": pid(orch), "country_or_region": loc, "location": loc,
        "useCases": [vid(3, 1)], "participants": [{"_id": f"ffffffffffffffffffff{n}9{m:02d}", "organization": f"aaaaaaaaaaaaaaaaaaaa1{m:03d}", "participant": pid(m), "roles": ["Data Provider" if m in DATA_PROVIDERS else "Service Provider"], "offerings": []} for m in members],
        "searchedData": data, "searchedDataCategories": data, "searchedServices": [], "provides": data,
    }


def vocab(group: int, items: list[tuple[str, str]]) -> list[dict[str, Any]]:
    return [{"_id": vid(group, i + 1), "name": hu, "icon": "",
             "names": [{"_id": vid(group, 50 + i + 1), "lang": "en", "name": en}],
             "schema_version": "2", "createdAt": TS, "updatedAt": TS, "__v": 0}
            for i, (hu, en) in enumerate(items)]


def build() -> dict[str, Any]:
    return {
        "defaultParticipant": pid(1),
        "participants": [participant(*p) for p in PARTICIPANTS],
        "dataresources": [dataresource(r) for r in DATA],
        "softwareresources": [software(c) for c in CONSUMERS] + [infra_software(i) for i in INFRA],
        "serviceofferings": [data_offering(r) for r in DATA] + [consumer_offering(c) for c in CONSUMERS],
        "infrastructureservices": [infra(i) for i in INFRA],
        "ecosystems": [ecosystem(e) for e in ECOSYSTEMS],
        "globaldatatypes": vocab(1, [("Tanulási eredmények", "Learning outcomes"), ("Beiratkozás", "Enrollment"),
                                     ("Készségprofil", "Skills profile"), ("Személyes adat", "Personal data"), ("Tárgyleírás", "Course description")]),
        "globalpurposes": vocab(2, [("Kutatás", "Research"), ("Vállalati képzés", "Learning & development"),
                                    ("Modelltanítás", "Model training"), ("Toborzás", "Recruitment")]),
        "usecases": [{"_id": vid(3, 1), "name": "UC-16 AI agent mandate", "description": "Ágens-mandátum alapú közvetítés (DS4Skills UC-16)"},
                     {"_id": vid(3, 2), "name": "UC academic and career advice", "description": "Tanulmányi és karrier-tanácsadás ajánlások"},
                     {"_id": vid(3, 3), "name": "UC corporate L&D", "description": "Vállalati upskilling tanulási rekordokból"}],
        "negotiations": [],
    }


def expected() -> dict[str, Any]:
    """DataResource -> elvárt profil/státusz (a tesztek és a kiértékelés várt értékei)."""
    return {
        "dataResources": {drid(r[0]): {"profile": r[10][0], "status": r[10][1],
                                        "applicable": r[10][1] in ("VALID", "VALID_WITH_WARNING",
                                                                    "INVALID_MISSING_REQUIRED")}
                          for r in DATA},
        "offerings": {
            **{oid(r[0]): {"catalogueEntry": "INVALID_MISSING_REQUIRED" if r[0] == 4 else "VALID",
                           "policies": [] if r[0] == 4 else ["INVALID_MISSING_REQUIRED" if r[0] == 5 else "VALID"]}
               for r in DATA},
            **{oid(20 + c[0]): {"catalogueEntry": "VALID", "policies": ["VALID"]} for c in CONSUMERS},
        },
        "hardRules": {
            "region_EU_excludes": [iid(3), iid(4), oid(24)],
            "commercial_use_excludes": [oid(r[0]) for r in DATA
                                        if r[9] in (POL_NONCOMMERCIAL, POL_RESEARCH) and r[0] != 4]
                                       + [iid(r[0]) for r in INFRA if r[0] not in INFRA_OPEN_IDS]
                                       + [oid(20 + c[0]) for c in CONSUMERS if not c[6]],
        },
    }


if __name__ == "__main__":
    here = Path(__file__).parent
    (here / "seed.json").write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline=chr(10))
    (here / "expected.json").write_text(json.dumps(expected(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline=chr(10))
    print("seed.json + expected.json written")
