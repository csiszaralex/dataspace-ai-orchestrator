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
    assert ds.program_block == "Mérnök informatikus alapszak Szoftverfejlesztés specializáció"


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
    assert ds.objectives.endswith("zárul.\nA tantárgyat sikeresen teljesítő hallgató képes lesz:")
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
    assert en.responsible == "Dr. Mintavári György"
    assert en.objectives is not None
    assert en.objectives.startswith(
        "The subject aims to provide an overview of a variety of information integration"
    )
    assert en.learning_outcomes == []
    assert en.lecturers == ["Dr. István Próbafalvi, MIT", "Dr. György Mintavári, MIT"]
    assert (en.semester, en.requirement_code, en.credit) == (6, "2/1/0/v", 4)
    assert en.last_modified == date(2016, 6, 22)
    assert en.total_hours == 120 and en.workload["Contact hours"] == 56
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


def _replace_section(html: str, legend: str, body: str) -> str:
    """A `legend` szakasz tartalmát `body`-ra cseréli (a legend marad)."""
    tag = f"<legend>{legend}</legend>"
    start = html.index(tag) + len(tag)
    end = html.index("</fieldset>", start)
    return html[:start] + body + html[end:]


_HU_LECTURERS = "4. A tantárgy előadója"
_HU_WORKLOAD = "14. A tantárgy elvégzéséhez átlagosan szükséges tanulmányi munka"
_HU_PREREQ = "6. Előtanulmányi rend"


def _hu(fixture_html, legend: str, body: str):
    ds = parse_datasheet(_replace_section(fixture_html("VIMIAC04.hu.html"), legend, body), "hu")
    assert ds is not None
    return ds


def test_long_datasheet_keeps_utf8_accents(fixture_html):
    padding = "<p>" + "x" * 1000 + "</p>"
    ds = _hu(fixture_html, "12. Konzultációs lehetőségek", padding * 700 + "Árvíztűrő tükörfúrógép")
    assert ds.consultation is not None
    assert ds.consultation.endswith("Árvíztűrő tükörfúrógép")


def test_names_read_every_table_and_drop_header_rows(fixture_html):
    body = (
        "<table><tr><td>Név</td><td>Beosztás</td><td>Tanszék</td></tr>"
        "<tr><td>Dr. Teszt Anna</td><td>docens</td><td>MIT</td></tr></table>"
        "<p>Vendégelőadó: Teszt Cecil</p><p>Korábban:</p><p>Név, Beosztás</p>"
        "<table><tr><td>Name:</td><td>Classification</td><td>Department</td></tr>"
        "<tr><td>Teszt Béla</td><td>adjunktus</td><td>MIT</td></tr></table>"
    )
    assert _hu(fixture_html, _HU_LECTURERS, body).lecturers == [
        "Dr. Teszt Anna, docens, MIT",
        "Vendégelőadó: Teszt Cecil",
        "Korábban:",
        "Teszt Béla, adjunktus, MIT",
    ]


def test_names_fall_back_to_lines_when_tables_are_empty(fixture_html):
    body = "<table><tr><th>Dr. Teszt Anna</th></tr><tr><th>Teszt Béla</th></tr></table>"
    assert _hu(fixture_html, _HU_LECTURERS, body).lecturers == ["Dr. Teszt Anna", "Teszt Béla"]


def _workload_table(rows: list[tuple[str, str]]) -> str:
    cells = "".join(f"<tr><td>{label}</td><td>{value}</td></tr>" for label, value in rows)
    return f'<table border="1">{cells}</table>'


def test_workload_accepts_units_and_products(fixture_html):
    body = _workload_table(
        [
            ("Kontakt óra", "42 óra"),
            ("Készülés", "56 hours"),
            ("Házi", "14x6=84"),
            ("Labor", "3×14 = 42"),
            ("Zárthelyi", "10 h."),
            ("Vegyes", "28+14"),
            ("Összesen", "150 óra"),
        ]
    )
    ds = _hu(fixture_html, _HU_WORKLOAD, body)
    assert ds.workload == {
        "Kontakt óra": 42,
        "Készülés": 56,
        "Házi": 84,
        "Labor": 42,
        "Zárthelyi": 10,
    }
    assert ds.total_hours == 150


def test_workload_total_with_product(fixture_html):
    body = _workload_table([("Kontakt óra", "42"), ("Total", "4 x 30 = 120")])
    assert _hu(fixture_html, _HU_WORKLOAD, body).total_hours == 120


