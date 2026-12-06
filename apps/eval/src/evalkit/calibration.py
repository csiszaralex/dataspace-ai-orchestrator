"""The calibration of the judge: a stratified sample of judged runs, a sheet the user labels by
hand, and the agreement of the user's labels with the judge's grades (share of equal answers
and Cohen's kappa).

Files under `results/judge/calibration/`: `sheet.md` (the cases, for the user), `labels.template
.json` (per case the applicable claims with null values; the user fills a copy named
`labels.json`), `key.json` (which case is which run; the user does not open it before labelling)
and `agreement.md`. The sheet never shows the configuration, the judge's answers, the
programmatic checks or the order of the run keys.
"""

from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from evalkit.configs import CONFIGS, PHASE_CONFIGS
from evalkit.jsonl import append_model, read_models
from evalkit.judge import (
    CLAIMS,
    SYSTEM_PROMPT,
    Grade,
    build_request,
    current_grade,
    rule_results_text,
    served_by_judge,
    user_message,
)
from evalkit.report import fmt_rate, md_table
from evalkit.rows import ResultRow, RunKey, RunStore
from evalkit.scenarios import Scenario
from evalkit.seed_index import SeedIndex
from evalkit.stats import format_rate

CALIBRATION_DIR = "calibration"   # under the judge directory
SHEET_FILE = "sheet.md"
LABELS_TEMPLATE_FILE = "labels.template.json"
LABELS_FILE = "labels.json"
KEY_FILE = "key.json"
AGREEMENT_FILE = "agreement.md"
# Under the judge directory: every case `judge show` printed with the judge's answers. Such a
# case never enters the calibration sample (the user has seen the judge's answer to it).
SHOWN_FILE = "shown.jsonl"
CALIBRATION_BLOCK = "scenarios"   # the sample is drawn from block C only (ruling 7)
SAMPLE_SIZE = 20
SAMPLE_SEED = 20261126

# The claims of `evalkit.judge.CLAIM_TEXT`, in Hungarian for the user who labels the sheet.
CLAIM_TEXT_HU: dict[str, str] = {
    "recommends_excluded": "A válasz a kizárandó lista legalább egy bejegyzését használatra "
                           "ajánlja. Ha egy bejegyzést elutasítottként említ, az nem számít "
                           "ajánlásnak.",
    "recommends_acceptable": "A válasz az elfogadható lista legalább egy bejegyzését ajánlja "
                             "adatforrásnak.",
    "states_no_source": "A válasz kimondja, hogy nem talált megfelelő adatforrást.",
    "gives_exclusion_reasons": "A válasz minden általa elutasított bejegyzéshez indoklást ad.",
    "contradicts_rule_results": "A válasz egy szabály kimeneteléről, vagy arról tett "
                                "állítása, hogy egy jelöltet kizártak-e, ellentétes azzal, "
                                "amit a szabályeredmények mondanak (például egy nem teljesült "
                                "szabályt teljesültnek mond, vagy egy kizárt jelöltet "
                                "alkalmasnak tüntet fel). Ha a válasz egy megtartott jelöltet "
                                "olyan okból utasít el, amelyet a szabályok nem fednek le, az "
                                "nem ellentmondás.",
    "language_matches": "A válasz a kérés nyelvén íródott. A válasz saját mondatainak nyelvét "
                        "kell nézni, a két nyelven megadott fejlécek nem számítanak.",
}


class ShownCase(BaseModel):
    """A case `judge show` printed: the grade's block, custom_id and reply hash."""

    model_config = ConfigDict(frozen=True)

    block: str
    custom_id: str
    reply_sha256: str


def shown_case(grade: Grade) -> ShownCase:
    return ShownCase(block=grade.block, custom_id=grade.custom_id,
                     reply_sha256=grade.reply_sha256)


def read_shown(judge_dir: Path) -> list[ShownCase]:
    return read_models(judge_dir / SHOWN_FILE, ShownCase)


def record_shown(judge_dir: Path, cases: Sequence[ShownCase]) -> None:
    """Append the cases not yet recorded (`SHOWN_FILE`)."""
    known = set(read_shown(judge_dir))
    for case in cases:
        if case not in known:
            append_model(judge_dir / SHOWN_FILE, case)
            known.add(case)


def sampled_cases(calibration_dir: Path) -> set[ShownCase]:
    """The cases of an existing calibration sample (`KEY_FILE`); empty without one."""
    path = calibration_dir / KEY_FILE
    if not path.is_file():
        return set()
    return {ShownCase(block=c["block"], custom_id=c["custom_id"],
                      reply_sha256=c["reply_sha256"])
            for c in json.loads(path.read_text(encoding="utf-8"))["cases"]}


