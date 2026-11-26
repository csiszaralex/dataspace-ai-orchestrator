# consumer-inbox: a consumer résztvevő fogadó végpontja

A PDC adatcsere demó **consumer** oldali fogadó végpontja, az „UpskillCorp L&D dashboard” szoftver-erőforráshoz tartozik. A consumer PDC (Prometheus-X Dataspace Connector) az adatcsere végén ide POST-olja, amit a provider PDC-től kapott: siker esetén az adatot, megtagadás esetén egy rövid jelzőobjektumot (lásd lent). Minden állapot memóriában van, újraindításkor elvész.

## Mit küld a consumer PDC
- Fejlécek: `x-ptx-dataExchangeId` (a consumer PDC csere-azonosítója), `x-ptx-contractId`, `x-ptx-contractURL`, `x-ptx-incomingDataspaceConnectorURI`. Az app a `x-ptx-dataExchangeId` és a `x-ptx-contractURL` fejlécet használja.
- Siker esetén a törzs a provider adata, itt egy JSON tömb kb. 1492 kurzusrekorddal (kb. 5,9 MB). Az app semmilyen méretkorlátot nem állít, 25 MB fölötti törzset is elfogad.
- Ha a provider PDC szabályzati okból megtagadja a cserét, a consumer végpont akkor is kap egy POST-ot, `{"providerDataExchange": "<id>"}` törzzsel. Ezért nem tömb törzs esetén a `recordCount` `null`, a `sample` pedig `[]`.

## Összegzés és törzs szétválasztása
Az MCP szerver (`get_exchange_result`) **csak** a `GET /inbox/{id}` összegzést olvassa: darabszám, méret, három redukált mintasor. A 4-lépcsős úton ezt az orchestrator kódja kéri és teszi a futás nézetébe, modell nem olvassa; az egyfordulós ágens ezt az eszközt nem is látja. A cserélt adat maga soha nem mehet át az MCP szerveren, ezért a teljes törzs csak a külön `GET /inbox/{id}/body` útvonalon érhető el. Ezt egyik komponens és egyik smoke szkript sem hívja, kézi ellenőrzésre való.

## Útvonalak
| Útvonal | Leírás |
|---|---|
| `POST /inbox` | A nyers törzset eltárolja. `x-ptx-dataExchangeId` nélkül 400 (`{"message": "missing x-ptx-dataExchangeId header"}`). Azonos id-vel újra POST-olva a bejegyzés cserélődik és a legújabbnak számít. Válasz: `{"ok": true}` |
| `GET /inbox` | Összegzések, legújabb elöl |
| `GET /inbox/{id}` | Összegzés a törzs nélkül, ismeretlen id-re 404 |
| `GET /inbox/{id}/body` | A tárolt nyers törzs az eredeti content-type-pal, ismeretlen id-re 404 |
| `GET /health` | `{"status": "ok", "entries": <szám>}` |
| `POST /_reset` | Kiüríti a tárolót |

Az összegzés: `dataExchangeId`, `receivedAt` (ISO 8601 UTC), `contractUrl` (a `x-ptx-contractURL` fejléc vagy `""`), `recordCount` (JSON tömbnél a hossza, különben `null`), `byteSize` (a nyers törzs bájtjai), `sample` (a tömb első három eleme, az `INBOX_SAMPLE_FIELDS` mezőire szűkítve). Érvénytelen JSON törzset az app változtatás nélkül eltárol, ilyenkor `recordCount` `null` és `sample` `[]`. Ha egy mintaelem nem objektum, `{}` lesz, ha hiányzik egy mező, az kimarad.

## Indítás
```
uv sync
uv run uvicorn consumer_inbox.main:app --reload --port 8500
```

## Env
`PORT` (8500, csak a Docker image ENV-je, az uvicorn parancs portja fix 8500) · `INBOX_MAX_ENTRIES` (20, ennél több bejegyzésnél a legrégebbi törlődik) · `INBOX_SAMPLE_FIELDS` (alap `courseCode,courseName`, vesszővel elválasztva). A beállításokat az app létrehozáskor (`create_app()`) olvassa, nem importáláskor.

## Tesztek
`uv run pytest -q` (TestClient, hálózat nélkül) · `uv run ruff check .` · `uv run mypy .`
