import json
from datetime import UTC, datetime
from pathlib import Path

from tad_scraper.export import build_index, build_subject, write_outputs
from tad_scraper.listing import ListingRow, SubjectStub
from tad_scraper.models import Datasheet, Department, Meta, Subject


def _stub(code: str = "VIMIB001", credit: int | None = 3) -> SubjectStub:
    return SubjectStub(
        row=ListingRow(
            code=code,
            name="Mérés",
            department=Department(abbr="MIT", name="Méréstechnika"),
            credit=credit,
        ),
        active=True,
        programs=["bsc", "msc"],
    )


def _datasheet(credit: int | None = 4) -> Datasheet:
    return Datasheet(
        name="Mérés",
        credit=credit,
        responsible="Kiss Béla",
        lecturers=["Nagy Anna"],
        authors=["Tóth Elek"],
    )


def _subject(code: str) -> Subject:
    return build_subject(
        _stub(code), _datasheet(), None, fetch_error=None, fetched_at=None, no_persons=False
    )


def test_build_subject_prefers_datasheet_credit_and_sets_flags() -> None:
    with_sheet = build_subject(
        _stub(), _datasheet(4), None, fetch_error=None, fetched_at=None, no_persons=False
    )
    assert with_sheet.credit == 4
    assert with_sheet.has_datasheet is True
    assert with_sheet.programs == ["bsc", "msc"]
    assert with_sheet.source_url == "https://portal.vik.bme.hu/kepzes/targyak/VIMIB001/hu/"

    without = build_subject(
        _stub(), None, None, fetch_error=None, fetched_at=None, no_persons=False
    )
    assert without.credit == 3
    assert without.has_datasheet is False


def test_build_subject_no_persons_clears_names() -> None:
    subject = build_subject(
        _stub(),
        _datasheet(),
        _datasheet(),
        fetch_error=None,
        fetched_at=None,
        no_persons=True,
    )
    for sheet in (subject.hu, subject.en):
        assert sheet is not None
        assert sheet.responsible is None
        assert sheet.lecturers == []
        assert sheet.authors == []


def test_build_subject_keeps_names_by_default() -> None:
    hu = _datasheet()
    subject = build_subject(_stub(), hu, None, fetch_error=None, fetched_at=None, no_persons=False)
    assert subject.hu is not None
    assert subject.hu.responsible == "Kiss Béla"
    assert hu.responsible == "Kiss Béla"


def test_build_index_maps_code_to_entry() -> None:
    index = build_index([_subject("VIMIB001")])
    entry = index["VIMIB001"]
    assert entry.department_abbr == "MIT"
    assert entry.credit == 4
    assert entry.has_datasheet is True


def test_write_outputs_sorted_utf8_lf(tmp_path: Path) -> None:
    meta = Meta(
        scraped_at=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        source="https://example.invalid/",
        scraper_version="0.1.0",
        counts={"written": 2},
        options={"lang": ["hu", "en"]},
    )
    write_outputs(tmp_path, [_subject("VIMIB"), _subject("VIAUA")], meta)
    for name in ("subjects.json", "index.json", "meta.json"):
        raw = (tmp_path / name).read_bytes()
        assert b"\r\n" not in raw
        assert raw.endswith(b"\n")
    raw = (tmp_path / "subjects.json").read_bytes()
    assert "é".encode() in raw
    assert [s["code"] for s in json.loads(raw)] == ["VIAUA", "VIMIB"]
    index = json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))
    assert list(index) == ["VIAUA", "VIMIB"]
    assert index["VIAUA"]["programs"] == ["bsc", "msc"]
    written_meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert written_meta["counts"] == meta.counts
    assert written_meta["scraped_at"].startswith("2026-11-10T12:00:00")
