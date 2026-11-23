# infra/pdc: valódi Prometheus-X komponensek a `pdc` compose-profilban

A `pdc` profil a valódi Prometheus-X Dataspace Connectort (PDC) és szerződéskezelőt futtatja a saját
szolgáltatásaink mellett. A katalógus szerepét a `catalog-stub` játssza (a `stub` profilból), ezért a
`pdc` profil mindig a `stub` profillal együtt indul. Minden a `thesis` hálón fut, a címek konténernevek.

| Szolgáltatás | Szerep | Hoszt-port | Kép |
|---|---|---|---|
| `catalog-stub` | katalógus a PDC-k és a szerződéskezelő felé (`stub` profil) | 8200 | `apps/catalog-stub` |
| `tad-api` | a szolgáltató adat-API-ja (`tad-scraper serve`) | 8400 | `apps/tad-scraper` |
| `consumer-inbox` | a fogyasztó fogadó végpontja | 8500 | `apps/consumer-inbox` |
| `pdc-mongodb` | a szerződéskezelő és a két PDC adatbázisa | nincs kivezetve | `mongo:9.0` |
| `contract-manager` | Prometheus-X szerződéskezelő | 8888 | `contract-manager.Dockerfile` |
| `provider-pdc` | a BME VIK PDC-je | 3333 | `connector.Dockerfile` |
| `consumer-pdc` | az UpskillCorp PDC-je | 3335 | `connector.Dockerfile` (ugyanaz a kép) |

A `pdc-mongodb` egy példány, három adatbázissal: `contract-manager`, `provider-pdc`, `consumer-pdc`.
Nevesített kötet nincs. A `stop` és a `start` megtartja az adatbázist, a `down` után a következő `up`
üres adatbázissal indul. A `mongo` kép névtelen kötetet hoz létre, ezt a `down -v` törli.

## Rögzített változatok

| Komponens | Forrás | Rögzítés |
|---|---|---|
| Dataspace Connector 1.11.0 | `Prometheus-X-association/dataspace-connector` | commit `639448a1c7bd6b6410721047ef308fae46bb760c` |
| Contract manager 2.4.0 | `Prometheus-X-association/contract-manager` | commit `fe4b4a2a77c3dac349c578bfb870eec7e3047e70` |
| `contract-agent` függőség | `Prometheus-X-association/contract-consent-agent` | címke `v1.0.0` |
| MongoDB | Docker Hub `mongo` | `9.0` (a sandbox mérései a 9.0.8-cal futottak) |

A két commit a `ptx-docker` sandbox megépített képeinek HEAD commitja, a korábbi mérések ezeken futottak.
A build mindhárom repót a GitHubról tölti le, és npm-csomagokat telepít, ezért az első build hosszú
(mérve 2026-11-23-án: 168 s).

## A három javítás és az okuk

A Dockerfile-ok a `ptx-docker` sandbox `images/provider-pdc/dockerfile` és `images/contract/dockerfile`
fájljának helyben javított változatát követik. A javítások:

1. **`node:22` a `node:lts` helyett.** A `node:lts` (Node 26) alatt a PDC JWT-függősége összeomlik.
2. **`pnpm@9.15.9` rögzítve.** A rögzítetlen, legújabb pnpm-mel a build elbukik.
3. **A `contract-agent` csomagolása a `contract-consent-agent` repó `v1.0.0` címkéjéből.** A függőség
   eredeti gazdája (gitpkg) megszűnt, ezért a Dockerfile `npm pack`-kel helyi tgz-t készít, és a
   `package.json` erre mutat (`npm pkg set dependencies.contract-agent=file:...`).

**Eltérés a sandboxtól:** a TypeScript-build mindkét képben a build idején fut, a sandbox induláskor
futtatja. A connector a `config.production.json` fájlt futáskor olvassa a `dist/src` mappából
(`src/libs/loaders/configuration.ts`, `getConfigFile`), ezért a fordításhoz nem kell. A
`connector-entrypoint.sh` induláskor környezeti változókból írja meg (`PDC_ENDPOINT`, `PDC_CATALOG_URI`,
`PDC_CONTRACT_URI`, `PDC_CONSENT_URI`, `PDC_SERVICE_KEY`, `PDC_SECRET_KEY`, `expressLimitSize` 25mb),
megvárja, hogy a katalógus válaszoljon (legfeljebb 60 s), és elindítja a connectort.

## A PDC-k beállításai

- Az `endpoint` (`PDC_ENDPOINT`) betűre egyezik a `catalog-stub` seedjének `PDC_ENDPOINTS` konstansával
  (`apps/catalog-stub/seed/build_seed.py`), záró perjellel együtt. A PDC pontos
  sztringegyezéssel veti össze a katalógus `dataspaceEndpoint` értékével. Ha az egyiket módosítod, a
  másikat is.
- `catalogUri`: `http://catalog-stub:8200/v1/`, `contractUri`: `http://contract-manager:8888/`.
- `consentUri`: `http://consent-manager.invalid/v1/`. A connector nem üres értéket kér, de a mi utunk nem
  használ hozzájáruláskezelőt; a `.invalid` név sosem oldódik fel.
