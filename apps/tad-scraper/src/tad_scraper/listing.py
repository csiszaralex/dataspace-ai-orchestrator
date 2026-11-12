import logging
import re
from typing import Literal, get_args

from pydantic import BaseModel

from tad_scraper.markup import make_soup, normalize_space
from tad_scraper.models import Department, Program

logger = logging.getLogger(__name__)

ListingKey = tuple[Program | Literal["all"], Literal[1, -1]]

_COUNT_RE = re.compile(r"Listázva: (\d+) tantárgy")
_CREDIT_RE = re.compile(r"(\d+) kredit")
_PROGRAMS: tuple[Program, ...] = get_args(Program)


class ListingRow(BaseModel):
    code: str
    name: str
    department: Department
    credit: int | None


class ListingPage(BaseModel):
    count: int
    rows: list[ListingRow]


class SubjectStub(BaseModel):
    row: ListingRow
    active: bool
    programs: list[Program]


def listing_url(program: Program | Literal["all"], active: Literal[1, -1]) -> str:
    return (
        "https://portal.vik.bme.hu/kepzes/targyak/"
        f"?department_id=vik&has_datasheet=all&active={active}&program={program}"
    )


# Egyéni munkára épülő tárgyak: önálló laboratórium, témalaboratórium, diplomatervezés,
# diplomamunka, szakdolgozat, szakmai gyakorlat, projektgyakorlat, projektfeladat,
# projektlaboratórium és társaik. Ugyanaz a tárgy minden tanszéken külön kóddal fut, nagyrészt
# azonos sablonszöveggel, ezért tárgyi tartalom helyett ismétlődő tételeket adna. A
# „Szoftver projekt laboratórium” rendes, tematikus csoportos labor, ezért marad.
_INDIVIDUAL_WORK_RE = re.compile(
    r"önálló (?:laboratórium|projekt|munka)|témalaboratórium|diplomatervezés|diplomamunka"
    r"|szakdolgozat|szakmai gyakorlat|projektgyakorlat|projektfeladat"
    r"|(?<!szoftver )projekt ?laboratórium|\bdesign project\b|\bthesis\b",
    re.IGNORECASE,
)


def is_individual_work(name: str) -> bool:
    """Igaz, ha a tárgynév egyéni munkára épülő tárgyat jelöl (pl. "Önálló laboratórium 2")."""
    return _INDIVIDUAL_WORK_RE.search(name) is not None


def parse_listing(html: str) -> ListingPage:
    soup = make_soup(html)
    count_match = _COUNT_RE.search(soup.get_text())
    if count_match is None:
        raise ValueError("A listaoldalon nincs 'Listázva: N tantárgy' sor")
    rows: list[ListingRow] = []
    for tr in soup.select("table.subject_list tr"):
        if "header" in (tr.get("class") or []):
            continue
        cells = tr.find_all("td")
        if len(cells) < 4:
            logger.warning("Hiányos sor a listában: %s", tr.get_text(" ", strip=True))
            continue
        span = cells[2].find("span")
        if span is None:
            cell_text = normalize_space(cells[2].get_text())
            department = Department(abbr=cell_text, name=cell_text)
        else:
            department = Department(
                abbr=normalize_space(span.get_text()), name=normalize_space(str(span["title"]))
            )
        credit_match = _CREDIT_RE.search(cells[3].get_text())
        rows.append(
            ListingRow(
                code=normalize_space(cells[0].get_text()),
                name=normalize_space(cells[1].get_text()),
                department=department,
                credit=int(credit_match.group(1)) if credit_match else None,
            )
        )
    return ListingPage(count=int(count_match.group(1)), rows=rows)


def merge_listings(pages: dict[ListingKey, ListingPage]) -> dict[str, SubjectStub]:
    """Az ("all", a) oldalak adják az alapot, a program-oldalak a címkéket."""
    tags: dict[str, set[Program]] = {}
    stubs: dict[str, SubjectStub] = {}
    for (program, active), page in pages.items():
        if program == "all":
            for row in page.rows:
                stubs[row.code] = SubjectStub(row=row, active=active == 1, programs=[])
    for (program, active), page in pages.items():
        if program == "all":
            continue
        for row in page.rows:
            if row.code not in stubs:
                logger.warning("A(z) %s tantárgy csak a(z) %s oldalon szerepel", row.code, program)
                stubs[row.code] = SubjectStub(row=row, active=active == 1, programs=[])
            tags.setdefault(row.code, set()).add(program)
    for code, stub in stubs.items():
        stub.programs = [p for p in _PROGRAMS if p in tags.get(code, set())]
    return stubs
