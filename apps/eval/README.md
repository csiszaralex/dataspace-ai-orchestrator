# eval (`evalkit`)

A dolgozat kiértékelő harnessa. Folyamaton belül importálja az orchestratort, a validátort és a TAD scrapert, és belőlük méri a dolgozat kiértékelő fejezetének blokkjait. Minden modellhívás egy közös költségnaplóba kerül, amely nem indít el olyan munkát, amelyre a keret már nem elég.

## Tesztek

```sh
cd apps/eval
uv sync
uv run pytest -q
uv run ruff check .
uv run mypy .
```

A repó gyökeréből: `pnpm run test:eval` és `pnpm run lint:eval`. A tesztek nem hívnak modellt és nem használnak hálózatot.

## Parancsok

A belépési pont a `thesis-eval` (`uv run thesis-eval <parancs>`). Közös kapcsolók: `--paid` (modellhívás csak ezzel engedélyezett), `--budget-usd` (alapértéke 50), `--results-dir` (alapértéke az `apps/eval/results`, az app könyvtárához képest, nem az aktuális könyvtárhoz).

A `formal` kivételével egyik parancs sincs még megvalósítva, ezek a `not implemented` üzenettel és 2-es kilépési kóddal állnak le:

- `validator`
- `ai-layer`
- `scenarios`
- `judge`
- `gates`
- `injection`
- `inputs`
- `summary`

### `formal`

Az A blokk: a validátor SHACL-alakzatainak formális verifikációja (`validator.verify_shapes`, három szint: meta-SHACL, kielégíthetőség, illesztés az ontológiához). Először minden regisztrált profilt lefuttat mutálatlanul (A1), majd minden alakzatfájlba egyenként egy hibát visz be (`evalkit/shape_mutation.py`, az operátorok és a szintjük ott vannak rögzítve), és megmondja, hogy a hibáért felelős szint elkapta-e. A mutáns várt szintje az operátor szintje, nem a verifikátor válasza. A pontszámot az előre rögzített hibaosztályok adják (`in_scope=True`). Az `in_scope=False` operátorok két további kielégíthetetlen kényszert visznek be (üres `sh:in`, a felsorolás egyik elemére sem illő `sh:pattern`). Ezek külön táblába kerülnek, és nem számítanak a pontszámba.

```sh
uv run thesis-eval formal
```

Nem hív modellt, offline fut, néhány percig tart (mutánsonként egy meta-SHACL futás, a mért futások 2,5 és 5 perc között voltak). Kimenet a `results/formal/` alatt: `rows.jsonl` és `summary.md`, mindkettő bájtra azonos újrafuttatáskor (nincs időbélyeg), és minden futás felülírja az előzőt. Nem nulla kilépési kód, ha egy mutálatlan profil megbukik valamelyik szinten (ekkor mutációs pontszám nem készül), vagy ha egy ellenőrzés hibával állt le.

Előzmény: az első mérésben (a `chore(eval): record the results of the formal verification block` commit eredményfájljai) a kielégíthetőségi szint a két pontszámon kívüli operátor 18 mutánsából egyet sem fogott meg, így a szint összesen 73 mutánsból 55 darabot jelzett (75,3%). Ez vezetett a `validator.verify_shapes.check_satisfiability` felsorolás-ellenőrzéséhez. Az újramérésben a szint mind a 18 mutánst megfogja (73-ból 73). A bővítés a két operátor ismeretében készült, ezért az utólagos arány a hiány megszűnését mutatja, nem független mérés.

## Árak és költségnapló

Az árak egyetlen helyen vannak: `apps/eval/prices.json` (USD millió tokenenként, az `as_of` és a `source` mező mondja meg, honnan és mikori). A költségnapló (`evalkit.ledger.CostLedger`) csak hozzáfűzött JSON-sorokból álló fájl. A fizetős parancsok a `results/ledger.jsonl` fájlt fogják használni, ezek még nincsenek kész. A napló mindig a fájlban lévő összegből számol, így újraindítás után is onnan folytatja. A keret és a tartalék alapértéke a `DEFAULT_BUDGET_USD` és a `DEFAULT_RESERVE_USD` konstans az `evalkit/ledger.py` fájlban. Fizetős munka csak akkor indul, ha a becsült költsége belefér a keret, a tartalék és az eddigi költés különbségébe.

Egy naplóra egyszerre csak egy fizetős folyamat futhat. A fizetős munka a `CostLedger.paid_session()` blokkban fut, amely kizárólagos zárfájlt tart (`<napló>.lock`, benne a folyamat azonosítója és az indulás ideje), és a blokk végén, hiba esetén is törli. Ha egy összeomlott folyamat után a zárfájl ott maradt, kézzel kell törölni, de csak miután meggyőződtél róla, hogy egyetlen fizetős parancs sem fut.
