from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Program = Literal["bsc", "msc", "phd"]
Lang = Literal["hu", "en"]


class Department(BaseModel):
    abbr: str
    name: str


class Prerequisites(BaseModel):
    mandatory_raw: str | None = None
    recommended_raw: str | None = None
    subject_codes: list[str] = Field(default_factory=list)


class Datasheet(BaseModel):
    name: str
    name_en: str | None = None
    semester: int | None = None
    requirement_code: str | None = None
    credit: int | None = None
    course_semester: str | None = None
    program_block: str | None = None
    last_modified: date | None = None
    responsible: str | None = None
    department_url: str | None = None
    lecturers: list[str] = Field(default_factory=list)
    builds_on: str | None = None
    prerequisites: Prerequisites = Field(default_factory=Prerequisites)
    objectives: str | None = None
    learning_outcomes: list[str] = Field(default_factory=list)
    syllabus: str | None = None
    teaching_method: str | None = None
    requirements: str | None = None
    retake: str | None = None
    consultation: str | None = None
    literature: list[str] = Field(default_factory=list)
    workload: dict[str, int] = Field(default_factory=dict)
    total_hours: int | None = None
    authors: list[str] = Field(default_factory=list)
    extra_sections: dict[str, str] = Field(default_factory=dict)


class Subject(BaseModel):
    code: str
    name: str
    active: bool
    has_datasheet: bool
    programs: list[Program]
    department: Department
    credit: int | None
    hu: Datasheet | None = None
    en: Datasheet | None = None
    fetch_error: str | None = None
    source_url: str
    fetched_at: datetime | None = None


class IndexEntry(BaseModel):
    name: str
    programs: list[Program]
    department_abbr: str
    credit: int | None
    active: bool
    has_datasheet: bool


class Meta(BaseModel):
    scraped_at: datetime
    source: str
    scraper_version: str
    counts: dict[str, int]
    options: dict[str, object]
