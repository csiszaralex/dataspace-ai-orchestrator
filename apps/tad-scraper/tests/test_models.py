import pytest
from pydantic import ValidationError

from tad_scraper.models import Datasheet, Department, Subject


def test_subject_round_trip():
    s = Subject(
        code="VIMIAC04",
        name="Integrációs és ellenőrzési technikák",
        active=True,
        has_datasheet=True,
        programs=["bsc"],
        department=Department(
            abbr="MIT", name="Mesterséges Intelligencia és Rendszertervezés Tanszék"
        ),
        credit=4,
        hu=None,
        en=None,
        fetch_error=None,
        source_url="https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/",
        fetched_at=None,
    )
    assert Subject.model_validate_json(s.model_dump_json()) == s


def test_datasheet_defaults_are_empty_collections():
    d = Datasheet(name="x")
    assert d.lecturers == []
    assert d.learning_outcomes == []
    assert d.workload == {}
    assert d.extra_sections == {}
    assert d.prerequisites.subject_codes == []


def test_program_literal_rejects_unknown():
    with pytest.raises(ValidationError):
        Subject.model_validate(
            {
                "code": "X",
                "name": "x",
                "active": True,
                "has_datasheet": False,
                "programs": ["bsc", "ma"],
                "department": {"abbr": "A", "name": "B"},
                "credit": None,
                "source_url": "u",
            }
        )
