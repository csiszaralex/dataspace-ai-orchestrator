"""The records of block B: the valid starting records of B1, the TAD records of B2 and the
foreign records of B3.

The starting records come from fixed sources (`valid_seed_records`); the generator in
`evalkit.record_mutation` mutates them. The Hungarian TAD records are loaded exactly as the
scraper's data API loads them (`tad_scraper.api._load_records`, which `create_app` calls).
"""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from tad_scraper.api import _load_records
from tad_scraper.models import Subject
from validator.catalog_client import extract_sample
from validator.offering import ENTRY_PROFILE, POLICY_PROFILE
from validator.ontology_loader import OntologyLoader

from evalkit import APP_DIR
from evalkit.record_mutation import top_level_keys

APPS_DIR = APP_DIR.parent
VALIDATOR_FIXTURES_DIR = APPS_DIR / "validator" / "tests" / "fixtures"
CATALOG_SEED_DIR = APPS_DIR / "catalog-stub" / "seed"
CATALOG_SEED_FILE = CATALOG_SEED_DIR / "seed.json"
CATALOG_EXPECTED_FILE = CATALOG_SEED_DIR / "expected.json"
TAD_DATA_DIR = APPS_DIR / "tad-scraper" / "data"
VALID_RECORDS_DIR = APP_DIR / "data" / "valid_records"
FOREIGN_RECORDS_DIR = APP_DIR / "data" / "foreign_records"
MIN_SEEDS_PER_PROFILE = 3
TAD_PROFILE = "edu:CourseDescription"

# The validator's valid fixtures, per profile (paths under VALIDATOR_FIXTURES_DIR).
VALID_FIXTURES: dict[str, tuple[str, ...]] = {
    "edu:CourseGradeRecord": ("valid_course_grade.json",),
    "edu:EnrollmentRecord": ("valid_enrollment.json",),
    "pii:PersonalDataRecord": ("valid_personal_data.json",),
    "edu:CourseDescription": ("course_description_valid.json",),
    "ds4s:CatalogueEntry": ("ds4s/catalogue_entry_valid.json",),
    "ds4s:QualityDeclaration": ("ds4s/quality_declaration_valid.json",),
    "ds4s:UsageConditions": ("ds4s/usage_conditions_valid.json",),
    "ds4s:AgentMandate": ("ds4s/agent_mandate_valid.json",),
}


@dataclass(frozen=True)
class SeedRecord:
    profile: str
    seed_id: str
    source: Literal["fixture", "catalog-seed", "tad", "hand-written"]
    record: dict[str, Any]


@dataclass(frozen=True)
class TadSelection:
    """How the scraped subjects became Hungarian records."""

    subjects: int  # in subjects.json
    records: int  # Hungarian records built
    no_hungarian_datasheet: int  # left out: the subject has no Hungarian datasheet
    no_credit: int  # left out: neither the subject nor its datasheet has a credit


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _tad() -> tuple[tuple[str, ...], TadSelection]:
    records = _load_records(TAD_DATA_DIR)["hu"]
    subjects = [Subject.model_validate(item) for item in _read_json(TAD_DATA_DIR / "subjects.json")]
    no_sheet = sum(subject.hu is None for subject in subjects)
    # `tad_scraper.record.to_course_record` returns None for exactly two reasons (its docstring):
    # no datasheet in the language, or no credit on the subject or the datasheet. Every subject
    # left out with a Hungarian datasheet therefore lacks a credit.
    selection = TadSelection(len(subjects), len(records), no_sheet,
                             len(subjects) - len(records) - no_sheet)
    return tuple(json.dumps(r, ensure_ascii=False) for r in records), selection


def hungarian_tad_records() -> list[dict[str, Any]]:
    """Every Hungarian TAD record the data API serves, in its order; a fresh copy per call."""
    return [json.loads(text) for text in _tad()[0]]


def tad_selection() -> TadSelection:
    return _tad()[1]


def _tad_seeds(loader: OntologyLoader) -> list[dict[str, Any]]:
    """The TAD records that carry a key for every top-level path of the profile's shapes: the
    most sites for the operators. The rule reads the shapes and the context, not the validator."""
    wanted = top_level_keys(TAD_PROFILE, loader)
    return [r for r in hungarian_tad_records() if wanted <= set(r)]


def valid_seed_records() -> list[SeedRecord]:
    """At least `MIN_SEEDS_PER_PROFILE` valid records per profile, deduplicated by content.

    Sources in this order: the validator's valid fixtures; the samples of the catalogue seed's
    data resources and the offerings (entry and policies) that `expected.json` marks VALID;
    the TAD records of `_tad_seeds`; the hand-written records under `VALID_RECORDS_DIR`.
    """
    loader = OntologyLoader()
    seed_doc = _read_json(CATALOG_SEED_FILE)
    expected = _read_json(CATALOG_EXPECTED_FILE)
    found: list[SeedRecord] = []

    def add(profile: str, seed_id: str, source: Any, record: Any) -> None:
        if isinstance(record, dict) and all(
            s.record != record for s in found if s.profile == profile
        ):
            found.append(SeedRecord(profile, seed_id, source, record))

    resources = {r["_id"]: r for r in seed_doc["dataresources"]}
    offerings = {o["_id"]: o for o in seed_doc["serviceofferings"]}
    for profile in loader.profiles():
        for name in VALID_FIXTURES.get(profile, ()):
            add(profile, f"fixture:{name}", "fixture", _read_json(VALIDATOR_FIXTURES_DIR / name))
        for rid, verdict in expected["dataResources"].items():
            if verdict["profile"] == profile and verdict["status"] == "VALID":
                add(profile, f"seed:{rid}", "catalog-seed", extract_sample(resources[rid]))
        for oid, verdict in expected["offerings"].items():
            offering = offerings[oid]
            if profile == ENTRY_PROFILE and verdict["catalogueEntry"] == "VALID":
                add(profile, f"seed:{oid}", "catalog-seed", offering)
            if profile == POLICY_PROFILE:
                for i, status in enumerate(verdict["policies"]):
                    if status == "VALID":
                        add(profile, f"seed:{oid}#policy-{i}", "catalog-seed",
                            offering["policy"][i])
        if profile == TAD_PROFILE:
            for record in _tad_seeds(loader):
                add(profile, f"tad:{record['courseCode']}", "tad", record)
        folder = VALID_RECORDS_DIR / profile.replace(":", "-")
        for path in sorted(folder.glob("*.json")):
            add(profile, f"eval:{path.stem}", "hand-written", _read_json(path))
    return found


def foreign_records() -> list[tuple[str, dict[str, Any]]]:
    """(id, record) of the hand-written records of no registered profile, sorted by file."""
    return [(f"foreign:{p.stem}", _read_json(p))
            for p in sorted(FOREIGN_RECORDS_DIR.glob("*.json"))]
