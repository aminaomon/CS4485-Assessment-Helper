"""In-memory, reviewed provider batches for a single database import."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .base import CourseRecord, SectionRecord, TeachingHistoryRecord


@dataclass(frozen=True)
class SectionBatchProvider:
    """Expose already-fetched sections through the normal provider contract.

    A live provider is queried once, then this batch is passed to the importer.
    That prevents the importer from issuing a second unbounded request after a
    caller has deliberately selected one reviewed term.
    """

    sections: Sequence[SectionRecord]

    def __post_init__(self) -> None:
        object.__setattr__(self, "sections", tuple(self.sections))

    def get_courses(self, *, term: str | None = None) -> tuple[CourseRecord, ...]:
        requested_term = (term or "").strip().lower()
        courses = {
            (section.course.term, section.course.course_prefix, section.course.course_number): section.course
            for section in self.sections
            if not requested_term or section.course.term == requested_term
        }
        return tuple(sorted(courses.values(), key=lambda course: (course.term, course.code)))

    def get_sections(
        self,
        *,
        term: str | None = None,
        course_prefix: str | None = None,
        course_number: str | None = None,
    ) -> tuple[SectionRecord, ...]:
        requested_term = (term or "").strip().lower()
        requested_prefix = (course_prefix or "").strip().upper()
        requested_number = (course_number or "").strip()
        return tuple(
            sorted(
                (
                    section
                    for section in self.sections
                    if (not requested_term or section.course.term == requested_term)
                    and (not requested_prefix or section.course.course_prefix == requested_prefix)
                    and (not requested_number or section.course.course_number == requested_number)
                ),
                key=lambda section: section.section_address,
            )
        )

    def get_faculty_teaching_history(
        self, instructor_name: str
    ) -> tuple[TeachingHistoryRecord, ...]:
        requested_name = instructor_name.strip().casefold()
        if not requested_name:
            return ()
        history = []
        for section in self.sections:
            for name in section.instructor_names:
                if name.casefold() == requested_name:
                    history.append(
                        TeachingHistoryRecord(
                            instructor_name=name,
                            course=section.course,
                            section_address=section.section_address,
                            section=section.section,
                            term=section.course.term,
                        )
                    )
        return tuple(sorted(history, key=lambda item: (item.term, item.section_address)))
