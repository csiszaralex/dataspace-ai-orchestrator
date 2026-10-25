"""End-to-end: web-ui-t megkerülve az orchestrator /chat végpontját hívjuk, a valódi
mcp-server + validator + Claude API mögött. Futtatás: docker compose up, majd
E2E=1 uv run pytest -m e2e -v
A célzott orchestrator URL az E2E_ORCHESTRATOR_URL-lel írható felül (alap:
http://localhost:8000, host-oldali cím — nem a compose-hálózaton belüli
"orchestrator" hostname, amit a gyökér .env ORCHESTRATOR_URL-je tartalmaz)."""

import os

import httpx
import pytest

pytestmark = pytest.mark.e2e

ORCH = os.getenv("E2E_ORCHESTRATOR_URL", "http://localhost:8000")

PROMPT = (
    "Ellenőrizd a validate_offering eszközzel, hogy ez helyes tanulási adat-e az "
    "edu:CourseGradeRecord profil szerint, és mondd meg, mi hiányzik: "
    '{"courseName": "Adatbázisok", "credits": 5, "term": "2025/26/1"}'
)


@pytest.mark.skipif(os.getenv("E2E") != "1", reason="set E2E=1 with the stack running")
def test_agent_uses_validator_end_to_end() -> None:
    r = httpx.post(f"{ORCH}/chat/single-shot", json={"message": PROMPT}, timeout=180.0)
    assert r.status_code == 200
    reply = r.json()["reply"].lower()
    assert "coursecode" in reply or "tárgykód" in reply


PIPELINE_PROMPT = (
    "Egy vállalati képzési (L&D) csapat anonimizált tanulási/skills rekordokat keres "
    "EU-s oktatási adatszolgáltatótól, hogy belső upskilling irányítópultot építsen belőle, "
    "kereskedelmi felhasználás nélkül. Javasolj szolgáltatási láncot az adatforrástól a "
    "felhasználóig."
)


@pytest.mark.skipif(os.getenv("E2E") != "1", reason="set E2E=1 with the stack running")
def test_pipeline_end_to_end() -> None:
    r = httpx.post(f"{ORCH}/chat", json={"message": PIPELINE_PROMPT}, timeout=900.0)
    assert r.status_code == 200, r.text[:2000]
    body = r.json()
    stages = {s["name"]: s for s in body["trace"]["stages"]}
    assert body["mode"] == "4stage" and body["executed"] is False
    assert [s["name"] for s in body["trace"]["stages"]] == [
        "decompose", "search", "policy", "compose"
    ]
    assert all(s["status"] == "ok" for s in stages.values())
    assert body["proposal"] is not None and len(body["proposal"]["chain"]) >= 1
    assert any(t["name"] == "search_catalog" for t in stages["search"]["tool_calls"])
    # the validator is only guaranteed to be consulted when a data_source *offering* that
    # isn't excluded by a hard rule survives into policy's output (F5: live-catalog dependent)
    policy_items = stages["policy"]["output"]["items"]
    expects_validation = any(
        item["layer_role"] == "data_source"
        and item["candidate"]["kind"] == "offering"
        and (item["excluded"] is False or item["validation"] is not None)
        for item in policy_items
    )
    if expects_validation:
        calls = [t for t in stages["policy"]["tool_calls"] if t["name"] == "validate_offering"]
        assert calls and all(
            ("resourceId" in t["arguments"]) or ("offeringId" in t["arguments"]) for t in calls
        )
        assert all(
            any(r["rule"] == "catalogue_entry" for r in item["rule_results"])
            for item in policy_items
            if item["layer_role"] == "data_source" and item["candidate"]["kind"] == "offering"
        )
        # live catalogue resources carry no anonymized_extract -> informational verdicts only
        validated = [item for item in policy_items if item["validation"] is not None]
        assert all(
            item["validation"]["overall_status"] in {"NO_SAMPLE", "UNAVAILABLE", "NO_RESOURCES"}
            for item in validated if item["validation"]["applicable"] is False
        )
        assert all(
            item["excluded"] for item in validated
            if item["validation"]["applicable"] is True
            and item["validation"]["overall_status"].startswith("INVALID_")
        )
    assert all(c["stage"] for s in stages.values() for c in s["llm_calls"])
    assert body["reply"]

    single = httpx.post(
        f"{ORCH}/chat/single-shot", json={"message": "Válaszolj egy szóval: ok"}, timeout=180.0
    )
    assert single.status_code == 200 and single.json()["reply"]
