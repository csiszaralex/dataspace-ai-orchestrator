import logging

import pytest

from tad_scraper.listing import (
    ListingPage,
    ListingRow,
    is_individual_work,
    listing_url,
    merge_listings,
    parse_listing,
)
from tad_scraper.models import Department


def _row(code: str) -> ListingRow:
    return ListingRow(code=code, name=code, department=Department(abbr="A", name="A"), credit=1)


def test_parse_listing_count_and_rows(fixture_html):
    page = parse_listing(fixture_html("list-all-1.html"))
    assert page.count == 2109
    assert len(page.rows) == 10
    first = page.rows[0]
    assert first.code == "VIAUA000"
    assert first.name == "Elektronikai rendszerek tervezése"
    assert first.department == Department(
        abbr="AUT", name="Automatizálási és Alkalmazott Informatikai Tanszék"
    )
    assert first.credit == 3


def test_parse_listing_non_numeric_credit_is_none(fixture_html):
    html = fixture_html("list-all-1.html").replace("3 kredit", "- kredit", 1)
    assert parse_listing(html).rows[0].credit is None


def test_parse_listing_row_without_department_span_keeps_row(fixture_html):
    html = fixture_html("list-all-1.html").replace(
        '<span title="Automatizálási és Alkalmazott Informatikai Tanszék">AUT</span>',
        "AUT",
        1,
    )
    assert parse_listing(html).rows[0].department == Department(abbr="AUT", name="AUT")


def test_parse_listing_short_row_is_skipped_with_warning(
    fixture_html, caplog: pytest.LogCaptureFixture
):
    html = fixture_html("list-all-1.html").replace(
        "</table>", "<tr><td>only one cell</td></tr></table>", 1
    )
    with caplog.at_level(logging.WARNING):
        page = parse_listing(html)
    assert len(page.rows) == 10
    assert "Hiányos sor a listában: only one cell" in caplog.text


_LONG_ROW = (
    '<tr><td><a name="{code}" href="/kepzes/targyak/{code}/">{code}</a></td>'
    '<td><a href="/kepzes/targyak/{code}/">{name}</a></td>'
    '<td><span title="Méréstechnika és Információs Rendszerek Tanszék">MIT</span></td>'
    '<td style="text-align: right;">4 kredit</td></tr>'
)


def test_parse_listing_long_iso_8859_2_page_keeps_utf8_accents():
    # Az iso-8859-2 meta miatt az lxml kb. 524 000 karakter után átértelmezte a str bemenetet.
    rows = "".join(
        _LONG_ROW.format(code=f"VIMIA{i:03d}", name="Árvíztűrő tükörfúrógép") for i in range(3000)
    )
    html = (
        '<html><head><meta http-equiv="Content-Type" content="text/html; charset=iso-8859-2">'
        "</head><body><p>Listázva: 3000 tantárgy</p>"
        f'<table class="subject_list">{rows}</table></body></html>'
    )
    assert len(html) > 600_000
    last = parse_listing(html).rows[-1]
    assert last.name == "Árvíztűrő tükörfúrógép"
    assert last.department.name == "Méréstechnika és Információs Rendszerek Tanszék"


def test_parse_listing_normalises_whitespace_and_soft_hyphens(fixture_html):
    html = fixture_html("list-all-1.html").replace(
        "Elektronikai rendszerek tervezése",
        "Elektro­nikai rendszerek  tervezése ",
        1,
    )
    html = html.replace(
        'title="Automatizálási és Alkalmazott Informatikai Tanszék"',
        'title=" Automatizálási és Alkalmazott Informatikai Tanszék "',
        1,
    )
    first = parse_listing(html).rows[0]
    assert first.name == "Elektronikai rendszerek tervezése"
    assert first.department.name == "Automatizálási és Alkalmazott Informatikai Tanszék"


