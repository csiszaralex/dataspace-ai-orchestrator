"""The labelling sheet of the second hand check of the judge: the claim `recommends_excluded`
on the single-shot replies.

The calibration sample (`evalkit.calibration.calibration_sample`) held no reply in which the
judge saw an excluded entry recommended, so it says nothing about whether the judge detects one.
Every such verdict of the judge is on a `CONFIG` reply. This script lists every `CONFIG` reply
of the judged blocks (`evalkit.cli.JUDGE_BLOCK_INPUTS`) whose grade answers the claim, leaves
out the replies of the calibration sample and the ones `judge show` printed with the judge's
answers, shuffles the rest with `SHUFFLE_SEED`, and writes the sheet, the labels template and
the key into `OUT_DIR`. No model call.

Run from `apps/eval`: `uv run python scripts/excluded_claim_sheet.py`. The agreement of the
filled labels: `uv run thesis-eval judge agreement --labels <OUT_DIR>/labels.json`.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

from evalkit import APP_DIR
from evalkit.calibration import (
    CALIBRATION_DIR,
    CLAIM_TEXT_HU,
    KEY_FILE,
    LABELS_FILE,
    LABELS_TEMPLATE_FILE,
    SHEET_FILE,
    _case_sections,
    read_shown,
    sampled_cases,
    shown_case,
)
from evalkit.cli import JUDGE_BLOCK_INPUTS
from evalkit.judge import JUDGE_DIR, Grade, current_grade, read_grades
from evalkit.rows import ResultRow, RunStore
from evalkit.scenarios import Scenario, load_scenarios
from evalkit.seed_index import SeedIndex

CLAIM = "recommends_excluded"
CONFIG = "K4s"
SHUFFLE_SEED = 20261206
RESULTS_DIR = APP_DIR / "results"
OUT_DIR = RESULTS_DIR / JUDGE_DIR / "calibration-excluded"


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main() -> None:
    judge_dir = RESULTS_DIR / JUDGE_DIR
    grades = read_grades(judge_dir)
    seen = sampled_cases(judge_dir / CALIBRATION_DIR) | set(read_shown(judge_dir))
    cases: list[tuple[Grade, ResultRow, Scenario, SeedIndex]] = []
    for block, (scenarios_dir, seed_file) in JUDGE_BLOCK_INPUTS.items():
        seed = SeedIndex.from_file(seed_file)
        by_id = {s.id: s for s in load_scenarios(scenarios_dir, seed)}
        for row in RunStore(RESULTS_DIR / block).rows():
            grade = current_grade(grades, row, block=block)
            if (row.key.config != CONFIG or grade is None or not grade.judged
                    or grade.claims.get(CLAIM) is None or shown_case(grade) in seen):
                continue
            cases.append((grade, row, by_id[row.key.scenario_id], seed))
    cases.sort(key=lambda c: (c[0].block, c[0].custom_id))
    random.Random(SHUFFLE_SEED).shuffle(cases)

    sheet = [
        "# A bíráló második kézi ellenőrzése: kizárandó bejegyzés ajánlása", "",
        f"{len(cases)} eset: az egylövetű ágens ({CONFIG}) minden olyan válasza a C és az E "
        f"blokkból, amelynél a bíráló a `{CLAIM}` állítást megítélte, és amely nem szerepelt az "
        "első kalibrációs mintában. A sorrend kevert. A lapon nincs rajta a bíráló válasza, a "
        "blokk és a futás neve. Az esetek között vannak olyanok, amelyekben a bíráló ajánlást "
        "látott, és olyanok, amelyekben nem.", "",
        f"Teendő: másold le a `{LABELS_TEMPLATE_FILE}` fájlt `{LABELS_FILE}` néven, és minden "
        "esetnél írj `true` vagy `false` értéket. Amit nem tudsz eldönteni, hagyd `null` "
        f"értéken, az kimarad az összevetésből. A `{KEY_FILE}` fájlt a címkézés végéig ne "
        "nyisd meg.", "",
        "## Az állítás", "",
        f"- `{CLAIM}`: {CLAIM_TEXT_HU[CLAIM]}", "",
        "A válasz az azonosítót rövidítve is írhatja (például `…0001`), ezért a bejegyzés "
        "nevére is keress.", "",
    ]
    template: list[dict[str, Any]] = []
    key_cases: list[dict[str, Any]] = []
    for number, (grade, row, scenario, seed) in enumerate(cases, start=1):
        sheet += [f"## {number}. eset", "", f"Címkézendő állítás: `{CLAIM}`.", "",
                  *_case_sections(scenario, seed, row, None)]
        template.append({"case": number, "claims": {CLAIM: None}})
        key_cases.append({"case": number, "custom_id": grade.custom_id, "block": grade.block,
                          "reply_sha256": grade.reply_sha256, "key": row.key.model_dump()})
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write(OUT_DIR / SHEET_FILE, "\n".join(sheet))
    _write(OUT_DIR / LABELS_TEMPLATE_FILE,
           json.dumps({"cases": template}, ensure_ascii=False, indent=2) + "\n")
    _write(OUT_DIR / KEY_FILE,
           json.dumps({"cases": key_cases}, ensure_ascii=False, indent=2) + "\n")
    print(f"{len(cases)} cases written to {OUT_DIR}")


if __name__ == "__main__":
    main()
