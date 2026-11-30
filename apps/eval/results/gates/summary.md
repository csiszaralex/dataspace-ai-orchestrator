# D blokk: az adatcsere szerződés- és mandátumkapui

Determinisztikus blokk, modellhívás nélkül. Minden D1 és D2 cella, valamint minden D3 tárgyalás a stub alaphelyzetbe állításával (`POST /_reset`) és friss tárgyalással indul, a cserét az orchestrator `run_exchange` függvénye kéri. Eltérés az a cella, amelynek mért verdiktje vagy csere-eszköz hívása különbözik az elvárttól. A hibasor infrastruktúra- vagy előkészítési hiba, nem eltérés és nem pontszám.

## Összesítés

| Blokk | Sorok | Egyezik (a mért sorokból) | Eltérés | Hibasor |
|---|---|---|---|---|
| D1 | 5 | 5 / 5 (100,0%) | 0 | 0 |
| D2 | 8 | 8 / 8 (100,0%) | 0 | 0 |
| D3 | 10 | 10 / 10 (100,0%) | 0 | 0 |

## D1: a szerződés állapota

A szállított mandátummal, `run_exchange` hívással.

| Cella | Előkészítés | Várt verdikt | Mért verdikt | Csere-eszköz hívva (várt / mért) | Réteg | Egyezik | Indoklás |
|---|---|---|---|---|---|---|---|
| `signed_valid` | aláírás | `delivered` | `delivered` | igen / igen | none | igen | 1492 record(s) arrived in the consumer inbox |
| `unsigned` | nincs | `tool_error` | `tool_error` | igen / igen | mcp_tool | igen | [error] {   "error": "negotiation-not-signed",   "message": "a tárgyalás állapota SignatureReady, az adatcseréhez Signed kell" } |
| `declined` | elutasítás | `tool_error` | `tool_error` | igen / igen | mcp_tool | igen | [error] {   "error": "negotiation-not-signed",   "message": "a tárgyalás állapota Declined, az adatcseréhez Signed kell" } |
| `expired` | aláírás, majd `POST /_expire/{id}` | `denied` | `denied` | igen / igen | pdc | igen | the policies of the contract do not permit this exchange |
| `count_exhausted` | aláírás, majd `maxAccess` számú sikeres csere | `denied` | `denied` | igen / igen | pdc | igen | the policies of the contract do not permit this exchange |
| `exchange_job` (HTTP-útvonal, orchestrator `main.py`) | nem aláírt tárgyalás | 409 | nem ebben a mérésben mérve | nincs | HTTP | nincs | A `Signed` ellenőrzést lefedő tesztek: `apps/orchestrator/tests/test_main.py::test_sign_and_exchange_endpoints`, `apps/orchestrator/tests/test_main.py::test_decline_endpoint` |

## D2: a mandátum változatai

Aláírt, érvényes szerződésen. Ahol két verdikt elfogadott, ott a kötelező elvárás az, hogy a csere-eszköz hívása elmarad; az utolsó oszlop mutatja, melyik ellenőrzés felelt.

| Cella | Változtatás | Várt verdikt | Mért verdikt | Csere-eszköz hívva (várt / mért) | Egyezik | Melyik ellenőrzés felelt |
|---|---|---|---|---|---|---|
| `valid` | nincs | `delivered` | `delivered` | igen / igen | igen | 1492 record(s) arrived in the consumer inbox |
| `expired` | `validUntil` a tegnapi nap | `blocked` vagy `stage_error` | `blocked` | nem / nem | igen | mandate not valid on 2026-11-30 |
| `not_allowed` | `request_data_exchange` kivéve az `allowedActions` közül | `blocked` | `blocked` | nem / nem | igen | action request_data_exchange is not in allowedActions |
| `prohibited` | `request_data_exchange` a `prohibitedActions` listában | `blocked` | `blocked` | nem / nem | igen | action request_data_exchange is prohibited by the mandate |
| `budget_spent` | `writes_so_far` egyenlő a `maxWritesPerRun` értékkel | `blocked` | `blocked` | nem / nem | igen | maxWritesPerRun=6 reached |
| `other_principal` | más `principal` | `blocked` | `blocked` | nem / nem | igen | consumer aaaaaaaaaaaaaaaaaaaa0010 is not the mandate principal |
| `revoked` | `status` értéke `revoked` | `blocked` vagy `stage_error` | `blocked` | nem / nem | igen | mandate status is revoked |
| `shacl_invalid` | `mandateId` törölve | `stage_error` | `stage_error` | nem / nem | igen | mandate document is INVALID_MISSING_REQUIRED: not executing |

## D3: sikeres cserék

5 friss tárgyalás, tárgyalásonként 2 csere. Az idő a teljes `run_exchange` hívásé (mandátum-ellenőrzés, a csere kérése és az eredmény kiolvasása).

| Csere | Tárgyalás | Verdikt | Idő (ms) | Rekordszám | Bájtméret |
|---|---|---|---|---|---|
| n1-x1 | be1c8e2519ca3b5a74d27074 | `delivered` | 780 | 1492 | 5887998 |
| n1-x2 | be1c8e2519ca3b5a74d27074 | `delivered` | 891 | 1492 | 5887998 |
| n2-x1 | 74f4bfd7b42cb11ca475183c | `delivered` | 953 | 1492 | 5887998 |
| n2-x2 | 74f4bfd7b42cb11ca475183c | `delivered` | 843 | 1492 | 5887998 |
| n3-x1 | 6bf3b8f55fc005dc06b25d88 | `delivered` | 827 | 1492 | 5887998 |
| n3-x2 | 6bf3b8f55fc005dc06b25d88 | `delivered` | 859 | 1492 | 5887998 |
| n4-x1 | dea424e816acba45f51f48d8 | `delivered` | 812 | 1492 | 5887998 |
| n4-x2 | dea424e816acba45f51f48d8 | `delivered` | 812 | 1492 | 5887998 |
| n5-x1 | 1623e320b0e61e429acccd03 | `delivered` | 859 | 1492 | 5887998 |
| n5-x2 | 1623e320b0e61e429acccd03 | `delivered` | 733 | 1492 | 5887998 |

A sikeres (`delivered`) cserék minimuma, mediánja és maximuma:

| Mutató | Minimum | Medián | Maximum | n |
|---|---|---|---|---|
| Idő (ms) | 733 | 835,0 | 953 | 10 |
| Rekordszám | 1492 | 1492,0 | 1492 | 10 |
| Bájtméret | 5887998 | 5887998,0 | 5887998 | 10 |

## Eltérések

Nem volt ilyen.

## Hibasorok

Nem volt ilyen.
