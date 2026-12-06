"""Block B: the validator's accuracy without a model (B1 to B3).

Everything runs in-process on `Aggregator(OntologyLoader(), ai=None)`: no HTTP, no model.
B1 validates the mutants of `evalkit.record_mutation` against their profile; their expectations
come from the generator, the validator's answer is the measured value. B2 validates every
Hungarian TAD record the scraper's data API loads against `edu:CourseDescription`. B3 runs the
best-match profile detection on the valid records of the record profiles, on their
single-defect mutants and on records of no registered profile. The files are byte-identical
across runs: no timestamps, fixed order, a fixed seed for the B2 sample.
"""

import logging
import random
import sys
import warnings
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel
from validator.aggregator import Aggregator
from validator.models import MultiValidationResult, OverallStatus, ValidationResult
from validator.multi import validate_multi
from validator.ontology_loader import OntologyLoader

from evalkit.jsonl import append_model
from evalkit.record_mutation import (
    DEFECT_OPERATORS,
    MULTI_DEFECT_OPERATORS,
    NEUTRAL_OPERATORS,
    OPERATORS,
    OUTCOMES,
    PATH_SEPARATOR,
    Constraint,
    RecordMutant,
    outcome_of,
    profile_constraints,
    record_mutants,
    seed_outcome,
)
from evalkit.record_sources import (
    TAD_PROFILE,
    SeedRecord,
    TadSelection,
    foreign_records,
    hungarian_tad_records,
    tad_selection,
    valid_seed_records,
)
from evalkit.report import SUMMARY_FILE
from evalkit.stats import confusion, format_rate, percent, precision_recall_specificity

ROWS_FILE = "rows.jsonl"
TAD_SAMPLE_FILE = "tad_sample.md"
TAD_SAMPLE_SIZE = 20
TAD_SAMPLE_SEED = 20261126  # the fixed seed of the B2 sample for the manual read
# Operators whose mutants carry ill-typed literals on purpose (see `_quiet_ill_typed_literals`).
ILL_TYPED_OPERATORS = frozenset({"wrong_datatype"})
NONE_CLASS = "none"  # B3: the record belongs to no registered profile
NO_CLASS_STATUSES = frozenset({OverallStatus.INVALID_SEMANTIC_MISMATCH,
                               OverallStatus.INVALID_UNKNOWN_PROFILE})
REASON_NESTED = "sh:node alatt"
REASON_NO_OPERATOR = "nincs rá operátor"
REASON_NO_SITE = "egyik kiinduló rekordban sincs rá hely"


class ValidatorRow(BaseModel):
    """One line of rows.jsonl. `kind`: a valid seed record (precondition), a B1 mutant, a B2
    TAD record or a B3 detection. The record body is never stored."""

    kind: Literal["seed", "mutant", "tad", "detection"]
    profile: str | None = None  # the profile validated against (None for a detection)
    seed_id: str | None = None  # seed, mutant and detection: the record it starts from
    source: str | None = None  # seed: its source; detection: "seed", "mutant" or "foreign"
    course_code: str | None = None  # tad only
    operator: str | None = None
    path: str | None = None
    expected: str | None = None  # an outcome; for a detection the expected class
    expected_status: str | None = None
    outcome: str | None = None  # None when the validation raised
    status: str | None = None
    rejected_by: Literal["structural", "shacl"] | None = None
    violated_paths: list[str] = []  # severity Violation
    warning_paths: list[str] = []  # severity Warning
    predicted: str | None = None  # detection only
    agrees: bool | None = None  # observed == expected; None when the validation raised
    error: str | None = None


def predicted_class(multi: MultiValidationResult) -> str:
    """The profile of the best match, or NONE_CLASS when the best match says the record is of
    no profile (semantic mismatch, unknown profile)."""
    best = multi.best_match
    if best is None or best.overall_status in NO_CLASS_STATUSES:
        return NONE_CLASS
    return best.domain_profile


