from tad_scraper.datasheet import subject_url
from tad_scraper.models import CourseRecord, Lang, Subject


def _text(value: str | None) -> str | None:
    """Az üres szöveg hiányzónak számít."""
    return value or None


def to_course_record(subject: Subject, lang: Lang) -> CourseRecord | None:
    """A tárgy egy nyelvi adatlapjából lapos, személynév nélküli rekord.

    A `responsible`, `lecturers` és `authors` mezőt nem olvassa. `None`, ha a kért nyelven
    nincs adatlap, vagy sem a tárgynak, sem az adatlapnak nincs kreditje (a 0 kredit érvényes).
    A kredit az adatlapé, ennek hiányában a `Subject.credit` (az is a listáé lehet). A
    `source_url` a kért nyelvű oldal: a `Subject.source_url` mindig a magyar, ezért angolnál
    eltér tőle.
    """
    sheet = subject.hu if lang == "hu" else subject.en
    if sheet is None:
        return None
    credits_ = sheet.credit if sheet.credit is not None else subject.credit
    if credits_ is None:
        return None
    return CourseRecord(
        course_code=subject.code,
        course_name=sheet.name,
        language=lang,
        credits=credits_,
        department=subject.department.abbr,
        programmes=subject.programs,
        requirement_code=_text(sheet.requirement_code),
        objectives=_text(sheet.objectives),
        syllabus=_text(sheet.syllabus),
        learning_outcomes=sheet.learning_outcomes,
        prerequisite_codes=sheet.prerequisites.subject_codes,
        total_hours=sheet.total_hours,
        last_modified=sheet.last_modified,
        source_url=subject_url(subject.code, lang),
    )


def course_record_json(record: CourseRecord) -> dict[str, object]:
    """A rekord JSON-alakja camelCase kulcsokkal, a `None` és az üres lista nélkül."""
    dumped = record.model_dump(by_alias=True, mode="json", exclude_none=True)
    return {key: value for key, value in dumped.items() if value != []}
