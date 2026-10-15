import json
import os
from pathlib import Path
from typing import Any

import pytest

# Insulate the unit suite from the root .env (load_dotenv never overrides existing variables).
# pytest imports conftest before any test module imports validator.main.
os.environ.setdefault("VALIDATOR_AI_ENABLED", "false")
os.environ.setdefault("CATALOG_WRITE_ENABLED", "false")

from validator.models import AiAssessment  # noqa: E402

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


@pytest.fixture
def valid_enrollment() -> dict[str, Any]:
    return _load("valid_enrollment.json")


@pytest.fixture
def enrollment_missing_term() -> dict[str, Any]:
    return _load("enrollment_missing_term.json")


@pytest.fixture
def valid_personal_data() -> dict[str, Any]:
    return _load("valid_personal_data.json")


@pytest.fixture
def personal_data_direct_identifiers() -> dict[str, Any]:
    return _load("personal_data_direct_identifiers.json")


class FakeAi:
    """Queue-driven stand-in for AiLayer.assess: returns (assessment, error) tuples."""

    def __init__(self) -> None:
        self.queue: list[tuple[AiAssessment | None, str | None]] = []
        self.calls: list[dict[str, Any]] = []

    async def assess(
        self, payload: dict[str, Any], profile: str, profile_comment: str,
        violations: list[Any],
    ) -> tuple[AiAssessment | None, str | None]:
        self.calls.append({"payload": payload, "profile": profile,
                           "comment": profile_comment, "violations": violations})
        return self.queue.pop(0)


@pytest.fixture
def fake_ai() -> FakeAi:
    return FakeAi()
