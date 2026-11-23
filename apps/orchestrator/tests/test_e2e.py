"""End-to-end: web-ui-t megkerülve az orchestrator /chat végpontját hívjuk, a valódi
mcp-server + validator + Claude API mögött. Futtatás: docker compose up, majd
E2E=1 uv run pytest -m e2e -v
A célzott orchestrator URL az E2E_ORCHESTRATOR_URL-lel írható felül (alap:
http://localhost:8000, host-oldali cím — nem a compose-hálózaton belüli
"orchestrator" hostname, amit a gyökér .env ORCHESTRATOR_URL-je tartalmaz)."""

import os
import time

import httpx
import pytest

from tests.test_tad_scenario import TAD_OFFERING, TAD_PROMPT

pytestmark = pytest.mark.e2e

ORCH = os.getenv("E2E_ORCHESTRATOR_URL", "http://localhost:8000")
MODE = os.getenv("E2E_CATALOG_MODE", "live")
VALIDATOR = os.getenv("E2E_VALIDATOR_URL", "http://localhost:8100")
STUB = os.getenv("E2E_STUB_URL", "http://localhost:8200")

live_only = pytest.mark.skipif(
    os.getenv("E2E") != "1" or MODE != "live", reason="E2E=1 and E2E_CATALOG_MODE=live"
)
stub_only = pytest.mark.skipif(
    os.getenv("E2E") != "1" or MODE != "stub", reason="E2E=1 and E2E_CATALOG_MODE=stub"
)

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


@live_only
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


def _wait_job(job_id: str, timeout_s: float = 900.0) -> dict:  # type: ignore[type-arg]
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        view = httpx.get(f"{ORCH}/jobs/{job_id}", timeout=30.0).json()
        if view["status"] != "running":
            return view
        time.sleep(3)
    raise AssertionError("job did not finish")


@stub_only
def test_pipeline_on_stub_excludes_invalid_sources_and_executes_approved_steps() -> None:
    httpx.post(f"{STUB}/_reset", timeout=10.0)
    health = httpx.get(f"{ORCH}/health", timeout=10.0).json()
    assert health["execute_allowed"] is True and health["mandate"]["requiresHumanApproval"] is True
    r = httpx.post(f"{ORCH}/jobs", json={"message": PIPELINE_PROMPT, "execute": True}, timeout=30.0)
    assert r.status_code == 202
    view = _wait_job(r.json()["job_id"])
    assert view["status"] == "done", (view.get("response") or {}).get("reply", "")[:500]
    stages = {s["name"]: s for s in view["trace"]["stages"]}
    assert [s["name"] for s in view["trace"]["stages"]] == [
        "decompose", "search", "policy", "compose", "execute"
    ]
    assert "approval required" in stages["execute"]["input_summary"]
    items = stages["policy"]["output"]["items"]
    sources = [
        i for i in items
        if i["layer_role"] == "data_source" and i["candidate"]["kind"] == "offering"
    ]
    assert sources, "the Search stage found no data offerings on the stub"
    validated = [
        i for i in sources if i["validation"] is not None and i["validation"]["applicable"]
    ]
    ok_statuses = {"VALID"}
    if httpx.get(f"{VALIDATOR}/health", timeout=10.0).json().get("ai_enabled"):
        ok_statuses.add("VALID_WITH_WARNING")
    assert any(i["validation"]["overall_status"] in ok_statuses for i in validated)
    assert all(
        i["excluded"] for i in validated
        if i["validation"]["overall_status"].startswith("INVALID_")
    )
    assert all(any(rr["rule"] == "catalogue_entry" for rr in i["rule_results"]) for i in sources)
    plan = view["response"]["proposal"]["negotiation_plan"]
    assert plan, "Compose proposed no writes"
    reg = [i for i, w in enumerate(plan) if w["tool"] == "register_offering"][:1]
    neg = [i for i, w in enumerate(plan) if w["tool"] == "start_negotiation"][:1]
    approved = sorted(reg + neg)
    assert approved, "the plan has neither register_offering nor start_negotiation"
    stub_records = httpx.get(f"{STUB}/health", timeout=10.0).json()["records"]
    offerings_before = stub_records["serviceofferings"]
    execute_url = f"{ORCH}/jobs/{view['job_id']}/execute"
    ex = httpx.post(execute_url, json={"approved_steps": approved}, timeout=300.0)
    assert ex.status_code == 200, ex.text[:800]
    body = ex.json()
    results = body["response"]["execution"]
    assert all(x["status"] == "done" for x in results if x["step"] in approved), results
    assert all(x["status"] == "skipped" for x in results if x["step"] not in approved)
    execute_stage = [s for s in body["trace"]["stages"] if s["name"] == "execute"][-1]
    execute_calls = [t["name"] for t in execute_stage["tool_calls"]]
    assert execute_calls[0] == "validate_offering"
    records = httpx.get(f"{STUB}/health", timeout=10.0).json()["records"]
    if neg:
        assert records["negotiations"] >= 1
    if reg:
        assert records["serviceofferings"] == offerings_before + 1
    again = httpx.post(execute_url, json={"approved_steps": approved}, timeout=30.0)
    assert again.status_code == 409


