import asyncio
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from validator.aggregator import Aggregator
from validator.models import MultiValidationResult, ValidationResult
from validator.ontology_loader import OntologyLoader

from evalkit import validator_eval
from evalkit.cli import main
from evalkit.jsonl import read_models
from evalkit.record_mutation import RecordMutant
from evalkit.record_sources import SeedRecord
from evalkit.validator_eval import (
    NONE_CLASS,
    REASON_NESTED,
    ValidatorRow,
    _operator_lines,
    _quiet_for,
    _reasons_sentence,
    own_path_hit,
    predicted_class,
    run_validator_eval,
)

OUTPUTS = ("rows.jsonl", "summary.md", "tad_sample.md")
TAD_SAMPLE = 3
FOREIGN_SAMPLE = 2
# The full block validates thousands of records at up to a second each; the tests sample it.
SAMPLED_OPERATORS = frozenset({"drop_required", "drop_warning_level", "add_unknown_key"})

_REAL_SEEDS = validator_eval.valid_seed_records
_REAL_MUTANTS = validator_eval.record_mutants


def _record_seeds() -> list[SeedRecord]:
    """The first seed of each record profile (the document profiles validate slowly)."""
    record_profiles = OntologyLoader().profiles(kind="record")
    picked: dict[str, SeedRecord] = {}
    for seed in _REAL_SEEDS():
        if seed.profile in record_profiles:
            picked.setdefault(seed.profile, seed)
    return list(picked.values())


def _first_mutants(operators: frozenset[str]) -> Callable[..., Iterator[RecordMutant]]:
    """The first mutant of each of `operators` over all sampled seeds; stateless, so a rerun
    yields the same sample."""
    loader = OntologyLoader()
    keys: dict[str, tuple[str, str, str]] = {}
    for seed in _record_seeds():
        for m in _REAL_MUTANTS(seed.profile, seed.seed_id, seed.record, loader):
            if m.operator in operators:
                keys.setdefault(m.operator, (m.seed_id, m.operator, m.path))
    chosen = set(keys.values())

    def mutants(profile: str, seed_id: str, record: dict[str, Any],
                loader: OntologyLoader) -> Iterator[RecordMutant]:
        for m in _REAL_MUTANTS(profile, seed_id, record, loader):
            if (m.seed_id, m.operator, m.path) in chosen:
                yield m

    return mutants


def _sample(mp: pytest.MonkeyPatch, operators: frozenset[str] = SAMPLED_OPERATORS) -> None:
    tad = validator_eval.hungarian_tad_records()[:TAD_SAMPLE]
    foreign = validator_eval.foreign_records()[:FOREIGN_SAMPLE]
    mp.setattr(validator_eval, "valid_seed_records", _record_seeds)
    mp.setattr(validator_eval, "record_mutants", _first_mutants(operators))
    mp.setattr(validator_eval, "hungarian_tad_records", lambda: tad)
    mp.setattr(validator_eval, "foreign_records", lambda: foreign)


@pytest.fixture(scope="module")
def shared_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, int]:
    out = tmp_path_factory.mktemp("validator")
    with pytest.MonkeyPatch.context() as mp:
        _sample(mp)
        code = asyncio.run(run_validator_eval(out))
    return out, code


def _rows(out: Path) -> list[ValidatorRow]:
    return read_models(out / "rows.jsonl", ValidatorRow)


def test_run_writes_rows_summary_and_tad_sample(shared_run: tuple[Path, int]) -> None:
    out, code = shared_run
    assert code == 0
    rows = _rows(out)
    assert {r.kind for r in rows} == {"seed", "mutant", "tad", "detection"}
    assert sum(r.kind == "tad" for r in rows) == TAD_SAMPLE
    mutants = [r for r in rows if r.kind == "mutant"]
    assert {r.operator for r in mutants} == SAMPLED_OPERATORS
    assert all(r.profile and r.seed_id and r.operator and r.path for r in mutants)
    assert all(r.outcome is not None and r.error is None for r in mutants)
    for row in mutants:
        if row.outcome == "nonconforming":
            assert row.rejected_by in ("structural", "shacl")
        else:
            assert row.rejected_by is None
    summary = (out / "summary.md").read_text(encoding="utf-8")
    for profile in OntologyLoader().profiles():
        assert profile in summary
    for text in (summary, (out / "tad_sample.md").read_text(encoding="utf-8")):
        assert "\r" not in text
        assert "–" not in text and "—" not in text


