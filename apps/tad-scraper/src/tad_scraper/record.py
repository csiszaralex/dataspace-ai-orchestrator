import re

from tad_scraper.datasheet import subject_url
from tad_scraper.models import CourseRecord, Datasheet, Lang, Subject

NAME_MASK = "[név]"
EMAIL_MASK = "[e-mail]"

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# A `Datasheet` személymezői és azok a szabad szöveges mezői, amelyekben név vagy cím állhat.
_PERSONS = ("responsible", "lecturers", "authors")
_FREE_TEXT = (
    "program_block",
    "builds_on",
    "objectives",
    "syllabus",
    "teaching_method",
    "requirements",
    "retake",
    "consultation",
)

# Tudományos fokozat és cím: a névből kimarad, akárhol áll (pl. "Dr. habil.", "PhD").
_TITLE_RE = re.compile(r"(?:dr|prof|phd|ph\.d|dsc|csc|habil|med|univ|c)\.?", re.IGNORECASE)
# Beosztás: ennél a szónál a név véget ér.
_POSITION_WORDS = frozenset(
    {
        "docens",
        "adjunktus",
        "tanársegéd",
        "professzor",
        "egyetemi",
        "tanár",
        "mestertanár",
        "emeritus",
        "associate",
        "assistant",
        "professor",
        "lecturer",
        "senior",
        "research",
        "engineer",
    }
)
# Intézményrövidítés: a név előtte véget ér (pl. "Mintavári Ákos BME VIK").
_ORGANISATION_ABBREVIATIONS = frozenset({"bme", "vik", "ttk", "vbk", "mta", "sztaki"})
# Intézményre utaló szó: az ilyen bejegyzés nem név (pl. "Villamos Energetika Tanszék oktatói").
_ORGANISATION_WORDS = frozenset(
    {
        "tanszék",
        "tsz",
        "intézet",
        "egyetem",
        "laboratórium",
        "kft",
        "zrt",
        "ltd",
        "department",
        "dept",
        "university",
        "institute",
        "academy",
        "hungary",
    }
)
# Szóköz nélkül a névhez tapadó cím ("Dr.Tesztházi István"): a pont után szóköz kerül.
_GLUED_TITLE_RE = re.compile(r"\b(dr|prof)\.(?=\w)", re.IGNORECASE)
# Nagybetűvel kezdődő, csak betűből, kötőjelből és aposztrófból álló szó.
_NAME_WORD_RE = re.compile(r"[^\W\d_][^\W\d_'-]*(?:['-][^\W\d_]+)*")
_MAX_NAME_WORDS = 4


def bare_name(entry: str) -> str | None:
    """Egy `responsible`, `lecturers` vagy `authors` bejegyzés puszta neve, vagy `None`.

    Az első vessző utáni rész (beosztás, tanszék) és a címek (Dr., Prof., PhD, DSc, habil.
    stb.) kimaradnak. A név a bejegyzés elején álló, nagybetűs, legalább kétbetűs szavak sora az
    első beosztásszóig, intézményrövidítésig vagy nem névszerű szóig. `None`, ha így kettőnél
    kevesebb vagy négynél több szó marad, vagy a szavak között intézményre utaló szó van: az ilyen
    bejegyzés szabad szöveg, nem név.
    """
    words: list[str] = []
    for token in _GLUED_TITLE_RE.sub(r"\1. ", entry.split(",", 1)[0]).split():
        if _TITLE_RE.fullmatch(token):
            continue
        folded = token.casefold()
        if (
            folded in _POSITION_WORDS
            or folded in _ORGANISATION_ABBREVIATIONS
            or len(token) < 2
            or not (_NAME_WORD_RE.fullmatch(token) and token[0].isupper())
        ):
            break
        words.append(token)
    if not 2 <= len(words) <= _MAX_NAME_WORDS:
        return None
    if any(word.casefold().rstrip(".") in _ORGANISATION_WORDS for word in words):
        return None
    return " ".join(words)


def staff_names(sheet: Datasheet) -> list[str]:
    """Az adatlap saját oktatóinak puszta nevei (`responsible`, `lecturers`, `authors`)."""
    entries = [sheet.responsible or "", *sheet.lecturers, *sheet.authors]
    names = {name for entry in entries if (name := bare_name(entry))}
    # A hosszabb név előbb: így a részleges egyezés nem töri meg a teljeset.
    return sorted(names, key=lambda name: (-len(name), name))


