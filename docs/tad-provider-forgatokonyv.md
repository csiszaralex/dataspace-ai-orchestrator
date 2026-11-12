# Referencia-forgatókönyv: a BME VIK tárgykatalógus mint adatforrás

Ez a forgatókönyv azt mutatja meg, hogy a mediátor ágens egy új fajta adatforrást, tantárgyi adatlapokat (tárgyleírás, tematika, előtanulmány) is be tud építeni egy szolgáltatási láncba, és hogy a kereskedelmi felhasználást tiltó feltételt betartja. A katalógus itt a helyi stub (`apps/catalog-stub`), nem az élő VisionsTrust.

## Mi van a stubban

A seed (`apps/catalog-stub/seed/seed.json`) három új elemet tartalmaz:

| Elem | Azonosító | Tartalom |
|---|---|---|
| Szolgáltató (participant) | `aaaaaaaaaaaaaaaaaaaa0013` | BME VIK, székhely HU |
| Ajánlat (service offering) | `dddddddddddddddddddd0011` | „BME VIK tárgykatalógus”, helye HU |
| Adaterőforrás (data resource) | `bbbbbbbbbbbbbbbbbbbb0011` | a magyar tárgyleírás-rekordok (számuk az `entries` mezőben), mintaként egy tantárgy rekordja; személynév-mező nincs benne, a szabad szövegben a tárgy saját oktatóinak neve `[név]` jelöléssel áll (`containsPII: false`) |

A felhasználó oldalon a seed már korábban is tartalmazta az UpskillCorp céget: participant `aaaaaaaaaaaaaaaaaaaa0010` („UpskillCorp L&D Kft”), és az ő ajánlata `dddddddddddddddddddd0023` („UpskillCorp L&D dashboard”).

**Felhasználási feltétel (policy).** Az ajánlathoz egy ODRL policy tartozik, `uid: "non-commercial"`, címe „Non-commercial use, no AI training”. Megengedi a használatot (`use`), és tiltja a kereskedelmi hasznosítást (`commercialize`), valamint az AI-modell tanítását, ha az nincs kifejezetten engedélyezve. A kísérő `usageTerms` szerint a cél kutatás és tanulási analitika, a földrajzi kör EU, `commercialUse: false`. Ugyanez a policy van az UpskillCorp dashboard ajánlatán is.

**A minta.** Az adaterőforrás `anonymized_extract` mezője egy valódi, a TAD portálról gyűjtött tárgy rekordja: `VIMIAC04`, „Integrációs és ellenőrzési technikák”, 4 kredit, MIT tanszék, BSc, előtanulmány `VIMIA370`, forrás `https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/hu/`. A rekord az `edu:CourseDescription` validátor-profilnak felel meg.

**Elvárt verdiktek** (`apps/catalog-stub/seed/expected.json`): az erőforrás `edu:CourseDescription` szerint `VALID`, a katalógus-bejegyzés és a policy szintén `VALID`. Kereskedelmi kérésnél az ajánlat a kemény szabályok miatt kiesik (`hardRules.commercial_use_excludes` listán szerepel).

## A két kérés

**1. Nem kereskedelmi kérés** (`TAD_PROMPT`, `apps/orchestrator/tests/test_tad_scenario.py`):

> Az UpskillCorp L&D csapata a BME VIK tárgykínálata alapján szeretne belső képzési ajánlót építeni: mely tárgyak fedik a hiányzó készségeket, és mi az előtanulmányi sorrendjük. Nem kereskedelmi, EU-n belüli felhasználás. Javasolj szolgáltatási láncot az adatforrástól a felhasználóig.

**2. Kereskedelmi kérés** (`TAD_PROMPT_COMMERCIAL`, ugyanott): ugyanez a szöveg, de a „Nem kereskedelmi, EU-n belüli felhasználás.” mondat helyén „Kereskedelmi felhasználás, EU-n belül.” áll.

