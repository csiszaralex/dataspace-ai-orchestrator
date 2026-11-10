import copy
import re
from datetime import date

from bs4 import BeautifulSoup, Comment, Tag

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
_SUBJECT_HREF_RE = re.compile(r"^/kepzes/targyak/([^/]+)/")
_TOTAL_LABEL_RE = re.compile(r"^(Összesen|Total|Sum)\b", re.IGNORECASE)
_OUTCOME_MARKER = "képes lesz"
_BULLET_RE = re.compile(r"^[-•]\s*")
_INT_RE = re.compile(r"[0-9]+")
_WHITESPACE_RE = re.compile(r"\s+")
_ESCAPED_MSO_RE = re.compile(r"<!--\[(?:if|endif)[^\]]*\]-->")
_BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "tr", "td", "th", "table", "h1", "h2", "h3", "h4"]
_JUNK_TAGS = ["style", "script", "xml", "o:p"]


def subject_url(code: str, lang: Lang) -> str:
    return f"https://portal.vik.bme.hu/kepzes/targyak/{code}/{lang}/"


def clean_text(node: Tag) -> str:
    """MSO-maradékok nélküli szöveg: a bekezdések és `<br>`-ek `\\n`-nel elválasztva."""
    root = copy.copy(node)
    for comment in root.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for junk in root.find_all(_JUNK_TAGS):
        junk.decompose()
    for text in root.find_all(string=True):
        text.replace_with(_WHITESPACE_RE.sub(" ", text))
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
            return match.group(1).strip()
    return None


def _cell(cells: list[str], index: int) -> str | None:
    return cells[index] if index < len(cells) and cells[index] else None


def _cell_int(cells: list[str], index: int) -> int | None:
    value = _cell(cells, index)
    return int(value) if value is not None and _INT_RE.fullmatch(value) else None


def _parse_header(main: Tag) -> dict[str, object]:
    fields: dict[str, object] = {}
    # A fejléc-táblázat jobb cellája a szak/specializáció (az első, nem keretes táblázat).
    first_table = main.find("table")
    if isinstance(first_table, Tag) and first_table.get("border") != "1":
        cells = first_table.find_all("td")
        if len(cells) >= 2:
            fields["program_block"] = clean_text(cells[1]).replace("\n", " ") or None
    boxed = main.select_one('table[border="1"]')
    rows = boxed.find_all("tr") if boxed else []
    if len(rows) >= 2:
        cells_text = [clean_text(td) for td in rows[1].find_all("td")]
        fields["semester"] = _cell_int(cells_text, 1)
        fields["requirement_code"] = _cell(cells_text, 2)
        fields["credit"] = _cell_int(cells_text, 3)
        fields["course_semester"] = _cell(cells_text, 4)
    return fields


def _names(fieldset: Tag, body: str) -> list[str]:
    """Egy név egy sor; táblázatos (angol) oldalon soronként a cellák ", "-vel összefűzve."""
    table = fieldset.find("table")
    if not isinstance(table, Tag):
        return _lines(body)
    names: list[str] = []
    for tr in table.find_all("tr"):
        # Word-ből beillesztett oldalon a névtáblázat egy külső táblázat cellájában ül:
        # csak a legbelső sorokat olvassuk, különben a nevek duplán jönnének.
        if tr.find("table") is not None:
            continue
        cells = [
            text.replace("\n", " ")
            for td in tr.find_all("td", recursive=False)
            if (text := clean_text(td))
        ]
        # A fejlécsor (pl. "Name:", "Affiliation:") minden cellája kettősponttal végződik.
        if cells and not all(cell.endswith(":") for cell in cells):
            names.append(", ".join(cells))
    return names


def _parse_prerequisites(fieldset: Tag, body: str) -> Prerequisites:
    # A split eredménye: [előtte, címke, szöveg, címke, szöveg, ...]
    parts = _PREREQ_LABEL_RE.split(body)
    values = {label: text.strip() or None for label, text in zip(parts[1::2], parts[2::2])}
    if len(parts) == 1:
        values["Kötelező"] = body or None
    codes: list[str] = []
    for a in fieldset.find_all("a"):
        match = _SUBJECT_HREF_RE.match(str(a.get("href", "")))
        if match:
            code = match.group(1).removeprefix("BME")
            if code not in codes:
                codes.append(code)
    return Prerequisites(
        mandatory_raw=values.get("Kötelező"),
        recommended_raw=values.get("Ajánlott"),
        subject_codes=codes,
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
    objectives = lines[:marker]
    outcomes: list[str] = []
    for line in lines[marker + 1 :]:
        if _BULLET_RE.match(line):
            outcomes.append(_BULLET_RE.sub("", line))
        elif outcomes:
            outcomes[-1] += " " + line  # felsorolásjelen belüli sortörés
        else:
            objectives.append(line)
    return "\n".join(objectives), outcomes


def _parse_workload(fieldset: Tag) -> tuple[dict[str, int], int | None]:
    workload: dict[str, int] = {}
    total: int | None = None
    for tr in fieldset.find_all("tr"):
        cells = [clean_text(td) for td in tr.find_all("td")]
        label = _cell(cells, 0)
        value = _cell_int(cells, 1)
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
        return str(link["href"])
    return body or None


def _parse_sections(main: Tag) -> dict[str, object]:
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
        body = clean_text(content)
        number = _LEGEND_NUMBER_RE.match(legend_text)
        field = SECTION_FIELDS.get(int(number.group(1))) if number else None
        if legend_text in _DEPARTMENT_URL_LEGENDS:
            fields["department_url"] = _department_url(content, body)
        elif field is None:
            extra[legend_text] = f"{extra[legend_text]}\n{body}" if legend_text in extra else body
        elif field == "responsible":
            fields[field] = body.rstrip(", ") or None
        elif field in ("lecturers", "authors"):
            fields[field] = _names(content, body)
        elif field == "literature":
            fields[field] = _lines(body)
        elif field == "prerequisites":
            fields[field] = _parse_prerequisites(content, body)
        elif field == "objectives":
            fields[field], fields["learning_outcomes"] = _split_objectives(body)
        elif field == "workload":
            fields[field], fields["total_hours"] = _parse_workload(content)
        else:
            fields[field] = body or None
    fields["extra_sections"] = extra
    return fields


def parse_datasheet(html: str, lang: Lang) -> Datasheet | None:
    """A tárgyoldalból `Datasheet`; `None`, ha a tárgyhoz nincs feltöltve adatlap."""
    soup = BeautifulSoup(html, "lxml")
    main = soup.select_one("#main")
    if main is None:
        raise ValueError("A tárgyoldalon nincs #main blokk")
    if _NO_DATASHEET in main.get_text() or main.find("fieldset") is None:
        return None
    title = main.select_one("p.title")
    if title is None:
        raise ValueError("A tárgyoldalon nincs p.title")
    fields: dict[str, object] = {
        "name": clean_text(title),
        "name_en": _parse_name_en(main) if lang == "hu" else None,
        "last_modified": _parse_date(main),
    }
    fields.update(_parse_header(main))
    fields.update(_parse_sections(main))
    return Datasheet.model_validate(fields)
