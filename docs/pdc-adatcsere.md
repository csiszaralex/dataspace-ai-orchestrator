# PDC-vezérelt adatcsere: a közvetítő folyamata a tényleges adatátadásig

Ez a dokumentum leírja, hogyan jut el a közvetítő (orchestrator, MCP-szerver) a jóváhagyott javaslattól
a valódi adatcseréig két Prometheus-X Dataspace Connector (PDC) között, mi ebben valódi és mi szimulált,
és mely tényeket mértük, melyik script vagy forráshely alapján. A mért eredmények a „Mért eredmény”
szakaszban vannak, dátummal.

A szolgáltatások, a rögzített változatok, a képek javításai, a PDC-beállítások és a helyi fejlesztői
kulcsok helye az [`infra/pdc/README.md`](../infra/pdc/README.md). A tárgyalás életciklusáé és a `/_expire`
útvonalé az [`apps/catalog-stub/README.md`](../apps/catalog-stub/README.md) („A tárgyalás életciklusa”).
Az MCP-eszközöké és a verdikt szabályaié az [`apps/mcp-server/README.md`](../apps/mcp-server/README.md)
(„Adatcsere eszközei”). Ez a dokumentum ezeket nem ismétli, csak hivatkozik rájuk.

## Indítás

A repó gyökeréből, Git Bashből:

```bash
make dev-pdc
```

A `make dev-pdc` a `stub` és a `pdc` profilt indítja hat környezeti változóval, előtérben. A Git Bash és a
PowerShell parancssor (háttérben, `-d`), a leállítás, a teljes törlés és a sandbox-ütközés (8888, 3333,
3335 port) az [`infra/pdc/README.md`](../infra/pdc/README.md) „Indítás, füstteszt, leállítás” szakaszában
van.

Füstteszt futó stack mellett (csak standard könyvtár, modellhívás nélkül):

```bash
python scripts/pdc_smoke.py gate
python scripts/pdc_smoke.py lifecycle
python scripts/pdc_smoke.py full
```

- `gate`: kézzel írt szerződés a szerződéskezelőben, csere a fogyasztói PDC-n, eredmény a `consumer-inbox`ban.
  Akkor sikeres, ha a cserén nincs `error`, és legalább egy rekord megérkezett (`expect_records`, M6).
- `lifecycle`: a `catalog-stub` tárgyalási életciklusa: tárgyalás, aláírás (a stub írja a szerződést),
  csere, `POST /_expire`, újabb csere, amelyet a szolgáltató PDC elutasít. Utána a lekérésszám-korlát:
  új tárgyalás és szerződés, a korlátnak megfelelő számú sikeres csere, majd egy elutasított.
- `full`: előbb `gate`, majd `lifecycle`, utána ugyanez a folyamat az MCP-szerveren át
  (`start_negotiation`, aláírás a stub útvonalán, `get_negotiation`, `request_data_exchange`,
  `get_exchange_result`), a végén összesítő tábla minden lépés idejével és eredményével.

A demó lépései a weboldalon: [`docs/demo-pdc-adatcsere.md`](demo-pdc-adatcsere.md).

## A folyamat

```
kérés → decompose → search → policy → compose            (modellhívásokkal, változatlan)
ember: a tervezett lépések jóváhagyása (POST /jobs/{id}/execute)
  execute: start_negotiation (MCP) → catalog-stub POST /v1/negotiation
    → a stub a szolgáltató nevében elfogad (szimulált) → SignatureReady
  execute: get_negotiation (MCP) → a weboldal szerződéspanelje
ember: aláírás (POST /jobs/{id}/sign)
  orchestrator human_actions.sign_negotiation → catalog-stub PUT /v1/negotiation/{id}/sign
    → contract-manager POST /contracts → Signed, a tárgyalás exchange mezője: a csere három URL-je
ember: adatcsere kérése (POST /jobs/{id}/exchange)
  orchestrator exchange lépcső: mandátum-ellenőrzés (validate_offering, ds4s:AgentMandate; check_write)
    → MCP request_data_exchange → consumer-pdc POST /login, POST /consumer/exchange
        consumer-pdc → contract-manager (szerződés), catalog-stub (önleírások)
        consumer-pdc → provider-pdc: exportkérés
        provider-pdc: PEP (a szerződés policyja) → GET tad-api /v1/courses?lang=hu
        provider-pdc → consumer-pdc → POST consumer-inbox /inbox
  MCP get_exchange_result: consumer-pdc GET /dataexchanges/{id} + consumer-inbox GET /inbox/{id} → verdikt
```

