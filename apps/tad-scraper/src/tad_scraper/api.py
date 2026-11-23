"""Csak olvasható adat-API: a `subjects.json` tárgyleírás-rekordjai HTTP-n.

A rekordot kizárólag a `tad_scraper.record.to_course_record` és a
`tad_scraper.record.course_record_json` állítja elő, az API nem képez külön leképezést.
"""

import json
from pathlib import Path
from typing import Annotated, get_args

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse

from tad_scraper.models import Lang, Subject
from tad_scraper.record import course_record_json, to_course_record

_LANGS: tuple[Lang, ...] = get_args(Lang)

Record = dict[str, object]


def _load_records(data_dir: Path) -> dict[Lang, list[Record]]:
    """Nyelvenként a rekordok a `subjects.json` sorrendjében (kód szerint rendezve)."""
    with (data_dir / "subjects.json").open(encoding="utf-8") as f:
        subjects = [Subject.model_validate(item) for item in json.load(f)]
    records: dict[Lang, list[Record]] = {lang: [] for lang in _LANGS}
    for subject in subjects:
        for lang in _LANGS:
            record = to_course_record(subject, lang)
            if record is not None:
                records[lang].append(course_record_json(record))
    return records


def create_app(data_dir: Path) -> FastAPI:
    """Az API a `data_dir/subjects.json` fájlt egyszer, az indításkor tölti be."""
    records = _load_records(data_dir)
    by_code: dict[Lang, dict[str, Record]] = {
        lang: {str(r["courseCode"]): r for r in rows} for lang, rows in records.items()
    }
    app = FastAPI(title="tad-scraper adat-API", version="1")

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "records": {lang: len(rows) for lang, rows in records.items()}}

    @app.get("/v1/courses")
    def list_courses(
        lang: Lang = "hu",
        limit: Annotated[int | None, Query(ge=1)] = None,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> JSONResponse:
        rows = records[lang]
        end = None if limit is None else offset + limit
        return JSONResponse(rows[offset:end])

    @app.get("/v1/courses/{code}")
    def get_course(code: str, lang: Lang = "hu") -> JSONResponse:
        row = by_code[lang].get(code)
        if row is None:
            raise HTTPException(status_code=404, detail=f"nincs ilyen tárgy: {code} ({lang})")
        return JSONResponse(row)

    return app
