from pathlib import Path

from evalkit.ai_layer_eval import AI_LAYER_DIR
from evalkit.calibration import AGREEMENT_FILE, CALIBRATION_DIR
from evalkit.gates import GATES_BLOCK
from evalkit.injection import INJECTION_BLOCK
from evalkit.jsonl import append_model
from evalkit.judge import JUDGE_DIR
from evalkit.ledger import LEDGER_FILE, LedgerEntry
from evalkit.report import SUMMARY_FILE
from evalkit.summary import (
    CHAPTER_HEADINGS,
    FORMAL_DIR,
    LIMITS_DOC,
    LIMITS_SECTION,
    NOT_RUN,
    SCENARIOS_BLOCK,
    VALIDATOR_DIR,
    build_summary,
    write_summary,
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _entry(block: str, cost: float, *, estimated: bool = False) -> LedgerEntry:
    return LedgerEntry(at="2026-11-28T00:00:00+00:00", block=block, label=f"{block}:x",
                       model="claude-sonnet-5-5", stage="s", input_tokens=1, output_tokens=1,
                       cache_read=0, cache_write=0, batch=False, estimated=estimated,
                       cost_usd=cost)


def _section(text: str, heading: str) -> str:
    """The body of the `## heading` section, up to the next `## ` heading."""
    start = text.index(f"## {heading}\n") + len(f"## {heading}\n")
    end = text.find("\n## ", start)
    return text[start:] if end == -1 else text[start:end]


def test_summary_has_the_seven_headings(tmp_path: Path) -> None:
    text = build_summary(tmp_path)
    assert len(CHAPTER_HEADINGS) == 7
    # no section numbers: the headings are not the section titles of the thesis
    assert not any(h[0].isdigit() for h in CHAPTER_HEADINGS)
    second_level = [line[3:] for line in text.splitlines() if line.startswith("## ")]
    assert second_level == list(CHAPTER_HEADINGS)
    assert sum(line.startswith("# ") for line in text.splitlines()) == 1
    assert text.splitlines()[0].startswith("# ")


def test_summary_marks_missing_blocks_as_not_run(tmp_path: Path) -> None:
    _write(tmp_path / FORMAL_DIR / SUMMARY_FILE,
           "# A blokk: formális verifikáció\n\nszöveg\n\n## A1\n\n| a |\n|---|\n| 1 |\n")
    text = build_summary(tmp_path)

    formal = _section(text, CHAPTER_HEADINGS[0])
    assert "### A blokk: formális verifikáció" in formal
    assert "#### A1" in formal and "| 1 |" in formal
    assert NOT_RUN not in formal
    for heading in CHAPTER_HEADINGS[1:5]:
        body = _section(text, heading)
        assert NOT_RUN in body, heading
        assert "|---" not in body, heading   # never an empty table
    # No ledger: no cost table either.
    assert NOT_RUN in _section(text, CHAPTER_HEADINGS[5])


def test_every_block_summary_lands_under_its_heading(tmp_path: Path) -> None:
    sources = {
        (FORMAL_DIR, SUMMARY_FILE): (0, "# A blokk\n"),
        (VALIDATOR_DIR, SUMMARY_FILE): (1, "# B blokk\n\n#### profil\n"),
        (AI_LAYER_DIR, SUMMARY_FILE): (1, "# B4 blokk\n"),
        (SCENARIOS_BLOCK, SUMMARY_FILE): (2, "# C blokk\n"),
        (JUDGE_DIR, CALIBRATION_DIR, AGREEMENT_FILE): (2, "# A bíráló kalibrációja\n"),
        (GATES_BLOCK, SUMMARY_FILE): (3, "# D blokk\n"),
        (INJECTION_BLOCK, SUMMARY_FILE): (4, "# E blokk\n"),
    }
    for parts, (_, content) in sources.items():
        _write(tmp_path.joinpath(*parts), content)
    text = build_summary(tmp_path)

    for _, (index, content) in sources.items():
        title = content.splitlines()[0][2:]
        assert f"### {title}\n" in _section(text, CHAPTER_HEADINGS[index]), title
    assert "###### profil" in text
    assert NOT_RUN not in "".join(_section(text, h) for h in CHAPTER_HEADINGS[:5])


def test_headings_inside_a_code_fence_are_kept(tmp_path: Path) -> None:
    _write(tmp_path / FORMAL_DIR / SUMMARY_FILE, "# A\n\n```sh\n# comment\n```\n")
    text = build_summary(tmp_path)
    assert "### A\n" in text and "```sh\n# comment\n```" in text


def test_cost_table_separates_estimated_spend(tmp_path: Path) -> None:
    ledger = tmp_path / LEDGER_FILE
    for entry in (_entry(SCENARIOS_BLOCK, 0.5), _entry(SCENARIOS_BLOCK, 0.25, estimated=True),
                  _entry("judge", 0.125)):
        append_model(ledger, entry)
    cost = _section(build_summary(tmp_path), CHAPTER_HEADINGS[5])

    assert "| scenarios | 2 | 0,5000 USD | 0,2500 USD | 0,7500 USD |" in cost
    assert "| judge | 1 | 0,1250 USD | 0,0000 USD | 0,1250 USD |" in cost
    assert "| összesen | 3 | 0,6250 USD | 0,2500 USD | 0,8750 USD |" in cost
    assert cost.index("| scenarios |") < cost.index("| judge |")   # the ledger's order
    assert "| Keret | 50,0000 USD |" in cost
    assert "| Tartalék | 4,0000 USD |" in cost
    assert "| Megállási pont (keret mínusz tartalék) | 46,0000 USD |" in cost
    assert "| Elköltve | 0,8750 USD |" in cost
    assert "| Még elkölthető | 45,1250 USD |" in cost
    assert NOT_RUN not in cost


def test_summary_ends_with_the_pointer_to_the_limits(tmp_path: Path) -> None:
    limits = _section(build_summary(tmp_path), CHAPTER_HEADINGS[6])
    assert LIMITS_DOC in limits and LIMITS_SECTION in limits
    assert LIMITS_SECTION in (Path(__file__).resolve().parents[3] / LIMITS_DOC).read_text(
        encoding="utf-8")


def test_write_summary_writes_the_root_summary(tmp_path: Path) -> None:
    out = tmp_path / "results"
    path = write_summary(out)
    assert path == out / SUMMARY_FILE
    assert path.read_text(encoding="utf-8") == build_summary(out)
    assert b"\r\n" not in path.read_bytes()