def test_a_rerun_replaces_the_files_byte_for_byte(
    shared_run: tuple[Path, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    out, _ = shared_run
    first = {name: (out / name).read_bytes() for name in OUTPUTS}
    _sample(monkeypatch)
    asyncio.run(run_validator_eval(out))
    assert {name: (out / name).read_bytes() for name in OUTPUTS} == first


def test_summary_reports_unexercised_constraints(shared_run: tuple[Path, int]) -> None:
    summary = (shared_run[0] / "summary.md").read_text(encoding="utf-8")
    assert "## Nem gyakorolt kényszerek" in summary
    # Under sh:node: the ODRL rule's action is a nested shape of the usage conditions.
    assert ("| ds4s:UsageConditions | ds4s:action | minCount | Violation "
            "| sh:node alatt |") in summary
    # No operator for sh:hasValue.
    assert ("| pii:PersonalDataRecord | pii:containsDirectIdentifiers | hasValue | Violation "
            "| nincs rá operátor |") in summary
    # A targeted constraint with no mutant in this sample: no site in any seed.
    assert ("| edu:CourseGradeRecord | edu:credits | maxInclusive | Violation "
            "| egyik kiinduló rekordban sincs rá hely |") in summary
    assert "és egyes kényszerekre egyik kiinduló rekordban sincs hely." in summary


def test_foreign_record_is_expected_as_none(shared_run: tuple[Path, int]) -> None:
    rows = _rows(shared_run[0])
    foreign = [r for r in rows if r.kind == "detection" and r.source == "foreign"]
    assert len(foreign) == FOREIGN_SAMPLE
    assert all(r.expected == NONE_CLASS for r in foreign)
    record_profiles = set(OntologyLoader().profiles(kind="record"))
    others = [r for r in rows if r.kind == "detection" and r.source != "foreign"]
    assert others and all(r.expected in record_profiles for r in others)
    # Only single-defect mutants of the record profiles take part, never a neutral one.
    assert all(r.operator != "add_unknown_key" for r in others)


def _multi(profile: str, status: str) -> MultiValidationResult:
    best = ValidationResult(resource_id=None, domain_profile=profile, structurally_valid=True,
                            shacl_conforms=status == "VALID", overall_status=status)
    return MultiValidationResult(results=[best], best_match=best, mode="best-match",
                                 overall_status=status)


def test_predicted_class_is_none_for_a_mismatch_or_an_unknown_profile() -> None:
    assert predicted_class(_multi("edu:EnrollmentRecord", "VALID")) == "edu:EnrollmentRecord"
    assert predicted_class(_multi("edu:EnrollmentRecord", "INVALID_MISSING_REQUIRED")) == (
        "edu:EnrollmentRecord")
    assert predicted_class(_multi("edu:EnrollmentRecord", "INVALID_SEMANTIC_MISMATCH")) == (
        NONE_CLASS)
    assert predicted_class(_multi("edu:EnrollmentRecord", "INVALID_UNKNOWN_PROFILE")) == (
        NONE_CLASS)


def _one_seed(mp: pytest.MonkeyPatch, operators: frozenset[str]) -> None:
    _sample(mp, operators)
    first = _record_seeds()[:1]
    mp.setattr(validator_eval, "valid_seed_records", lambda: first)
    mp.setattr(validator_eval, "foreign_records", lambda: [])


async def test_a_raising_validation_is_an_error_not_a_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _one_seed(monkeypatch, frozenset({"add_unknown_key"}))
    real = Aggregator.validate

    async def flaky(self: Aggregator, record: dict[str, Any], profile: str,
                    resource_id: str | None) -> ValidationResult:
        if "evalUnmappedKey" in record:  # only the add_unknown_key mutant
            raise RuntimeError("boom")
        return await real(self, record, profile, resource_id)

    monkeypatch.setattr(Aggregator, "validate", flaky)
    assert await run_validator_eval(tmp_path) == 1
    rows = read_models(tmp_path / "rows.jsonl", ValidatorRow)
    errors = [r for r in rows if r.error]
    assert len(errors) == 1 and "boom" in (errors[0].error or "")
    assert errors[0].kind == "mutant"
    assert errors[0].outcome is None and errors[0].agrees is None
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "## Hibával leállt validálások" in summary
    assert "| add_unknown_key | 1 | 0 | 0 | nincs | 1 |" in summary  # not counted as kept


async def test_a_nonconforming_seed_fails_the_precondition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sample(monkeypatch)

    def broken() -> list[SeedRecord]:
        first, *rest = _record_seeds()
        record = {k: v for k, v in first.record.items() if k != "courseCode"}
        return [SeedRecord(first.profile, first.seed_id, first.source, record), *rest]

    monkeypatch.setattr(validator_eval, "valid_seed_records", broken)
    assert await run_validator_eval(tmp_path) == 1
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "előfeltétel sérült" in summary
    rows = read_models(tmp_path / "rows.jsonl", ValidatorRow)
    assert all(r.kind == "seed" for r in rows)


def test_the_validator_subcommand_runs_the_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _one_seed(monkeypatch, frozenset())
    assert main(["validator", "--results-dir", str(tmp_path)]) == 0
    for name in OUTPUTS:
        assert (tmp_path / "validator" / name).is_file()


def test_b2_states_how_the_records_were_selected(shared_run: tuple[Path, int]) -> None:
    summary = (shared_run[0] / "summary.md").read_text(encoding="utf-8")
    selection = validator_eval.tad_selection()
    assert f"| a `subjects.json` tárgyai | {selection.subjects} |" in summary
    assert f"| kimaradt: nincs magyar adatlap | {selection.no_hungarian_datasheet} |" in summary
    assert f"| validált rekord | {TAD_SAMPLE} |" in summary
    assert "magrekord" not in summary and "| Mag |" not in summary


def _mutant_row(operator: str, path: str, *, outcome: str, violated: list[str],
                warned: list[str] | None = None, agrees: bool = True) -> ValidatorRow:
    return ValidatorRow(kind="mutant", profile="edu:CourseGradeRecord", seed_id="s",
                        operator=operator, path=path, expected="nonconforming", outcome=outcome,
                        violated_paths=violated, warning_paths=warned or [], agrees=agrees)


def test_the_own_path_column_counts_only_defects_reported_at_their_path() -> None:
    rows = [
        _mutant_row("drop_required", "edu:term", outcome="nonconforming",
                    violated=["edu:term"]),
        # Rejected, but at another path: caught on the outcome, not at its own path.
        _mutant_row("drop_required", "edu:courseName", outcome="nonconforming",
                    violated=["edu:credits"]),
        _mutant_row("drop_three_required", "edu:a,edu:b,edu:c", outcome="nonconforming",
                    violated=["edu:a", "edu:b"]),
        _mutant_row("drop_warning_level", "edu:objectives", outcome="conforms_with_warning",
                    violated=[], warned=["edu:objectives"]),
        _mutant_row("add_unknown_key", "*", outcome="conforms", violated=[]),
    ]
    assert [own_path_hit(r) for r in rows] == [True, False, False, True, None]
    lines = _operator_lines(rows)
    assert "| drop_required | 2 | 2 | 1 | 100,0% | 0 |" in lines
    assert "| drop_three_required | 1 | 1 | 0 | 100,0% | 0 |" in lines
    assert "| drop_warning_level | 1 | 1 | 1 | 100,0% | 0 |" in lines
    # Every caught mutant reported elsewhere is listed, not hidden.
    assert ("| edu:CourseGradeRecord | s | drop_required | edu:courseName | edu:credits |  |"
            in lines)
    assert any("| drop_three_required | edu:a,edu:b,edu:c |" in line for line in lines)


def test_the_reasons_sentence_names_only_the_reasons_that_occur() -> None:
    from evalkit.record_mutation import Constraint

    nested = [("ds4s:UsageConditions", Constraint("ds4s:action", "minCount", "Violation", True),
               REASON_NESTED)]
    sentence = _reasons_sentence(nested)
    assert sentence == " Ennek oka: a `sh:node` alatti kényszereket nem mutáljuk."
    assert _reasons_sentence([]) == ""


def test_ill_typed_literal_messages_are_quieted_only_for_wrong_datatype() -> None:
    term_logger = logging.getLogger("rdflib.term")
    before = term_logger.level
    with _quiet_for("drop_required"):
        assert term_logger.level == before
    with _quiet_for(None):
        assert term_logger.level == before
    with _quiet_for("wrong_datatype"):
        assert term_logger.level == logging.ERROR
    assert term_logger.level == before
