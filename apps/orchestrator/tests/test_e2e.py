"""End-to-end: web-ui-t megkerülve az orchestrator /chat végpontját hívjuk, a valódi
mcp-server + validator + Claude API mögött. Futtatás: docker compose up, majd
E2E=1 uv run pytest -m e2e -v"""

import os

import httpx
import pytest

pytestmark = pytest.mark.e2e

ORCH = os.getenv("ORCHESTRATOR_URL", "http://localhost:8000")

PROMPT = (
    "Ellenőrizd a validate_offering eszközzel, hogy ez helyes tanulási adat-e az "
    "edu:CourseGradeRecord profil szerint, és mondd meg, mi hiányzik: "
    '{"courseName": "Adatbázisok", "credits": 5, "term": "2025/26/1"}'
)


@pytest.mark.skipif(os.getenv("E2E") != "1", reason="set E2E=1 with the stack running")
def test_agent_uses_validator_end_to_end() -> None:
    r = httpx.post(f"{ORCH}/chat", json={"message": PROMPT}, timeout=180.0)
    assert r.status_code == 200
    reply = r.json()["reply"].lower()
    assert "coursecode" in reply or "tárgykód" in reply
