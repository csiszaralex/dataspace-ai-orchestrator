# thesis — PTX AI Orchestrator monorepo

Diplomaterv scaffold: AI alapú adattér-orkesztrátor a Prometheus-X Catalog API fölé.

## Architektúra

```
┌──────────┐    ┌────────────────┐    ┌─────────────┐    ┌─────────────┐
│  web-ui  │───▶│  orchestrator  │───▶│  mcp-server │───▶│ Catalog API │
│ (Next.js)│    │ (Python+Claude)│    │   (TS+MCP)  │    │ VisionsTrust│
└──────────┘    └────────────────┘    └──────┬──────┘    │ (élő, RO)   │
   :3001              :8000                  │ :4000     └─────────────┘
                                             │           ┌─────────────┐
validator (:8100) <── validate_offering ─────┤           │ catalog-stub│
                                             └──(flag)──▶│   :8200     │
                                                         │ (--profile  │
                                                         │  stub, R/W) │
                                                         └─────────────┘
```

A `web-ui` Next.js API route-okon át hívja az `orchestrator`t: a hosszú futású pipeline
a `POST /jobs` + `GET /jobs/{id}` pollingon fut (nincs proxy-időkorlát), a jóváhagyott
lépések végrehajtása `POST /jobs/{id}/execute`. Az orchestrator Claude API + MCP klienst
használ; az MCP szerver Streamable HTTP-n fut, és a Catalog API-t eszközökként kínálja
(10 olvasó eszköz + `validate_offering`; a 3 író eszköz — `register_offering`,
`patch_quality_score`, `start_negotiation` — csak `CATALOG_WRITE_ENABLED=true` ÉS
stub-host mellett jelenik meg). A validátor visszaírása ugyanezt a kaput használja.

## Mappák

```
thesis/
├── apps/
│   ├── mcp-server/     ← TypeScript, MCP SDK, Streamable HTTP
│   ├── catalog-stub/   ← seedelt Catalog API (írás-út, kiértékelés)
│   ├── validator/      ← Python, szemantikus domain-validátor
│   ├── orchestrator/   ← Python, FastAPI, Claude + MCP client (uv)
│   └── web-ui/         ← Next.js (App Router) chat felület
├── packages/
│   └── shared-types/   ← (helyfoglaló későbbi közös típusoknak)
├── docker-compose.yml  ← a teljes stack futtatásához
├── Makefile            ← cross-language task runner
├── pnpm-workspace.yaml ← TS workspace-ek
└── .env.example        ← konfiguráció minta
```

## Indítás

### Előkészítés

```bash
cp .env.example .env
# töltsd ki: ANTHROPIC_API_KEY (és később CATALOG_API_URL)
```

A parancsok kétféleképp futtathatók:
- **pnpm script** (cross-platform, Windows is OK): `pnpm run <task>`
- **Makefile** (Unix / WSL / git-bash, vagy ha telepítve van `make` Windowsra)

### Függőségek telepítése

```bash
pnpm run install:all      # vagy: make install
```

### Helyi fejlesztés (külön-külön)

```bash
pnpm run dev:mcp          # mcp-server (4000)
pnpm run dev:orch         # orchestrator (8000)
pnpm run dev:web          # web-ui (3001)
```

### Teljes stack docker-compose-zal

```bash
pnpm run dev              # vagy: make dev
pnpm run down             # vagy: make down
```

Ezután:
- web UI: http://localhost:3001
- orchestrator: http://localhost:8000/health
- mcp-server: http://localhost:4000/health

### Stub-mód (írás-út és kiértékelés)

```bash
# .env: CATALOG_API_URL=http://catalog-stub:8200/v1, CATALOG_WRITE_ENABLED=true, PIPELINE_EXECUTE_ALLOWED=true
docker compose --profile stub up --build
curl -s localhost:8200/health          # seed-számlálók
curl -s -X POST localhost:8200/_reset  # seed visszaállítása
```
Az élő VisionsTrust-katalógus ellen a rendszer mindig csak olvas; az író eszközök csak stub-host mellett jelennek meg.

## Mit tud most

