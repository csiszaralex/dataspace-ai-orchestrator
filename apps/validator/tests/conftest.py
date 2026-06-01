import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict[str, Any]:
    with open(FIXTURES_DIR / name, encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture
def valid_course_grade() -> dict[str, Any]:
    return _load("valid_course_grade.json")


@pytest.fixture
def missing_course_code() -> dict[str, Any]:
    return _load("missing_course_code.json")


@pytest.fixture
def not_education_data() -> dict[str, Any]:
    return _load("not_education_data.json")