def _name_patterns(names: list[str]) -> list[re.Pattern[str]]:
    """Kis- és nagybetűtől független, egész szavas minta; a szavak közt bármennyi szóköz."""
    return [
        re.compile(
            r"(?<!\w)" + r"\s+".join(re.escape(word) for word in name.split()) + r"(?!\w)",
            re.IGNORECASE,
        )
        for name in names
    ]


def _mask(text: str, patterns: list[re.Pattern[str]]) -> str:
    """A szöveg a nevek helyén `[név]`-vel."""
    for pattern in patterns:
        text = pattern.sub(NAME_MASK, text)
    return text


def _masked_text(value: str | None, patterns: list[re.Pattern[str]]) -> str | None:
    """Az üres szöveg hiányzónak számít."""
    return _mask(value, patterns) if value else None


def without_persons(sheet: Datasheet) -> Datasheet:
    """Az adatlap a saját oktatói és az e-mail-címek nélkül.

    A `responsible`, `lecturers` és `authors` mező kiürül. Előtte az ezekből vett puszta nevek
    (`staff_names`) a szabad szöveges mezőkben `[név]`-re, az e-mail-címek `[e-mail]`-re
    cserélődnek. A `to_course_record` az így kapott adatlapból ugyanazt a rekordot adja, mint az
    eredetiből, ha a rekord szövegmezőiben nincs e-mail-cím: a neveket a rekord is cseréli, az
    e-mail-címet csak ez a függvény. A `literature` változatlan: a hivatkozott művek szerzői
    bibliográfiai adatok.
    """
    patterns = _name_patterns(staff_names(sheet))

    def clean(text: str) -> str:
        return _EMAIL_RE.sub(EMAIL_MASK, _mask(text, patterns))

    update: dict[str, object] = {name: None if name == "responsible" else [] for name in _PERSONS}
    for name in _FREE_TEXT:
        value = getattr(sheet, name)
        update[name] = clean(value) if value else value
    update["learning_outcomes"] = [clean(item) for item in sheet.learning_outcomes]
    update["extra_sections"] = {key: clean(text) for key, text in sheet.extra_sections.items()}
    return sheet.model_copy(update=update)


def to_course_record(subject: Subject, lang: Lang) -> CourseRecord | None:
    """A tárgy egy nyelvi adatlapjából lapos tárgyleírás-rekord, személynév-mező nélkül.

    A `responsible`, `lecturers` és `authors` mező nem kerül a rekordba. Ezekből a tárgy saját
    oktatóinak puszta neve (`bare_name`) a szabad szövegben (`objectives`, `syllabus`, a
    `learningOutcomes` elemei) `[név]` lesz. Más név, például egy vendégelőadóé, a szabad
    szövegben felismeretlen marad. `None`, ha a kért nyelven nincs adatlap, vagy sem a tárgynak,
    sem az adatlapnak nincs kreditje (a 0 kredit érvényes). A kredit az adatlapé, ennek hiányában
    a `Subject.credit` (az is a listáé lehet). A `source_url` a kért nyelvű oldal: a
    `Subject.source_url` mindig a magyar, ezért angolnál eltér tőle.
    """
    sheet = subject.hu if lang == "hu" else subject.en
    if sheet is None:
        return None
    credits_ = sheet.credit if sheet.credit is not None else subject.credit
    if credits_ is None:
        return None
    patterns = _name_patterns(staff_names(sheet))
    return CourseRecord(
        course_code=subject.code,
        course_name=sheet.name,
        language=lang,
        credits=credits_,
        department=subject.department.abbr,
        programmes=subject.programs,
        requirement_code=sheet.requirement_code or None,
        objectives=_masked_text(sheet.objectives, patterns),
        syllabus=_masked_text(sheet.syllabus, patterns),
        learning_outcomes=[_mask(item, patterns) for item in sheet.learning_outcomes],
        prerequisite_codes=sheet.prerequisites.subject_codes,
        total_hours=sheet.total_hours,
        last_modified=sheet.last_modified,
        source_url=subject_url(subject.code, lang),
    )


def course_record_json(record: CourseRecord) -> dict[str, object]:
    """A rekord JSON-alakja camelCase kulcsokkal, a `None` és az üres lista nélkül."""
    dumped = record.model_dump(by_alias=True, mode="json", exclude_none=True)
    return {key: value for key, value in dumped.items() if value != []}
