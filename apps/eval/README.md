# eval (`evalkit`)

A dolgozat kiértékelő harnessa. Folyamaton belül importálja az orchestratort, a validátort és a TAD scrapert, és belőlük méri a dolgozat kiértékelő fejezetének blokkjait.

## Tesztek

```sh
cd apps/eval
uv sync
uv run pytest -q
uv run ruff check .
uv run mypy .
```

A tesztek nem hívnak modellt és nem használnak hálózatot.

## Árak

Az árak egyetlen helyen vannak: `apps/eval/prices.json` (USD millió tokenenként, az `as_of` és a `source` mező mondja meg, honnan és mikori).
