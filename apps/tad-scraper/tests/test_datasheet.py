from datetime import date

import pytest
from bs4 import BeautifulSoup

from tad_scraper.datasheet import _split_objectives, clean_text, parse_datasheet, subject_url


@pytest.fixture
def ds(fixture_html):
    result = parse_datasheet(fixture_html("VIMIAC04.hu.html"), "hu")
    assert result is not None
    return result


def test_header_fields(ds):
    assert ds.name == "Integrációs és ellenőrzési technikák"
    assert ds.name_en == "Integration and Verification Techniques"
    assert ds.last_modified == date(2026, 9, 24)
    assert (ds.semester, ds.requirement_code, ds.credit, ds.course_semester) == (
        6,
        "2/1/0/v",
        4,
        None,
    )
    assert ds.program_block is not None
    assert (
        "Mérnökinformatikus alapszak"
        in ds.program_block.replace("Mérnök\ninformatikus", "Mérnökinformatikus")
        or "informatikus alapszak" in ds.program_block
    )
    for junk in ("X-NONE", "Normal", "false", "mso-", "<!--"):
        assert junk not in (ds.program_block or "")


def test_persons_and_department_url(ds):
    assert ds.responsible == "Dr. Mintavári György"
    assert ds.department_url == "http://www.mit.bme.hu/oktatas/targyak/VIMIAC04"
    assert ds.lecturers == [
        "Dr. Tesztházi Zoltán egyetemi docens, MIT",
        "Dr. Mintavári György egyetemi docens, MIT",
    ]
    assert ds.authors == ds.lecturers


def test_prerequisites(ds):
    assert ds.builds_on == "Szoftvertechnológia, szoftvertechnikák, mesterséges intelligencia"
    assert ds.prerequisites.subject_codes == ["VIMIA370"]
    assert ds.prerequisites.mandatory_raw is not None
    assert ds.prerequisites.mandatory_raw.startswith("(Szakirany(")
    assert ds.prerequisites.recommended_raw in (None, "-")


def test_objectives_and_learning_outcomes(ds):
    assert ds.objectives is not None
    assert ds.objectives.startswith("A tárgy célja, hogy áttekintést adjon")
    assert "képes lesz" not in ds.objectives
    assert len(ds.learning_outcomes) == 6
    assert (
        ds.learning_outcomes[0]
        == "magas szintű, koncepcionális információ integrációs modellek megalkotására"
    )
    assert (
        ds.learning_outcomes[-1]
        == "komponensteszteket készíteni egyszerűbb teszttervezési technikák alkalmazásával."
    )


def test_syllabus_literature_workload(ds):
    assert ds.syllabus is not None
    assert "14." in ds.syllabus and "Gyakorlatok (6db 2 órás alkalom)" in ds.syllabus
    assert ds.teaching_method == "Előadás, gyakorlat."
    assert len(ds.literature) == 5 and ds.literature[-1].startswith("Gerard Meszaros")
    assert ds.workload["Kontakt óra"] == 42 and ds.workload["Vizsgafelkészülés"] == 32
    assert len(ds.workload) == 7 and ds.total_hours == 120
    assert ds.extra_sections == {}


def test_english_datasheet(fixture_html):
    en = parse_datasheet(fixture_html("VIMIAC04.en.html"), "en")
    assert en is not None
    assert en.name == "Integration and Verification Techniques"
    assert en.responsible and en.objectives
    assert en.department_url == "http://www.mit.bme.hu/eng/oktatas/targyak/vimiac04"


def test_no_datasheet_returns_none(fixture_html):
    assert parse_datasheet(fixture_html("VIAUA043.hu.html"), "hu") is None