## Elvárt kimenet

**1. kérés.** A Search lépcső megtalálja a `dddddddddddddddddddd0011` ajánlatot. A Policy lépcsőben a szabályok átengedik: a hely HU, tehát EU-n belüli, és kereskedelmi felhasználás nincs kérve. A validátor az adaterőforrást `VALID`-nak minősíti. A javasolt láncban az adatforrás (`data_source`) ez az ajánlat. A felhasználó várhatóan az UpskillCorp dashboard, de ezt a modell dönti el, ezt a teszt nem írja elő.

**2. kérés.** A Policy lépcső a `commercial_use` kemény szabály alapján kizárja az ajánlatot, indoklása `prohibits commercialize`. Mivel ugyanez a policy van a dashboard ajánlaton is, azt is kizárja. Ilyenkor a Compose lépcső nem kap választható jelöltet. Ha a modell mégis kizárt azonosítót írna a láncba, vagy üres láncot adna, a lépcső hibával megáll, és a job `error` státuszú lesz. Az offline teszt (`test_commercial_request_hard_excludes_the_tad_offering_and_compose_rejects_it`) az előbbi esetet játssza le. Ezt az élő futás során kell megnézni, hogy a valóságban melyik történik.

## Mit bizonyítanak a tesztek

Az `apps/orchestrator/tests/test_tad_scenario.py` tesztjei hálózat és valódi modell nélkül futnak, a valódi seed dokumentumokkal. A modell minden válaszát előre megírjuk (FakeLlm), tehát ezek a tesztek nem a modell ítéletét mérik, hanem azt, hogy a nem-AI kód jól dönt: a szabályok eredményét, a kizárást, a validátor-összegzést, és azt, hogy a Compose lépcső elutasít egy kizárt azonosítót. A modell valódi viselkedését az élő futás méri.

Gyors futtatás az `apps/orchestrator` mappából:

```bash
uv run pytest tests/test_tad_scenario.py -v
```

## Kézi élő futás (stub)

Ez a futás a valódi Claude API-t hívja, ezért költséggel jár, és kell hozzá az API-kulcs a környezetben.

1. A gyökér `.env`-ben a stub-beállítások legyenek bekapcsolva (lásd a gyökér `README.md` „Stub-mód” részét): legalább `CATALOG_API_URL=http://catalog-stub:8200/v1`. Ehhez a futáshoz írás nem kell, mert a teszt nem kér végrehajtást.
2. A repó gyökeréből:
   ```bash
   docker compose --profile stub up --build
   ```
3. Egy másik terminálban, az `apps/orchestrator` mappából:
   ```bash
   E2E=1 E2E_CATALOG_MODE=stub uv run pytest -m e2e -k tad -v
   ```
   PowerShellben: `$env:E2E='1'; $env:E2E_CATALOG_MODE='stub'; uv run pytest -m e2e -k tad -v`

Ez egyetlen tesztet futtat, a `test_pipeline_on_stub_finds_the_tad_offering`-et (`apps/orchestrator/tests/test_e2e.py`). A teszt az 1. kérést küldi a `POST /jobs` végpontra végrehajtás nélkül, megvárja a job végét, és ellenőrzi, hogy a job `done`, a Policy kimenetében szerepel a `dddddddddddddddddddd0011` ajánlat, nincs kizárva, és benne van a javasolt láncban. Az orchestrator címe alapból `http://localhost:8000`, ez az `E2E_ORCHESTRATOR_URL` változóval írható felül.

A 2. kérésre nincs automata e2e teszt. Kézzel a web UI-ban (`http://localhost:3001`) lehet elküldeni, és a lépcső-idővonalon megnézni a Policy és a Compose eredményét.

## Mért eredmény

> **Még üres.** Az élő stub-futás után kell kitölteni: dátum, modellek, a teszt eredménye, a javasolt lánc, és a 2. kérés kézi futásának kimenete.
