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

A `web-ui` egy Next.js API route-on keresztül hívja az `orchestrator` `/chat` végpontját.
Az orchestrator Claude API + MCP klienst használ; az MCP szerver Streamable HTTP-n
fut és a Catalog API REST végpontjait fogja eszközökként kínálni (jelenleg csak egy
`ping` eszköz a wiring-ellenőrzéshez).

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

## Mit tud most a scaffold

- A web UI elküld egy szöveges üzenetet az orchestratornak
- Modell: ANTHROPIC_MODEL (alap claude-opus-5), fordulólimit MAX_TURNS
- Az orchestrator Claude-tól kér választ, közben elérhető neki a `ping` MCP eszköz
- A `ping` visszaad egy timestamp-et + visszhangoz
- Tesztkérdés: *"Hívd meg a ping eszközt 'helló' üzenettel"* — ez végigfut a teljes stack-en

## Következő lépések

- `mcp-server`: valódi Catalog API eszközök (`search_offerings`, `get_participant`, `start_negotiation`, ...)
- `orchestrator`: streaming válasz, conversation history, többfordulós tool use
- `web-ui`: TanStack AI integráció (streaming chat, message state hook-okkal)
- Szemantikus réteg külön szolgáltatásként (embedding + vektoros keresés)