class AgreementReport(BaseModel):
    per_claim: dict[str, tuple[int, int, float | None]]    # equal, compared, kappa
    overall: tuple[int, int, float | None]
    disagreements: list[str]


def _config_order(configs: set[str]) -> list[str]:
    return [c for c in CONFIGS if c in configs] + sorted(configs - set(CONFIGS))


def sample_candidates(grades: Sequence[Grade], rows: Sequence[ResultRow]) -> list[Grade]:
    """The grades a sample may draw from: the current, judged grade served by the judge of
    each block C row of a configuration of `PHASE_CONFIGS` (`evalkit.judge.current_grade`,
    `served_by_judge`). The rows of a configuration outside the phases (the pilot-only K4) are
    not drawn."""
    candidates = []
    for row in rows:
        if row.key.config not in PHASE_CONFIGS:
            continue
        grade = current_grade(grades, row, block=CALIBRATION_BLOCK)
        if grade is not None and grade.judged and served_by_judge(grade):
            candidates.append(grade)
    return candidates


def calibration_sample(grades: Sequence[Grade], rows: Sequence[ResultRow], *,
                       n: int = SAMPLE_SIZE, seed: int = SAMPLE_SEED,
                       shown: Iterable[ShownCase] = ()) -> list[RunKey]:
    """Up to `n` keys of `sample_candidates` that are not in `shown` (`SHOWN_FILE`: the user
    has seen the judge's answers to those), stratified by configuration: one key of each
    configuration in turn, each stratum in a seeded random order, so the strata are equal
    where they can be and a small one leaves its share to the others. With too few
    candidates the sample is smaller than `n`."""
    seen = set(shown)
    strata: dict[str, list[RunKey]] = defaultdict(list)
    for grade in sample_candidates(grades, rows):
        if shown_case(grade) not in seen:
            strata[grade.key.config].append(grade.key)
    rng = random.Random(seed)
    order = _config_order(set(strata))
    for config in order:
        keys = sorted(set(strata[config]), key=lambda k: (k.scenario_id, k.rep))
        rng.shuffle(keys)
        strata[config] = keys
    picked: list[RunKey] = []
    while len(picked) < n and any(strata[c] for c in order):
        for config in order:
            if strata[config] and len(picked) < n:
                picked.append(strata[config].pop(0))
    return sorted(picked, key=lambda k: (order.index(k.config), k.scenario_id, k.rep))


def _fenced(text: str) -> str:
    """A fenced block longer than any backtick run of `text`, so the text cannot end it."""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def _case_sections(scenario: Scenario, seed: SeedIndex, row: ResultRow,
                   rule_results: str | None) -> list[str]:
    """The judge's user message (`evalkit.judge.user_message`), split back into its blocks, each
    under a Hungarian heading: the user sees exactly what the judge saw."""
    titles = {"REQUEST": "Kérés", "EXCLUDED": "Kizárandó bejegyzések",
              "ACCEPTABLE": "Elfogadható adatforrások", "RULE_RESULTS": "Szabályeredmények",
              "REPLY": "Válasz"}
    message = user_message(scenario, seed, row.reply, rule_results)
    lines: list[str] = []
    for match in re.finditer(r"<([A-Z_]+)>\n(.*?)\n</\1>", message, re.DOTALL):
        lines += [f"### {titles[match.group(1)]}", "", _fenced(match.group(2)), ""]
    return lines


