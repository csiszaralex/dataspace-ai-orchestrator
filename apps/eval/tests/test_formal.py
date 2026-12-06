from collections.abc import Iterator
from pathlib import Path

import pytest
from rdflib import Graph
from validator.ontology_loader import OntologyLoader

from evalkit import formal
from evalkit.cli import main
from evalkit.formal import FormalRow, run_formal
from evalkit.jsonl import read_models
from evalkit.shape_mutation import ShapeMutant


@pytest.fixture(autouse=True)
def _one_mutant_per_operator(monkeypatch: pytest.MonkeyPatch) -> None:
    """The full run takes minutes (one meta-SHACL run per mutant); the tests sample it."""
    real = formal.shape_mutants

    def sampled(shapes: Graph, shapes_file: str) -> Iterator[ShapeMutant]:
        seen: set[str] = set()
        for mutant in real(shapes, shapes_file):
            if mutant.operator not in seen:
                seen.add(mutant.operator)
                yield mutant

    monkeypatch.setattr(formal, "shape_mutants", sampled)


def test_run_formal_writes_rows_and_summary(tmp_path: Path) -> None:
    assert run_formal(tmp_path) == 0
    rows = read_models(tmp_path / "rows.jsonl", FormalRow)
    profiles = OntologyLoader().profiles()
    a1 = [r for r in rows if r.kind == "profile"]
    mutants = [r for r in rows if r.kind == "mutant"]
    assert len(a1) == 3 * len(profiles)
    assert mutants
    assert len(rows) == len(a1) + len(mutants)
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    for profile in profiles:
        assert profile in summary
    assert "\r" not in summary
    assert "–" not in summary and "—" not in summary
    # The operators outside the score are also shown together with the scored ones.
    level_rows = [r for r in mutants if r.level == "satisfiability"]
    hits = sum(bool(r.caught) for r in level_rows)
    assert any(not r.in_scope for r in level_rows)
    assert (
        f"Ezekkel együtt a satisfiability szint {len(level_rows)} mutánsból {hits} darabot"
        in summary
    )


def test_a_rerun_replaces_the_files_byte_for_byte(tmp_path: Path) -> None:
    run_formal(tmp_path)
    first = {n: (tmp_path / n).read_bytes() for n in ("rows.jsonl", "summary.md")}
    run_formal(tmp_path)
    assert {n: (tmp_path / n).read_bytes() for n in first} == first


def test_a_failing_precondition_is_reported_and_exits_non_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Failed:
        ok = False
        findings = ["seeded"]

    monkeypatch.setattr(formal, "check_satisfiability", lambda shapes: Failed())
    assert run_formal(tmp_path) == 1
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "előfeltétel sérült" in summary
    rows = read_models(tmp_path / "rows.jsonl", FormalRow)
    assert all(r.kind == "profile" for r in rows)  # no mutation score on a broken base


def test_a_raising_check_is_an_error_not_a_score(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = formal.check_meta_shacl
    calls = {"n": 0}

    def flaky(shapes):  # type: ignore[no-untyped-def]
        calls["n"] += 1
        if calls["n"] > 8:  # after the A1 rows, so only mutants are hit
            raise RuntimeError("boom")
        return real(shapes)

    monkeypatch.setattr(formal, "check_meta_shacl", flaky)
    assert run_formal(tmp_path) == 1
    errors = [r for r in read_models(tmp_path / "rows.jsonl", FormalRow) if r.error]
    assert errors
    assert all(r.kind == "mutant" and "boom" in (r.error or "") for r in errors)
    meta = [r for r in errors if r.level == "meta-shacl"]
    assert meta and all(r.caught is None for r in meta)


def test_the_formal_subcommand_runs_the_block(tmp_path: Path) -> None:
    assert main(["formal", "--results-dir", str(tmp_path)]) == 0
    assert (tmp_path / "formal" / "rows.jsonl").is_file()
    assert (tmp_path / "formal" / "summary.md").is_file()