@stub_only
def test_pipeline_on_stub_finds_the_tad_offering() -> None:
    r = httpx.post(f"{ORCH}/jobs", json={"message": TAD_PROMPT}, timeout=30.0)
    assert r.status_code == 202
    view = _wait_job(r.json()["job_id"])
    assert view["status"] == "done", (view.get("response") or {}).get("reply", "")[:500]
    stages = {s["name"]: s for s in view["trace"]["stages"]}
    tad = [i for i in stages["policy"]["output"]["items"] if i["candidate"]["id"] == TAD_OFFERING]
    assert tad, "the Search stage did not find the BME VIK course catalogue"
    assert all(i["excluded"] is False for i in tad), [i["rationale"] for i in tad]
    chain_ids = [link["candidate_id"] for link in view["response"]["proposal"]["chain"]]
    assert TAD_OFFERING in chain_ids, chain_ids


@stub_only
def test_exchange_endpoints_on_the_pdc_stack() -> None:
    """A referencia-kérés a jóváhagyástól a cseréig. A stub és a pdc profil kell hozzá
    (`make dev-pdc`), és élő modell: a normál `uv run pytest` kihagyja."""
    httpx.post(f"{STUB}/_reset", timeout=10.0)
    r = httpx.post(f"{ORCH}/jobs", json={"message": TAD_PROMPT, "execute": True}, timeout=30.0)
    assert r.status_code == 202
    view = _wait_job(r.json()["job_id"])
    assert view["status"] == "done", (view.get("response") or {}).get("reply", "")[:500]
    job_url = f"{ORCH}/jobs/{view['job_id']}"
    plan = view["response"]["proposal"]["negotiation_plan"]
    neg = [i for i, w in enumerate(plan) if w["tool"] == "start_negotiation"][:1]
    assert neg, "the plan has no start_negotiation step"

    ex = httpx.post(f"{job_url}/execute", json={"approved_steps": neg}, timeout=300.0)
    assert ex.status_code == 200, ex.text[:800]
    contract = ex.json()["response"]["contract"]
    assert contract is not None and contract["status"] == "SignatureReady", contract

    signed = httpx.post(f"{job_url}/sign", timeout=60.0)
    assert signed.status_code == 200, signed.text[:800]
    assert signed.json()["response"]["contract"]["status"] == "Signed"

    exchanged = httpx.post(f"{job_url}/exchange", timeout=180.0)
    assert exchanged.status_code == 200, exchanged.text[:800]
    entry = exchanged.json()["response"]["exchanges"][-1]
    deadline = time.monotonic() + 120.0
    while entry["verdict"] == "pending" and time.monotonic() < deadline:
        refreshed = httpx.get(f"{job_url}/exchange/{entry['data_exchange_id']}", timeout=120.0)
        assert refreshed.status_code == 200, refreshed.text[:800]
        entry = next(e for e in refreshed.json()["response"]["exchanges"]
                     if e["data_exchange_id"] == entry["data_exchange_id"])
    assert entry["verdict"] == "delivered", entry
    assert entry["record_count"] and entry["record_count"] >= 1 and entry["sample"], entry