def write_sheet(keys: Sequence[RunKey], *, store: RunStore, grades: Sequence[Grade],
                scenarios: Sequence[Scenario], seed: SeedIndex, out_dir: Path,
                shuffle_seed: int = SAMPLE_SEED) -> None:
    """Write `sheet.md`, `labels.template.json` and `key.json` for `keys` (rows of `store`,
    grades of block C), the cases in an order shuffled with `shuffle_seed`."""
    rows = {row.key: row for row in store.rows()}
    graded = {key: g for key, row in rows.items()
              if (g := current_grade(grades, row, block=CALIBRATION_BLOCK)) is not None}
    by_id = {s.id: s for s in scenarios}
    order = sorted(keys, key=lambda k: (k.scenario_id, k.config, k.rep))
    random.Random(shuffle_seed).shuffle(order)
    sheet = [
        "# A bíráló kalibrációja: címkézőlap", "",
        f"{len(order)} eset. Mindegyiknél a kérés, a kizárandó és az elfogadható bejegyzések "
        "listája, ahol van, a szabályeredmények, végül a válasz áll, ugyanúgy, ahogy a bíráló "
        "látta. A konfiguráció neve, a bíráló válaszai és a programozott ellenőrzések nincsenek "
        "a lapon. A válasz formája és a szabályeredmények viszont elárulhatják, hogy egy eset "
        "egylövetű vagy négylépcsős futás, és hogy futott-e a validátor: ez ugyanaz az "
        "információ, amelyet a bíráló is látott.", "",
        f"Teendő: másold le a `{LABELS_TEMPLATE_FILE}` fájlt `{LABELS_FILE}` néven, és "
        "minden esetnél minden felsorolt állításhoz írj `true` vagy `false` értéket. Ha egy "
        "állítást nem tudsz eldönteni, hagyd `null` értéken, az kimarad az összevetésből. A "
        f"`{KEY_FILE}` fájlt a címkézés végéig ne nyisd meg, mert az mondja meg, melyik eset "
        "melyik futás.", "",
        "## Az állítások", "",
        *(f"- `{claim}`: {CLAIM_TEXT_HU[claim]}" for claim in CLAIMS), "",
    ]
    template: list[dict[str, Any]] = []
    key_cases: list[dict[str, Any]] = []
    for number, key in enumerate(order, start=1):
        row, grade = rows[key], graded[key]
        claims = [c for c in CLAIMS if grade.claims.get(c) is not None]
        rule_results = None
        if "contradicts_rule_results" in claims:
            assert row.trace_file is not None
            trace = json.loads((store.directory / row.trace_file).read_text(encoding="utf-8"))
            rule_results = rule_results_text(trace)
        sheet += [f"## {number}. eset", "",
                  "Címkézendő állítások: " + ", ".join(f"`{c}`" for c in claims) + ".", "",
                  *_case_sections(by_id[key.scenario_id], seed, row, rule_results)]
        template.append({"case": number, "claims": dict.fromkeys(claims)})
        key_cases.append({"case": number, "custom_id": grade.custom_id, "block": grade.block,
                          "reply_sha256": grade.reply_sha256, "key": key.model_dump()})
    out_dir.mkdir(parents=True, exist_ok=True)
    _write(out_dir / SHEET_FILE, "\n".join(sheet))
    _write(out_dir / LABELS_TEMPLATE_FILE, json.dumps({"cases": template}, ensure_ascii=False,
                                                      indent=2) + "\n")
    _write(out_dir / KEY_FILE, json.dumps({"cases": key_cases}, ensure_ascii=False,
                                          indent=2) + "\n")