- Az aláírás nem MCP-eszköz. Az orchestrator közvetlen HTTP-hívással írja alá a mandátum `humanApprover`
  nevében (`apps/orchestrator/src/orchestrator/human_actions.py`, `sign_negotiation`), és csak akkor, ha a
  katalógus hosztja szerepel a mandátum `allowedCatalogueHosts` listájában.
- A csere kérése az ágens írása a mandátum alatt: a `request_data_exchange` az `allowedActions` listában
  van, a `sign_contract` és a `transfer_data` a `prohibitedActions` listában
  (`apps/orchestrator/mandate.json`). Az írások korlátja `maxWritesPerRun` (6), a végrehajtott lépések és
  az elküldött cserekérések együtt számítanak (`apps/orchestrator/src/orchestrator/exchange.py`,
  `writes_sent`).
- Az aláírás, a megtagadás és a csere lépcsőjében az orchestrator nem hív modellt: a rekordjuk
  `llm_calls` listája üres. A csere lépcsője viszont hívja a validátort (`validate_offering` a mandátumra,
  `assert_mandate_valid`). A validátor AI-rétege a 2026-11-26-i futásokban ki volt kapcsolva: aznap, a
  futásokéval azonos beállítással, a `GET http://localhost:8100/health` válasza `ai_enabled: false`. A
  2026-11-23-i futásnál ezt nem mértük. A compose alapértéke `VALIDATOR_AI_ENABLED=false`. Bekapcsolt
  AI-réteggel a validátor a mandátum minden formális ellenőrzésénél modellnek küldené a mandátumot
  (`Aggregator.validate`, 3. réteg, `apps/validator/src/validator/aggregator.py`).
- Az egyfordulós összehasonlító mód (`POST /chat/single-shot`, `POST /jobs` `mode: "single-shot"`) csak
  a katalógus olvasó eszközeit, a `ping`-et és a `validate_offering`-et látja, író, tárgyalási és
  adatcsere-eszközt soha (`SINGLE_SHOT_TOOLS`, `apps/orchestrator/src/orchestrator/agent.py`).
- A sikert nem a PDC állapota dönti el (M6). A verdikt szabályai egy helyen vannak: `verdictOf`,
  `apps/mcp-server/src/pdc-client.ts`.
- Az ember az aláírást meg is tagadhatja (`POST /jobs/{id}/decline`, `decline_negotiation` ugyanabban a
  modulban, ugyanazzal a host-ellenőrzéssel). A tárgyalás ekkor `Declined`, a szerződéskezelőbe semmi
  nem kerül, és ugyanarra az ügyletre új tárgyalás indítható. A megtagadás sem MCP-eszköz, és nem számít
  az ágens írásai közé.
- Ha a Policy lépcső szabályai minden adatforrás-jelöltet kizárnak, a compose lépcső modellhívás nélkül,
  üres lánccal zárul (`has_no_eligible_source`, `apps/orchestrator/src/orchestrator/stages/compose.py`).
  A futás sikeres, tervezett lépés és szerződés nincs, a weboldal a kizárt jelölteket mutatja az okukkal.
- A `consumer-pdc` és a `provider-pdc` közötti lépések (export, PEP, továbbítás) a connector forrásából
  vannak (F2, F4), a végpontokon mért eredmény a `gate` és a `lifecycle` kimenete.

## Mi valódi és mi szimulált

