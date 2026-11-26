"""Block A: formal verification of the validator's SHACL shapes, with seeded shape defects.

A1 runs the three levels of `validator.verify_shapes` on every registered profile. The mutation
score then says how many seeded defects the level responsible for them catches. The files are
byte-identical across runs: no timestamps, fixed order.
"""

import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from rdflib import Graph
from validator.ontology_loader import OntologyLoader
from validator.verify_shapes import (
    LevelResult,
    check_alignment,
    check_meta_shacl,
    check_satisfiability,
)

from evalkit.jsonl import append_model
from evalkit.shape_mutation import OPERATORS, Level, shape_mutants

LEVELS: tuple[Level, ...] = ("meta-shacl", "satisfiability", "alignment")
ROWS_FILE = "rows.jsonl"
SUMMARY_FILE = "summary.md"
NO_SCORE = "nincs"


class FormalRow(BaseModel):
    """One line of rows.jsonl: an A1 check of a profile level, or one seeded-defect mutant."""

    kind: Literal["profile", "mutant"]
    level: str  # A1: the checked level; mutant: the expected level (the operator's level)
    profile: str | None = None  # A1 only
    shapes_file: str | None = None  # mutant only
    operator: str | None = None
    site: str | None = None
    in_scope: bool | None = None
    ok: bool | None = None  # A1 only: the level reported ok
    caught: bool | None = None  # mutant: the own level reported not ok; None when it raised
    flagged_levels: list[str] = []  # mutant: the levels that reported anything
    findings: list[str] = []  # A1: findings of the level
    error: str | None = None  # a check raised: neither caught nor survived


def _run_levels(
    shapes: Graph, loader: OntologyLoader, profile: str
) -> dict[Level, LevelResult | Exception]:
    entry = loader.entry(profile)
    checks = {
        "meta-shacl": lambda: check_meta_shacl(shapes),
        "satisfiability": lambda: check_satisfiability(shapes),
        "alignment": lambda: check_alignment(
            shapes, loader.ontology(), entry.covered_roots, entry.covered_namespaces
        ),
    }
    results: dict[Level, LevelResult | Exception] = {}
    for level in LEVELS:
        try:
            results[level] = checks[level]()
        except Exception as exc:  # an infrastructure failure is recorded, never scored
            results[level] = exc
    return results


