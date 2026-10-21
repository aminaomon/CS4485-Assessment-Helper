"""Local JSON adapter for CourseBook-format exports and fictional fixtures.

The adapter performs no network requests. It normalizes CourseBook-format
JSON for the database importer. Scraper output with another shape needs an
adapter returning the same provider records.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from .base import CourseRecord, SectionRecord, TeachingHistoryRecord


def _clean(value: object) -> str:
    return str(value or "").strip()


def _names(value: object) -> tuple[str, ...]:
    """Return explicit instructor names without inventing identifiers.

    CourseBook exports use a single string today. Semicolons are recognized as
    separators for a future co-instructor export; commas remain part of names.
    """

    return tuple(name.strip() for name in _clean(value).split(";") if name.strip())


class CourseBookJSONProvider:
    """Normalize a local CourseBook v11-style JSON export.

    Expected payload shape: ``{"report_data": [{...section fields...}]}``.
    Only the course metadata needed by the project is mapped. Textbooks,
    syllabi, assistants, and enrollment counts are deliberately not exposed by
    this provider because they are outside the current assessment workflow.
    """

    def __init__(self, source: Path | str | dict[str, object]) -> None:
        if isinstance(source, (Path, str)):
            payload = json.loads(Path(source).read_text(encoding="utf-8"))
        else:
            payload = source
        report_data = payload.get("report_data", [])
        if not isinstance(report_data, list):
            raise ValueError("CourseBook export field 'report_data' must be a list")
        self._rows = tuple(row for row in report_data if isinstance(row, dict))

    @classmethod
    def from_rows(cls, rows: Iterable[dict[str, object]]) -> "CourseBookJSONProvider":
        return cls({"report_data": list(rows)})

    @staticmethod
    def _course(row: dict[str, object]) -> CourseRecord:
        prefix = _clean(row.get("course_prefix")).upper()
        number = _clean(row.get("course_number"))
        term = _clean(row.get("term")).lower()
        source_id = ".".join(part for part in (prefix.lower(), number, term) if part)
        return CourseRecord(
            term=term,
            course_prefix=prefix,
            course_number=number,
            title=_clean(row.get("title")),
            department=_clean(row.get("dept")),
            school=_clean(row.get("school")),
            source_id=source_id,
        )

    @classmethod
    def _section(cls, row: dict[str, object]) -> SectionRecord:
        course = cls._course(row)
        return SectionRecord(
            section_address=_clean(row.get("section_address")),
            course=course,
            section=_clean(row.get("section")),
            class_number=_clean(row.get("class_number")),
            instructor_names=_names(row.get("instructors")),
            days=_clean(row.get("days")),
            times=_clean(row.get("times_12h") or row.get("times")),
            location=_clean(row.get("location")),
            modality=_clean(row.get("instruction_mode") or row.get("modality")),
            activity_type=_clean(row.get("activity_type")),
            enrollment_status=_clean(row.get("enrolled_status") or row.get("enrollment_status")),
        )

    def get_courses(self, *, term: str | None = None) -> tuple[CourseRecord, ...]:
        requested_term = _clean(term).lower()
        unique: dict[tuple[str, str, str], CourseRecord] = {}
        for row in self._rows:
            course = self._course(row)
            if requested_term and course.term != requested_term:
                continue
            unique[(course.term, course.course_prefix, course.course_number)] = course
        return tuple(sorted(unique.values(), key=lambda item: (item.term, item.code)))

    def get_sections(
        self,
        *,
        term: str | None = None,
        course_prefix: str | None = None,
        course_number: str | None = None,
    ) -> tuple[SectionRecord, ...]:
        requested_term = _clean(term).lower()
        requested_prefix = _clean(course_prefix).upper()
        requested_number = _clean(course_number)
        sections = []
        for row in self._rows:
            section = self._section(row)
            if requested_term and section.course.term != requested_term:
                continue
            if requested_prefix and section.course.course_prefix != requested_prefix:
                continue
            if requested_number and section.course.course_number != requested_number:
                continue
            sections.append(section)
        return tuple(sorted(sections, key=lambda item: item.section_address))

    def get_faculty_teaching_history(
        self, instructor_name: str
    ) -> tuple[TeachingHistoryRecord, ...]:
        requested = _clean(instructor_name).casefold()
        if not requested:
            return ()
        history = []
        for row in self._rows:
            section = self._section(row)
            for name in section.instructor_names:
                if name.casefold() == requested:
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
