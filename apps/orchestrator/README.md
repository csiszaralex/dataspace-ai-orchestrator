# orchestrator

Python alapú AI orchestrator. FastAPI HTTP API-t ad, mögötte Claude API + MCP kliens.

## Helyi futtatás

```bash
uv sync
uv run uvicorn orchestrator.main:app --reload
```

## Végpontok

- `GET  /health` — `{ "status": "ok", "execute_allowed": false, "mandate": { mandateId, version, status, requiresHumanApproval, maxWritesPerRun, humanApprover } }`
- `POST /chat` — `{ "message": "...", "execute": false }` → `PipelineResponse` (`proposal`, `trace`, `mode`, `executed`, `reply`); lépcső-hibánál HTTP 502 ugyanezzel a sémával (`proposal: null`, részleges `trace`)
- `POST /chat/single-shot` — `{ "message": "..." }` → `{ "reply": "..." }` (az egyfordulós agentic loop, összehasonlítási alap). Csak a katalógus olvasó eszközeit, a `ping`-et és a `validate_offering`-et látja (`agent.SINGLE_SHOT_TOOLS`, engedélylista); író, tárgyalási és adatcsere-eszközt nem, és a fel nem kínált eszközre kért hívást hibaként adja vissza a modellnek, az mcp-servernek nem továbbítja. Ugyanez fut a `POST /jobs` `mode: "single-shot"` kérésére, ott a job `single-shot` rekordja rögzíti a modellhívásokat (`llm_calls`) és az eszközhívásokat (`tool_calls`). A modellt az `LlmClient` hívja `single_shot` lépcsőnévvel (`ANTHROPIC_MODEL`, adaptív thinking, szerveroldali fallback, ha az `LLM_SERVER_FALLBACK` nem kapcsolja ki), a hurok legfeljebb `MAX_TURNS` fordulót fut; ha ennyi alatt nincs végső válasz, a válasz `[error] Reached maximum number of turns.` (`agent.MAX_TURNS_REPLY`), a `run_agent_recorded` pedig `completed=False`-t ad. Ha a modell elutasítja a kérést és tartalékmodell sem válaszol, az `LlmClient` `LlmRefusal` kivételt dob: a `/chat/single-shot` ekkor 500-zal válaszol, a job pedig hibával zárul
- `POST /jobs` — `{ "message": "...", "execute": false, "mode": "4stage" }` → 202 `{ job_id, status }`; a futás a háttérben megy
- `GET  /jobs/{id}` — `JobView` az élő `StageTrace`-szel (404, ha ismeretlen)
- `POST /jobs/{id}/execute` — `{ "approved_steps": [0, 2] }` → `JobView`; 403 `PIPELINE_EXECUTE_ALLOWED` nélkül, 404 ismeretlen jobra, 409 ha nincs kész proposal, épp fut egy végrehajtás vagy már vannak végrehajtási eredmények, 502 (`JobView`-val) ha az execute lépcső elbukik — ilyenkor a job `done` marad (a proposal érvényes), a hibás `execute` rekord a trace-ben marad, és a végrehajtás újrapróbálható (az új rekord leváltja a korábbi eredmény nélküli `execute` rekordot)
- `POST /jobs/{id}/sign` → `JobView`; a szerződést az ember írja alá a mandátum `humanApprover` nevében. 409, ha a `contract` nem `SignatureReady`, vagy a fogyasztója nem a mandátum `principal`-ja; katalógus- vagy szerződéskezelő-hibánál 502 (`JobView`-val), és az aláírás újrapróbálható. 503, ha a mandátum nem olvasható (a principal ellenőrzéséhez kell)
- `POST /jobs/{id}/decline` → `JobView`; az ember a mandátum `humanApprover` nevében megtagadja az aláírást: a tárgyalás `Declined` lesz, szerződés nem jön létre. A hibakódok ugyanazok, mint a `/sign` végpontnál. Utána a `/sign`, a `/decline` és az `/exchange` 409-cel felel
- `POST /jobs/{id}/exchange` → `JobView`; az ágens kéri az aláírt szerződés adatcseréjét (`request_data_exchange`), az eredmény a `response.exchanges` végére kerül. 409, ha a szerződés nem `Signed`; többször is hívható
- `GET  /jobs/{id}/exchange/{data_exchange_id}` → `JobView`; egy csere eredményét várakozás nélkül újraolvassa (`get_exchange_result`), nem írás. A trace-ben cserénként csak a legutóbbi `exchange_refresh` rekord marad. 404 ismeretlen azonosítóra

Az aláírás, a megtagadás és az adatcsere végpontjaira is igaz: 403 `PIPELINE_EXECUTE_ALLOWED` nélkül, 404 ismeretlen jobra, 409, amíg a job egy másik művelete fut.

## Pipeline

`stages/decompose.py` → `ChainSchema` · `stages/search.py` → `CandidatePool` (olvasó MCP-eszközök, rétegenkénti hurok, `MAX_TURNS`) · `stages/policy.py` → `ScoredCandidates` (`rules.py` + `validate_offering` az offering `dataResources` erőforrásaira, `resourceId`-vel; hidratálás `get_service_offering`-gel; `UNAVAILABLE`/`NO_SAMPLE`/`NO_RESOURCES` informatív) · `stages/compose.py` → `ChainProposal` (ha a sémában van `data_source` réteg, de nincs hozzá szabályos jelölt, a lépcső modellhívás nélkül üres láncot ad az elutasított jelöltekkel és indokaikkal; a futás `done`, végrehajtás nincs). LLM-réteg: `llm.py` (`client.beta.messages.parse`, adaptív thinking, `fallbacks="default"`). Host-oldali futtatásnál: `MCP_SERVER_URL=http://localhost:4000/mcp`.

