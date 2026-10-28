# @thesis/mcp-server

MCP szerver (Streamable HTTP, `POST /mcp`) a Prometheus-X Catalog API fölött. Kérésenként új
`McpServer` példány épül (`buildServer()`), mert az SDK egy példányt csak egy transporthoz enged.

## Eszközök

Olvasó (10): `ping`, `search_catalog`, `get_participant`, `list_participant_offerings`,
`get_service_offering`, `get_ecosystem`, `get_infrastructure_service`, `list_global_datatypes`,
`list_global_purposes`, `list_usecases`.

`validate_offering` a validátort hívja, három módban: inline `dataResource` rekord, `resourceId`
(katalógus DataResource) vagy `offeringId` (service offering bejegyzése + policyk,
`/validate/offering/{id}`).

Író (3, kapu mögött): `register_offering` (a `basedOnOfferingId` ajánlatból örökli a
policy/category/location mezőket; előtte `ds4s:CatalogueEntry` validáció, INVALID nem íródik be),
`patch_quality_score` (`agentQualityScore`/`agentScoredAt`/`agentScoreSource`; a validátor
qualityScore/qualityDeclaration mezőit nem írja felül), `start_negotiation`. Az argumentumok string-értékek is
lehetnek (a Compose `negotiation_plan` ilyet ad).

## Az író eszközök kapuja

`writeEnabled()` (`src/catalog-client.ts`): a `CATALOG_WRITE_ENABLED` igaz (`1`/`true`/`yes`/`on`)
ÉS a `CATALOG_API_URL` host-ja stub-host (`localhost`, `127.0.0.1`, `catalog-stub`). Különben a
3 író eszköz nem is regisztrálódik, így az élő VisionsTrust felé sosem érhető el. A validátor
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

## `/health`

`GET /health` → `{status, catalog_url, write_enabled}`.

## Tesztek

`pnpm --filter @thesis/mcp-server test` (vitest, hálózat nélkül). E2E-t az orchestrator és a
validator tesztjei fednek le (`E2E_CATALOG_MODE=live|stub`).
