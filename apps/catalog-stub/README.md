# catalog-stub — in-memory katalógus a write-úthoz

Az élő VisionsTrust-katalógus **olvasó** válaszalakjait (`/v1/catalog/search`, `/v1/serviceofferings/{id}?populated=true`, `/v1/catalog/dataresources/{id}` …) és a nyílt forrású `catalog-api` **író** kontraktusait (`POST /v1/serviceofferings` → 201, `PATCH|PUT /v1/dataresources/{id}`, `POST /v1/negotiation` → `negotiationStatus: "Requested"`) tükrözi, `seed/seed.json`-ból. Minden állapot memóriában van; `POST /_reset` visszaállítja a seedet.

## Indítás
```
uv sync
uv run uvicorn catalog_stub.main:app --reload --port 8200
```
Compose-ban: `docker compose --profile stub up --build` és `CATALOG_API_URL=http://catalog-stub:8200/v1`.

## Env
`PORT` (8200) · `STUB_SEED_FILE` (alap `seed/seed.json`) · `STUB_BASE_URL` (alap `http://localhost:8200/v1`, az `@context` prefixe).

## Tesztek
`uv run pytest -v` (TestClient, mini seed) · `uv run ruff check .` · `uv run mypy .`