- `POST /chat` (szinkron) és `POST /jobs` + `GET /jobs/{id}` (háttérfutás, polling): 4-lépcsős mediátor pipeline (Decompose → Search → Policy → Compose), típusos `ChainProposal` + lépcsőnkénti `StageTrace`. A Policy lépcső az offering `dataResources` erőforrásait és magát a katalógus-bejegyzést is validáltatja (`validate_offering`, `catalogue_entry` szabály); `NO_SAMPLE`/`UNAVAILABLE` sosem zár ki. Régi egyfordulós ágens: `POST /chat/single-shot`.
- Mandátum + jóváhagyás: az ágens mandátuma (`ds4s:AgentMandate`, `AGENT_MANDATE_FILE`, alap `apps/orchestrator/mandate.json`) emberi jóváhagyást ír elő; a Compose `negotiation_plan` lépéseit a felhasználó hagyja jóvá (`POST /jobs/{id}/execute {approved_steps}`), a nem jóváhagyott lépés `skipped`, végrehajtás előtt a `validate_offering` újra lefut. Végrehajtás csak `PIPELINE_EXECUTE_ALLOWED=true` mellett.
- catalog-stub (`:8200`, `--profile stub`) seedelt katalógussal és `seed/expected.json` elvárt verdiktekkel; `POST /_reset` visszaállítja a seedet, `GET /health` rekordszámlálókat ad.
- Validátor: struktúra + SHACL + AI-réteg (Sonnet 5.5, `VALIDATOR_AI_ENABLED`), 7 profil (köztük `ds4s:CatalogueEntry`, `ds4s:UsageConditions`), `POST /validate/multi`, `POST /validate/{resourceId}` (`anonymized_extract` minta; minta nélkül `NO_SAMPLE`; stubon `qualityScore` + `qualityDeclaration` visszaírás), `POST /validate/offering/{id}` (bejegyzés + policyk), providernek szóló `feedback`; `uv run verify-shapes` formális önellenőrzés
- mcp-server: 10 olvasó eszköz + `validate_offering` (inline rekord / `resourceId` / `offeringId`) + 3 író eszköz a kapu mögött (részletek: `apps/mcp-server/README.md`)
- web-ui: lépcső-idővonal, jóváhagyó panel az execute-hoz, hibaszöveg megőrzése
- Modellek lépcsőnként: `ANTHROPIC_MODEL_DECOMPOSE|_SEARCH|_POLICY|_COMPOSE` (alap Fable 5.2 / Opus 5.5), refusal-fallback `LLM_SERVER_FALLBACK`; `MAX_TURNS`, `MAX_TOKENS`; időkorlátok: `MCP_TOOL_TIMEOUT` (s), `VALIDATOR_TIMEOUT_MS`, `CATALOG_TIMEOUT_MS`
- Tesztek: `pnpm test` (mcp-server + web-ui vitest, orchestrator + validator pytest, catalog-stub), `pnpm run verify:shapes`, `pnpm run lint`
- E2E két módban (`E2E_CATALOG_MODE=live|stub`, alap `live`):
  - `live`: `docker compose up --build`, majd `E2E=1 uv run pytest -m e2e -v` az `apps/validator`-ban és az `apps/orchestrator`-ban — élő VisionsTrust, csak olvasás
  - `stub`: `docker compose --profile stub up --build` és a stub-beállítások a `.env`-ben, majd `E2E=1 E2E_CATALOG_MODE=stub uv run pytest -m e2e -v` mindkét appban — seed-verdiktek, visszaírt `qualityDeclaration`, teljes pipeline kizárásokkal, jóváhagyott végrehajtás `/jobs`-on át
  - cél URL-ek: `E2E_VALIDATOR_URL`, `E2E_ORCHESTRATOR_URL`, `E2E_STUB_URL`; PowerShellben `$env:E2E='1'; uv run pytest -m e2e -v`
- Ismert korlát: az élő katalógus `DataResource`-ai nem hordoznak `anonymized_extract` mintát, ezért az élő adat-verdikt `NO_SAMPLE` marad (az érdemi verdiktek a stubon láthatók); az élő VisionsTrust ellen a rendszer sosem ír. A web-ui proxy-időkorlátja a pollinggal megoldott.

## Következő lépések

- Kiértékelés (eval) a stubon és a seed elvárt verdiktjein
