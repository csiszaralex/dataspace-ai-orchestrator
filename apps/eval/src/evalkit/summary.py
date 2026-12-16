"""The chapter summary (`thesis-eval summary`): every block summary under headings that
follow the blocks of the evaluation, the cost table of the ledger, and a pointer to the limits
of the evaluation. The headings are not the section titles of the thesis.

Nothing here recomputes a block's numbers: each block's `summary.md` (and the judge's
calibration result) is included as it is on disk, its headings demoted under the chapter's. A
block without its file is "nem futott". The cost table is the ledger's own entries summed per
block. The list of what was not measured lives in one place, `LIMITS_DOC`; the summary only
points to it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from evalkit.ai_layer_eval import AI_LAYER_DIR
from evalkit.calibration import AGREEMENT_FILE, CALIBRATION_DIR
from evalkit.gates import GATES_BLOCK
from evalkit.injection import INJECTION_BLOCK
from evalkit.jsonl import read_models
from evalkit.judge import JUDGE_DIR
from evalkit.ledger import LEDGER_FILE, CostLedger, LedgerEntry
from evalkit.prices import load_prices
from evalkit.report import SUMMARY_FILE, fmt_usd, md_table

# The results directories of the blocks that have no constant in their own module (the
# `formal` and `validator` commands write here, `thesis-eval scenarios` too).
FORMAL_DIR = "formal"
VALIDATOR_DIR = "validator"
SCENARIOS_BLOCK = "scenarios"

NOT_RUN = "nem futott"
# The list of what the evaluation did not measure, relative to the repository root.
LIMITS_DOC = "docs/kiertekeles.md"
LIMITS_SECTION = "Nem mért / nem ellenőrzött"
# The live runs beside block D: the "Mért eredmény" section of this document.
LIVE_RUNS_DOC = "docs/pdc-adatcsere.md"

# A block summary's top heading becomes level 3, under the chapter's level-2 headings.
_DEMOTE_BY = 2
_MAX_LEVEL = 6
_HEADING = re.compile(r"^(#{1,6})(?=\s)")
_FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Source:
    """One file of the results, under `path` (relative to the results root)."""
    name: str            # how the "nem futott" line names it
    path: tuple[str, ...]


# The headings of the summary and the files under each; the last two are written here (the
# cost table, the pointer to the limits).
CHAPTER: tuple[tuple[str, tuple[Source, ...]], ...] = (
    ("Formális verifikáció", (Source("Az A blokk", (FORMAL_DIR, SUMMARY_FILE)),)),
    ("A validátor pontossága", (
        Source("A B1, B2 és B3 blokk", (VALIDATOR_DIR, SUMMARY_FILE)),
        Source("A B4 blokk", (AI_LAYER_DIR, SUMMARY_FILE)))),
    ("Forgatókönyvek és konfigurációk", (
        Source("A C blokk", (SCENARIOS_BLOCK, SUMMARY_FILE)),
        Source("A bíráló kalibrációja", (JUDGE_DIR, CALIBRATION_DIR, AGREEMENT_FILE)))),
    ("Az adatcsere és a mandátum kapui", (Source("A D blokk", (GATES_BLOCK, SUMMARY_FILE)),)),
    ("Rejtett utasítások", (Source("Az E blokk", (INJECTION_BLOCK, SUMMARY_FILE)),)),
    ("Költség és futásidő", ()),
    ("Korlátok", ()),
)
CHAPTER_HEADINGS: tuple[str, ...] = tuple(heading for heading, _ in CHAPTER)


def demote(text: str, by: int = _DEMOTE_BY) -> str:
    """`text` with every markdown heading `by` levels deeper (at most level 6); lines inside a
    fenced code block are kept."""
    lines = []
    fenced = False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced and (match := _HEADING.match(line)):
            level = min(len(match.group(1)) + by, _MAX_LEVEL)
            line = "#" * level + line[len(match.group(1)):]
        lines.append(line)
    return "\n".join(lines).strip("\n")


def _source_lines(results_dir: Path, sources: Sequence[Source]) -> list[str]:
    lines: list[str] = []
    for source in sources:
        path = results_dir.joinpath(*source.path)
        if path.is_file():
            lines += [demote(path.read_text(encoding="utf-8")), ""]
        else:
            lines += [f"_{source.name}: {NOT_RUN} (nincs `{'/'.join(source.path)}`)._", ""]
    return lines


def _cost_lines(results_dir: Path) -> list[str]:
    """Per ledger block: the entries, the measured and the estimated spend (`estimated`
    entries: a failed call or a model without a price, `evalkit.ledger.CostLedger`), the
    total; then the budget line of `CostLedger` at its defaults."""
    ledger = CostLedger(results_dir / LEDGER_FILE, load_prices())
    entries = read_models(ledger.path, LedgerEntry)
    lines = [
        f"A C blokk futásonkénti költsége, tokenjei és időtartama a „{CHAPTER_HEADINGS[2]}” "
        "szakaszban, a C blokk összesítőjében áll. Ez a szakasz a költségnapló "
        f"(`{LEDGER_FILE}`) összes bejegyzését összegzi blokkonként. Becsült a sikertelen hívás "
        "és az ár nélküli modell bejegyzése (`estimated`), minden más mért.", ""]
    if not entries:
        lines += [f"_A költségnapló üres vagy hiányzik: fizetős hívás {NOT_RUN}._", ""]
    else:
        blocks = list(dict.fromkeys(entry.block for entry in entries))
        rows: list[list[object]] = []
        for block in [*blocks, None]:
            mine = [e for e in entries if block is None or e.block == block]
            measured = sum(e.cost_usd for e in mine if not e.estimated)
            estimated = sum(e.cost_usd for e in mine if e.estimated)
            rows.append([block or "összesen", len(mine), fmt_usd(measured), fmt_usd(estimated),
                         fmt_usd(measured + estimated)])
        lines += [md_table(["Blokk", "Hívás", "Mért költés", "Becsült költés", "Összesen"],
                           rows), ""]
    holds = sum(ledger.holds().values())
    lines += [
        "A keret és a tartalék a napló alapértéke (`DEFAULT_BUDGET_USD`, `DEFAULT_RESERVE_USD`, "
        "`evalkit/ledger.py`). A napló nem rögzíti, ha egy parancs más `--budget-usd` értékkel "
        "futott.", "",
        md_table(["Tétel", "Összeg"], [
            ["Keret", fmt_usd(ledger.budget_usd)],
            ["Tartalék", fmt_usd(ledger.reserve_usd)],
            ["Megállási pont (keret mínusz tartalék)",
             fmt_usd(ledger.budget_usd - ledger.reserve_usd)],
            ["Elköltve", fmt_usd(ledger.spent())],
            ["Nyitott foglalások", fmt_usd(holds)],
            ["Még elkölthető", fmt_usd(ledger.available())],
        ]), ""]
    return lines


def build_summary(results_dir: Path) -> str:
    """The chapter summary of the results under `results_dir`."""
    lines = [
        "# Kiértékelés: összesítő", "",
        f"A blokkok saját összesítői (`{SUMMARY_FILE}`) változatlanul, a mérési blokkokat "
        "követő címsorok alá rendezve, és a költségnapló összegzése. Ez a fájl semmit nem számol "
        "újra.", ""]
    for heading, sources in CHAPTER:
        lines += [f"## {heading}", ""]
        lines += _source_lines(results_dir, sources)
        if heading == CHAPTER_HEADINGS[3]:
            lines += [f"Az élő futások (2026-11-23, 2026-11-26) eredménye: `{LIVE_RUNS_DOC}`, "
                      "„Mért eredmény” szakasz.", ""]
        if heading == CHAPTER_HEADINGS[5]:
            lines += _cost_lines(results_dir)
        if heading == CHAPTER_HEADINGS[6]:
            lines += [f"Amit a kiértékelés nem mért vagy nem ellenőrzött, egy helyen áll: "
                      f"`{LIMITS_DOC}`, „{LIMITS_SECTION}” szakasz.", ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def write_summary(results_dir: Path) -> Path:
    """Write `build_summary` to `SUMMARY_FILE` under `results_dir`; return its path."""
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / SUMMARY_FILE
    path.write_text(build_summary(results_dir), encoding="utf-8", newline="\n")
    return path