def _error_text(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _profile_rows(loader: OntologyLoader) -> list[FormalRow]:
    rows: list[FormalRow] = []
    for profile in loader.profiles():
        results = _run_levels(loader.shapes_for(profile), loader, profile)
        for level in LEVELS:
            result = results[level]
            if isinstance(result, Exception):
                rows.append(FormalRow(kind="profile", level=level, profile=profile,
                                      ok=False, error=_error_text(result)))
            else:
                rows.append(FormalRow(kind="profile", level=level, profile=profile,
                                      ok=result.ok, findings=result.findings))
    return rows


def _mutant_rows(loader: OntologyLoader) -> list[FormalRow]:
    profile_of_file: dict[str, str] = {}
    for profile in loader.profiles():
        profile_of_file.setdefault(loader.entry(profile).shapes, profile)
    rows: list[FormalRow] = []
    for shapes_file in sorted(profile_of_file):
        profile = profile_of_file[shapes_file]
        for mutant in shape_mutants(loader.shapes_for(profile), shapes_file):
            results = _run_levels(mutant.graph, loader, profile)
            own = results[mutant.level]
            errors = [f"{lv}: {_error_text(r)}" for lv, r in results.items()
                      if isinstance(r, Exception)]
            flagged: list[str] = [lv for lv, r in results.items()
                                  if not isinstance(r, Exception) and not r.ok]
            rows.append(FormalRow(
                kind="mutant", level=mutant.level, shapes_file=shapes_file,
                operator=mutant.operator, site=mutant.site, in_scope=mutant.in_scope,
                caught=None if isinstance(own, Exception) else not own.ok,
                flagged_levels=flagged, error="; ".join(errors) or None,
            ))
    return rows


def _percent(caught: int, generated: int) -> str:
    return f"{100 * caught / generated:.1f}%".replace(".", ",") if generated else NO_SCORE


def _summary(rows: list[FormalRow], precondition_ok: bool, loader: OntologyLoader) -> str:
    profile_rows = [r for r in rows if r.kind == "profile"]
    mutants = [r for r in rows if r.kind == "mutant"]
    lines = ["# A blokk: formális verifikáció, hibabevitellel az alakzatokba", ""]
    if not precondition_ok:
        lines += [
            "**Az előfeltétel sérült:** a mutálatlan alakzatok nem mennek át mindhárom szinten, "
            "ezért mutációs pontszám nem készült.", "",
        ]
    lines += ["## A1: a mutálatlan profilok", "",
              "| Profil | " + " | ".join(LEVELS) + " |", "|---|---|---|---|"]
    for profile in loader.profiles():
        cells = []
        for level in LEVELS:
            row = next(r for r in profile_rows if r.profile == profile and r.level == level)
            cells.append("hiba" if row.error else ("OK" if row.ok else "NEM OK"))
        lines.append(f"| {profile} | " + " | ".join(cells) + " |")
    lines.append("")

    scoped = [m for m in mutants if m.in_scope]
    generated: Counter[tuple[str, str]] = Counter()
    caught: Counter[tuple[str, str]] = Counter()
    for m in scoped:
        assert m.shapes_file is not None
        generated[(m.shapes_file, m.level)] += 1
        caught[(m.shapes_file, m.level)] += bool(m.caught)
    files = sorted({m.shapes_file for m in mutants if m.shapes_file})
    lines += ["## A2: mutációs pontszám (az előre rögzített hibaosztályok)", "",
              "| Alakzatfájl | Szint | Generált | Elkapott | Pontszám |", "|---|---|---|---|---|"]
    for shapes_file in files:
        for level in LEVELS:
            n, c = generated[(shapes_file, level)], caught[(shapes_file, level)]
            lines.append(f"| {shapes_file} | {level} | {n} | {c} | {_percent(c, n)} |")
    lines += ["", "A pontszám nevezője a szinthez tartozó, előre rögzített hibaosztályokból "
              "generált mutánsok száma. Ahol nincs mutáns, ott nincs pontszám.", ""]

    survivors = [m for m in scoped if m.caught is False]
    lines += ["## A3: túlélő mutánsok (az előre rögzített hibaosztályokból)", ""]
    if survivors:
        lines += ["| Alakzatfájl | Szint | Operátor | Hely |", "|---|---|---|---|"]
        lines += [f"| {m.shapes_file} | {m.level} | {m.operator} | {m.site} |"
                  for m in survivors]
    else:
        lines.append("Nincs túlélő mutáns.")
    lines.append("")

    lines += ["## A4: a verifikátor korlátai (a pontszámon kívüli operátorok)", "",
              "Ezek is kielégíthetetlen kényszerek: üres `sh:in` lista, illetve olyan "
              "`sh:pattern`, amelyre a felsorolás egyik eleme sem illik. A kielégíthetőségi "
              "szint leírása minden ilyen kényszerre szól, a megvalósítása viszont csak a "
              "minimum és maximum párokat és az adattípusok ütközését vizsgálja. A pontszámba "
              "azért nem számítanak bele, mert nem szerepelnek az előre rögzített "
              "hibaosztályok között.", "",
              "| Operátor | Szint | Generált | Elkapott |", "|---|---|---|---|"]
    extra_levels: list[str] = []
    for op in (o for o in OPERATORS if not o.in_scope):
        mine = [m for m in mutants if m.operator == op.name]
        lines.append(f"| {op.name} | {op.level} | {len(mine)} | "
                     f"{sum(bool(m.caught) for m in mine)} |")
        if op.level not in extra_levels:
            extra_levels.append(op.level)
    lines.append("")
    for extra_level in extra_levels:
        every = [m for m in mutants if m.level == extra_level]
        hits = sum(bool(m.caught) for m in every)
        lines.append(f"Ezekkel együtt a {extra_level} szint {len(every)} mutánsból {hits} darabot "
                     f"fogott meg ({_percent(hits, len(every))}).")
    if extra_levels:
        lines.append("")

    per_operator: dict[str, int] = defaultdict(int)
    for m in mutants:
        assert m.operator is not None
        per_operator[m.operator] += 1
    lines += ["## Generált mutánsok operátoronként", "", "| Operátor | Generált |", "|---|---|"]
    lines += [f"| {op.name} | {per_operator[op.name]} |" for op in OPERATORS]
    lines.append("")

    errored = [r for r in rows if r.error]
    lines += ["## Hibával leállt ellenőrzések", ""]
    if errored:
        lines += ["Ezek sem elkapottnak, sem túlélőnek nem számítanak.", "",
                  "| Fajta | Szint | Hely | Hiba |", "|---|---|---|---|"]
        for r in errored:
            where = r.profile or f"{r.shapes_file}: {r.operator} {r.site}"
            error = (r.error or "").replace("|", "/")
            lines.append(f"| {r.kind} | {r.level} | {where} | {error} |")
    else:
        lines.append("Nem volt ilyen.")
    lines.append("")
    return "\n".join(lines)


def run_formal(out_dir: Path) -> int:
    """Write rows.jsonl and summary.md into `out_dir` (replacing earlier ones); exit code.

    Non-zero when an unmutated profile fails a level (the scores would mean nothing) or when
    a check raised.
    """
    loader = OntologyLoader()
    rows = _profile_rows(loader)
    precondition_ok = all(r.ok for r in rows)
    if precondition_ok:
        rows += _mutant_rows(loader)
    out_dir.mkdir(parents=True, exist_ok=True)
    rows_path = out_dir / ROWS_FILE
    rows_path.unlink(missing_ok=True)
    for row in rows:
        append_model(rows_path, row)
    (out_dir / SUMMARY_FILE).write_text(
        _summary(rows, precondition_ok, loader), encoding="utf-8", newline="\n"
    )
    failed = not precondition_ok or any(r.error for r in rows)
    if failed:
        print("formal: the precondition failed or a check raised, see summary.md", file=sys.stderr)
    return 1 if failed else 0