| Elem | Állapot |
|---|---|
| Szerződéskezelő (Prometheus-X `contract-manager`): a szerződés és az ODRL tárolása | valódi, upstream kód a rögzített commiton. Csak a `contract-agent` függőség forrása más, mert az eredeti gazdája megszűnt ([`infra/pdc/README.md`](../infra/pdc/README.md)) |
| Két PDC (Prometheus-X `dataspace-connector`): a szerződés letöltése, a policy kiértékelése, az adat lekérése és átadása | valódi, változatlan upstream kód a rögzített commiton. A beállításokat a `connector-entrypoint.sh` írja környezeti változókból |
| Az időablak és a lekérésszám-korlát kikényszerítése futás közben | valódi: a szolgáltató PDC utasítja el a lejárt ablakú cserét és a korláton felüli cserét (M5). A lekérések számlálója a connector forrása szerint a szolgáltató PDC adatbázisában van, szerződésenként és ajánlatonként. A mérésben az új szerződés számlálása elölről indult |
| Az adat útja | valódi: `tad-api`, a két PDC és a `consumer-inbox` között. Az MCP-szerver csak az inbox összefoglalóját kéri (`GET /inbox/{id}`, `getInboxSummary`), a törzset soha. A közvetítő a rekordszámot, a bájtméretet és három rekord `courseCode` és `courseName` mezőjét látja |
| Katalógus | **szimulált**: a `catalog-stub` adja a PDC-nek az önleírásokat, és ő írja a szerződést a szerződéskezelőbe. A nyílt forrású katalógus használható szerződést nem adna (M1, nem mért ebben a repóban) |
| A szolgáltató (BME VIK) válasza a tárgyalásra és az aláírása | **szimulált**: a stub elfogadja a kérést, célt nem értékel. A `history` bejegyzése `simulated: true`, a szolgáltatói aláírás `"<legalName> (simulated)"`. A weboldal kiírja: „Szolgáltatói válasz: elfogadva (szimulált)” |
| Aláírás | feljegyzés a stubban (az aláíró neve), nem kriptográfiai aláírás. A PDC nem ellenőrzi (M4). Nálunk a folyamat és a mandátum része: az ágensnek nincs aláíró eszköze |
| Az érvényességi idő hossza (30 nap) | **szimulált** szolgáltatói feltétel (`STUB_CONTRACT_VALIDITY_DAYS`) |
| A lekérések legnagyobb száma (2) | **szimulált** szolgáltatói feltétel (`STUB_CONTRACT_MAX_ACCESS`). A szerződésbe a Prometheus-X `rule-access-4` szabályának alakjában kerül (`count_constraint`, `apps/catalog-stub/src/catalog_stub/negotiation.py`) |
| A „nem kereskedelmi” és az „AI-tanítás tilos” feltétel | a szerződésben szerepel, a csere a tiltások mellett átmegy (M7). A cél szerinti megfelelést a közvetítő Policy lépcsője ellenőrzi a szerződés előtt. Hogy a PDC a tiltásokat kiértékeli-e, nem vizsgáltuk |
| A lejáratás (`POST /_expire/{id}`) | **tesztkapcsoló** a stubon a demó és a füstteszt elutasítási esetéhez, a weboldalon nincs hozzá gomb |
| Azonosítás az adatvégpontokon | nincs (`method: "none"` a seed `representation` mezőiben), helyi hálózat |
| Hozzájárulás-kezelés (consent) | nincs, a tárgykatalógus nem személyes adat |
| Ökoszisztéma-típusú szerződés kétszereplős ügyletre | egyszerűsítés: ezt az utat mértük (M3), a kétoldalú szerződés közvetlen írását nem |

**Kétszintű kikényszerítés.** A cél szerinti megfelelést a közvetítő ellenőrzi a szerződés előtt, mert
ilyet a PDC nem tud. A szerződés futás közbeni megkötését (az időablakot) a PDC kényszeríti ki, mert azt
a közvetítő nem tudná.

## Mért tények

A mérések a `pdc` profil rögzített komponensein futnak (Dataspace Connector 1.11.0, commit `639448a`,
contract-manager 2.4.0, commit `fe4b4a2`; részletek: [`infra/pdc/README.md`](../infra/pdc/README.md),
„Rögzített változatok”). A számok a „Mért eredmény” szakaszban vannak.

