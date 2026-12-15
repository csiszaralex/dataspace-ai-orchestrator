import json

import pytest

from tad_scraper.datasheet import parse_datasheet
from tad_scraper.export import build_subject
from tad_scraper.listing import ListingRow, SubjectStub
from tad_scraper.models import Datasheet, Department, Lang, Subject
from tad_scraper.record import (
    bare_name,
    course_record_json,
    staff_names,
    to_course_record,
    without_persons,
)

_FIXTURE_LANGS: tuple[Lang, ...] = ("hu", "en")


def _subject(code: str, fixture_html) -> Subject:
    """A tárgy a fixture-oldalakból; ahol nincs `<kód>.<nyelv>.html`, ott az adatlap `None`."""
    sheets: dict[str, Datasheet | None] = {}
    for lang in _FIXTURE_LANGS:
        try:
            sheets[lang] = parse_datasheet(fixture_html(f"{code}.{lang}.html"), lang)
        except FileNotFoundError:
            sheets[lang] = None
    stub = SubjectStub(
        row=ListingRow(
            code=code,
            name="Listanév",
            department=Department(abbr="MIT", name="Méréstechnika és Információs Rendszerek"),
            credit=3,
        ),
        active=True,
        programs=["msc"],
    )
    return build_subject(
        stub, sheets["hu"], sheets["en"], fetch_error=None, fetched_at=None, no_persons=False
    )


def _record_json(subject: Subject, lang: Lang) -> dict[str, object]:
    record = to_course_record(subject, lang)
    assert record is not None
    return course_record_json(record)


