from pathlib import Path

from evalkit.cli import main
from evalkit.inputs import render_inputs
from evalkit.scenarios import SCENARIOS_DIR, load_scenarios
from evalkit.seed_index import SeedIndex


def test_inputs_file_lists_every_scenario(tmp_path: Path) -> None:
    seed = SeedIndex.from_file()
    out = tmp_path / "inputs.md"
    render_inputs(out)
    text = out.read_text(encoding="utf-8")
    for scenario in load_scenarios(SCENARIOS_DIR, seed):
        assert f"| `{scenario.id}` |" in text
        assert f"### `{scenario.id}`" in text
        assert f"```text\n{scenario.text.strip()}\n```" in text
        for ids in scenario.expect.must_include_any.values():
            for i in ids:
                assert f"`{i}` {seed.name_of(i)}" in text
        for i in scenario.expect.must_exclude:
            assert f"`{i}` {seed.name_of(i)}" in text
    assert "\r" not in out.read_bytes().decode("utf-8")
    assert "–" not in text and "—" not in text


def test_inputs_is_byte_identical_on_rerun(tmp_path: Path) -> None:
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    render_inputs(first)
    render_inputs(second)
    assert first.read_bytes() == second.read_bytes()


def test_the_inputs_command_writes_the_file(tmp_path: Path) -> None:
    assert main(["inputs", "--results-dir", str(tmp_path)]) == 0
    assert (tmp_path / "inputs.md").is_file()


def test_inputs_file_lists_every_ai_layer_record(tmp_path: Path) -> None:
    from evalkit.ai_layer_eval import load_records

    out = tmp_path / "inputs.md"
    render_inputs(out)
    text = out.read_text(encoding="utf-8")
    assert "## B4 blokk: az AI-réteg rekordjai" in text
    for record in load_records():
        assert f"| `{record.id}` | {record.profile} | {record.label} | {record.note} |" in text
        assert f"### `{record.id}`" in text
    assert "- `courseName`: Két tojást habosra keverünk" in text
    assert "- `dataCategories`: teljes név; lakcím;" in text