| # | Tény | Mi méri, mi igazolja |
|---|---|---|
| M3 | Ha a szerződést közvetlenül a szerződéskezelőbe írjuk (`POST /contracts`, `x-ptx-catalog-key` fejléccel, kész ODRL-lel, ökoszisztéma-típusú törzzsel), a csere végigmegy, és a TAD-rekordok megérkeznek a fogadó végpontra. A stub ugyanebben az alakban ír (`contract_body`, `apps/catalog-stub/src/catalog_stub/negotiation.py`). | `scripts/pdc_smoke.py gate` (2. és 3. lépés); a stub írását a `lifecycle` 4. lépése. Teszt: `apps/catalog-stub/tests/test_negotiation.py`, `test_signing_writes_the_measured_contract_shape` |
| M3b | Meglévő, közvetlenül írt szerződés `serviceOfferings` listája felülírható: `PUT /contracts/{id}`, `{"serviceOfferings": [...]}` törzzsel. A stub `/_expire` útvonala így teszi a múltba az időablak végét. | `scripts/pdc_smoke.py lifecycle`, 7. lépés: a szerződés visszaolvasása a lejáratás után (`check_contract`, `window_of`) |
| M4 | A PDC nem nézi az aláírásokat: aláírás nélkül írt szerződéssel is cserél. | `scripts/pdc_smoke.py gate`: a `contract_body` törzsében nincs aláírás, és a csere rekordokat ad |
| M5 | A policy valódi kapu: lejárt időablak (`dateTime` `gt`/`lt` megkötés, `TIME_FORMAT` alakban) esetén a szolgáltató PDC nem adja ki az adatot. Ugyanígy a lekérésszám-korlátnál (`count` `lt` megkötés): a korlátnak megfelelő számú csere átmegy, a következőt a PDC elutasítja, az időablakkal és a két tiltással egy szerződésben is. | időablak: `scripts/pdc_smoke.py lifecycle`, 8. lépés (`expect_denial`); `scripts/pdc_smoke.py full`, MCP-szakasz 8. lépés. Lekérésszám: `lifecycle`, 10. és 11. lépés (`run_count_limit`) |
| M6 | Elutasított cserénél is `IMPORT_SUCCESS` a végállapot. A különbség: `error.message: "The policies can't be verified"`, és a fogyasztó végpontja rekordok helyett csonkot kap (`{"providerDataExchange": "<id>"}`), az inbox-összefoglaló `recordCount` értéke `null`. | `scripts/pdc_smoke.py lifecycle` (`expect_denial`, `POLICY_DENIAL`). Teszt: `apps/consumer-inbox/tests/test_inbox.py`, `test_denied_exchange_stub_has_no_record_count`. A connectorban: `ProviderExportService` |
| M7 | A PDC elfogadja a TAD-ajánlat saját ODRL-policyját a két tiltással (`commercialize`, `trainAIModel` egyedi `leftOperand`-dal): tiltásokkal és érvényes időablakkal a csere átmegy, tiltásokkal és lejárt ablakkal elutasítás jön. | `scripts/pdc_smoke.py lifecycle`: a tárgyalt ajánlat (`dddddddddddddddddddd0011`) policyja a seed `POL_NONCOMMERCIAL` eleme (`apps/catalog-stub/seed/build_seed.py`), a stub a tiltásokat változatlanul viszi át (`build_terms`; teszt: `test_negotiation.py`, `test_exchangeable_request_is_authorised_by_the_simulated_provider`) |
| M8 | A PDC a fogyasztó végpontjának küldött kérésben `x-ptx-dataExchangeId` fejlécként adja a fogyasztói PDC saját csereazonosítóját. | `scripts/pdc_smoke.py gate`: az inbox-bejegyzést a fogyasztói PDC csereazonosítójával olvassuk vissza (`read_inbox`). Az inbox kulcsa: `EXCHANGE_ID_HEADER` (`apps/consumer-inbox/src/consumer_inbox/main.py`) |
| M9 | A magyar tárgyrekordok teljes listája egy cserében átmegy a PDC-ken. A PDC-k testméret-korlátja nálunk 25 MB (`expressLimitSize`). | `scripts/pdc_smoke.py gate` (rekordszám és bájtméret: „Mért eredmény”). A korlát: `infra/pdc/connector-entrypoint.sh` (`PDC_EXPRESS_LIMIT_SIZE`, alapérték `25mb`) |

**Forrásolvasásból, nem mérésből** (`dataspace-connector`, commit `639448a`; az M2-ben a `catalog-api` is):

