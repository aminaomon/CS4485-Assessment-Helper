"""Provider-neutral records used by the course-data adapter layer.

These records intentionally do not depend on Django models. Yash's database
models can consume this stable shape once the approved ER diagram is finalized.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence


@dataclass(frozen=True)
class CourseRecord:
    term: str
    course_prefix: str
    course_number: str
    title: str
    department: str
    school: str
    source_id: str

    @property
    def code(self) -> str:
        return f"{self.course_prefix} {self.course_number}"


@dataclass(frozen=True)
class SectionRecord:
    section_address: str
    course: CourseRecord
    section: str
    class_number: str
    instructor_names: tuple[str, ...]
    days: str
    times: str
    location: str
    modality: str
    activity_type: str
    enrollment_status: str


@dataclass(frozen=True)
class TeachingHistoryRecord:
    instructor_name: str
    course: CourseRecord
    section_address: str
    section: str
    term: str


class CourseDataProvider(Protocol):
    """Minimum interface consumed by Assessment Helper service code."""

    def get_courses(self, *, term: str | None = None) -> Sequence[CourseRecord]: ...

    def get_sections(
        self,
        *,
        term: str | None = None,
        course_prefix: str | None = None,
        course_number: str | None = None,
    ) -> Sequence[SectionRecord]: ...

    def get_faculty_teaching_history(
        self, instructor_name: str
    ) -> Sequence[TeachingHistoryRecord]: ...
