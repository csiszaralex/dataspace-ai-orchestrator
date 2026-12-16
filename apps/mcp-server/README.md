# @thesis/mcp-server

MCP szerver (Streamable HTTP, `POST /mcp`) a Prometheus-X Catalog API fölött. Kérésenként új
`McpServer` példány épül (`buildServer()`), mert az SDK egy példányt csak egy transporthoz enged.

## Indítás

A repó gyökeréből: `pnpm run dev:mcp` (`tsx watch`, alapból a 4000-es porton). A változók az „Env”
részben állnak.

## Eszközök

Olvasó (11): `ping`, `search_catalog`, `get_participant`, `list_participant_offerings`,
`get_service_offering`, `get_ecosystem`, `get_infrastructure_service`, `list_global_datatypes`,
`list_global_purposes`, `list_usecases`, `get_negotiation`.

`validate_offering` a validátort hívja, három módban: inline `dataResource` rekord, `resourceId`
(katalógus DataResource) vagy `offeringId` (service offering bejegyzése + policyk,
`/validate/offering/{id}`).

Író eszközök (`WRITE_TOOLS`, `src/server.ts`), mind az író kapu mögött. A katalógust írók:
`register_offering` (a `basedOnOfferingId` ajánlatból örökli a
policy/category/location mezőket; előtte `ds4s:CatalogueEntry` validáció, INVALID nem íródik be),
`patch_quality_score` (`agentQualityScore`/`agentScoredAt`/`agentScoreSource`; a validátor
qualityScore/qualityDeclaration mezőit nem írja felül), `start_negotiation` (csereképes ajánlatnál
`SignatureReady` az eredmény; a `consumerOfferingId` elhagyásakor a consumer egyetlen
szoftvererőforrásos ajánlata kerül be; nyitott duplikátumnál a meglévő rekordot adja vissza
`reused: true` jelzéssel). Az argumentumok string-értékek is lehetnek (a Compose `negotiation_plan` ilyet ad).
A `request_data_exchange` is író eszköz, a PDC-változókat is igényli (lásd lent).

## Adatcsere eszközei

A két valódi PDC közti adatcserét a fogyasztói PDC indítja; az adat nem halad át az MCP szerveren,
és a szerződést az ügynök sosem írja alá (nincs `sign_contract` eszköz).

- `request_data_exchange {negotiationId}` (író kapu ÉS PDC-változók): egy `Signed` tárgyalás
  `exchange` mezőjének három URL-jével elindítja a cserét. Hibák: `negotiation-not-signed`,
  `pdc-rejected`, `pdc-unreachable`.
- `get_exchange_result {dataExchangeId, waitSeconds?}` (PDC-változók): `verdict`
  (`delivered`, `denied`, `failed`, `pending`), `pdcStatus`, `reason`, `recordCount`, `byteSize`,
  `sample`. Pending esetén 2 másodpercenként újra olvas, legfeljebb `waitSeconds` ideig (alap 20,
  0 és 60 közé szorítva). Csak az inbox összegzését (`/inbox/{id}`) kéri, a teljes törzset soha.
  Az ítélet szabályai a `verdictOf` függvényben vannak (`src/pdc-client.ts`); a sikert nem a PDC
  állapota dönti el, mert az elutasított csere is `IMPORT_SUCCESS`.

A PDC-változók: `pdcConfigured()` igaz, ha a `CONSUMER_PDC_URL` hosztja `consumer-pdc`, `localhost`
vagy `127.0.0.1`, és a `CONSUMER_PDC_SERVICE_KEY`, `CONSUMER_PDC_SECRET_KEY`, `CONSUMER_INBOX_URL`
mind meg van adva. A kulcsok és a bejelentkezési token nem kerülnek eszközválaszba, hibaüzenetbe
vagy naplóba.

## Az író eszközök kapuja

`writeEnabled()` (`src/catalog-client.ts`): a `CATALOG_WRITE_ENABLED` igaz (`1`/`true`/`yes`/`on`)
ÉS a `CATALOG_API_URL` host-ja stub-host (`localhost`, `127.0.0.1`, `catalog-stub`). Különben a
író eszközök nem is regisztrálódnak, így az élő VisionsTrust felé sosem érhető el. A validátor
visszaírása ugyanezt a szabályt használja.

## Env

| Kulcs | Alap | Jelentés |
|---|---|---|
| `PORT` | 4000 | HTTP port (compose-ban az `MCP_SERVER_PORT`-ból) |
| `CATALOG_API_URL` | `https://api.visionstrust.com/v1` | katalógus (élő vagy stub) |
| `CATALOG_API_TOKEN` | | opcionális Bearer token |
| `VALIDATOR_URL` | `http://localhost:8100` | validátor (compose-ban `http://validator:8100`) |
| `CATALOG_WRITE_ENABLED` | false | író eszközök kapuja |
| `VALIDATOR_TIMEOUT_MS` | 120000 | validátor-hívás időkorlátja |
| `CATALOG_TIMEOUT_MS` | 30000 | katalógus-hívás időkorlátja |
| `CONSUMER_PDC_URL` | | fogyasztói PDC alapcíme |
| `CONSUMER_PDC_SERVICE_KEY`, `CONSUMER_PDC_SECRET_KEY` | | a fogyasztói PDC belépési kulcsai |
| `CONSUMER_INBOX_URL` | | a consumer-inbox címe |
| `PDC_TIMEOUT_MS` | 45000 | a csere indításának időkorlátja (a PDC akár 30 s-ig blokkol) |

## `/health`

`GET /health` → `{status, catalog_url, write_enabled}`.

## Tesztek

`pnpm --filter @thesis/mcp-server test` (vitest, hálózat nélkül). E2E-t az orchestrator és a
validator tesztjei fednek le (`E2E_CATALOG_MODE=live|stub`).