| # | Tény | Hol |
|---|---|---|
| M2 | A nyílt forrású katalógus `representation` sémája csak a `resourceID`, `url`, `credential` mezőt tárolja, a `type` és a `method` elvész. A szolgáltató PDC a `representation.type` szerint választja az olvasás módját (`REST` esetén `GET representation.url`), `type` nélkül egyik ág sem fut. A stub ezért maga adja a teljes mezőt. A 2026-11-22-i sandbox-mérés ebben a repóban nem ismételhető meg (lásd M1). | forrás: `catalog-api` (`125a1c3`) `src/models/Representation/Representation.model.ts`, `representationSchema`; connector `src/services/public/v1/provider.public.service.ts`, `ProviderExportService`. A stub oldala (saját tesztünk, nem a katalógusé): `apps/catalog-stub/tests/test_self_description.py`, `test_representations_and_pii_flags` |
| F1 | A PDC induláskor `POST {catalogUri}/participants/check` hívást küld `{appKey, endpoint}` törzzsel. Ha a válaszban nincs `dataspaceConnectorRegistered: true`, `POST {catalogUri}/participants` következik. A hibát elnyeli, a PDC ettől még elindul. | `src/libs/loaders/configuration.ts`, `registerSelfDescription`. A stub oldala: `apps/catalog-stub/tests/test_self_description.py`, `test_participant_check_matches_by_endpoint`. Futás közben: a `catalog-stub` naplójának `POST /v1/participants/check` sora ([`infra/pdc/README.md`](../infra/pdc/README.md), „Mire figyelj induláskor”) |
| F2 | Az ökoszisztéma-ágban (a `contract` URL-je tartalmazza a `contracts` szót) a fogyasztó PDC lekéri a szerződést, a `resourceId` és a `purposeId` URL-t (ajánlat-önleírás, benne `dataResources`, illetve `softwareResources` URL-listaként), a résztvevők önleírását (`dataspaceEndpoint`), és minden erőforrás URL-jét (`containsPII`, `usePII`, `representation`). | `src/services/public/v1/consumer.public.service.ts`, `triggerEcosystemFlow`, `resourcesMapper`, `verifyPII`; `src/controllers/public/v1/consumer.public.controller.ts`, `consumerExchange`. A stub oldala: `test_self_description.py`, `test_offering_links_its_resources_by_url`, `test_representations_and_pii_flags` |
| F3 | A fogyasztó PDC a katalógusból kapott `dataspaceEndpoint` értéket pontos sztringegyezéssel veti össze a saját `endpoint` beállításával (a záró perjel is számít). | `triggerEcosystemFlow` (`getEndpoint` összevetések). Nálunk: a seed `PDC_ENDPOINTS` konstansa és a compose `PDC_ENDPOINT` sorai ([`infra/pdc/README.md`](../infra/pdc/README.md), „A PDC-k beállításai”) |
| F4 | A szolgáltató PDC a PEP-ellenőrzés után az adaterőforrás `representation` mezőjéből olvas: `type === "REST"` esetén `GET representation.url`. A PEP a szerződést a szerződéskezelő URL-jéről tölti le, és helyben értékel. | `src/services/public/v1/provider.public.service.ts`, `ProviderExportService`; `src/utils/pepVerification.ts`, `pepVerification`. A stub oldala: `test_representations_and_pii_flags` |
| F5 | A cserét a fogyasztó PDC-n `POST /consumer/exchange` indítja `{contract, purposeId, resourceId}` törzzsel, a `POST /login` (`serviceKey`, `secretKey`) által adott tokennel. A hívás `PENDING` állapotban legfeljebb az `EXCHANGE_TIMEOUT` idejéig (alapérték 30 s) vár, és akkor is 200-zal válaszol, ha a csere nem `IMPORT_SUCCESS` lett; kivételnél 500. Az állapot a `GET /dataexchanges` listából és a `GET /dataexchanges/{id}` útvonalról olvasható. | `src/controllers/public/v1/consumer.public.controller.ts`, `consumerExchange`; `src/routes/public/v1/dataExchange.public.router.ts`. Használja: `scripts/pdc_smoke.py` (`login`, `trigger_exchange_with`, `find_exchange`), `apps/mcp-server/src/pdc-client.ts` (`triggerExchange`, `getExchange`) |

## A sandbox helyi javításai

