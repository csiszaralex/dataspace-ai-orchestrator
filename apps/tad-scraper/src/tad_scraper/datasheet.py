import copy
import re
from datetime import date

from bs4 import Comment, Tag

from tad_scraper.markup import collapse_space, make_soup, normalize_space
from tad_scraper.models import Datasheet, Lang, Prerequisites

SECTION_FIELDS: dict[int, str] = {
    3: "responsible",
    4: "lecturers",
    5: "builds_on",
    6: "prerequisites",
    7: "objectives",
    8: "syllabus",
    9: "teaching_method",
    10: "requirements",
    11: "retake",
    12: "consultation",
    13: "literature",
    14: "workload",
    15: "authors",
}

_NO_DATASHEET = "A tantárgyhoz nincs feltöltve adatlap."
_DEPARTMENT_URL_LEGENDS = ("A tantárgy tanszéki weboldala", "Web page of the course")
_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "január",
            "február",
            "március",
            "április",
            "május",
            "június",
            "július",
            "augusztus",
            "szeptember",
            "október",
            "november",
            "december",
        ),
        start=1,
    )
}

_LEGEND_NUMBER_RE = re.compile(r"^(\d+)\.")
_NAME_EN_RE = re.compile(r"A tantárgy angol neve:\s*(.+)")
_DATE_RE = re.compile(
    r"(?:Adatlap utolsó módosítása|Last updated):\s*(\d{4})\.\s*(\w+)\s+(\d{1,2})\."
)
_PREREQ_LABEL_RE = re.compile(r"^(Kötelező|Ajánlott):", re.MULTILINE)
# Relatív vagy abszolút (bme.hu) tárgyhivatkozás, záró perjellel vagy anélkül.
_SUBJECT_HREF_RE = re.compile(
    r"^(?:https?://(?:[\w-]+\.)*bme\.hu)?/kepzes/targyak/([^/?#]+)(?:[/?#]|$)"
)
# Szövegben említett kód; a "BMEVI**AL02" jellegű helyettesítő mintát kihagyjuk.
_SUBJECT_TEXT_RE = re.compile(r"\bBME([A-Z0-9-]+)(?![A-Z0-9*-])")
_TOTAL_LABEL_RE = re.compile(r"^(Összesen|Total|Sum)\b", re.IGNORECASE)
_OUTCOME_MARKER = "képes lesz"
_BULLET_RE = re.compile(r"^[-•]\s*")
_INT_RE = re.compile(r"[0-9]+")
_HOUR_UNIT = r"(?:\s*(?:óra|hours?|h))?\.?"
_HOURS_RE = re.compile(rf"([0-9]+){_HOUR_UNIT}", re.IGNORECASE)
# "14x6=84", "3×14 = 42": az egyenlőségjel utáni szám számít.
_PRODUCT_RE = re.compile(rf"[0-9]+\s*[x×]\s*[0-9]+\s*=\s*([0-9]+){_HOUR_UNIT}", re.IGNORECASE)
_HEADER_CODE_LABELS = ("Tantárgykód", "Course ID")
_NAME_HEADER_WORDS = ("név", "name")
# Saját használatú karakter: a névszakaszban egy táblázat helyét jelöli a szövegben.
_TABLE_MARKER = "\ue000"
_TABLE_MARKER_RE = re.compile(f"{_TABLE_MARKER}([0-9]+){_TABLE_MARKER}")
_ESCAPED_MSO_RE = re.compile(r"<!--\[(?:if|endif)[^\]]*\]-->")
_BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "tr", "td", "th", "table", "h1", "h2", "h3", "h4"]
_JUNK_TAGS = ["style", "script", "xml", "o:p"]


def subject_url(code: str, lang: Lang) -> str:
    return f"https://portal.vik.bme.hu/kepzes/targyak/{code}/{lang}/"


