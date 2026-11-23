"""Fogadó végpont a PDC adatcsere demóhoz: ide POST-olja a cserélt adatot a consumer PDC."""

from __future__ import annotations

import json
import os
from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

EXCHANGE_ID_HEADER = "x-ptx-dataExchangeId"
CONTRACT_URL_HEADER = "x-ptx-contractURL"
SAMPLE_SIZE = 3
DEFAULT_MAX_ENTRIES = 20
DEFAULT_SAMPLE_FIELDS = "courseCode,courseName"


@dataclass(frozen=True)
class Entry:
    data_exchange_id: str
    received_at: str
    contract_url: str
    content_type: str
    body: bytes


def _parse_json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:  # érvénytelen JSON (UnicodeDecodeError is ValueError)
        return None


def _summary(entry: Entry, sample_fields: list[str]) -> dict[str, Any]:
    parsed = _parse_json(entry.body)
    is_array = isinstance(parsed, list)
    sample = (
        [
            {k: item[k] for k in sample_fields if k in item} if isinstance(item, dict) else {}
            for item in parsed[:SAMPLE_SIZE]
        ]
        if is_array
        else []
    )
    return {
        "dataExchangeId": entry.data_exchange_id,
        "receivedAt": entry.received_at,
        "contractUrl": entry.contract_url,
        "recordCount": len(parsed) if is_array else None,
        "byteSize": len(entry.body),
        "sample": sample,
    }


def create_app() -> FastAPI:
    """App gyár: a beállításokat létrehozáskor olvassa az env-ből, nem importáláskor."""
    max_entries = int(os.getenv("INBOX_MAX_ENTRIES", str(DEFAULT_MAX_ENTRIES)))
    sample_fields = [
        f.strip()
        for f in os.getenv("INBOX_SAMPLE_FIELDS", DEFAULT_SAMPLE_FIELDS).split(",")
        if f.strip()
    ]
    entries: OrderedDict[str, Entry] = OrderedDict()  # a sorrend a beérkezés, a vége a legújabb

    app = FastAPI(title="consumer-inbox", version="0.1.0")

    def _not_found(exchange_id: str) -> JSONResponse:
        return JSONResponse(
            status_code=404, content={"message": f"data exchange {exchange_id} not found"}
        )

    @app.post("/inbox")
    async def receive(request: Request) -> JSONResponse:
        exchange_id = request.headers.get(EXCHANGE_ID_HEADER)
        if not exchange_id:
            return JSONResponse(
                status_code=400, content={"message": f"missing {EXCHANGE_ID_HEADER} header"}
            )
        entries.pop(exchange_id, None)  # azonos id: csere, és az új bejegyzés a legújabb
        entries[exchange_id] = Entry(
            data_exchange_id=exchange_id,
            received_at=datetime.now(UTC).isoformat(),
            contract_url=request.headers.get(CONTRACT_URL_HEADER, ""),
            content_type=request.headers.get("content-type", "application/octet-stream"),
            body=await request.body(),
        )
        while len(entries) > max_entries:
            entries.popitem(last=False)
        return JSONResponse({"ok": True})

    @app.get("/inbox")
    def list_inbox() -> list[dict[str, Any]]:
        return [_summary(e, sample_fields) for e in reversed(entries.values())]

    @app.get("/inbox/{exchange_id}", response_model=None)
    def get_summary(exchange_id: str) -> dict[str, Any] | JSONResponse:
        entry = entries.get(exchange_id)
        return _summary(entry, sample_fields) if entry else _not_found(exchange_id)

    @app.get("/inbox/{exchange_id}/body", response_model=None)
    def get_body(exchange_id: str) -> Response:
        entry = entries.get(exchange_id)
        if entry is None:
            return _not_found(exchange_id)
        return Response(content=entry.body, media_type=entry.content_type)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "entries": len(entries)}

    @app.post("/_reset")
    def reset() -> dict[str, bool]:
        entries.clear()
        return {"ok": True}

    return app


app = create_app()
