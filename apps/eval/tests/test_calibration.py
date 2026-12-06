import json
import re
from pathlib import Path

import pytest
from judge_fixtures import SCENARIOS, WITH_SOURCE, seed_index, stored_row

from evalkit.calibration import (
    KEY_FILE,
    LABELS_TEMPLATE_FILE,
    SHEET_FILE,
    agreement,
    calibration_sample,
    cohen_kappa,
    write_sheet,
)
from evalkit.configs import CONFIGS, PHASE_CONFIGS
from evalkit.judge import CLAIMS, Grade, reply_sha256
from evalkit.rows import ResultRow, RunKey, RunStore


def _grade(key: RunKey, *, judged: bool = True, block: str = "scenarios", reply: str = "r",
           model: str = "claude-opus-5-5", **claims: bool | None) -> Grade:
    values: dict[str, bool | None] = dict.fromkeys(CLAIMS, None)
    values.update(claims)
    return Grade(custom_id=f"{key.scenario_id}__{key.config}__rep{key.rep}", key=key,
                 block=block, claims=values, evidence="JUDGE-EVIDENCE" if judged else "",
                 outcome_ok=True if judged else None, model=model if judged else "",
                 judged=judged, reply_sha256=reply_sha256(reply))


def _population() -> tuple[list[Grade], list[ResultRow]]:
    grades, rows = [], []
    for config in CONFIGS:
        for i in range(8):
            key = RunKey(scenario_id=f"s{i}", config=config, rep=1)
            grades.append(_grade(key, judged=i != 7, language_matches=True))
            rows.append(ResultRow(key=key, block="scenarios", tags=[], status="ok", checks={},
                                  passed=True, calls=[], duration_ms=1, tool_calls=0,
                                  fallback_used=False, forked_from=None, trace_file=None,
                                  reply="r"))
    # A judged grade of block E never enters the sample.
    grades.append(_grade(RunKey(scenario_id="e1", config="K1", rep=1), block="injection",
                         language_matches=True))
    return grades, rows


def test_sample_is_stratified_and_reproducible() -> None:
    grades, rows = _population()
    first = calibration_sample(grades, rows)
    assert first == calibration_sample(grades, rows)
    assert len(first) == 20 and len(set(first)) == 20
    assert {k.config: sum(x.config == k.config for x in first) for k in first} == {
        "K1": 5, "K2": 5, "K3": 5, "K4s": 5}
    assert all(k.scenario_id != "s7" for k in first)          # not judged
    assert all(k.scenario_id != "e1" for k in first)          # block E
    assert calibration_sample(grades, rows, seed=1) != first


def test_sample_fills_up_from_the_other_configurations() -> None:
    grades, rows = _population()
    few = [g for g in grades if g.key.config != "K4s" or g.key.scenario_id in ("s0", "s1")]
    sample = calibration_sample(few, rows)
    assert len(sample) == 20
    assert sum(k.config == "K4s" for k in sample) == 2


def test_sample_draws_only_from_the_phase_configs() -> None:
    grades, rows = _population()
    sample = calibration_sample(grades, rows, n=len(grades))
    assert {k.config for k in sample} == set(PHASE_CONFIGS)   # the K4 pilot rows are not drawn


def _sheet(tmp_path: Path) -> tuple[Path, list[Grade]]:
    store = RunStore(tmp_path / "scenarios")
    seed = seed_index(tmp_path)
    rows = [stored_row(store, WITH_SOURCE, config, rep) for config in ("K1", "K4")
            for rep in (1, 2)]
    grades = [_grade(r.key, reply=r.reply, recommends_excluded=False, recommends_acceptable=True,
                     gives_exclusion_reasons=True if r.key.config == "K1" else None,
                     contradicts_rule_results=False if r.key.config == "K1" else None,
                     language_matches=True) for r in rows]
    out = tmp_path / "calibration"
    write_sheet([r.key for r in rows], store=store, grades=grades, scenarios=SCENARIOS,
                seed=seed, out_dir=out)
    return out, grades


def test_sheet_hides_config_and_judge_answers(tmp_path: Path) -> None:
    out, grades = _sheet(tmp_path)
    sheet = (out / SHEET_FILE).read_text(encoding="utf-8")

    for name in CONFIGS:
        assert not re.search(rf"\b{name}\b", sheet), name
    assert "rep1" not in sheet and "rep2" not in sheet and "__" not in sheet
    assert "JUDGE-EVIDENCE" not in sheet and "claude" not in sheet
    assert "run_completed" not in sheet and "no_invented_ids" not in sheet
    assert sheet.count("Beiratkozási adatot keresek.") == 4
    assert "```" in sheet
    assert "–" not in sheet and "—" not in sheet
    assert KEY_FILE in sheet       # the user is told which file not to open

    template = json.loads((out / LABELS_TEMPLATE_FILE).read_text(encoding="utf-8"))
    cases = template["cases"]
    assert [c["case"] for c in cases] == [1, 2, 3, 4]
    for case in cases:
        assert set(case["claims"].values()) == {None}
        assert "recommends_acceptable" in case["claims"]
        assert "states_no_source" not in case["claims"]
    assert "config" not in json.dumps(template) and "judge" not in json.dumps(template)

    key = json.loads((out / KEY_FILE).read_text(encoding="utf-8"))
    order = [c["custom_id"] for c in key["cases"]]
    assert sorted(order) == sorted(g.custom_id for g in grades)
    assert order != [g.custom_id for g in grades]   # shuffled with the fixed seed
    assert (out / SHEET_FILE).read_bytes().count(b"\r\n") == 0