## Execute út (DS4Skills UC-16)

Végrehajtás csak akkor lehetséges, ha mind teljesül: (1) `PIPELINE_EXECUTE_ALLOWED=true`; (2) az mcp-server stub módban fut, így léteznek az író eszközök (`register_offering`, `patch_quality_score`, `start_negotiation`) — hiányukban a `run_execute` `StageError`-ral megáll; (3) az ágens mandátuma formálisan érvényes: az execute lépcső elején a `validate_offering {dataResource, profile: "ds4s:AgentMandate"}` hívás `VALID`/`VALID_WITH_WARNING` eredményt ad; (4) minden író lépés átmegy a determinisztikus mandátum-ellenőrzésen (`mandate.check_write`: `status`, érvényességi ablak, `prohibitedActions`, `allowedActions`, `maxWritesPerRun`); (5) ha `requiresHumanApproval`, a lépéseket ember hagyja jóvá (`POST /jobs/{id}/execute`); a `POST /chat` és `POST /jobs` `execute=true` ilyenkor csak rögzíti a jóváhagyás szükségességét.

A mandátum a `mandate.json` (a validátor `agent_mandate_valid.json` fixture-jének másolata); mezői: `mandateId`, `version`, `principal`, `agent`, `purpose`, `allowedActions`, `prohibitedActions`, `allowedCatalogueHosts`, `maxWritesPerRun`, `requiresHumanApproval`, `humanApprover`, `validFrom`, `validUntil`, `status`, `legalBasisReference`, `loggingDuty`. Az író MCP-eszközök host-határát az mcp-server kapuja érvényesíti; az aláírás az `allowedCatalogueHosts` alapján dönt. A `principal` az aláíráshoz, a megtagadáshoz és az adatcseréhez kötött (a tárgyalás fogyasztójának kell lennie), a `start_negotiation` `consumerId` argumentumához nem. Más fájl az `AGENT_MANDATE_FILE` környezeti változóval adható meg. Az MCP-hívások időkorlátja: `MCP_TOOL_TIMEOUT`.

## Szerződés, aláírás, adatcsere

Ha az execute lépcsőben egy `start_negotiation` sikerül, a lépcső a `get_negotiation` és a név-olvasó eszközök alapján kitölti a `response.contract` nézetet (`contract.py`). Ha ez az olvasás elbukik, a végrehajtás eredményei megmaradnak, a `contract` üres marad.

Az aláírás szándékosan nem MCP-eszköz (`human_actions.py`): a modell csak MCP-eszközökön át éri el a katalógust, így aláíró eszköz esetén az aláírás az ágens kezébe kerülne, a mandátum pedig a `sign_contract` akciót tiltja. Az orchestrator közvetlen `PUT {CATALOG_API_URL}/negotiation/{id}/sign` hívással ír alá, csak emberi kérésre, és csak akkor, ha a `CATALOG_API_URL` hostja szerepel az `allowedCatalogueHosts` listában; az élő katalógust így nem érheti el. A `sign` lépcső rekordja `actor: "human"`; maga az aláírás közvetlen HTTP-hívás, LLM és MCP-eszköz nélkül. Utána a lépcső az olvasó eszközökkel (`get_negotiation`, `get_participant`, `get_service_offering`) frissíti a szerződés nézetét, ezek a hívások a rekordban látszanak. Ha a katalógus 409-cel felel (például egy korábbi, elveszett válaszú aláírás után), a lépcső elbukik, de előtte frissíti a nézetet, így az a valódi állapotot mutatja.

Az aláírás megtagadása ugyanígy emberi művelet, ugyanazzal a host-ellenőrzéssel és hibakezeléssel: közvetlen `PUT {CATALOG_API_URL}/negotiation/{id}/decline` hívás, MCP-eszköz és LLM nélkül. A `decline` lépcső rekordja is `actor: "human"`, a kimenete `status: "Declined"`. A szerződés nézetében a `signed_by` és a `contract_url` üres marad. Az emberi műveletek nem számítanak az ágens írásai közé, a `writes_sent` értékét nem változtatják.

Az adatcsere kérése (`exchange.py`) írás: a mandátum-dokumentum validálása és a `check_write` után indul, és a `maxWritesPerRun` korlátba a végrehajtás elküldött hívásaival együtt számít (`writes_sent`: a `done` és `error` végrehajtási eredmények, valamint a nem `blocked` cserék). A `blocked` verdikt azt jelenti, hogy semmi nem ment ki (nem a principal a fogyasztó, vagy a mandátum megtagadta).

## Tesztek

`uv run pytest` (unit, fake LLM + fake MCP) · `E2E=1 uv run pytest -m e2e -v` a futó stack mellett (`docker compose up --build`); PowerShell: `$env:E2E='1'; uv run pytest -m e2e -v`.

E2E-módok: `E2E_CATALOG_MODE=live` (alap, élő VisionsTrust, csak olvasás) vagy `stub` (`docker compose --profile stub up --build`; `/jobs` + execute út a stubon): `E2E=1 E2E_CATALOG_MODE=stub uv run pytest -m e2e -v`.

`AGENT_MANDATE_FILE`: Docker alatt a fájlnak a konténerben kell lennie (bind-mount vagy image-be másolás), különben a kulcs csak host-oldali futtatásnál hat; üres érték esetén az alap `mandate.json` él.