def test_prerequisite_codes_from_absolute_links_and_text(fixture_html):
    body = (
        "<div><strong>Kötelező:</strong><br/>"
        '<a href="https://portal.vik.bme.hu/kepzes/targyak/BMEVIMIA370/">A</a> '
        '<a href="https://www.vik.bme.hu/kepzes/targyak/VIHIA205">B</a> '
        '<a href="https://example.com/kepzes/targyak/VIXXA999/">C</a> '
        "BMEVIMIA370, BMEVISZA100 és BMEVIMIAC04, Projekt (BMEVI**AL02)</div>"
        "<div><strong>Ajánlott:</strong><br/>BMEVIIIA316</div>"
    )
    ds = _hu(fixture_html, _HU_PREREQ, body)
    assert ds.prerequisites.subject_codes == ["VIMIA370", "VIHIA205", "VISZA100", "VIIIA316"]


def test_header_comes_from_the_course_id_table(fixture_html):
    html = fixture_html("VIMIAC04.hu.html")
    table = '<table border="1" cellspacing="2" cellpadding="4" width="600" align="center">'
    decoy = (
        '<table border="1"><tr><td>Szak</td><td>x</td></tr><tr><td>a</td><td>9</td></tr></table>'
    )
    ds = parse_datasheet(html.replace(table, decoy + table, 1), "hu")
    assert ds is not None
    assert (ds.semester, ds.requirement_code, ds.credit) == (6, "2/1/0/v", 4)


def test_header_without_course_id_table_is_none(fixture_html):
    html = fixture_html("VIMIAC04.hu.html").replace(
        '<td width="100" align="center">Tantárgykód</td>', '<td width="100">Szak</td>', 1
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None
    assert (ds.semester, ds.requirement_code, ds.credit, ds.course_semester) == (None,) * 4


def test_name_en_and_department_url_normalise_whitespace(fixture_html):
    html = (
        fixture_html("VIMIAC04.hu.html")
        .replace("Integration and Verification", "Integ­ration and  Verification", 1)
        .replace(
            '<a href="http://www.mit.bme.hu/oktatas/targyak/VIMIAC04"',
            '<a href=" http://www.mit.bme.hu/oktatas/targyak/VIMIAC04 "',
            1,
        )
    )
    ds = parse_datasheet(html, "hu")
    assert ds is not None
    assert ds.name_en == "Integration and Verification Techniques"
    assert ds.department_url == "http://www.mit.bme.hu/oktatas/targyak/VIMIAC04"


def test_duplicate_numbered_legends_do_not_overwrite(fixture_html):
    html = fixture_html("VIMIAC04.hu.html")
    start = html.index('<div class="subject_datafields">')
    end = html.index("<legend>15.", start)
    end = html.index("</fieldset>", end) + len("</fieldset>")
    sections = html[html.index("<fieldset>", start) : end]
    second = (
        sections.replace("Egyeztetés alapján.", "Második konzultáció.")
        .replace("Dr. Tesztházi Zoltán", "Dr. Második Ember")
        .replace("<td>42</td>", "<td>99</td>")
    )
    ds = parse_datasheet(html[:end] + second + html[end:], "hu")
    assert ds is not None
    assert ds.consultation == "Egyeztetés alapján.\nMásodik konzultáció."
    assert ds.teaching_method == "Előadás, gyakorlat."
    assert ds.lecturers[0] == "Dr. Tesztházi Zoltán egyetemi docens, MIT"
    assert ds.workload["Kontakt óra"] == 42 and ds.total_hours == 120
    assert len(ds.learning_outcomes) == 6
    assert ds.prerequisites.subject_codes == ["VIMIA370"]


def test_truncated_tag_does_not_pull_later_sections_into_the_syllabus(fixture_html):
    # A portál néhány lapon a tematikát egy félbevágott címkével zárja ("<span st"), ezért az
    # lxml a szakasz `</fieldset>` záróját elnyeli, és a további szakaszok beágyazódnak.
    ds = _hu(fixture_html, "8. A tantárgy részletes tematikája", "<p>Tematika eleje</p><span st")
    assert ds.syllabus == "Tematika eleje"
    assert ds.authors
    assert ds.literature


def test_inner_fieldset_without_legend_stays_section_content(fixture_html):
    # Word-ből beillesztett oldalon a szakasz tartalma egy címke nélküli belső fieldsetben ül.
    body = "<fieldset><legend></legend><p>Dr. Minta Péter, docens, MIT</p></fieldset>"
    ds = _hu(fixture_html, _HU_LECTURERS, body)
    assert ds.lecturers == ["Dr. Minta Péter, docens, MIT"]