- A PDC az első induláskor a beállításait a saját MongoDB-adatbázisába írja, és utána onnan olvassa.
  Kulcs- vagy címváltozás után ezért `down` kell (az adatbázis törlése), a `restart` nem elég.

## Helyi fejlesztői kulcsok

A `docker-compose.yml` minden kulcsnak `dev-...` alapértéket ad. Ezek csak ezen a helyi hálón érvényesek,
nem titkok. A nevek a `.env.example` fájlban vannak; üresen hagyva az alapérték érvényes. A kulcspárok:

- `CONSUMER_PDC_SERVICE_KEY`, `CONSUMER_PDC_SECRET_KEY`: a `consumer-pdc` belépési kulcsa, az
  `mcp-server` is ezt kapja.
- `PROVIDER_PDC_SERVICE_KEY`, `PROVIDER_PDC_SECRET_KEY`: a `provider-pdc` belépési kulcsa.
- `CONTRACT_CATALOG_KEY`: a szerződéskezelő `CATALOG_AUTHORIZATION_KEY` értéke és a stub
  `x-ptx-catalog-key` fejléce.
- `PDC_INTERNAL_JWT_SECRET`, `CONTRACT_MANAGER_AUTH_SECRET`, `CONTRACT_MANAGER_SESSION_SECRET`: a
  komponensek saját belső titkai.

## Indítás, füstteszt, leállítás

Előbb állítsd le a `ptx-docker` sandboxot: a 8888, 3333 és 3335 port azonos, a kettő egyszerre nem fut
(`docker ps` ne mutasson `ptx-` konténert).

Git Bash (vagy `make dev-pdc`, ez előtérben fut):

```bash
CATALOG_API_URL=http://catalog-stub:8200/v1 \
CATALOG_WRITE_ENABLED=true \
PIPELINE_EXECUTE_ALLOWED=true \
CONTRACT_MANAGER_URL=http://contract-manager:8888 \
CONSUMER_PDC_URL=http://consumer-pdc:3335 \
CONSUMER_INBOX_URL=http://consumer-inbox:8500 \
docker compose --profile stub --profile pdc up --build -d
```

PowerShell:

```powershell
$env:CATALOG_API_URL = "http://catalog-stub:8200/v1"
$env:CATALOG_WRITE_ENABLED = "true"
$env:PIPELINE_EXECUTE_ALLOWED = "true"
$env:CONTRACT_MANAGER_URL = "http://contract-manager:8888"
$env:CONSUMER_PDC_URL = "http://consumer-pdc:3335"
$env:CONSUMER_INBOX_URL = "http://consumer-inbox:8500"
docker compose --profile stub --profile pdc up --build -d
```

PowerShellben a hat változó az ablak bezárásáig beállítva marad. Ugyanabban az ablakban egy későbbi sima
`docker compose up` is a stubra mutatna, bekapcsolt írással. Utána nyiss új ablakot, vagy töröld őket:
`Remove-Item Env:CATALOG_API_URL, Env:CATALOG_WRITE_ENABLED, Env:PIPELINE_EXECUTE_ALLOWED, Env:CONTRACT_MANAGER_URL, Env:CONSUMER_PDC_URL, Env:CONSUMER_INBOX_URL`.

Füstteszt (a repó gyökeréből, futó stack mellett, csak standard könyvtár):

```bash
python scripts/pdc_smoke.py gate
```

Mért eredmény (2026-11-23, hideg indítás után, majd megismételve): kilépési kód 0, 1492 rekord,
5 887 998 bájt, a csere indítása 0,4 s, illetve 0,2 s.

A `gate` kézzel írt szerződést tesz a szerződéskezelőbe, a fogyasztói PDC-n elindítja a cserét, megvárja
a végét, és a `consumer-inbox`ban ellenőrzi az eredményt. Akkor sikeres, ha a cserén nincs `error`, és
legalább egy rekord megérkezett. A PDC állapota önmagában nem dönt: elutasított csere is
`IMPORT_SUCCESS` lesz, csak `error` mezővel. A portokat és a kulcsokat a
`docker compose ... config --format json` kimenetéből veszi, a `.env` fájlt nem olvassa, és kulcsot
nem ír ki. Hiba esetén kiírja a csere `error` mezőjét és az érintett szolgáltatások naplójának végét.

Leállítás (megtartja a konténereket és az adatbázist):

```bash
docker compose --profile stub --profile pdc stop
```

Teljes törlés (az adatbázissal és a névtelen kötetekkel együtt):

```bash
docker compose --profile stub --profile pdc down -v
```

## Mire figyelj induláskor

- `contract-manager`: `MongoDB connected`, majd `Server is running on port 8888.`
- `provider-pdc`, `consumer-pdc`: `connector-entrypoint: wrote ...`, majd
  `Server running on: http://localhost:3333` (illetve `3335`).
- A `catalog-stub` naplójában a két PDC indulásakor egy-egy `POST /v1/participants/check` sor jelenik
  meg 200-zal. Ha 404, a PDC `endpoint` értéke nem egyezik a seed `PDC_ENDPOINTS` konstansával.