def _error_text(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _observed(result: ValidationResult) -> dict[str, Any]:
    outcome = outcome_of(result)
    rejected_by: Literal["structural", "shacl"] | None = None
    if not result.structurally_valid:
        rejected_by = "structural"
    elif not result.shacl_conforms:
        rejected_by = "shacl"
    return {
        "outcome": outcome,
        "status": result.overall_status.value,
        "rejected_by": rejected_by,
        "violated_paths": sorted({v.path for v in result.shacl_violations
                                  if v.severity == "Violation"}),
        "warning_paths": sorted({v.path for v in result.shacl_violations
                                 if v.severity == "Warning"}),
    }


def own_path_hit(row: ValidatorRow) -> bool | None:
    """Whether the validator reports a defect mutant at its own mutated path (every path of a
    drop_three_required mutant; among the warnings for a warning-level operator); None for a
    neutral mutant or a validation that raised."""
    if row.operator not in DEFECT_OPERATORS or row.error is not None or row.path is None:
        return None
    warning_level = DEFECT_OPERATORS[row.operator][1] == "Warning"
    reported = row.warning_paths if warning_level else row.violated_paths
    return set(row.path.split(PATH_SEPARATOR)) <= set(reported)


def _quiet_for(operator: str | None) -> AbstractContextManager[None]:
    return _quiet_ill_typed_literals() if operator in ILL_TYPED_OPERATORS else nullcontext()


async def _validate(aggregator: Aggregator, record: dict[str, Any], profile: str,
                    resource_id: str | None, operator: str | None = None
                    ) -> tuple[ValidationResult | None, dict[str, Any]]:
    try:
        with _quiet_for(operator):
            result = await aggregator.validate(record, profile, resource_id)
    except Exception as exc:  # an infrastructure failure is recorded, never scored
        return None, {"error": _error_text(exc)}
    return result, _observed(result)


async def _seed_rows(aggregator: Aggregator, loader: OntologyLoader,
                     seeds: list[SeedRecord]) -> list[ValidatorRow]:
    rows = []
    for seed in seeds:
        _, observed = await _validate(aggregator, seed.record, seed.profile, seed.seed_id)
        expected = seed_outcome(seed.profile, seed.record, loader)
        rows.append(ValidatorRow(
            kind="seed", profile=seed.profile, seed_id=seed.seed_id, source=seed.source,
            expected=expected, expected_status=OverallStatus.VALID.value, **observed,
            agrees=None if "error" in observed else observed["outcome"] == expected,
        ))
    return rows


async def _mutant_rows(aggregator: Aggregator, loader: OntologyLoader, seeds: list[SeedRecord]
                       ) -> tuple[list[ValidatorRow], list[RecordMutant]]:
    rows: list[ValidatorRow] = []
    mutants: list[RecordMutant] = []
    for seed in seeds:
        for mutant in record_mutants(seed.profile, seed.seed_id, seed.record, loader):
            mutants.append(mutant)
            _, observed = await _validate(aggregator, mutant.record, mutant.profile,
                                          mutant.seed_id, mutant.operator)
            rows.append(ValidatorRow(
                kind="mutant", profile=mutant.profile, seed_id=mutant.seed_id,
                operator=mutant.operator, path=mutant.path, expected=mutant.expected,
                expected_status=mutant.expected_status, **observed,
                agrees=None if "error" in observed else observed["outcome"] == mutant.expected,
            ))
    return rows, mutants


async def _tad_rows(aggregator: Aggregator, records: list[dict[str, Any]]
                    ) -> tuple[list[ValidatorRow], dict[str, list[tuple[str, str, str]]]]:
    rows: list[ValidatorRow] = []
    messages: dict[str, list[tuple[str, str, str]]] = {}
    for record in records:
        code = str(record.get("courseCode"))
        result, observed = await _validate(aggregator, record, TAD_PROFILE, code)
        rows.append(ValidatorRow(kind="tad", profile=TAD_PROFILE, course_code=code, **observed))
        if result is not None:
            messages[code] = sorted({(v.path, v.severity, v.message)
                                     for v in result.shacl_violations})
    return rows, messages


async def _detection_rows(aggregator: Aggregator, loader: OntologyLoader,
                          seeds: list[SeedRecord], mutants: list[RecordMutant]
                          ) -> list[ValidatorRow]:
    record_profiles = set(loader.profiles(kind="record"))
    inputs: list[tuple[str, str, str | None, str | None, str, dict[str, Any]]] = []
    inputs += [("seed", s.seed_id, None, None, s.profile, s.record)
               for s in seeds if s.profile in record_profiles]
    inputs += [("mutant", m.seed_id, m.operator, m.path, m.profile, m.record) for m in mutants
               if m.profile in record_profiles and m.operator in DEFECT_OPERATORS
               and m.operator not in MULTI_DEFECT_OPERATORS]
    inputs += [("foreign", fid, None, None, NONE_CLASS, record)
               for fid, record in foreign_records()]
    rows = []
    for source, seed_id, operator, path, expected, record in inputs:
        row = ValidatorRow(kind="detection", seed_id=seed_id, source=source, operator=operator,
                           path=path, expected=expected)
        try:
            with _quiet_for(operator):
                multi = await validate_multi(aggregator, loader, record, "all", "best-match",
                                             None)
        except Exception as exc:  # an infrastructure failure is recorded, never scored
            row.error = _error_text(exc)
        else:
            row.predicted = predicted_class(multi)
            row.status = multi.overall_status.value
            row.agrees = row.predicted == expected
        rows.append(row)
    return rows


# --- the report ----------------------------------------------------------------------------

def _cell(text: object) -> str:
    return str(text).replace("|", "/").replace("\n", " ")


def _confusion_lines(expected: Sequence[str], actual: Sequence[str],
                     labels: Sequence[str]) -> list[str]:
    matrix = confusion(expected, actual, labels)
    lines = ["| Várt \\ kapott | " + " | ".join(labels) + " | Összesen |",
             "|---" * (len(labels) + 2) + "|"]
    for label, row in zip(labels, matrix, strict=True):
        lines.append(f"| {label} | " + " | ".join(str(n) for n in row) + f" | {sum(row)} |")
    totals = [sum(row[j] for row in matrix) for j in range(len(labels))]
    lines.append("| Összesen | " + " | ".join(str(n) for n in totals)
                 + f" | {sum(totals)} |")
    return lines


def _seed_section(rows: list[ValidatorRow], loader: OntologyLoader) -> list[str]:
    seeds = [r for r in rows if r.kind == "seed"]
    lines = ["## Kiinduló rekordok (előfeltétel)", "",
             "Minden profilhoz legalább három érvényes kiinduló rekord. Forrás szerint: a "
             "validátor érvényes fixture-jei (fixture), a katalógus-seed VALID mintái és "
             "ajánlatai (catalog-seed), a TAD-rekordok (tad), a kézzel írt rekordok "
             "(hand-written).", "",
             "| Profil | Kiinduló rekord | Forrás szerint | conforms | conforms_with_warning "
             "| nonconforming | Hiba |", "|---|---|---|---|---|---|---|"]
    for profile in loader.profiles():
        mine = [r for r in seeds if r.profile == profile]
        by_source = Counter(r.source for r in mine)
        sources = ", ".join(f"{s} {n}" for s, n in sorted(by_source.items()))
        counts = Counter(r.outcome for r in mine)
        lines.append(f"| {profile} | {len(mine)} | {sources} | " + " | ".join(
            str(counts[o]) for o in OUTCOMES) + f" | {sum(bool(r.error) for r in mine)} |")
    lines.append("")
    off = [r for r in seeds if r.agrees is False]
    lines += ["A semleges operátorok várt kimenete a kiinduló rekord alakzatokból számított "
              "kimenete (`record_mutation.seed_outcome`). Ahol ez eltér a validátor válaszától "
              "a kiinduló rekordon:", ""]
    if off:
        lines += ["| Profil | Kiinduló rekord | Várt | Kapott | Figyelmeztetett útvonalak |",
                  "|---|---|---|---|---|"]
        lines += [f"| {r.profile} | {r.seed_id} | {r.expected} | {r.outcome} | "
                  f"{', '.join(r.warning_paths)} |" for r in off]
    else:
        lines.append("Nincs eltérés.")
    lines.append("")
    return lines


def _operator_lines(mutants: list[ValidatorRow]) -> list[str]:
    """The pooled caught counts of the defect operators, with the own-path column."""
    lines = ["Megfogott: a validátor kimenete a várt kimenet (a drop_warning_level operátornál "
             "conforms_with_warning, a többinél nonconforming). A saját útvonalán: a megfogott "
             "mutánsok közül azok, amelyeknél a validátor a mutált útvonalat jelzi "
             "(drop_three_required esetén mindhárom útvonalat, drop_warning_level esetén "
             "figyelmeztetésként).", "",
             "| Operátor | Generált | Megfogott | A saját útvonalán | Arány | Hiba |",
             "|---|---|---|---|---|---|"]
    for op in DEFECT_OPERATORS:
        mine = [r for r in mutants if r.operator == op]
        ok = [r for r in mine if r.error is None]
        caught = sum(bool(r.agrees) for r in ok)
        own = sum(bool(r.agrees) and bool(own_path_hit(r)) for r in ok)
        lines.append(f"| {op} | {len(mine)} | {caught} | {own} | {percent(caught, len(ok))} "
                     f"| {len(mine) - len(ok)} |")
    lines.append("")
    elsewhere = [r for r in mutants if r.agrees and own_path_hit(r) is False]
    lines += ["Megfogott mutánsok, amelyeket a validátor nem a saját útvonalukon jelez:", ""]
    if elsewhere:
        lines += ["| Profil | Kiinduló rekord | Operátor | Útvonal | Sértett útvonalak "
                  "| Figyelmeztetett útvonalak |", "|---|---|---|---|---|---|"]
        lines += [f"| {r.profile} | {r.seed_id} | {r.operator} | {r.path} | "
                  f"{', '.join(r.violated_paths)} | {', '.join(r.warning_paths)} |"
                  for r in elsewhere]
    else:
        lines.append("Nincs ilyen mutáns.")
    lines.append("")
    return lines


def _profile_operator_lines(mutants: list[ValidatorRow], profiles: list[str]) -> list[str]:
    """Caught (for a neutral operator: kept) over generated, per profile and operator."""
    lines = ["A cella: a várt kimenetű mutánsok száma / a generált mutánsok száma (a semleges "
             "operátornál a kiinduló rekord kimenetét megtartók). A hibával leállt validálások "
             "egyik számban sincsenek benne. Üres a cella, ahol az operátornak a profil egyik "
             "kiinduló rekordjában sincs helye.", "",
             "| Profil | " + " | ".join(OPERATORS) + " |", "|---" * (len(OPERATORS) + 1) + "|"]
    for profile in profiles:
        cells = []
        for op in OPERATORS:
            mine = [r for r in mutants if r.profile == profile and r.operator == op]
            ok = [r for r in mine if r.error is None]
            cells.append(f"{sum(bool(r.agrees) for r in ok)}/{len(ok)}" if mine else "")
        lines.append(f"| {profile} | " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def _reasons_sentence(unexercised: list[tuple[str, Constraint, str]]) -> str:
    texts = {REASON_NESTED: "a `sh:node` alatti kényszereket nem mutáljuk",
             REASON_NO_OPERATOR: "egyes kényszerekre nincs operátor",
             REASON_NO_SITE: "egyes kényszerekre egyik kiinduló rekordban sincs hely"}
    present = [texts[r] for r in texts if any(reason == r for _, _, reason in unexercised)]
    if not present:
        return ""
    if len(present) == 1:
        return f" Ennek oka: {present[0]}."
    return " Ennek okai: " + ", ".join(present[:-1]) + f", és {present[-1]}."


def _b1_section(rows: list[ValidatorRow], loader: OntologyLoader,
                unexercised: list[tuple[str, Constraint, str]],
                constraint_total: int) -> list[str]:
    mutants = [r for r in rows if r.kind == "mutant"]
    scored = [r for r in mutants if r.error is None]
    lines = ["## B1: hibabevitel a kiinduló rekordokba", "",
             f"Mutánsok: {len(mutants)}, ebből hibával leállt: {len(mutants) - len(scored)}. "
             "A várt kimenetet az operátor és a profil alakzata adja, nem a validátor.", "",
             "### Tévesztési mátrix profilonként", "",
             "Sorok: a várt kimenet, oszlopok: a validátor kimenete. A pontosság, a felidézés "
             "és a specificitás a nonconforming osztályra vonatkozik.", ""]
    labels = list(OUTCOMES)
    for profile in loader.profiles():
        mine = [r for r in scored if r.profile == profile]
        expected = [str(r.expected) for r in mine]
        actual = [str(r.outcome) for r in mine]
        lines += [f"#### {profile}", ""] + _confusion_lines(expected, actual, labels)
        p, rc, sp = precision_recall_specificity(confusion(expected, actual, labels), labels,
                                                 "nonconforming")
        lines += ["", f"nonconforming: pontosság {format_rate(p)}, felidézés "
                  f"{format_rate(rc)}, specificitás {format_rate(sp)}.", ""]

    lines += ["### Megfogott hibák operátoronként", ""] + _operator_lines(mutants)
    lines += ["### Semleges operátorok", "",
              "A semleges mutáns várt kimenete a kiinduló rekord saját kimenete.", "",
              "| Operátor | Generált | A kiinduló rekord kimenetét megtartotta | Elutasított "
              "| Arány | Hiba |", "|---|---|---|---|---|---|"]
    for op in NEUTRAL_OPERATORS:
        mine = [r for r in mutants if r.operator == op]
        ok = [r for r in mine if r.error is None]
        kept = sum(bool(r.agrees) for r in ok)
        rejected = sum(r.outcome == "nonconforming" for r in ok)
        lines.append(f"| {op} | {len(mine)} | {kept} | {rejected} | {percent(kept, len(ok))} "
                     f"| {len(mine) - len(ok)} |")
    lines.append("")
    lines += ["### Profilonként és operátoronként", "",
              "Az összesített arány mögött a mutánsok nem egyenletesen oszlanak meg a profilok "
              "között.", ""] + _profile_operator_lines(mutants, loader.profiles())

    missed = [r for r in scored if r.agrees is False]
    lines += ["### A várttól eltérő mutánsok", "",
              "Minden mutáns, amelynél a validátor kimenete nem a várt: a 100% alatti "
              "operátorok és az elutasított semleges mutánsok esetei.", ""]
    if missed:
        lines += ["| Profil | Kiinduló rekord | Operátor | Útvonal | Várt | Kapott | Státusz "
                  "| Elutasító réteg | Sértett útvonalak |",
                  "|---|---|---|---|---|---|---|---|---|"]
        lines += [f"| {r.profile} | {r.seed_id} | {r.operator} | {r.path} | {r.expected} | "
                  f"{r.outcome} | {r.status} | {r.rejected_by or ''} | "
                  f"{', '.join(r.violated_paths + r.warning_paths)} |" for r in missed]
    else:
        lines.append("Nincs ilyen mutáns.")
    lines.append("")

    lines += ["### Pontos státusz", "",
              "Az operátorok, amelyekhez a státusz-taxonómia rögzített státuszt ad:", "",
              "| Operátor | Várt státusz | Összevetett | Egyező | Arány |", "|---|---|---|---|---|"]
    for op in OPERATORS:
        mine = [r for r in scored if r.operator == op and r.expected_status is not None]
        if not mine:
            continue
        same = sum(r.status == r.expected_status for r in mine)
        lines.append(f"| {op} | {mine[0].expected_status} | {len(mine)} | {same} | "
                     f"{percent(same, len(mine))} |")
    lines += ["", "A többi operátornál a taxonómia nem rögzít státuszt, ezért a kapott státuszok "
              "eloszlása:", "", "| Operátor | Státusz | Darab |", "|---|---|---|"]
    for op in OPERATORS:
        statuses = Counter(r.status for r in scored
                           if r.operator == op and r.expected_status is None)
        lines += [f"| {op} | {status} | {n} |" for status, n in sorted(statuses.items())]
    lines.append("")

    lines += ["### Elutasító réteg", "",
              "A nonconforming kimenetű mutánsok: a szerkezeti réteg (a JSON-LD nem emelhető "
              "gráffá) vagy a SHACL-réteg utasította el.", "",
              "| Operátor | Szerkezeti réteg | SHACL-réteg |", "|---|---|---|"]
    for op in OPERATORS:
        layers = Counter(r.rejected_by for r in scored if r.operator == op)
        if layers["structural"] or layers["shacl"]:
            lines.append(f"| {op} | {layers['structural']} | {layers['shacl']} |")
    lines.append("")

    lines += ["## Nem gyakorolt kényszerek", "",
              f"A profilok {constraint_total} kényszeréből {len(unexercised)} darabot egyetlen "
              "mutáns sem sért." + _reasons_sentence(unexercised), "",
              "| Profil | Útvonal | Kényszer | Súlyosság | Ok |", "|---|---|---|---|---|"]
    lines += [f"| {profile} | {c.path} | {c.component} | {c.severity} | {reason} |"
              for profile, c, reason in unexercised]
    lines.append("")
    return lines


def _unexercised(rows: list[ValidatorRow], loader: OntologyLoader
                 ) -> tuple[list[tuple[str, Constraint, str]], int]:
    hit = {(r.profile, r.path, DEFECT_OPERATORS[r.operator])
           for r in rows if r.kind == "mutant" and r.operator in DEFECT_OPERATORS}
    found: list[tuple[str, Constraint, str]] = []
    total = 0
    targeted = set(DEFECT_OPERATORS.values())
    for profile in loader.profiles():
        for constraint in profile_constraints(profile, loader):
            total += 1
            key = (constraint.component, constraint.severity)
            if constraint.nested:
                found.append((profile, constraint, REASON_NESTED))
            elif key not in targeted:
                found.append((profile, constraint, REASON_NO_OPERATOR))
            elif (profile, constraint.path, key) not in hit:
                found.append((profile, constraint, REASON_NO_SITE))
    return found, total


def _b2_section(rows: list[ValidatorRow], selection: TadSelection, sample_size: int,
                violating: int) -> list[str]:
    tad = [r for r in rows if r.kind == "tad"]
    ok = [r for r in tad if r.error is None]
    counts = Counter(r.outcome for r in ok)
    conforming = counts["conforms"] + counts["conforms_with_warning"]
    lines = [f"## B2: a magyar TAD-rekordok az {TAD_PROFILE} profil ellen", "",
             "A blokk pontosan azokat a magyar rekordokat validálja, amelyeket a scraper "
             "adat-API-ja betölt (`tad_scraper.api._load_records`).", "",
             "| Kiválasztás | Darab |", "|---|---|",
             f"| a `subjects.json` tárgyai | {selection.subjects} |",
             f"| ebből magyar rekord lett | {selection.records} |",
             f"| kimaradt: nincs magyar adatlap | {selection.no_hungarian_datasheet} |",
             f"| kimaradt: sem a tárgynak, sem az adatlapnak nincs kreditje | "
             f"{selection.no_credit} |", f"| validált rekord | {len(tad)} |", "",
             "A kredit nélküli tárgyból nem készül rekord (`tad_scraper.record.to_course_record`), "
             "ezért a hiányzó kredit a megfelelési arányban sosem jelenik meg sértésként: az arány "
             "csak a felépített rekordokra vonatkozik.", "",
             "| Kimenet | Rekord | Arány |", "|---|---|---|"]
    lines += [f"| {o} | {counts[o]} | {percent(counts[o], len(ok))} |" for o in OUTCOMES]
    lines += [f"| hiba | {len(tad) - len(ok)} | |", "",
              f"Megfelelési arány (conforms vagy conforms_with_warning): {conforming} / "
              f"{len(ok)}, {percent(conforming, len(ok))}.", "",
              "### Sértett útvonalak", "", "| Útvonal | Súlyosság | Rekord |", "|---|---|---|"]
    per_path: Counter[tuple[str, str]] = Counter()
    for r in ok:
        per_path.update((p, "Violation") for p in r.violated_paths)
        per_path.update((p, "Warning") for p in r.warning_paths)
    for (path, severity), n in sorted(per_path.items(), key=lambda i: (-i[1], i[0])):
        lines.append(f"| {path} | {severity} | {n} |")
    if not per_path:
        lines.append("| nincs | | 0 |")
    lines += ["", f"A kézi átnézésre szánt minta a `{TAD_SAMPLE_FILE}` fájlban: {sample_size} "
              f"rekord a {violating} legalább egy SHACL-eredményt (Violation vagy Warning) "
              "jelző rekordból, rögzített kezdőértékű véletlen mintavétellel "
              f"(`TAD_SAMPLE_SEED` = {TAD_SAMPLE_SEED}).", ""]
    return lines


def _b3_section(rows: list[ValidatorRow], loader: OntologyLoader) -> list[str]:
    detections = [r for r in rows if r.kind == "detection"]
    ok = [r for r in detections if r.error is None]
    labels = [*loader.profiles(kind="record"), NONE_CLASS]
    lines = ["## B3: profilfelismerés", "",
             "`validate_multi(..., \"all\", \"best-match\", None)` a négy rekordprofilon. A "
             "bemenetek: a négy rekordprofil érvényes kiinduló rekordjai, azok egyhibás mutánsai "
             "(a drop_warning_level mutánsokkal együtt, a drop_three_required és a semleges "
             "operátorok mutánsai nélkül), valamint az idegen rekordok. A jósolt osztály a "
             f"legjobb találat profilja, vagy `{NONE_CLASS}`, ha a legjobb találat státusza "
             "INVALID_SEMANTIC_MISMATCH vagy INVALID_UNKNOWN_PROFILE. A várt osztály a kiinduló "
             f"rekord profilja, idegen rekordnál `{NONE_CLASS}`.", "",
             "| Bemenet | Darab | Helyes | Arány | Hiba |", "|---|---|---|---|---|"]
    for source in ("seed", "mutant", "foreign"):
        mine = [r for r in detections if r.source == source]
        good = [r for r in mine if r.error is None]
        right = sum(bool(r.agrees) for r in good)
        lines.append(f"| {source} | {len(mine)} | {right} | {percent(right, len(good))} | "
                     f"{len(mine) - len(good)} |")
    right = sum(bool(r.agrees) for r in ok)
    lines += [f"| összesen | {len(detections)} | {right} | {percent(right, len(ok))} | "
              f"{len(detections) - len(ok)} |", "", "### Tévesztési mátrix", "",
              "Sorok: a várt osztály, oszlopok: a jósolt osztály.", ""]
    lines += _confusion_lines([str(r.expected) for r in ok], [str(r.predicted) for r in ok],
                              labels)
    lines.append("")
    wrong = [r for r in ok if r.agrees is False]
    if wrong:
        lines += ["### Téves felismerések", "",
                  "| Bemenet | Kiinduló rekord | Operátor | Útvonal | Várt | Jósolt | Státusz |",
                  "|---|---|---|---|---|---|---|"]
        lines += [f"| {r.source} | {r.seed_id} | {r.operator or ''} | {r.path or ''} | "
                  f"{r.expected} | {r.predicted} | {r.status} |" for r in wrong]
        lines.append("")
    return lines


def _error_section(rows: list[ValidatorRow]) -> list[str]:
    errored = [r for r in rows if r.error]
    lines = ["## Hibával leállt validálások", ""]
    if errored:
        lines += ["Ezek sem megfogottnak, sem elszalasztottnak nem számítanak.", "",
                  "| Fajta | Profil | Rekord | Operátor | Útvonal | Hiba |",
                  "|---|---|---|---|---|---|"]
        lines += [f"| {r.kind} | {r.profile or ''} | {r.seed_id or r.course_code} | "
                  f"{r.operator or ''} | {r.path or ''} | {_cell(r.error)} |" for r in errored]
    else:
        lines.append("Nem volt ilyen.")
    lines.append("")
    return lines


def _summary(rows: list[ValidatorRow], precondition_ok: bool, loader: OntologyLoader,
             selection: TadSelection | None, sample_size: int, violating: int) -> str:
    lines = ["# B blokk: a validátor pontossága modell nélkül", "",
             "Folyamaton belüli futás, `Aggregator(OntologyLoader(), ai=None)`: az AI-réteg ki "
             "van kapcsolva, nincs hálózat.", ""]
    if not precondition_ok:
        lines += ["**Az előfeltétel sérült:** egy kiinduló rekord nonconforming, vagy a "
                  "validálása hibával leállt, ezért mutáns, B2 és B3 nem készült.", ""]
    lines += _seed_section(rows, loader)
    if precondition_ok and selection is not None:
        unexercised, total = _unexercised(rows, loader)
        lines += _b1_section(rows, loader, unexercised, total)
        lines += _b2_section(rows, selection, sample_size, violating)
        lines += _b3_section(rows, loader)
    lines += _error_section(rows)
    return "\n".join(lines)


def _tad_sample(rows: list[ValidatorRow], messages: dict[str, list[tuple[str, str, str]]]
                ) -> tuple[str, int, int]:
    violating = [r for r in rows if r.kind == "tad" and r.error is None
                 and (r.violated_paths or r.warning_paths)]
    size = min(TAD_SAMPLE_SIZE, len(violating))
    picked = sorted(random.Random(TAD_SAMPLE_SEED).sample(violating, size),
                    key=lambda r: str(r.course_code))
    lines = ["# B2 minta: SHACL-eredményt jelző TAD-rekordok kézi átnézésre", "",
             f"{size} rekord a {len(violating)} legalább egy SHACL-eredményt (Violation vagy "
             f"Warning) jelző magyar TAD-rekordból, `random.Random({TAD_SAMPLE_SEED})` "
             "mintavétellel, tárgykód szerint rendezve. A minta a csak figyelmeztetést jelző "
             "rekordokból is merít. Rekordonként a tárgykód, a kimenet, "
             "a státusz, a sértett útvonalak és az alakzat üzenete; a rekord szabad szöveges "
             "mezői nem szerepelnek.", ""]
    for row in picked:
        code = str(row.course_code)
        lines += [f"## {code}", "", f"Kimenet: {row.outcome}, státusz: {row.status}.", "",
                  "| Útvonal | Súlyosság | Üzenet |", "|---|---|---|"]
        lines += [f"| {path} | {severity} | {_cell(message)} |"
                  for path, severity, message in messages.get(code, [])]
        lines.append("")
    if not picked:
        lines += ["Nincs ilyen rekord.", ""]
    return "\n".join(lines), size, len(violating)


@contextmanager
def _quiet_ill_typed_literals() -> Iterator[None]:
    """The ILL_TYPED_OPERATORS mutants carry ill-typed literals on purpose ("not-a-integer" as
    xsd:integer); rdflib logs a traceback or warns for each while lifting them. The validator's
    verdict on them is the measured value, so the messages are silenced while such a mutant is
    validated, and only then: an ill-typed literal anywhere else is still logged."""
    term_logger = logging.getLogger("rdflib.term")
    level = term_logger.level
    term_logger.setLevel(logging.ERROR)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Parsing weird boolean")
            yield
    finally:
        term_logger.setLevel(level)


def _write(out_dir: Path, rows: list[ValidatorRow], summary: str, sample: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows_path = out_dir / ROWS_FILE
    rows_path.unlink(missing_ok=True)
    for row in rows:
        append_model(rows_path, row)
    (out_dir / SUMMARY_FILE).write_text(summary, encoding="utf-8", newline="\n")
    (out_dir / TAD_SAMPLE_FILE).write_text(sample, encoding="utf-8", newline="\n")


async def run_validator_eval(out_dir: Path) -> int:
    """Write rows.jsonl, summary.md and tad_sample.md into `out_dir` (replacing earlier ones);
    the exit code.

    Non-zero when a seed record is nonconforming or its validation raised (the precondition:
    nothing else is measured then) or when any validation raised. The rates never change it.
    """
    loader = OntologyLoader()
    aggregator = Aggregator(loader, ai=None)
    seeds = valid_seed_records()
    rows = await _seed_rows(aggregator, loader, seeds)
    precondition_ok = all(r.error is None and r.outcome != "nonconforming" for r in rows)
    selection: TadSelection | None = None
    messages: dict[str, list[tuple[str, str, str]]] = {}
    if precondition_ok:
        mutant_rows, mutants = await _mutant_rows(aggregator, loader, seeds)
        rows += mutant_rows
        records = hungarian_tad_records()
        selection = tad_selection()
        print(f"validator: validating the {len(records)} Hungarian TAD records the data API "
              f"loads ({selection.subjects} subjects scraped)")
        tad_rows, messages = await _tad_rows(aggregator, records)
        rows += tad_rows
        rows += await _detection_rows(aggregator, loader, seeds, mutants)
    sample, size, violating = _tad_sample(rows, messages)
    _write(out_dir, rows, _summary(rows, precondition_ok, loader, selection, size, violating),
           sample)
    failed = not precondition_ok or any(r.error for r in rows)
    if failed:
        print("validator: the precondition failed or a validation raised, see summary.md",
              file=sys.stderr)
    return 1 if failed else 0