def clean_text(node: Tag) -> str:
    """MSO-maradékok nélküli szöveg: a bekezdések és `<br>`-ek `\\n`-nel elválasztva.

    A szövegcsomópontokon `collapse_space` fut (lágy elválasztójel ki, szóközök egyesítve).
    """
    root = copy.copy(node)
    for comment in root.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for junk in root.find_all(_JUNK_TAGS):
        junk.decompose()
    for text in root.find_all(string=True):
        text.replace_with(collapse_space(text))
    for br in root.find_all("br"):
        br.replace_with("\n")
    for block in root.find_all(_BLOCK_TAGS):
        block.insert_before("\n")
        block.insert_after("\n")
    # Néhány oldalon a Word feltételes jelölői entitásként, szövegként maradtak meg.
    text_only = _ESCAPED_MSO_RE.sub("", root.get_text())
    lines = (line.strip() for line in text_only.split("\n"))
    return "\n".join(line for line in lines if line)


def _lines(text: str) -> list[str]:
    return text.split("\n") if text else []


def _parse_date(main: Tag) -> date | None:
    date_tag = main.select_one("p.date")
    match = _DATE_RE.search(date_tag.get_text(" ")) if date_tag else None
    month = _MONTHS.get(match.group(2).lower()) if match else None
    if match is None or month is None:
        return None
    return date(int(match.group(1)), month, int(match.group(3)))


def _parse_name_en(main: Tag) -> str | None:
    for p in main.find_all("p"):
        match = _NAME_EN_RE.search(p.get_text(" ", strip=True))
        if match:
            return normalize_space(match.group(1))
    return None


def _cell(cells: list[str], index: int) -> str | None:
    return cells[index] if index < len(cells) and cells[index] else None


def _cell_int(cells: list[str], index: int) -> int | None:
    value = _cell(cells, index)
    return int(value) if value is not None and _INT_RE.fullmatch(value) else None


def _header_cells(main: Tag) -> list[str]:
    """A "Tantárgykód" vagy "Course ID" kezdetű keretes táblázat második sorának cellái.

    Néhány oldalon a tantárgyfelelős vagy a szak egy korábbi keretes táblázatban áll, ezért
    nem elég az első `table[border="1"]`.
    """
    for table in main.select('table[border="1"]'):
        rows = table.find_all("tr")
        first = rows[0].find("td") if rows else None
        if isinstance(first, Tag) and clean_text(first) in _HEADER_CODE_LABELS:
            return [clean_text(td) for td in rows[1].find_all("td")] if len(rows) >= 2 else []
    return []


def _parse_header(main: Tag, cells: list[str]) -> dict[str, object]:
    fields: dict[str, object] = {}
    # A fejléc-táblázat jobb cellája a szak/specializáció (az első, nem keretes táblázat).
    first_table = main.find("table")
    if isinstance(first_table, Tag) and first_table.get("border") != "1":
        block_cells = first_table.find_all("td")
        if len(block_cells) >= 2:
            fields["program_block"] = clean_text(block_cells[1]).replace("\n", " ") or None
    if cells:
        fields["semester"] = _cell_int(cells, 1)
        fields["requirement_code"] = _cell(cells, 2)
        fields["credit"] = _cell_int(cells, 3)
        fields["course_semester"] = _cell(cells, 4)
    return fields


def _starts_with_name_header(cells: list[str]) -> bool:
    """Az első cella kettőspont és szóköz nélkül "Név" vagy "Name" (kis-nagybetűtől függetlenül)."""
    return cells[0].strip(": ").casefold() in _NAME_HEADER_WORDS


def _is_header_row(cells: list[str]) -> bool:
    """Táblázat fejlécsora: "Név"/"Name" az első cella, vagy minden cella kettősponttal
    végződik (pl. "Beosztás:", "Tanszék:")."""
    return _starts_with_name_header(cells) or all(cell.endswith(":") for cell in cells)


def _table_rows(table: Tag) -> list[str]:
    rows: list[str] = []
    for tr in table.find_all("tr"):
        cells = [
            text.replace("\n", " ")
            for td in tr.find_all("td", recursive=False)
            if (text := clean_text(td))
        ]
        if cells and not _is_header_row(cells):
            rows.append(", ".join(cells))
    return rows


def _name_lines(text: str) -> list[str]:
    return [line for line in _lines(text) if not _starts_with_name_header(line.split(","))]