def test_missing_section_goes_to_extra_without_error(fixture_html):
    html = fixture_html("VIMIAC04.hu.html").replace(
        "<legend>4. A tantárgy előadója</legend>", "<legend>99. Egyéb</legend>"
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None
    assert ds.lecturers == [] and "99. Egyéb" in ds.extra_sections


def test_missing_credit_cell_is_none(fixture_html):
    html = fixture_html("VIMIAC04.hu.html").replace(
        '<td width="100" align="center">4</td>',
        '<td width="100" align="center">&nbsp;</td>',
        1,
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None
    assert ds.credit is None


def test_subject_url():
    assert subject_url("VIMIAC04", "en") == "https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/en/"


def test_lecturers_table_skips_rows_without_td(fixture_html):
    html = fixture_html("VIMIAC04.en.html")
    start = html.index("<legend>4. Instructors</legend>") + len("<legend>4. Instructors</legend>")
    end = html.index("</fieldset>", start)
    table = (
        "<table><tr><th>Name</th></tr><tr><th>x</th></tr>"
        "<tr><td>Anna Test, DEP</td></tr><tr><td>Bela Test, DEP</td></tr></table>"
    )
    ds = parse_datasheet(html[:start] + table + html[end:], "en")
    assert ds is not None
    assert ds.lecturers == ["Anna Test, DEP", "Bela Test, DEP"]


def test_line_break_inside_outcome_joins_with_space(fixture_html):
    html = fixture_html("VIMIAC04.hu.html").replace(
        "kinyerésére </p>", "kinyerésére<br />és feldolgozására</p>"
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None
    assert len(ds.learning_outcomes) == 6
    assert ds.learning_outcomes[1] == (
        "elosztott, heterogén információforrások feltárására és az elérhető információ "
        "kinyerésére és feldolgozására"
    )


def test_prose_kepes_lesz_stays_in_objectives():
    objectives, outcomes = _split_objectives("Bevezető.\nA tárgy képes lesz fontos.")
    assert objectives == "Bevezető.\nA tárgy képes lesz fontos."
    assert outcomes == []


def test_headerless_person_table_joins_columns(fixture_html):
    html = fixture_html("VIMIAC04.en.html")
    start = html.index("<legend>4. Instructors</legend>") + len("<legend>4. Instructors</legend>")
    end = html.index("</fieldset>", start)
    table = (
        "<table><tr><td>Anna Test</td><td>Professor</td><td>DEP</td></tr>"
        "<tr><td>Bela Test</td><td></td><td>DEP</td></tr></table>"
    )
    ds = parse_datasheet(html[:start] + table + html[end:], "en")
    assert ds is not None
    assert ds.lecturers == ["Anna Test, Professor, DEP", "Bela Test, DEP"]


def test_english_authors_keep_affiliation(fixture_html):
    en = parse_datasheet(fixture_html("VIMIAC04.en.html"), "en")
    assert en is not None
    assert en.authors == [
        "Dr. István Próbafalvi, Associate professor, MIT",
        "Dr. György Mintavári, Associate professor, MIT",
    ]


def test_clean_text_separates_table_cells():
    table = BeautifulSoup("<table><tr><td>A</td><td>B</td></tr></table>", "lxml").table
    assert table is not None
    assert clean_text(table) == "A\nB"


def test_non_ascii_digit_credit_is_none(fixture_html):
    html = fixture_html("VIMIAC04.hu.html").replace(
        '<td width="100" align="center">4</td>', '<td width="100" align="center">²</td>', 1
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None and ds.credit is None


def test_capitalised_month_parses(fixture_html):
    html = fixture_html("VIMIAC04.hu.html").replace("szeptember 24.", "Szeptember 24.")
    ds = parse_datasheet(html, "hu")
    assert ds is not None and ds.last_modified == date(2026, 9, 24)


def test_unlabelled_prerequisites_are_kept(fixture_html):
    html = fixture_html("VIMIAC04.hu.html")
    start = html.index("<legend>6. Előtanulmányi rend</legend>")
    end = html.index("</fieldset>", start)
    ds = parse_datasheet(
        html[:start] + "<legend>6. Előtanulmányi rend</legend>Nincs." + html[end:], "hu"
    )
    assert ds is not None
    assert ds.prerequisites.mandatory_raw == "Nincs."


def test_duplicate_unknown_legend_is_appended(fixture_html):
    html = (
        fixture_html("VIMIAC04.hu.html")
        .replace("<legend>4. A tantárgy előadója</legend>", "<legend>99. Egyéb</legend>")
        .replace("<legend>12. Konzultációs lehetőségek</legend>", "<legend>99. Egyéb</legend>")
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None
    assert ds.extra_sections["99. Egyéb"].endswith("Egyeztetés alapján.")
    assert "Tesztházi" in ds.extra_sections["99. Egyéb"]


def test_program_block_is_single_line(ds):
    assert ds.program_block == "Mérnök informatikus alapszak Szoftverfejlesztés specializáció"


def test_lecturers_nested_word_table_reads_innermost_rows_once(fixture_html):
    html = fixture_html("VIMIAC04.hu.html")
    legend = "<legend>4. A tantárgy előadója</legend>"
    start = html.index(legend) + len(legend)
    end = html.index("</fieldset>", start)
    table = (
        "<table><tr><td><table>"
        "<tr><td>Név:</td><td>Beosztás:</td><td>Tanszék, Int.:</td></tr>"
        "<tr><td><p>Dr. Teszt Anna</p></td><td>docens</td><td>Minta Tanszék</td></tr>"
        "<tr><td>Teszt Béla</td><td>adjunktus</td><td>Minta Tanszék</td></tr>"
        "</table></td></tr></table>"
    )
    ds = parse_datasheet(html[:start] + table + html[end:], "hu")
    assert ds is not None
    assert ds.lecturers == [
        "Dr. Teszt Anna, docens, Minta Tanszék",
        "Teszt Béla, adjunktus, Minta Tanszék",
    ]


def test_clean_text_drops_escaped_mso_conditionals():
    html = "<div><p>&lt;!--[if !supportLists]--&gt;I. &lt;!--[endif]--&gt;Az internet működése</p></div>"
    node = BeautifulSoup(html, "lxml").div
    assert node is not None
    assert clean_text(node) == "I. Az internet működése"
