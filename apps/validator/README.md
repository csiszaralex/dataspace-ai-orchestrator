# validator — szemantikus domain-validátor

A `thesis/` monorepo része. 3 réteg: strukturális (JSON-LD → RDF), SHACL, AI.

## Indítás
```
uv sync
uv run uvicorn validator.main:app --reload --port 8100
```

## Tesztek
```
uv run pytest -v
```
