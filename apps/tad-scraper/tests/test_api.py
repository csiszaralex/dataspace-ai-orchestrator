"""Az adat-API tesztjei a commitolt `data/` mappán (a betöltés lassú, ezért modulonként egyszer)."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tad_scraper.api import create_app
from tad_scraper.models import Subject
from tad_scraper.record import course_record_json, to_course_record

_DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app(_DATA))


@pytest.fixture(scope="module")
def subjects() -> list[Subject]:
    with (_DATA / "subjects.json").open(encoding="utf-8") as f:
        return [Subject.model_validate(item) for item in json.load(f)]


def test_course_list_is_the_full_hungarian_catalogue(client: TestClient) -> None:
    rows = client.get("/v1/courses").json()
    assert len(rows) == 1492  # measured 2026-11-23 with to_course_record over data/subjects.json
    assert {"courseCode", "courseName", "language", "credits", "department", "sourceUrl"} <= rows[
        0
    ].keys()
    assert all(r["language"] == "hu" for r in rows)


def test_records_come_from_the_single_mapping(client: TestClient, subjects: list[Subject]) -> None:
    subject = next(s for s in subjects if s.code == "VIMIAC04")
    record = to_course_record(subject, "hu")
    assert record is not None
    assert client.get("/v1/courses/VIMIAC04").json() == course_record_json(record)


def test_no_person_fields_reach_the_api(client: TestClient) -> None:
    rows = client.get("/v1/courses").json()
    assert not any({"responsible", "lecturers", "authors"} & r.keys() for r in rows)


def test_paging_and_errors(client: TestClient) -> None:
    assert len(client.get("/v1/courses", params={"limit": 3, "offset": 2}).json()) == 3
    assert client.get("/v1/courses", params={"lang": "xx"}).status_code == 422
    assert client.get("/v1/courses", params={"limit": 0}).status_code == 422
    assert client.get("/v1/courses", params={"offset": -1}).status_code == 422
    assert client.get("/v1/courses/NOPE0000").status_code == 404
    assert client.get("/health").json()["records"]["hu"] == 1492


def test_english_catalogue_and_missing_language(client: TestClient) -> None:
    english = client.get("/v1/courses", params={"lang": "en"}).json()
    assert len(english) == client.get("/health").json()["records"]["en"]
    assert all(r["language"] == "en" for r in english)
    hungarian_only = next(
        r["courseCode"]
        for r in client.get("/v1/courses").json()
        if client.get(f"/v1/courses/{r['courseCode']}", params={"lang": "en"}).status_code == 404
    )
    assert client.get(f"/v1/courses/{hungarian_only}").status_code == 200