def _names(fieldset: Tag, body: str) -> list[str]:
    """Egy név egy sor. Táblázatban (magyar és angol oldalon is előfordul) soronként a cellák
    ", "-vel összefűzve; a táblázatokon kívüli szöveg soronként, a fejlécsorok nélkül."""
    root = copy.copy(fieldset)
    # Word-ből beillesztett oldalon a névtáblázat egy külső táblázat cellájában ül:
    # csak a legbelső táblázatok sorait olvassuk, különben a nevek duplán jönnének.
    tables = [table for table in root.find_all("table") if table.find("table") is None]
    table_rows = [_table_rows(table) for table in tables]
    if not any(table_rows):
        return _name_lines(body)
    for index, table in enumerate(tables):
        table.replace_with(f"{_TABLE_MARKER}{index}{_TABLE_MARKER}")
    names: list[str] = []
    for line in _lines(clean_text(root)):
        # A split eredménye: [szöveg, táblázatindex, szöveg, ...]
        for position, piece in enumerate(_TABLE_MARKER_RE.split(line)):
            if position % 2:
                names.extend(table_rows[int(piece)])
            elif piece.strip():
                names.extend(_name_lines(piece.strip()))
    return names


def _subject_codes(fieldset: Tag, body: str, own_code: str | None) -> list[str]:
    """A szakaszban hivatkozott vagy szövegesen említett tárgykódok, "BME" előtag nélkül."""
    found = [
        match.group(1)
        for a in fieldset.find_all("a")
        if (match := _SUBJECT_HREF_RE.match(str(a.get("href", "")).strip()))
    ]
    found += _SUBJECT_TEXT_RE.findall(body)
    codes: list[str] = []
    for raw in found:
        code = raw.removeprefix("BME").rstrip("-")
        if code and code != own_code and code not in codes:
            codes.append(code)
    return codes


def _parse_prerequisites(fieldset: Tag, body: str, own_code: str | None) -> Prerequisites:
    # A split eredménye: [előtte, címke, szöveg, címke, szöveg, ...]
    parts = _PREREQ_LABEL_RE.split(body)
    values = {label: text.strip() or None for label, text in zip(parts[1::2], parts[2::2])}
    if len(parts) == 1:
        values["Kötelező"] = body or None
    return Prerequisites(
        mandatory_raw=values.get("Kötelező"),
        recommended_raw=values.get("Ajánlott"),
        subject_codes=_subject_codes(fieldset, body, own_code),
    )


def _split_objectives(body: str) -> tuple[str, list[str]]:
    lines = _lines(body)
    marker = next(
        (
            i
            for i, line in enumerate(lines)
            if _OUTCOME_MARKER in line
            and (line.endswith(":") or (i + 1 < len(lines) and _BULLET_RE.match(lines[i + 1])))
        ),
        None,
    )
    if marker is None:
        return body, []
    # A "… képes lesz:" sor a célkitűzés szövegében marad.
    objectives = lines[: marker + 1]
    outcomes: list[str] = []
    for line in lines[marker + 1 :]:
        if _BULLET_RE.match(line):
            outcomes.append(_BULLET_RE.sub("", line))
        elif outcomes:
            outcomes[-1] += " " + line  # felsorolásjelen belüli sortörés
        else:
            objectives.append(line)
    return "\n".join(objectives), outcomes


def _hours(value: str | None) -> int | None:
    """Óraszám: egész szám, utána esetleg "óra"/"hours"/"h" és pont; "a×b=c" alakban a `c`.

    Minden más (pl. "28+14") kimarad, összeget nem számolunk.
    """
    if value is None:
        return None
    text = value.replace("\n", " ")
    match = _HOURS_RE.fullmatch(text) or _PRODUCT_RE.fullmatch(text)
    return int(match.group(1)) if match else None


def _parse_workload(fieldset: Tag) -> tuple[dict[str, int], int | None]:
    workload: dict[str, int] = {}
    total: int | None = None
    for tr in fieldset.find_all("tr"):
        cells = [clean_text(td) for td in tr.find_all("td")]
        label = _cell(cells, 0)
        value = _hours(_cell(cells, 1))
        if label is None or value is None:
            continue
        if _TOTAL_LABEL_RE.match(label):
            total = value
        else:
            workload[label] = value
    return workload, total


def _department_url(fieldset: Tag, body: str) -> str | None:
    link = fieldset.find("a")
    if isinstance(link, Tag) and link.get("href"):
        return normalize_space(str(link["href"])) or None
    return normalize_space(body) or None