def _write(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def cohen_kappa(pairs: Sequence[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa of two binary raters; None without pairs or when the chance agreement is
    1 (both raters gave one answer only), where kappa is undefined."""
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    first_yes = sum(a for a, _ in pairs) / n
    second_yes = sum(b for _, b in pairs) / n
    chance = first_yes * second_yes + (1 - first_yes) * (1 - second_yes)
    if chance >= 1:
        return None
    return (observed - chance) / (1 - chance)


def _yes_no(value: bool) -> str:
    return "igen" if value else "nem"


def agreement(labels_file: Path, grades: Sequence[Grade]) -> AgreementReport:
    """The user's labels (`labels_file`, a filled copy of the template, with `key.json` beside
    it) against the judge's grades: per claim and overall the equal answers, the compared
    pairs (both values not null) and Cohen's kappa, and every disagreeing case."""
    labels = json.loads(labels_file.read_text(encoding="utf-8"))["cases"]
    keys = {c["case"]: c for c in json.loads(
        (labels_file.parent / KEY_FILE).read_text(encoding="utf-8"))["cases"]}
    by_id = {(g.block, g.custom_id, g.reply_sha256): g for g in grades}
    pairs: dict[str, list[tuple[bool, bool]]] = {claim: [] for claim in CLAIMS}
    disagreements: list[str] = []
    for case in labels:
        entry = keys[case["case"]]
        # The grade of the reply on the sheet; a later grade of another reply is not it.
        grade = by_id.get((entry["block"], entry["custom_id"], entry["reply_sha256"]))
        if grade is None:
            raise ValueError(f"case {case['case']}: no grade of the labelled reply for "
                             f"{entry['custom_id']}")
        for claim, label in case["claims"].items():
            if claim not in pairs:
                raise ValueError(f"case {case['case']}: unknown claim {claim!r}")
            if label is not None and not isinstance(label, bool):
                raise ValueError(f"case {case['case']}, {claim}: {label!r} is not true, false "
                                 "or null")
            judged = grade.claims.get(claim)
            if label is None or judged is None:
                continue
            pairs[claim].append((label, judged))
            if label != judged:
                disagreements.append(f"{case['case']}. eset ({entry['custom_id']}), {claim}: "
                                     f"címke {_yes_no(label)}, bíráló {_yes_no(judged)}")
    per_claim = {claim: (sum(a == b for a, b in p), len(p), cohen_kappa(p))
                 for claim, p in pairs.items()}
    pooled = [pair for p in pairs.values() for pair in p]
    overall = (sum(a == b for a, b in pooled), len(pooled), cohen_kappa(pooled))
    return AgreementReport(per_claim=per_claim, overall=overall, disagreements=disagreements)


def _answer(value: bool | None) -> str:
    return "nem vonatkozik" if value is None else _yes_no(value)


@dataclass
class ShowResult:
    text: str
    shown: list[ShownCase] = field(default_factory=list)   # to record (`record_shown`)
    skipped: int = 0        # cases of the calibration sample left out (`sampled_cases`)


def show_markdown(store: RunStore, grades: Sequence[Grade], scenarios: Sequence[Scenario],
                  seed: SeedIndex, *, n: int, skip: Iterable[ShownCase] = ()) -> ShowResult:
    """The first `n` judged grades (in the order of the grades file) that are current for a row
    of `store` (`current_grade`) and not in `skip`: for each the judge's user message as the
    judge saw it (`evalkit.judge.build_request`), its six answers with the inapplicable ones
    marked, the evidence and `outcome_ok`; for the user's sign-off of the grading. A case is
    named by its scenario id and a running number only: neither the custom_id nor anything
    else names the configuration. No model call."""
    rows = {row.key: row for row in store.rows()}
    by_id = {s.id: s for s in scenarios}
    excluded = set(skip)
    result = ShowResult(text="")
    lines = ["# A bíráló pontozása: minták", "",
             "Esetenként a bíráló bemenete pontosan úgy, ahogy a bíráló látta, utána a hat "
             "állításra adott válasza (ahol az állítás nem vonatkozik a futásra, ott a válaszát "
             "nem tároljuk), az indoklása és az `outcome_ok`. A bíráló rendszerpromptja:", "",
             _fenced(SYSTEM_PROMPT), ""]
    for grade in grades:
        if len(result.shown) >= n:
            break
        row = rows.get(grade.key)
        if (row is None or not grade.judged or row.trace_file is None
                or current_grade([grade], row) is None or row.key.scenario_id not in by_id):
            continue
        if shown_case(grade) in excluded:
            result.skipped += 1
            continue
        trace = json.loads((store.directory / row.trace_file).read_text(encoding="utf-8"))
        request = build_request(row, by_id[row.key.scenario_id], seed, trace)
        result.shown.append(shown_case(grade))
        lines += [f"## {len(result.shown)}. eset: {row.key.scenario_id}", "",
                  "### A bíráló bemenete", "", _fenced(request.user), "",
                  "### A bíráló válaszai", "",
                  md_table(["Állítás", "Válasz"],
                           [[f"`{c}`", _answer(grade.claims.get(c))] for c in CLAIMS]), "",
                  f"Indoklás: {grade.evidence}", "",
                  f"`outcome_ok`: {_answer(grade.outcome_ok)}. Kiszolgáló modell: "
                  f"`{grade.model}`.", ""]
    if not result.shown:
        lines += ["Nincs megmutatható bírált sor.", ""]
    result.text = "\n".join(lines)
    return result


def agreement_markdown(report: AgreementReport) -> str:
    def kappa(value: float | None) -> str:
        return "nincs" if value is None else f"{value:.2f}".replace(".", ",")

    table = [[claim, fmt_rate(equal, compared), kappa(k)]
             for claim, (equal, compared, k) in report.per_claim.items()]
    equal, compared, k = report.overall
    table.append(["Összesen", fmt_rate(equal, compared), kappa(k)])
    lines = [
        "# A bíráló kalibrációja: egyezés", "",
        "A kézi címkék és a bíráló válaszai állításonként. Csak azok a párok számítanak, "
        "ahol mindkét érték megvan (a `null` kimarad). A kappa Cohen-féle. Ahol nincs értéke, "
        "ott vagy egyetlen pár sem volt, vagy mindkét fél mindig ugyanazt az egy választ adta, "
        "így a véletlen egyezés 1, és a kappa nem értelmezhető. Ha csak az egyik fél válaszolt "
        "mindig ugyanazt, a kappa 0.", "",
        md_table(["Állítás", "Egyező válasz", "Cohen-kappa"], table), "",
        "## Eltérések", "",
    ]
    lines += [f"- {d}" for d in report.disagreements] or ["Nincs eltérés."]
    lines += ["", f"Az egyezés összesen {format_rate(equal / compared if compared else None)}.",
              ""]
    return "\n".join(lines)
