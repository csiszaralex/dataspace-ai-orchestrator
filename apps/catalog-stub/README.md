# catalog-stub — in-memory katalógus a write-úthoz

Az élő VisionsTrust-katalógus **olvasó** válaszalakjait (`/v1/catalog/search`, `/v1/serviceofferings/{id}?populated=true`, `/v1/catalog/dataresources/{id}` …) és a nyílt forrású `catalog-api` **író** kontraktusait (`POST /v1/serviceofferings` → 201, `PATCH|PUT /v1/dataresources/{id}`, `POST /v1/negotiation`, lásd lent az életciklust) tükrözi, `seed/seed.json`-ból. Minden állapot memóriában van; `POST /_reset` visszaállítja a seedet.

## Indítás
```
uv sync
uv run uvicorn catalog_stub.main:app --reload --port 8200
```
Compose-ban: `docker compose --profile stub up --build` és `CATALOG_API_URL=http://catalog-stub:8200/v1`.

## Env
`PORT` (8200) · `STUB_SEED_FILE` (alap `seed/seed.json`) · `STUB_BASE_URL` (alap `http://localhost:8200/v1`, az `@context` prefixe).

A tárgyalás életciklusához:
- `CONTRACT_MANAGER_URL`: a szerződéskezelő címe (a `make dev-pdc` `http://contract-manager:8888` értékkel indítja, a compose alapértéke üres). Ha üres, az aláírás és a `/_expire` 503-mal válaszol, a tárgyalás nem változik.
- `CONTRACT_CATALOG_KEY`: az `x-ptx-catalog-key` fejléc értéke; ugyanannak kell lennie, mint a szerződéskezelő `CATALOG_AUTHORIZATION_KEY` értékének. A stub soha nem írja ki, hibaüzenetbe sem teszi.
- `STUB_CONTRACT_VALIDITY_DAYS` (alap 30): a szerződés időablakának hossza napban.
- `STUB_CONTRACT_MAX_ACCESS` (alap 2, a `DEFAULT_MAX_ACCESS` konstans és a compose is ezt adja): legfeljebb ennyi adatcsere egy szerződéssel. A `0` és az üres érték (a stub saját olvasásában) kikapcsolja a korlátot; a compose az üres értéket az alapértékre cseréli, ott a `0` kapcsol ki. Negatív érték indításkor hibát ad.

## PDC felé néző útvonalak
A Prometheus-X Dataspace Connector (PDC) katalógusként ezt a stubot kérdezi. Hitelesítés nincs: az `appKey`-t és az `Authorization` fejlécet a stub figyelmen kívül hagyja.
- `POST /v1/participants/check` (`{appKey, endpoint}`): az a résztvevő, akinek a `dataspaceEndpoint`-ja sztring-egyenlőséggel (záró perjellel együtt) megegyezik az `endpoint`-tal → `{"dataspaceConnectorRegistered": true, "participant": …}`, különben 404. A két endpoint (`PDC_ENDPOINTS`) a `seed/build_seed.py`-ban van, és karakterre egyeznie kell az `infra/pdc` PDC-konfigurációjával.
- `GET /v1/catalog/{participants|serviceofferings|dataresources|softwareresources|ecosystems}/{id}`: önleírások `@context` és `@type` kulccsal. Az ajánlat `dataResources`, `softwareResources` és `providedBy` mezője URL (az `sd_url` építi, `self_description.py`), a régi `GET /v1/serviceofferings/{id}` továbbra is azonosítókat ad.
- A `representation` (`type`, `method` megtartva) a seedben a BME VIK adatforráson (`TAD_REPRESENTATION_URL`) és az UpskillCorp szoftverforráson (`INBOX_REPRESENTATION_URL`) van. A provider PDC `type == "REST"` esetén az adatforrás `url`-jéről GET-tel olvas, a consumer PDC a szoftverforrás `url`-jére POST-ol.

