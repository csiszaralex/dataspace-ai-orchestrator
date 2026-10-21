# thesis — PTX AI Orchestrator monorepo

Diplomaterv scaffold: AI alapú adattér-orkesztrátor a Prometheus-X Catalog API fölé.

## Architektúra

```
┌──────────┐    ┌────────────────┐    ┌─────────────┐    ┌─────────────┐
│  web-ui  │───▶│  orchestrator  │───▶│  mcp-server │───▶│ Catalog API │
│ (Next.js)│    │ (Python+Claude)│    │   (TS+MCP)  │    │   (külső)   │
└──────────┘    └────────────────┘    └─────────────┘    └─────────────┘
   :3001              :8000                 :4000          .env-ből
```

validator (:8100) ← mcp-server validate_offering ← orchestrator

A `web-ui` egy Next.js API route-on keresztül hívja az `orchestrator` `/chat` végpontját.
Az orchestrator Claude API + MCP klienst használ; az MCP szerver Streamable HTTP-n
fut és a Catalog API REST végpontjait fogja eszközökként kínálni (jelenleg 10 olvasó
katalógus-eszközt és a `validate_offering` eszközt kínálja).

## Mappák

```
thesis/
├── apps/
│   ├── mcp-server/     ← TypeScript, MCP SDK, Streamable HTTP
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

- `POST /chat`: 4-lépcsős mediátor pipeline (Decompose → Search → Policy → Compose), típusos `ChainProposal` + lépcsőnkénti `StageTrace` (LLM-hívások, tool-hívások, fallback-jelzés); a Policy lépcső az offering `dataResources` erőforrásait validáltatja a `validate_offering` eszközön át (`resourceId`); `NO_SAMPLE`/`UNAVAILABLE` sosem zár ki. A régi egyfordulós ágens: `POST /chat/single-shot`.
- Modellek lépcsőnként: `ANTHROPIC_MODEL_DECOMPOSE|_SEARCH|_POLICY|_COMPOSE` (alap Fable 5.1 / Opus 5), refusal-fallback `LLM_SERVER_FALLBACK`
- 10 valós Catalog API olvasó eszköz + `validate_offering` (inline rekord vagy katalógus `resourceId` → a validátor `/validate/{id}`-je)
- Validátor: struktúra + SHACL + AI-réteg (Sonnet 5, `VALIDATOR_AI_ENABLED`), 3 profil (`edu:CourseGradeRecord`, `edu:EnrollmentRecord`, `pii:PersonalDataRecord`), `POST /validate/multi` (best-match profil-felismerés), `POST /validate/{resourceId}` (a katalógus-erőforrás `anonymized_extract` mintáját validálja, minta nélkül `NO_SAMPLE`), providernek szóló `feedback`; `uv run verify-shapes` formális önellenőrzés mindhárom profilra
- Tesztek: `pnpm test` (mcp-server vitest, orchestrator + validator pytest); E2E: `E2E=1 uv run pytest -m e2e` az orchestratorban futó stack mellett (a cél URL `E2E_ORCHESTRATOR_URL`-lel írható felül, alap `http://localhost:8000`)
- Single-shot ágens modellje: `ANTHROPIC_MODEL` (alap claude-opus-5); a pipeline lépcsői külön kulcsokból olvasnak. `MAX_TURNS` (Search-hurok rétegenként + single-shot), `MAX_TOKENS` — a gyökér .env-ből
- E2E PowerShellből: `$env:E2E='1'; uv run pytest -m e2e -v` (Git Bash: `E2E=1 uv run pytest -m e2e -v`)
- Ismert korlát: a web-ui a 4-lépcsős választ `reply`-ként mutatja; 502 esetén a hibaszöveg elvész (`{error}`), és a Next.js proxy 300 s-os fetch-időkorlátja hosszú futásnál lejárhat.

## Következő lépések

- catalog-stub, write-eszközök, web-ui idővonal
