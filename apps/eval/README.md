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

Egyik parancs sincs még megvalósítva, mind a `not implemented` üzenettel és 2-es kilépési kóddal áll le:

- `formal`
- `validator`
- `ai-layer`
- `scenarios`
- `judge`
- `gates`
- `injection`
- `inputs`
- `summary`

## Árak és költségnapló

Az árak egyetlen helyen vannak: `apps/eval/prices.json` (USD millió tokenenként, az `as_of` és a `source` mező mondja meg, honnan és mikori). A költségnapló (`evalkit.ledger.CostLedger`) csak hozzáfűzött JSON-sorokból álló fájl. A fizetős parancsok a `results/ledger.jsonl` fájlt fogják használni, ezek még nincsenek kész. A napló mindig a fájlban lévő összegből számol, így újraindítás után is onnan folytatja. A keret és a tartalék alapértéke a `DEFAULT_BUDGET_USD` és a `DEFAULT_RESERVE_USD` konstans az `evalkit/ledger.py` fájlban. Fizetős munka csak akkor indul, ha a becsült költsége belefér a keret, a tartalék és az eddigi költés különbségébe.

Egy naplóra egyszerre csak egy fizetős folyamat futhat. A fizetős munka a `CostLedger.paid_session()` blokkban fut, amely kizárólagos zárfájlt tart (`<napló>.lock`, benne a folyamat azonosítója és az indulás ideje), és a blokk végén, hiba esetén is törli. Ha egy összeomlott folyamat után a zárfájl ott maradt, kézzel kell törölni, de csak miután meggyőződtél róla, hogy egyetlen fizetős parancs sem fut.