## A tárgyalás életciklusa
Az állapotnevek a nyílt forrású katalóguséi: `Requested` → `Authorized` → `SignatureReady` → `Signed`, vagy aláírás helyett `SignatureReady` → `Declined`. A `Declined` szerepel a nyílt forrású katalógus `ExchangeConfigurationNegotiationStatus` típusában, de ott egyetlen route sem állítja be. A tiszta függvények a `negotiation.py`-ban vannak, a szerződéskezelő kliense a `contract_client.py`-ban.
- `POST /v1/negotiation`: a stub eldönti, hogy az ügylet **cserélhető-e** (`exchangeability`, öt feltétel sorrendben: mindkét résztvevőnek van `dataspaceEndpoint` értéke; a szolgáltatói ajánlatnak van adatforrása, és mindegyiknek `REST` típusú `representation` mezője; a fogyasztói ajánlatnak van `REST` szoftverforrása; a szolgáltatói policyban van `use` engedély; van közös ökoszisztéma). Ha igen, a válasz `SignatureReady`, a `terms` mezőben a szerződésbe kerülő ODRL áll (`build_terms`: a `use` engedélyhez két `dateTime` megkötés, `gt` `validFrom` és `lt` `validUntil`, bekapcsolt korlátnál egy harmadik, a lekérésszám-korlát; a tiltások változatlanok). Ha nem, az állapot `Requested` marad, `exchangeable: false`, és a `notExchangeableReason` megnevezi az első hiányzó feltételt.
- **A szolgáltató szimulált.** Az `Authorized` lépést a stub teszi meg a szolgáltató nevében, célt nem értékel (a cél megfelelését a közvetítő Policy lépcsője már ellenőrizte). A `history` minden bejegyzése `{status, at, actor, simulated}`, ennél a lépésnél `simulated: true`. Aláíráskor a szolgáltató aláírása `"<legalName> (simulated)"`.
- **Lekérésszám-korlát (szimulált szolgáltatói feltétel).** A szimulált szolgáltató a feltételek közé teszi, hogy a szerződéssel legfeljebb `STUB_CONTRACT_MAX_ACCESS` csere engedett. A `terms.maxAccess` a korlát (kikapcsolva `null`), a `use` engedélyen pedig a Prometheus-X `rule-access-4` („Count”) szabály alakja áll: `{"leftOperand": "count", "operator": "lt", "rightOperand": <korlát>}` (`count_constraint`, ott a forrás is). A számlálót a szolgáltató PDC vezeti szerződésenként és erőforrásonként, a stub nem látja. A kimerült korlátú, de még érvényes szerződés tárgyalása ezért nyitott marad (`is_open`): ugyanarra az ügyletre új tárgyalás csak a lejárat (vagy a `/_expire`) után indulhat. Hogy a PDC az időablakkal és a tiltásokkal együtt is így értékeli, azt a `scripts/pdc_smoke.py lifecycle` méri.
- Ismétlődés: azonos szolgáltató, fogyasztó és két ajánlat mellett csak **nyitott** tárgyalás ad 409-et (`is_open`: `Requested`, `Authorized`, `SignatureReady`, vagy `Signed` még jövőbeli `terms.validUntil` értékkel). A 409 törzse a meglévő tárgyalás `_id`-ját viszi.
- `PUT /v1/negotiation/{id}/sign` (`{"party": "consumer", "signer": "<név>"}`, más `party`: 422): csak `SignatureReady` állapotban (különben 409). A stub megírja a szerződést (`POST {CONTRACT_MANAGER_URL}/contracts`, `contract_body`), és csak utána vált állapotot: ha a szerződéskezelő nincs beállítva vagy hibát ad, 503 jön, a tárgyalás változatlan. Siker esetén `Signed`, a `contract` a szerződés URL-je, az `exchange` pedig a csere három URL-je (`contract`, `purposeId`, `resourceId`). Ez a három URL az egyetlen forrás, a hívók innen olvassák.
- `PUT /v1/negotiation/{id}/decline` (ugyanaz a törzs, más `party`: 422): az ember megtagadja az aláírást. Csak `SignatureReady` állapotban (különben 409, ismeretlen azonosítóra 404). Az állapot `Declined` lesz, a `history` végére `consumer` szereplős `Declined` bejegyzés kerül, az elutasító neve a `declinedBy` mezőbe. A `signatures` üres marad, így a rekord nem néz ki aláírtnak; a `contract` és az `exchange` `null`. A szerződéskezelőt nem hívja, ezért üres `CONTRACT_MANAGER_URL` mellett is működik. A `Declined` tárgyalás nem nyitott (`is_open`), így ugyanarra az ügyletre azonnal új tárgyalás indulhat.
- `POST /_expire/{negotiationId}` (admin, a `/_reset` mintájára): `Signed` tárgyalásnál (különben 409) a szerződés időablakának végét egy órával a mostani idő elé teszi, a kezdete (`validFrom`) és a lekérésszám-korlát marad. Az ablak így üres: a vége a kezdete előtt és a múltban van, ezért a szolgáltató PDC a cserét elutasítja (`The policies can't be verified`). A módosítás: `PUT {CONTRACT_MANAGER_URL}/contracts/{id}` a két `serviceOfferings` elemmel, frissíti a `terms` mezőt, és `admin` szereplős `history` bejegyzést tesz (`note: "expired for demo"`). Hibánál 503, a tárgyalás változatlan. **Csak a demó elutasítási esetét és a füstteszt (`scripts/pdc_smoke.py lifecycle`) szolgálja**, a weboldalon nincs hozzá gomb. Lejárt szerződés mellett ugyanarra az ügyletre új tárgyalás indulhat.

## Tesztek
`uv run pytest -v` (TestClient, mini seed) · `uv run ruff check .` · `uv run mypy .`
