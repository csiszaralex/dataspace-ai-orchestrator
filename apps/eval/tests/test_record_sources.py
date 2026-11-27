import json
from collections import Counter

from tad_scraper.models import Subject
from tad_scraper.record import to_course_record
from validator.aggregator import Aggregator
from validator.ontology_loader import OntologyLoader

from evalkit.record_mutation import outcome_of
from evalkit.record_sources import (
    MIN_SEEDS_PER_PROFILE,
    TAD_DATA_DIR,
    hungarian_tad_records,
    tad_selection,
    valid_seed_records,
)


def test_every_profile_has_three_valid_seed_records() -> None:
    per_profile = Counter(seed.profile for seed in valid_seed_records())
    assert set(per_profile) == set(OntologyLoader().profiles())
    assert MIN_SEEDS_PER_PROFILE == 3
    assert all(n >= MIN_SEEDS_PER_PROFILE for n in per_profile.values()), per_profile


async def test_seed_records_conform() -> None:
    loader = OntologyLoader()
    aggregator = Aggregator(loader, ai=None)
    failing = []
    for seed in valid_seed_records():
        result = await aggregator.validate(seed.record, seed.profile, seed.seed_id)
        if outcome_of(result) == "nonconforming":
            failing.append((seed.profile, seed.seed_id, result.overall_status,
                            [v.path for v in result.shacl_violations]))
    assert failing == []


def test_tad_selection_accounts_for_every_subject() -> None:
    selection = tad_selection()
    assert selection.records == len(hungarian_tad_records())
    assert selection.subjects == (selection.records + selection.no_hungarian_datasheet
                                  + selection.no_credit)
    # The left-out reasons, recounted subject by subject from the scraper's own function.
    raw = json.loads((TAD_DATA_DIR / "subjects.json").read_text(encoding="utf-8"))
    subjects = [Subject.model_validate(item) for item in raw]
    left = [s for s in subjects if to_course_record(s, "hu") is None]
    assert selection.no_hungarian_datasheet == sum(s.hu is None for s in left)
    assert selection.no_credit == sum(s.hu is not None for s in left)
