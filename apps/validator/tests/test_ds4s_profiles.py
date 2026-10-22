import json
from pathlib import Path
from typing import Any

import pytest

from validator.aggregator import Aggregator
from validator.models import OverallStatus
from validator.ontology_loader import OntologyLoader

DS4S = Path(__file__).parent / "fixtures" / "ds4s"


def _load(name: str) -> dict[str, Any]:
    return json.loads((DS4S / name).read_text(encoding="utf-8"))


@pytest.fixture
def agg() -> Aggregator:
    return Aggregator(loader=OntologyLoader(), ai=None)


async def test_catalogue_entry_valid_has_no_violations(agg: Aggregator) -> None:
    r = await agg.validate(_load("catalogue_entry_valid.json"), "ds4s:CatalogueEntry", "o1")
    assert r.overall_status == OverallStatus.VALID and r.shacl_conforms is True
    assert r.shacl_violations == []
    assert r.feedback is not None and "ds4s:CatalogueEntry" in r.feedback.summary


async def test_live_like_entry_is_invalid_with_warnings_listed(agg: Aggregator) -> None:
    r = await agg.validate(_load("catalogue_entry_live_like.json"), "ds4s:CatalogueEntry", "live")
    assert r.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    by_path = {(v.path, v.severity) for v in r.shacl_violations}
    assert ("ds4s:description", "Violation") in by_path          # minLength 10
    assert ("ds4s:containsPII", "Warning") in by_path
    assert ("ds4s:keywords", "Warning") in by_path
    assert ("ds4s:termsAndConditions", "Warning") in by_path
    # a populated provider object counts towards minCount
    assert not any(v.path == "ds4s:providedBy" for v in r.shacl_violations)
    assert r.feedback is not None and any("description" in i.path for i in r.feedback.items)


async def test_entry_without_policy_is_invalid(agg: Aggregator) -> None:
    r = await agg.validate(_load("catalogue_entry_no_policy.json"), "ds4s:CatalogueEntry", "o4")
    assert r.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    assert [v.path for v in r.shacl_violations if v.severity == "Violation"] == ["ds4s:policy"]
    assert r.feedback is not None and "CAT-11" in r.feedback.items[0].how_to_fix


async def test_warnings_do_not_break_validity(agg: Aggregator) -> None:
    doc = _load("catalogue_entry_valid.json")
    del doc["containsPII"]
    r = await agg.validate(doc, "ds4s:CatalogueEntry", "o1")
    assert r.overall_status == OverallStatus.VALID and r.shacl_conforms is True
    assert [v.severity for v in r.shacl_violations] == ["Warning"]
    assert r.feedback is not None and "1 figyelmeztetéssel" in r.feedback.summary


@pytest.mark.filterwarnings("ignore:Parsing weird boolean:UserWarning")
async def test_quality_declaration_valid_and_bad(agg: Aggregator) -> None:
    qd = "ds4s:QualityDeclaration"
    ok = await agg.validate(_load("quality_declaration_valid.json"), qd, "q1")
    assert ok.overall_status == OverallStatus.VALID and ok.shacl_violations == []
    bad = await agg.validate(_load("quality_declaration_bad.json"), qd, "q2")
    assert bad.overall_status == OverallStatus.INVALID_MISSING_REQUIRED
    paths = {v.path for v in bad.shacl_violations}
    assert {"ds4s:score", "ds4s:status", "ds4s:validatedAt", "ds4s:sampleSize", "ds4s:limitations",
            "ds4s:advisory"} <= paths


async def test_record_profiles_do_not_match_a_catalogue_entry(agg: Aggregator) -> None:
    r = await agg.validate(_load("catalogue_entry_valid.json"), "edu:CourseGradeRecord", "o1")
    assert r.overall_status == OverallStatus.INVALID_SEMANTIC_MISMATCH


@pytest.mark.parametrize("score", [0, 1, "0.7"])
async def test_quality_score_accepts_integers_and_numeric_strings(
    agg: Aggregator, score: Any
) -> None:
    doc = {**_load("quality_declaration_valid.json"), "score": score}
    r = await agg.validate(doc, "ds4s:QualityDeclaration", "q")
    assert r.overall_status == OverallStatus.VALID and r.shacl_violations == []


async def test_quality_score_out_of_range_is_a_range_violation(agg: Aggregator) -> None:
    doc = {**_load("quality_declaration_valid.json"), "score": 2}
    r = await agg.validate(doc, "ds4s:QualityDeclaration", "q")
    assert [(v.path, v.constraint) for v in r.shacl_violations] == [
        ("ds4s:score", "MaxInclusiveConstraintComponent")]
