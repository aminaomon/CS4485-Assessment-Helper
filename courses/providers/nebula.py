"""Backend-only adapter for the Nebula Labs API.

The provider deliberately keeps Nebula HTTP details here. Views, templates, and
Django models should use the provider-neutral records in ``base.py`` instead of
handling an API key or provider-specific response keys.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

from .base import CourseRecord, SectionRecord, TeachingHistoryRecord


class NebulaAPIError(RuntimeError):
    """A sanitized error from the Nebula transport layer."""


def _clean(value: object) -> str:
    return str(value or "").strip()


def _first(row: Mapping[str, object], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value is not None and _clean(value):
            return _clean(value)
    return ""


def _name_list(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(";") if part.strip())
    if isinstance(value, list):
        names = []
        for item in value:
            if isinstance(item, Mapping):
                name = _first(item, "name", "full_name", "display_name")
            else:
                name = _clean(item)
            if name:
                names.append(name)
        return tuple(names)
    if isinstance(value, Mapping):
        name = _first(value, "name", "full_name", "display_name")
        return (name,) if name else ()
    return ()


def _rows(payload: object) -> list[Mapping[str, object]]:
    """Accept common API list envelopes without silently accepting invalid data."""

    values: object = payload
    if isinstance(payload, Mapping):
        for key in ("data", "results", "items"):
            if key in payload:
                values = payload[key]
                break
    if not isinstance(values, list):
        raise NebulaAPIError("Nebula response must contain a list of records")
    return [value for value in values if isinstance(value, Mapping)]


@dataclass(frozen=True)
class NebulaAPIClient:
    """Small JSON client that sends the key only in the backend request header."""

    base_url: str
    api_key: str
    timeout_seconds: float = 10.0
    opener: Callable[..., Any] = urlopen

    @classmethod
    def from_environment(cls) -> "NebulaAPIClient":
        api_key = os.environ.get("NEBULA_API_KEY", "").strip()
        if not api_key:
            raise NebulaAPIError("NEBULA_API_KEY is not configured")
        return cls(
            base_url=os.environ.get("NEBULA_API_BASE_URL", "https://api.utdnebula.com"),
            api_key=api_key,
        )

    def get_json(
        self, path: str, query: Mapping[str, str] | None = None
    ) -> object:
        if not path.startswith("/"):
            raise ValueError("Nebula API paths must start with '/'")
        url = urljoin(self.base_url.rstrip("/") + "/", path.lstrip("/"))
        if query:
            url = f"{url}?{urlencode({key: value for key, value in query.items() if value})}"
        request = Request(
            url,
            headers={"Accept": "application/json", "x-api-key": self.api_key},
            method="GET",
        )
        try:
            with self.opener(request, timeout=self.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            raise NebulaAPIError(f"Nebula request failed with HTTP {error.code}") from error
        except URLError as error:
            raise NebulaAPIError("Nebula request could not be completed") from error
        except json.JSONDecodeError as error:
            raise NebulaAPIError("Nebula returned invalid JSON") from error


class NebulaCourseDataProvider:
    """Map Nebula course and section records into the internal provider contract.

    Default paths reflect the provider's documented resource names, but are
    environment-configurable because the production Swagger contract must be
    rechecked before deployment.
    """

    def __init__(
        self,
        client: NebulaAPIClient,
        *,
        course_path: str | None = None,
        section_path: str | None = None,
    ) -> None:
        self.client = client
        self.course_path = course_path or os.environ.get("NEBULA_COURSE_PATH", "/course")
        self.section_path = section_path or os.environ.get("NEBULA_SECTION_PATH", "/section")

    @classmethod
    def from_environment(cls) -> "NebulaCourseDataProvider":
        return cls(NebulaAPIClient.from_environment())

    @staticmethod
    def _course(row: Mapping[str, object]) -> CourseRecord:
        nested_course = row.get("course")
        source: Mapping[str, object] = nested_course if isinstance(nested_course, Mapping) else row
        prefix = _first(source, "course_prefix", "subject_prefix", "prefix", "subject").upper()
        number = _first(source, "course_number", "catalog_number", "number")
        term = _first(row, "term", "semester", "semester_code").lower()
        source_id = _first(source, "id", "_id", "course_id") or ".".join(
            part for part in (prefix.lower(), number, term) if part
        )
        return CourseRecord(
            term=term,
            course_prefix=prefix,
            course_number=number,
            title=_first(source, "title", "name", "course_name"),
            department=_first(source, "department", "dept"),
            school=_first(source, "school", "college"),
            source_id=source_id,
        )

    @classmethod
    def _section(cls, row: Mapping[str, object]) -> SectionRecord:
        course = cls._course(row)
        section_address = _first(row, "section_address", "address", "id", "_id")
        return SectionRecord(
            section_address=section_address,
            course=course,
            section=_first(row, "section", "section_number", "number"),
            class_number=_first(row, "class_number", "classNumber", "crn"),
            instructor_names=_name_list(
                row.get("instructors") or row.get("professors") or row.get("instructor")
            ),
            days=_first(row, "days", "meeting_days"),
            times=_first(row, "times_12h", "times", "meeting_times"),
            location=_first(row, "location", "room"),
            modality=_first(row, "modality", "instruction_mode"),
            activity_type=_first(row, "activity_type", "component_type"),
            enrollment_status=_first(row, "enrolled_status", "status"),
        )

    def get_courses(self, *, term: str | None = None) -> tuple[CourseRecord, ...]:
        rows = _rows(self.client.get_json(self.course_path, {"term": _clean(term)}))
        courses = [self._course(row) for row in rows]
        if term:
            courses = [course for course in courses if course.term == _clean(term).lower()]
        unique = {(course.term, course.course_prefix, course.course_number): course for course in courses}
        return tuple(sorted(unique.values(), key=lambda course: (course.term, course.code)))

    def get_sections(
        self,
        *,
        term: str | None = None,
        course_prefix: str | None = None,
        course_number: str | None = None,
    ) -> tuple[SectionRecord, ...]:
        rows = _rows(self.client.get_json(self.section_path, {"term": _clean(term)}))
        sections = [self._section(row) for row in rows]
        if term:
            sections = [section for section in sections if section.course.term == _clean(term).lower()]
        if course_prefix:
            sections = [section for section in sections if section.course.course_prefix == _clean(course_prefix).upper()]
        if course_number:
            sections = [section for section in sections if section.course.course_number == _clean(course_number)]
        return tuple(sorted(sections, key=lambda section: section.section_address))

    def get_faculty_teaching_history(
        self, instructor_name: str
    ) -> tuple[TeachingHistoryRecord, ...]:
        requested = _clean(instructor_name).casefold()
        if not requested:
            return ()
        history = []
        for section in self.get_sections():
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
