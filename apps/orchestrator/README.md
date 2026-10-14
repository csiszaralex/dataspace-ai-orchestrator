# orchestrator

Python alapú AI orchestrator. FastAPI HTTP API-t ad, mögötte Claude API + MCP kliens.

## Helyi futtatás

```bash
uv sync
uv run uvicorn orchestrator.main:app --reload
```

## Endpoints

- `GET  /health` — `{ "status": "ok", "execute_allowed": false }`
- `POST /chat` — `{ "message": "...", "execute": false }` → `PipelineResponse` (`proposal`, `trace`, `mode`, `executed`, `reply`); lépcső-hibánál HTTP 502 ugyanezzel a sémával (`proposal: null`, részleges `trace`)
- `POST /chat/single-shot` — `{ "message": "..." }` → `{ "reply": "..." }` (az agentic loop)

## Pipeline

`stages/decompose.py` → `ChainSchema` · `stages/search.py` → `CandidatePool` (olvasó MCP-eszközök, rétegenkénti hurok, `MAX_TURNS`) · `stages/policy.py` → `ScoredCandidates` (`rules.py` + `validate_offering` az offering `dataResources` erőforrásaira, `resourceId`-vel; hidratálás `get_service_offering`-gel; `UNAVAILABLE`/`NO_SAMPLE`/`NO_RESOURCES` informatív) · `stages/compose.py` → `ChainProposal`. LLM-réteg: `llm.py` (`client.beta.messages.parse`, adaptív thinking, `fallbacks="default"`). Host-oldali futtatásnál: `MCP_SERVER_URL=http://localhost:4000/mcp`.

## Tesztek

`uv run pytest` (unit, fake LLM + fake MCP) · `E2E=1 uv run pytest -m e2e -v` a futó stack mellett (`docker compose up --build`); PowerShell: `$env:E2E='1'; uv run pytest -m e2e -v`.
