# orchestrator

Python alapú AI orchestrator. FastAPI HTTP API-t ad, mögötte Claude API + MCP kliens.

## Helyi futtatás

```bash
uv sync
uv run uvicorn orchestrator.main:app --reload
```

## Endpoints

- `GET  /health` — egészség-ellenőrzés
- `POST /chat` — `{ "message": "..." }` → `{ "reply": "..." }`