def _is_empty(value: object) -> bool:
    return value is None or value in ("", [], {}) or value == Prerequisites()


def _store(fields: dict[str, object], key: str, value: object) -> None:
    """Ismétlődő számozott szakasz (egy oldalon minden szakasz kétszer is állhat) kezelése.

    Lista- és szerkezetes mezőnél az első nem üres érték marad. Szöveges mezőnél az eltérő
    újabb szöveg `\\n`-nel hozzáfűződik; a szó szerint azonos ismétlés nem duplázódik.
    """
    old = fields.get(key)
    if _is_empty(old):
        fields[key] = value
    elif isinstance(old, str) and isinstance(value, str) and value and value != old:
        fields[key] = f"{old}\n{value}"


def _legend_text(fieldset: Tag) -> str:
    """A fieldset első `legend` elemének szövege, üres, ha nincs."""
    legend = fieldset.find("legend")
    return clean_text(legend) if isinstance(legend, Tag) else ""


def _parse_sections(main: Tag, own_code: str | None) -> dict[str, object]:
    fields: dict[str, object] = {}
    extra: dict[str, str] = {}
    for fieldset in main.select("div.subject_datafields fieldset"):
        legend = fieldset.find("legend")
        if not isinstance(legend, Tag):
            continue
        legend_text = clean_text(legend)
        content = copy.copy(fieldset)
        content_legend = content.select_one("legend")
        if content_legend is not None:
            content_legend.decompose()
        # Félbevágott címke (pl. "<span st") után az lxml elnyeli a `</fieldset>` zárót, és a
        # további szakaszok ebbe ágyazódnak. Azokat a ciklus külön is feldolgozza, ide nem valók.
        # A címke nélküli belső fieldset (Word-ből beillesztett keret) a szakasz tartalma, marad.
        for nested in content.find_all("fieldset"):
            if _legend_text(nested):
                nested.decompose()
        body = clean_text(content)
        number = _LEGEND_NUMBER_RE.match(legend_text)
        field = SECTION_FIELDS.get(int(number.group(1))) if number else None
        if legend_text in _DEPARTMENT_URL_LEGENDS:
            if fields.get("department_url") is None:
                fields["department_url"] = _department_url(content, body)
        elif field is None:
            extra[legend_text] = f"{extra[legend_text]}\n{body}" if legend_text in extra else body
        elif field == "responsible":
            _store(fields, field, body.rstrip(", ") or None)
        elif field in ("lecturers", "authors"):
            _store(fields, field, _names(content, body))
        elif field == "literature":
            _store(fields, field, _lines(body))
        elif field == "prerequisites":
            _store(fields, field, _parse_prerequisites(content, body, own_code))
        elif field == "objectives":
            objectives, outcomes = _split_objectives(body)
            _store(fields, field, objectives)
            _store(fields, "learning_outcomes", outcomes)
        elif field == "workload":
            workload, total = _parse_workload(content)
            _store(fields, field, workload)
            _store(fields, "total_hours", total)
        else:
            _store(fields, field, body or None)
    fields["extra_sections"] = extra
    return fields


def parse_datasheet(html: str, lang: Lang) -> Datasheet | None:
    """A tárgyoldalból `Datasheet`; `None`, ha a tárgyhoz nincs feltöltve adatlap."""
    soup = make_soup(html)
    main = soup.select_one("#main")
    if main is None:
        raise ValueError("A tárgyoldalon nincs #main blokk")
    if _NO_DATASHEET in main.get_text() or main.find("fieldset") is None:
        return None
    title = main.select_one("p.title")
    if title is None:
        raise ValueError("A tárgyoldalon nincs p.title")
    header_cells = _header_cells(main)
    # A saját kód a fejléc első cellája; az előtanulmányi kódok közül kimarad.
    own_code = (_cell(header_cells, 0) or "").removeprefix("BME") or None
    fields: dict[str, object] = {
        "name": clean_text(title),
        "name_en": _parse_name_en(main) if lang == "hu" else None,
        "last_modified": _parse_date(main),
    }
    fields.update(_parse_header(main, header_cells))
    fields.update(_parse_sections(main, own_code))
    return Datasheet.model_validate(fields)