def test_hungarian_record_has_the_spec_fields(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    record = to_course_record(subject, "hu")
    assert record is not None
    dumped = course_record_json(record)
    assert dumped["courseCode"] == "VIMIAC04"
    assert dumped["courseName"] == "Integrációs és ellenőrzési technikák"
    assert dumped["language"] == "hu"
    assert dumped["credits"] == 4
    assert dumped["department"] == "MIT"
    assert dumped["programmes"] == ["msc"]
    assert dumped["requirementCode"] == "2/1/0/v"
    assert dumped["prerequisiteCodes"] == ["VIMIA370"]
    assert dumped["totalHours"] == 120
    assert dumped["lastModified"] == "2026-09-24"
    assert dumped["sourceUrl"] == "https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/hu/"
    assert isinstance(dumped["learningOutcomes"], list) and dumped["learningOutcomes"]
    assert dumped["objectives"] and dumped["syllabus"]
    assert record.course_code == "VIMIAC04"


def test_english_record_uses_the_english_sheet(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    hu = to_course_record(subject, "hu")
    en = to_course_record(subject, "en")
    assert hu is not None and en is not None
    assert en.language == "en"
    assert en.course_name == "Integration and Verification Techniques"
    assert en.course_name != hu.course_name
    assert en.source_url == "https://portal.vik.bme.hu/kepzes/targyak/VIMIAC04/en/"
    assert en.last_modified != hu.last_modified


def test_missing_language_gives_none(fixture_html) -> None:
    # A VIAUA043-hoz nincs adatlap, így az EN fixture sincs; a HU oldala "nincs feltöltve".
    subject = _subject("VIAUA043", fixture_html)
    assert subject.hu is None and subject.en is None
    assert to_course_record(subject, "en") is None
    assert to_course_record(subject, "hu") is None


def test_no_credit_anywhere_gives_none(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    assert subject.hu is not None
    no_credit = subject.model_copy(
        update={"credit": None, "hu": subject.hu.model_copy(update={"credit": None})}
    )
    assert to_course_record(no_credit, "hu") is None


def test_datasheet_credit_missing_falls_back_to_subject_credit(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    assert subject.en is not None
    subject = subject.model_copy(
        update={"credit": 5, "en": subject.en.model_copy(update={"credit": None})}
    )
    record = to_course_record(subject, "en")
    assert record is not None and record.credits == 5


def test_no_person_name_reaches_the_record(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    for lang, sheet in (("hu", subject.hu), ("en", subject.en)):
        assert sheet is not None
        assert sheet.responsible and sheet.lecturers and sheet.authors
        names = staff_names(sheet)
        assert names
        text = json.dumps(_record_json(subject, lang), ensure_ascii=False)
        assert all(name not in text for name in names)
        assert "Mintavári" not in text and "Tesztházi" not in text and "Próbafalvi" not in text


def test_zero_credit_subject_is_a_record(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    assert subject.hu is not None
    zero = subject.model_copy(
        update={"credit": 0, "hu": subject.hu.model_copy(update={"credit": 0})}
    )
    record = to_course_record(zero, "hu")
    assert record is not None and record.credits == 0


def test_empty_strings_count_as_missing(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    assert subject.hu is not None
    blank = subject.hu.model_copy(update={"objectives": "", "syllabus": "", "requirement_code": ""})
    record = to_course_record(subject.model_copy(update={"hu": blank}), "hu")
    assert record is not None
    assert record.objectives is None
    assert record.syllabus is None
    assert record.requirement_code is None


def test_dump_drops_none_and_empty_lists(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    assert subject.hu is not None
    sparse = subject.hu.model_copy(
        update={
            "objectives": None,
            "learning_outcomes": [],
            "last_modified": None,
            "total_hours": None,
            "prerequisites": subject.hu.prerequisites.model_copy(update={"subject_codes": []}),
        }
    )
    full = _record_json(subject, "hu")
    dumped = _record_json(subject.model_copy(update={"hu": sparse, "programs": []}), "hu")
    assert all(v is not None and v != [] for v in dumped.values())
    for dropped in (
        "objectives",
        "learningOutcomes",
        "lastModified",
        "totalHours",
        "prerequisiteCodes",
        "programmes",
    ):
        assert dropped in full and dropped not in dumped


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ("Dr. Mintavári György", "Mintavári György"),
        ("DR. Példaházy Márta Barbara", "Példaházy Márta Barbara"),
        ("Dr. Sablonczy György, egyetemi docens, EET", "Sablonczy György"),
        ("Kitaláthy Zsuzsanna PhD, Egyetemi docens, TMIT", "Kitaláthy Zsuzsanna"),
        ("Dr. Mintafalvi Péter DSc, tudományos tanácsadó", "Mintafalvi Péter"),
        ("Prof. Zár András, egyetemi tanár", "Zár András"),
        ("dr. habil. Próbavári Béla egyetemi docens MIT", "Próbavári Béla"),
        ("Dr. Gábor Testmann, associate professor", "Gábor Testmann"),
        ("Példafalvy László - thyssenkrupp Components Kft.", "Példafalvy László"),
        ("Gergely Mintai Associate Professor", "Gergely Mintai"),
        ("Dr.Tesztházi István, egyetemi tanár, VET", "Tesztházi István"),
        ("Bálint Próbaházy MTA SZTAKI", "Bálint Próbaházy"),
        ("Mintainé Dr. Tesztvári Eszter, docens", "Mintainé Tesztvári Eszter"),
        ("A Laboratórium oktatói", None),
        ("Hungarian Academy of Sciences", None),
        ("guest lecturers from Protecta Ltd", None),
        ("Villamos Energetika Tanszék oktatói", None),
        ("Dr. Mintavári", None),
        ("", None),
    ],
)
def test_bare_name(entry: str, expected: str | None) -> None:
    assert bare_name(entry) == expected


def _with_people(subject: Subject, **update: object) -> Subject:
    assert subject.hu is not None
    return subject.model_copy(update={"hu": subject.hu.model_copy(update=update)})


def test_staff_name_in_the_syllabus_is_masked(fixture_html) -> None:
    subject = _with_people(
        _subject("VIMIAC04", fixture_html),
        responsible="Dr. Minta Péter",
        lecturers=["Dr. habil. Próba Anna, egyetemi docens, MIT"],
        authors=[],
        syllabus="1. hét: bevezető (Minta Péter)\n2. hét: tesztelés, vendég: dr. Próba Anna",
        objectives="A tárgyat MINTA PÉTER gondozza.",
        learning_outcomes=["Próba Anna módszerével tervez."],
    )
    record = to_course_record(subject, "hu")
    assert record is not None
    assert record.syllabus == "1. hét: bevezető ([név])\n2. hét: tesztelés, vendég: dr. [név]"
    assert record.objectives == "A tárgyat [név] gondozza."
    assert record.learning_outcomes == ["[név] módszerével tervez."]


def test_free_text_lecturer_entry_masks_nothing(fixture_html) -> None:
    subject = _with_people(
        _subject("VIMIAC04", fixture_html),
        responsible=None,
        lecturers=["Villamos Energetika Tanszék oktatói", "guest lecturers from Protecta Ltd"],
        authors=["Dr. Mintavári"],
        syllabus="A Villamos Energetika Tanszék laborjában, Protecta Ltd eszközökkel. Mintavári.",
    )
    record = to_course_record(subject, "hu")
    assert record is not None
    assert record.syllabus == (
        "A Villamos Energetika Tanszék laborjában, Protecta Ltd eszközökkel. Mintavári."
    )


def test_record_without_names_in_the_text_is_unchanged(fixture_html) -> None:
    subject = _subject("VIMIAC04", fixture_html)
    assert subject.hu is not None
    plain = _with_people(subject, responsible=None, lecturers=[], authors=[])
    assert _record_json(subject, "hu") == _record_json(plain, "hu")


def test_name_inside_a_longer_word_is_not_masked(fixture_html) -> None:
    subject = _with_people(
        _subject("VIMIAC04", fixture_html),
        responsible="Kis Ottó",
        lecturers=[],
        authors=[],
        syllabus="Kis Ottóék módszere; Kis Ottó.",
    )
    record = to_course_record(subject, "hu")
    assert record is not None
    assert record.syllabus == "Kis Ottóék módszere; [név]."


def _sheet_with_staff_in_the_text() -> Datasheet:
    return Datasheet(
        name="Mérés",
        credit=4,
        responsible="Dr. Minta Péter, egyetemi docens",
        lecturers=["Teszt Anna, adjunktus"],
        authors=["Próba Elek"],
        program_block="Villamosmérnöki szak, Dr. Minta Péter",
        builds_on="Minta Péter korábbi tárgyára épül.",
        objectives="A tárgyat Minta Péter dolgozta ki.",
        learning_outcomes=["Teszt Anna módszerét alkalmazza."],
        syllabus="1. hét: bevezetés (Próba Elek).",
        teaching_method="Előadás, Teszt Anna vezetésével.",
        requirements="A házi feladatot Minta Péter értékeli.",
        retake="Pótlás Teszt Anna előadónál.",
        consultation="Minta Péter, kedd 10 óra, minta.peter@example.org",
        literature=["Minta Péter: Méréstechnika, 2019"],
        extra_sections={"Egyéb megjegyzések": "Felelős: Próba Elek (proba.elek@example.org)."},
    )


def test_without_persons_masks_staff_names_in_the_free_text() -> None:
    clean = without_persons(_sheet_with_staff_in_the_text())
    assert (clean.responsible, clean.lecturers, clean.authors) == (None, [], [])
    assert clean.program_block == "Villamosmérnöki szak, Dr. [név]"
    assert clean.builds_on == "[név] korábbi tárgyára épül."
    assert clean.objectives == "A tárgyat [név] dolgozta ki."
    assert clean.learning_outcomes == ["[név] módszerét alkalmazza."]
    assert clean.syllabus == "1. hét: bevezetés ([név])."
    assert clean.teaching_method == "Előadás, [név] vezetésével."
    assert clean.requirements == "A házi feladatot [név] értékeli."
    assert clean.retake == "Pótlás [név] előadónál."


def test_without_persons_replaces_email_addresses() -> None:
    clean = without_persons(_sheet_with_staff_in_the_text())
    assert clean.consultation == "[név], kedd 10 óra, [e-mail]"
    assert clean.extra_sections == {"Egyéb megjegyzések": "Felelős: [név] ([e-mail])."}


def test_without_persons_keeps_the_literature_and_the_missing_fields() -> None:
    sheet = _sheet_with_staff_in_the_text()
    assert without_persons(sheet).literature == sheet.literature
    bare = without_persons(Datasheet(name="Mérés", objectives=""))
    assert (bare.objectives, bare.syllabus, bare.consultation) == ("", None, None)


def test_without_persons_keeps_the_course_record(fixture_html) -> None:
    subject = _with_people(
        _subject("VIMIAC04", fixture_html),
        responsible="Minta Péter",
        lecturers=["Teszt Anna, adjunktus"],
        authors=[],
        objectives="A tárgyat Minta Péter dolgozta ki.",
        syllabus="Teszt Anna előadásai; teszt anna gyakorlatai.",
    )
    assert subject.hu is not None
    clean = subject.model_copy(update={"hu": without_persons(subject.hu)})
    assert _record_json(clean, "hu") == _record_json(subject, "hu")
    assert "[név]" in str(_record_json(clean, "hu")["syllabus"])
