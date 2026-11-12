"""A commitolt `data/` mappán futó ellenőrzések (a gyorsítótárat nem olvassák)."""

import json
from pathlib import Path

import pytest

from tad_scraper.models import CourseRecord, Lang, Subject
from tad_scraper.record import _name_patterns, staff_names, to_course_record

_DATA = Path(__file__).resolve().parents[1] / "data"
_LANGS: tuple[Lang, ...] = ("hu", "en")


@pytest.fixture(scope="module")
def subjects() -> list[Subject]:
    with (_DATA / "subjects.json").open(encoding="utf-8") as f:
        return [Subject.model_validate(item) for item in json.load(f)]


@pytest.fixture(scope="module")
def meta() -> dict[str, object]:
    with (_DATA / "meta.json").open(encoding="utf-8") as f:
        loaded = json.load(f)
    assert isinstance(loaded, dict)
    return loaded


def _free_text(record: CourseRecord) -> str:
    return "\n".join([record.objectives or "", record.syllabus or "", *record.learning_outcomes])


def test_no_record_carries_a_staff_name_of_its_own_subject(subjects: list[Subject]) -> None:
    leaks: list[str] = []
    for subject in subjects:
        for lang in _LANGS:
            sheet = subject.hu if lang == "hu" else subject.en
            record = to_course_record(subject, lang)
            if sheet is None or record is None:
                continue
            text = _free_text(record)
            leaks += [
                f"{subject.code}/{lang}: {pattern.pattern}"
                for pattern in _name_patterns(staff_names(sheet))
                if pattern.search(text)
            ]
    assert leaks == []


def test_hungarian_record_count_equals_the_datasheet_count(
    subjects: list[Subject], meta: dict[str, object]
) -> None:
    # A katalógus-stub `entries` értéke a `with_datasheet` számra épül, ezt itt ellenőrizzük.
    counts = meta["counts"]
    assert isinstance(counts, dict)
    hungarian = sum(to_course_record(subject, "hu") is not None for subject in subjects)
    assert hungarian == counts["with_datasheet"]