def test_parse_listing_keeps_subject_without_datasheet():
    # A lista sorában nincs jele az adatlap hiányának (VIAUA043 a gyorsítótárban).
    html = (
        "<p>Listázva: 1 tantárgy</p>"
        '<table class="subject_list">'
        '<tr><td><a name="VIAUA043" href="/kepzes/targyak/VIAUA043/">VIAUA043</a></td>'
        '<td><a href="/kepzes/targyak/VIAUA043/">Épületvillamosság</a></td>'
        '<td><span title="Automatizálási és Alkalmazott Informatikai Tanszék">AUT</span></td>'
        '<td style="white-space: nowrap; text-align: right;">3 kredit</td></tr></table>'
    )
    (row,) = parse_listing(html).rows
    assert (row.code, row.name, row.department.abbr, row.credit) == (
        "VIAUA043",
        "Épületvillamosság",
        "AUT",
        3,
    )


def test_merge_listings_programs_and_active():
    pages = {
        ("all", 1): ListingPage(count=2, rows=[_row("A1"), _row("A2")]),
        ("all", -1): ListingPage(count=1, rows=[_row("I1")]),
        ("bsc", 1): ListingPage(count=1, rows=[_row("A1")]),
        ("msc", 1): ListingPage(count=2, rows=[_row("A1"), _row("A2")]),
        ("phd", 1): ListingPage(count=0, rows=[]),
    }
    merged = merge_listings(pages)
    assert merged["A1"].programs == ["bsc", "msc"] and merged["A1"].active is True
    assert merged["A2"].programs == ["msc"]
    assert merged["I1"].active is False and merged["I1"].programs == []


def test_merge_listings_program_order_ignores_dict_order():
    pages = {
        ("phd", 1): ListingPage(count=1, rows=[_row("A1")]),
        ("msc", 1): ListingPage(count=1, rows=[_row("A1")]),
        ("bsc", 1): ListingPage(count=1, rows=[_row("A1")]),
        ("all", 1): ListingPage(count=1, rows=[_row("A1")]),
    }
    assert merge_listings(pages)["A1"].programs == ["bsc", "msc", "phd"]


def test_merge_listings_code_only_in_program_page_is_added_with_warning(
    caplog: pytest.LogCaptureFixture,
):
    pages = {
        ("all", 1): ListingPage(count=0, rows=[]),
        ("bsc", 1): ListingPage(count=1, rows=[_row("X9")]),
    }
    with caplog.at_level(logging.WARNING):
        merged = merge_listings(pages)
    assert merged["X9"].programs == ["bsc"] and merged["X9"].active is True
    assert "X9" in caplog.text


def test_listing_url():
    assert (
        listing_url("bsc", 1)
        == "https://portal.vik.bme.hu/kepzes/targyak/?department_id=vik&has_datasheet=all&active=1&program=bsc"
    )


@pytest.mark.parametrize(
    "name",
    [
        "Önálló laboratórium 2",
        "Témalaboratórium",
        "Diplomatervezés 1",
        "Innovációs és vállalkozási diplomatervezés",
        "Szakdolgozat-készítés",
        "Szakmai gyakorlat",
        "Projektgyakorlat",
        "Önálló projekt A",
        "Önálló munka 1",
        "Innovation & Entrepreneurship Thesis",
        "Diplomamunka 1",
        "Projektfeladat mechatronikusoknak",
        "Projektlaboratórium 2",
        "Médiakommunikációs rendszerek projektlaboratórium",
        "Projekt laboratórium",
        "Design Project",
    ],
)
def test_is_individual_work_matches_individual_subjects(name: str) -> None:
    assert is_individual_work(name)


@pytest.mark.parametrize(
    "name",
    [
        "Integrációs és ellenőrzési technikák",
        "Szoftver projekt laboratórium",
        "Mikrokontroller laboratórium",
        "Fordítóprogramok a gyakorlatban",
        "Logic Synthesis",
        "Szoftver Projekt Laboratórium",
        "Projektmenedzsment",
        "Tanköri foglalkozás",
        "Smart Systems Design Laboratory",
    ],
)
def test_is_individual_work_keeps_regular_subjects(name: str) -> None:
    assert not is_individual_work(name)
