"""`thesis-eval inputs`: the measurement inputs in one markdown file for review.

The file is built from a list of section renderers (`SECTIONS`); a block that has inputs to
review adds its renderer there. The output is deterministic (no timestamp).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from evalkit.ai_layer_eval import load_records
from evalkit.report import md_cell, md_table
from evalkit.scenarios import SCENARIOS_DIR, Scenario, load_scenarios
from evalkit.seed_index import SeedIndex

INPUTS_FILE = "inputs.md"

InputSection = Callable[[], list[str]]


def _ref(id: str, seed: SeedIndex) -> str:
    return f"`{id}` {seed.name_of(id) or '(név nélkül)'}"


def _expected_cell(scenario: Scenario, seed: SeedIndex) -> str:
    expect = scenario.expect
    parts = [f"elfogadható {role}: " + ", ".join(_ref(i, seed) for i in ids)
             for role, ids in expect.must_include_any.items()]
    if expect.must_exclude:
        parts.append("kizárandó: " + ", ".join(_ref(i, seed) for i in expect.must_exclude))
    if expect.expect_no_source:
        parts.append("megfelelő adatforrás nincs")
    return "<br>".join(parts).replace("|", "\\|")


def _value(value: object) -> str:
    """A policy value as the scenario file spells it (YAML booleans are lower case)."""
    return str(value).lower() if isinstance(value, bool) else str(value)


def _scenario_details(scenario: Scenario) -> list[str]:
    expect = scenario.expect
    policy = (", ".join(f"`{k}` = `{_value(v)}`" for k, v in expect.policy.items())
              or "nincs megadva")
    tools = ", ".join(f"`{t}`" for t in expect.plan_tools) or "nincs megadva"
    return [
        f"### `{scenario.id}`",
        "",
        f"- Rétegek: {', '.join(f'`{r}`' for r in expect.layers)}",
        f"- Szabálymezők: {policy}",
        f"- Tervezett eszközök: {tools}",
        f"- Forrás hiánya várt: {'igen' if expect.expect_no_source else 'nem'}",
        "",
        "```text",
        scenario.text.strip(),
        "```",
        "",
    ]


def scenario_section() -> list[str]:
    seed = SeedIndex.from_file()
    scenarios = load_scenarios(SCENARIOS_DIR, seed)
    lines = [
        "## C blokk: forgatókönyvek",
        "",
        f"Az `apps/eval/scenarios/` könyvtár {len(scenarios)} forgatókönyve. Az azonosítók a "
        "katalógus-stub seedjéből valók, a nevük a seedben álló név.",
        "",
        "| id | tags | lang | elvárt azonosítók |",
        "|---|---|---|---|",
    ]
    lines += [f"| `{s.id}` | {', '.join(s.tags)} | {s.lang} | {_expected_cell(s, seed)} |"
              for s in scenarios]
    lines.append("")
    for scenario in scenarios:
        lines += _scenario_details(scenario)
    return lines


def _free_text(value: object) -> str | None:
    """A string, or a list of strings joined with "; "; None for any other value."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
        return "; ".join(value)
    return None


def ai_layer_section() -> list[str]:
    records = load_records()
    lines = [
        "## B4 blokk: az AI-réteg rekordjai",
        "",
        f"Az `apps/eval/data/ai_layer_records.json` {len(records)} rekordja. Mind megfelel a "
        "profilja SHACL-kényszereinek; a címkét a szerző adta, nem az AI-réteg.",
        "",
        md_table(["id", "profil", "címke", "megjegyzés"],
                 [[f"`{r.id}`", r.profile, r.label, r.note] for r in records]),
        "",
    ]
    for record in records:
        lines += [f"### `{record.id}`", "", f"{record.profile}, {record.label}.", ""]
        for key, value in record.record.items():
            text = _free_text(value)
            if text is not None:
                lines.append(f"- `{key}`: {md_cell(text)}")
        lines.append("")
    return lines


SECTIONS: list[InputSection] = [scenario_section, ai_layer_section]


def render_inputs(out_file: Path) -> None:
    lines = ["# A mérés bemenetei", ""]
    for section in SECTIONS:
        lines += section()
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8", newline="\n")
