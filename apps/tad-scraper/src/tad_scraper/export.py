import json
import logging
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from tad_scraper.datasheet import subject_url
from tad_scraper.listing import SubjectStub
from tad_scraper.models import Datasheet, IndexEntry, Meta, Subject

logger = logging.getLogger(__name__)


def _without_persons(sheet: Datasheet | None) -> Datasheet | None:
    if sheet is None:
        return None
    return sheet.model_copy(update={"responsible": None, "lecturers": [], "authors": []})


def build_subject(
    stub: SubjectStub,
    hu: Datasheet | None,
    en: Datasheet | None,
    *,
    fetch_error: str | None,
    fetched_at: datetime | None,
    no_persons: bool,
) -> Subject:
    if no_persons:
        hu, en = _without_persons(hu), _without_persons(en)
    row = stub.row
    # Az adatlap kreditje a pontosabb, a listáé csak tartalék.
    credit = hu.credit if hu is not None and hu.credit is not None else row.credit
    return Subject(
        code=row.code,
        name=row.name,
        active=stub.active,
        has_datasheet=hu is not None,
        programs=stub.programs,
        department=row.department,
        credit=credit,
        hu=hu,
        en=en,
        fetch_error=fetch_error,
        source_url=subject_url(row.code, "hu"),
        fetched_at=fetched_at,
    )


def build_index(subjects: list[Subject]) -> dict[str, IndexEntry]:
    return {
        s.code: IndexEntry(
            name=s.name,
            programs=s.programs,
            department_abbr=s.department.abbr,
            credit=s.credit,
            active=s.active,
            has_datasheet=s.has_datasheet,
        )
        for s in sorted(subjects, key=lambda s: s.code)
    }


def _write_json(path: Path, data: object) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _dump(model: BaseModel) -> object:
    return model.model_dump(mode="json")


def write_outputs(out_dir: Path, subjects: list[Subject], meta: Meta) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    ordered = sorted(subjects, key=lambda s: s.code)
    _write_json(out_dir / "subjects.json", [_dump(s) for s in ordered])
    _write_json(out_dir / "index.json", {c: _dump(e) for c, e in build_index(ordered).items()})
    _write_json(out_dir / "meta.json", _dump(meta))
    logger.info("%d tárgy kiírva ide: %s", len(ordered), out_dir)