A korábbi mérések a Prometheus-X `ptx-docker` sandboxán futottak
(<https://github.com/Prometheus-X-association/ptx-docker>), amelynek Dockerfile-jait helyben javítani kellett
(a sandbox klónjában nem commitolt módosítások). Négy javítás volt:

1. `node:22` a `node:lts` helyett,
2. rögzített `pnpm@9.15.9`,
3. a `contract-agent` függőség csomagolása a `contract-consent-agent` repó `v1.0.0` címkéjéből,
4. `debian:bookworm-slim` a `debian:bullseye-slim` helyett.

Az első három a mi két képünkben is benne van, az okukkal együtt: [`infra/pdc/README.md`](../infra/pdc/README.md),
„A három javítás és az okuk”. A negyedik csak a sandbox `images/template-preprocessor/dockerfile`
fájlját érinti, amely a sandbox seedjét készíti elő. A mi `pdc` profilunkban ilyen kép nincs, ezért ez a
javítás itt nem kell; az oka a sandbox fájljában nincs rögzítve.

## Mért eredmény

### 2026-11-23, `gate`

`python scripts/pdc_smoke.py gate`, hideg indítás után, majd megismételve: kilépési kód 0, 1492 rekord,
5 887 998 bájt, a csere indítása 0,4 s, illetve 0,2 s.

### 2026-11-23, `lifecycle`

`python scripts/pdc_smoke.py lifecycle`: kilépési kód 0. Az engedélyezett csere 1492 rekordot adott. A
`POST /_expire` után a csere rekordja `IMPORT_SUCCESS` állapotú, `error.message` értéke
`"The policies can't be verified"`, az inbox-bejegyzés `recordCount` értéke `null`.

### 2026-11-23, `lifecycle` a lekérésszám-korláttal

`python scripts/pdc_smoke.py lifecycle`, `STUB_CONTRACT_MAX_ACCESS` alapértékével (2): kilépési kód 0. A
lejáratás ellenőrzése után új tárgyalás és új szerződés készült, a visszaolvasott szerződésben a korlát 2
volt. Az első két csere 1492 rekordot adott, a harmadikat a szolgáltató PDC elutasította
(`IMPORT_SUCCESS`, `error.message`: `"The policies can't be verified"`, `recordCount`: `null`). Ez az
első mérés, amelyben a lekérésszám-korlát az időablakkal és a két tiltással egy szerződésben szerepel.
Utána a `python scripts/pdc_smoke.py full` is `PASS` (kilépési kód 0).

### 2026-11-23, `full`

`python scripts/pdc_smoke.py full`, frissen épített képekkel, az első futásra: kilépési kód 0, mindhárom
szakasz `PASS`. Az MCP-szakaszban a `tad-api` 1492 rekordot szolgált ki, a `get_exchange_result`
eredménye `delivered` volt 1492 rekorddal és 5 887 998 bájttal (`pdcStatus`: `IMPORT_SUCCESS`), három
mintasorral. A `POST /_expire` után az újabb `request_data_exchange` eredménye `denied`
(`pdcStatus`: `IMPORT_SUCCESS`, `recordCount`: `null`). Ez a futás mérte először a
`request_data_exchange` eszközt a futó MCP-szerveren át. Az összesítő tábla MCP-szakasza:

```
  phase      step                          seconds  result
  mcp        1 read compose config             0.2  ok
  mcp        1 MCP server answers              0.0  ok
  mcp        2 MCP tools                       0.1  17 tools
  mcp        2 reset stub                      0.0  ok
  mcp        2 provider records                0.1  1492
  mcp        3 start_negotiation               0.0  SignatureReady
  mcp        4 sign (stub route, not MCP)      0.0  Signed
  mcp        5 get_negotiation                 0.0  Signed
  mcp        6 request_data_exchange           0.2  ok
  mcp        6 get_exchange_result             0.0  delivered recordCount=1492
  mcp        7 expire                          0.0  validUntil=2026-11-23T14:35:38Z
  mcp        8 request_data_exchange           0.1  ok
  mcp        8 get_exchange_result             0.0  denied recordCount=None
PASS full: gate, lifecycle and the MCP flow
```

A `gate` és a `lifecycle` szakasz ugyanebben a futásban a fenti két eredményt adta (1492 rekord, majd
elutasítás a lejáratás után).

### 2026-11-23, futás a weboldalról

Egy futás a `http://localhost:3001` oldalról a referencia-kéréssel
([`docs/demo-pdc-adatcsere.md`](demo-pdc-adatcsere.md), 2. lépés), a teljes stacken. A számok a futás
rekordjából valók (`GET http://localhost:8000/jobs/{id}`), a panelek szövege a böngészőből.

| Lépés | Eredmény |
|---|---|
| A négy lépcső | mind `ok`: lebontás 9,8 s, keresés 44,6 s, szabályok és validálás 7,7 s, lánc-javaslat 18,8 s. 14 modellhívás, 80 135 bemeneti és 6 945 kimeneti token |
| A terv | három lépés: `register_offering`, `patch_quality_score`, `start_negotiation` (`dddddddddddddddddddd0011`, a fogyasztó `aaaaaaaaaaaaaaaaaaaa0010`, `consumerOfferingId`: `dddddddddddddddddddd0023`) |
| Jóváhagyás | csak a `start_negotiation` lépés: `done`, a másik kettő `skipped`. A „Szerződés” panel `SignatureReady`, a 30 napos időablakkal és a „Szolgáltatói válasz: elfogadva (szimulált)” sorral |
| Aláírás | a `sign` lépcső `ok` (0,3 s), modellhívás nélkül. A rekordban csak az öt olvasó eszközhívás áll. A panel `Signed`, a szerződés címe `http://contract-manager:8888/contracts/<id>` |
| Adatcsere | az `exchange` lépcső `ok` (1,1 s), az orchestrator modellhívása nélkül (a validátor AI-rétegének állapotát ennél a futásnál nem mértük), eszközhívásai: `validate_offering`, `request_data_exchange`, `get_exchange_result`. Verdikt: `delivered`, 1492 rekord, 5 887 998 bájt, három mintasor. A panelen: „átadva”, „1492 rekord”, „5.6 MB”, „PDC: IMPORT_SUCCESS” |
| `POST /_expire/{id}`, majd újabb adatcsere | második `exchange` lépcső, verdikt: `denied`, `pdc_status`: `IMPORT_SUCCESS`, `record_count`: `null`, 51 bájt (a csonk), minta nélkül. A panelen: „elutasítva (szolgáltató PDC)” |

A lejáratás után a „Szerződés” panel a régi időablakot mutatta, ahogy a demó leírása is jelzi.

### 2026-11-26, a nem sikeres utak a weboldalról

Három futás a `http://localhost:3001` oldalról, újraépített képekkel, a stub visszaállítása után. A
számok a futások rekordjából valók (`GET http://localhost:8000/jobs/{id}`), a panelek szövege a
böngészőből. A lépések: [`docs/demo-pdc-adatcsere.md`](demo-pdc-adatcsere.md), 4., 5. és 6. lépés.

| Futás | Eredmény |
|---|---|
| Kereskedelmi célú kérés | a futás `done`. A Policy lépcső mindkét jelöltet kizárta (`prohibits commercialize`). A compose lépcső `ok`, 0 modellhívással, az összefoglalója: `0 eligible / 2 candidates: short-circuited, no eligible data_source candidate`. A panelen: „Nincs a feltételeknek megfelelő adatforrás.”, alatta a két kizárt jelölt. Tervezett lépés, végrehajtási űrlap és szerződés nincs. 13 modellhívás, 80 304 bemeneti és 5 349 kimeneti token |
| Rendes kérés, a `start_negotiation` jóváhagyása, majd „Nem írom alá” | a `decline` lépcső `ok` (0,1 s), modellhívás nélkül, a kimenetében `actor: "human"` és `status: "Declined"`. A panel `Declined`, „Lekérések: legfeljebb 2” sorral, gombok nélkül, a mondattal: „Az aláírást megtagadtad, szerződés nem jött létre.” Utána a `POST /jobs/{id}/sign`, a `/decline` és az `/exchange` is 409. 15 modellhívás, 95 379 bemeneti és 7 063 kimeneti token |
| Rendes kérés, mindhárom tervezett lépés jóváhagyása, aláírás, majd négy „Adatcsere kérése” | a három lépés `done` (3 írás). Az 1. és a 2. csere `delivered`, 1492 rekord, 5 887 998 bájt. A 3. `denied` (`IMPORT_SUCCESS`, `record_count`: `null`, 51 bájt): a lekérésszám-korlát. A 4. `blocked`, az indok `maxWritesPerRun=6 reached`, az `exchange` lépcsőben csak a `validate_offering` hívás áll, `request_data_exchange` nincs. 13 modellhívás, 67 852 bemeneti és 7 662 kimeneti token |

Az aláírás, a megtagadás és a csere lépcsőiben az orchestrator egyik futásban sem hívott modellt, a
validátor AI-rétege ki volt kapcsolva (`ai_enabled: false`, lásd „A folyamat”). A sorok a panelen:
„átadva 1492 rekord · 5.6 MB · PDC: IMPORT_SUCCESS”, „elutasítva (szolgáltató PDC) 51 B · PDC:
IMPORT_SUCCESS”, „megtagadva (mandátum)”.

### 2026-11-26, `full` a tiltások ellenőrzésével

`python scripts/pdc_smoke.py full`, újraépített képekkel: mindhárom szakasz `PASS`. Ebben a futásban a
`check_contract` már a tiltásokat is összevetette: a szerződéskezelőből visszaolvasott szerződés
szolgáltatói ajánlatán a tiltások megegyeztek a tárgyalás `terms.policies` tiltásaival. Az új
szolgáltatások hoszt portjai ekkor már csak a `127.0.0.1` címen voltak kiadva, a füstteszt így is elérte
őket.

## Nem mért / nem ellenőrzött

- **M1.** A nyílt forrású katalógus egyik úton sem ad a PDC-nek használható szerződést: a kétoldalú
  tárgyalás `Signed` lesz, de a szerződésben csupasz azonosítók állnak üres `policy` listával, az
  ökoszisztéma-út szerződésében üres a `serviceOfferings`. Ezt 2026-11-22-én a sandboxon mértük, eldobható
  scriptekkel, amelyek nem részei a repónak. Ebben a repóban nem ismételhető meg. Ez az oka annak, hogy a
  katalógus szerepét a `catalog-stub` játssza.
- **A lekérések számlálása.** Hogy a szolgáltató PDC mit számol lekérésnek (például az elutasított
  kérést is), a connector forrásából olvastuk ki, külön nem mértük. A füstteszt annyit mér, hogy a
  korlátnak megfelelő számú sikeres csere után a következő elutasítás.
- **A `rule-access-4` szabály szövege.** A megkötés alakját a nyilvános
  `Prometheus-X-association/reference-models` repó fájljából vettük, a weben olvasva. A sandbox
  regiszterének saját példányával nem vetettük össze.
- **M7, tárolás.** A `lifecycle` füstteszt `check_contract` lépése a visszaolvasott szerződésben a
  szolgáltatói ajánlat tiltásait is összeveti a tárgyalás `terms.policies` tiltásaival (`prohibitions_of`,
  a `_id` kulcsok nélkül). Ez az ellenőrzés 2026-11-26-án átment (lásd „Mért eredmény”), a tárolás tehát
  mért. Azt továbbra sem vizsgáltuk, hogy a PDC a tiltásokat egyáltalán kiértékeli-e.
- **M8, további fejlécek.** A PDC a sandbox-mérés szerint `x-ptx-contractURL`, `x-ptx-contractId` és
  `x-ptx-incomingDataspaceConnectorURI` fejlécet is küld. Az inbox az `x-ptx-contractURL` értékét tárolja
  (`CONTRACT_URL_HEADER`), de a füstteszt egyiket sem ellenőrzi.
- **A képek javításainak oka.** Hogy a `node:lts` (Node 26) alatt a PDC JWT-függősége összeomlik, és hogy
  a rögzítetlen pnpm-mel a build elbukik, korábbi sandbox-tapasztalat, ebben a repóban nem mértük újra.
- **A csere frissítése.** A `GET /jobs/{id}/exchange/{data_exchange_id}` végpont és a weboldal
  „Frissítés” gombja a valódi stacken nem futott, mert a csere egyik mérésben sem maradt `pending`.
  Ezt csak a tesztek fedik.
- **Az orchestrator PDC-s E2E tesztje.** A `test_exchange_endpoints_on_the_pdc_stack`
  (`apps/orchestrator/tests/test_e2e.py`) a jóváhagyás, az aláírás és a csere végpontjait járná végig a
  `make dev-pdc` stacken, élő modellel (`E2E=1`, `E2E_CATALOG_MODE=stub`). Még egyszer sem futott, a
  normál `uv run pytest` kihagyja.