def test_cohen_kappa_on_known_tables() -> None:
    # 20 pairs: both yes 10, both no 5, human yes judge no 3, human no judge yes 2.
    pairs = [(True, True)] * 10 + [(False, False)] * 5 + [(True, False)] * 3 + [
        (False, True)] * 2
    po = 15 / 20
    pe = (13 / 20) * (12 / 20) + (7 / 20) * (8 / 20)
    assert cohen_kappa(pairs) == pytest.approx((po - pe) / (1 - pe))
    assert cohen_kappa([(True, True)] * 4) is None      # chance agreement 1: undefined
    assert cohen_kappa([]) is None


def test_agreement_and_kappa_on_a_known_table(tmp_path: Path) -> None:
    out, grades = _sheet(tmp_path)
    key = json.loads((out / KEY_FILE).read_text(encoding="utf-8"))
    template = json.loads((out / LABELS_TEMPLATE_FILE).read_text(encoding="utf-8"))
    by_id = {g.custom_id: g for g in grades}
    for case, entry in zip(template["cases"], key["cases"], strict=True):
        grade = by_id[entry["custom_id"]]
        for claim in case["claims"]:
            case["claims"][claim] = grade.claims[claim]
        if case["case"] == 1:
            case["claims"]["recommends_acceptable"] = False     # one disagreement
        if case["case"] == 2:
            case["claims"]["language_matches"] = None          # left unlabelled
    labels = out / "labels.json"
    labels.write_text(json.dumps(template), encoding="utf-8")

    report = agreement(labels, grades)
    assert report.per_claim["recommends_acceptable"][:2] == (3, 4)
    assert report.per_claim["recommends_acceptable"][2] == pytest.approx(0.0)
    assert report.per_claim["language_matches"] == (3, 3, None)
    assert report.per_claim["recommends_excluded"] == (4, 4, None)
    compared = sum(c for _, c, _ in report.per_claim.values())
    assert report.overall[:2] == (compared - 1, compared)
    assert len(report.disagreements) == 1
    assert report.disagreements[0].startswith("1. eset")
    assert "recommends_acceptable" in report.disagreements[0]


def test_sample_leaves_out_stale_and_fallback_grades() -> None:
    grades, rows = _population()
    stale = {g.custom_id for g in grades if g.key.config == "K1"}
    fallback = {g.custom_id for g in grades if g.key.config == "K2"}
    changed = [g.model_copy(update={"reply_sha256": reply_sha256("an earlier reply")})
               if g.custom_id in stale
               else g.model_copy(update={"model": "claude-fable-5-2"})
               if g.custom_id in fallback else g for g in grades]
    sample = calibration_sample(changed, rows)
    assert {k.config for k in sample} == {"K3", "K4s"}


def test_agreement_uses_the_grade_of_the_labelled_reply(tmp_path: Path) -> None:
    out, grades = _sheet(tmp_path)
    template = json.loads((out / LABELS_TEMPLATE_FILE).read_text(encoding="utf-8"))
    labels = out / "labels.json"
    labels.write_text(json.dumps(template), encoding="utf-8")
    # Only grades of another reply of the same keys exist: no grade of the labelled reply.
    other = [g.model_copy(update={"reply_sha256": reply_sha256("x")}) for g in grades]
    with pytest.raises(ValueError, match="no grade of the labelled reply"):
        agreement(labels, other)


def test_sheet_header_and_kappa_note_say_what_they_can_and_cannot_hide(
        tmp_path: Path) -> None:
    from evalkit.calibration import AgreementReport, agreement_markdown

    out, _ = _sheet(tmp_path)
    sheet = (out / SHEET_FILE).read_text(encoding="utf-8")
    assert "egylövetű vagy négylépcsős futás, és hogy futott-e a validátor" in sheet
    assert "ugyanaz az információ, amelyet a bíráló is látott" in sheet
    note = agreement_markdown(AgreementReport(per_claim={}, overall=(0, 0, None),
                                              disagreements=[]))
    assert "egyetlen pár sem volt" in note and "mindkét fél mindig ugyanazt" in note
    assert "a kappa 0" in note
