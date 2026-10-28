# orchestrator

Python alapú AI orchestrator. FastAPI HTTP API-t ad, mögötte Claude API + MCP kliens.

## Helyi futtatás

```bash
uv sync
uv run uvicorn orchestrator.main:app --reload
```

## Endpoints

- `GET  /health` — `{ "status": "ok", "execute_allowed": false, "mandate": { mandateId, version, status, requiresHumanApproval, maxWritesPerRun } }`
- `POST /chat` — `{ "message": "...", "execute": false }` → `PipelineResponse` (`proposal`, `trace`, `mode`, `executed`, `reply`); lépcső-hibánál HTTP 502 ugyanezzel a sémával (`proposal: null`, részleges `trace`)
- `POST /chat/single-shot` — `{ "message": "..." }` → `{ "reply": "..." }` (az agentic loop)
- `POST /jobs` — `{ "message": "...", "execute": false, "mode": "4stage" }` → 202 `{ job_id, status }`; a futás a háttérben megy
- `GET  /jobs/{id}` — `JobView` az élő `StageTrace`-szel (404, ha ismeretlen)
- `POST /jobs/{id}/execute` — `{ "approved_steps": [0, 2] }` → `JobView`; 403 `PIPELINE_EXECUTE_ALLOWED` nélkül, 404 ismeretlen jobra, 409 ha nincs kész proposal, épp fut egy végrehajtás vagy már vannak végrehajtási eredmények, 502 (`JobView`-val) ha az execute lépcső elbukik — ilyenkor a job `done` marad (a proposal érvényes), a hibás `execute` rekord a trace-ben marad, és a végrehajtás újrapróbálható (az új rekord leváltja a korábbi eredmény nélküli `execute` rekordot)

## Pipeline

`stages/decompose.py` → `ChainSchema` · `stages/search.py` → `CandidatePool` (olvasó MCP-eszközök, rétegenkénti hurok, `MAX_TURNS`) · `stages/policy.py` → `ScoredCandidates` (`rules.py` + `validate_offering` az offering `dataResources` erőforrásaira, `resourceId`-vel; hidratálás `get_service_offering`-gel; `UNAVAILABLE`/`NO_SAMPLE`/`NO_RESOURCES` informatív) · `stages/compose.py` → `ChainProposal`. LLM-réteg: `llm.py` (`client.beta.messages.parse`, adaptív thinking, `fallbacks="default"`). Host-oldali futtatásnál: `MCP_SERVER_URL=http://localhost:4000/mcp`.

## Execute út (DS4Skills UC-16)

Végrehajtás csak akkor lehetséges, ha mind teljesül: (1) `PIPELINE_EXECUTE_ALLOWED=true`; (2) az mcp-server stub módban fut, így léteznek az író eszközök (`register_offering`, `patch_quality_score`, `start_negotiation`) — hiányukban a `run_execute` `StageError`-ral megáll; (3) az ágens mandátuma formálisan érvényes: az execute lépcső elején a `validate_offering {dataResource, profile: "ds4s:AgentMandate"}` hívás `VALID`/`VALID_WITH_WARNING` eredményt ad; (4) minden író lépés átmegy a determinisztikus mandátum-ellenőrzésen (`mandate.check_write`: `status`, érvényességi ablak, `prohibitedActions`, `allowedActions`, `maxWritesPerRun`); (5) ha `requiresHumanApproval`, a lépéseket ember hagyja jóvá (`POST /jobs/{id}/execute`); a `POST /chat` és `POST /jobs` `execute=true` ilyenkor csak rögzíti a jóváhagyás szükségességét.

A mandátum a `mandate.json` (a validátor `agent_mandate_valid.json` fixture-jének másolata); mezői: `mandateId`, `version`, `principal`, `agent`, `purpose`, `allowedActions`, `prohibitedActions`, `allowedCatalogueHosts`, `maxWritesPerRun`, `requiresHumanApproval`, `humanApprover`, `validFrom`, `validUntil`, `status`, `legalBasisReference`, `loggingDuty`. Az `allowedCatalogueHosts` és a `principal` ebben a verzióban deklaratív: a host-határt az mcp-server kapuja érvényesíti, a principal nincs a `consumerId`-hoz kötve. Más fájl az `AGENT_MANDATE_FILE` környezeti változóval adható meg. Az MCP-hívások időkorlátja: `MCP_TOOL_TIMEOUT`.

## Tesztek

`uv run pytest` (unit, fake LLM + fake MCP) · `E2E=1 uv run pytest -m e2e -v` a futó stack mellett (`docker compose up --build`); PowerShell: `$env:E2E='1'; uv run pytest -m e2e -v`.

E2E-módok: `E2E_CATALOG_MODE=live` (alap, élő VisionsTrust, csak olvasás) vagy `stub` (`docker compose --profile stub up --build`; `/jobs` + execute út a stubon): `E2E=1 E2E_CATALOG_MODE=stub uv run pytest -m e2e -v`.

`AGENT_MANDATE_FILE`: Docker alatt a fájlnak a konténerben kell lennie (bind-mount vagy image-be másolás), különben a kulcs csak host-oldali futtatásnál hat; üres érték esetén az alap `mandate.json` él.
