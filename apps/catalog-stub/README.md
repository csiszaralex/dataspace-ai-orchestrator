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

## PDC felé néző útvonalak
A Prometheus-X Dataspace Connector (PDC) katalógusként ezt a stubot kérdezi. Hitelesítés nincs: az `appKey`-t és az `Authorization` fejlécet a stub figyelmen kívül hagyja.
- `POST /v1/participants/check` (`{appKey, endpoint}`): az a résztvevő, akinek a `dataspaceEndpoint`-ja sztring-egyenlőséggel (záró perjellel együtt) megegyezik az `endpoint`-tal → `{"dataspaceConnectorRegistered": true, "participant": …}`, különben 404. A két endpoint (`PDC_ENDPOINTS`) a `seed/build_seed.py`-ban van, és karakterre egyeznie kell az `infra/pdc` PDC-konfigurációjával.
- `GET /v1/catalog/{participants|serviceofferings|dataresources|softwareresources|ecosystems}/{id}`: önleírások `@context` és `@type` kulccsal. Az ajánlat `dataResources`, `softwareResources` és `providedBy` mezője URL (az `sd_url` építi, `self_description.py`), a régi `GET /v1/serviceofferings/{id}` továbbra is azonosítókat ad.
- A `representation` (`type`, `method` megtartva) a seedben a BME VIK adatforráson (`TAD_REPRESENTATION_URL`) és az UpskillCorp szoftverforráson (`INBOX_REPRESENTATION_URL`) van. A provider PDC `type == "REST"` esetén az adatforrás `url`-jéről GET-tel olvas, a consumer PDC a szoftverforrás `url`-jére POST-ol.

## Tesztek
`uv run pytest -v` (TestClient, mini seed) · `uv run ruff check .` · `uv run mypy .`
