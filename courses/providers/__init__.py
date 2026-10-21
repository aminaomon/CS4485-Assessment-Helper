"""Provider adapters for course and teaching-history data."""

from .base import CourseDataProvider, CourseRecord, SectionRecord, TeachingHistoryRecord
from .coursebook_json import CourseBookJSONProvider
from .nebula import NebulaAPIError, NebulaCourseDataProvider

__all__ = [
    "CourseDataProvider",
    "CourseRecord",
    "SectionRecord",
    "TeachingHistoryRecord",
    "CourseBookJSONProvider",
    "NebulaAPIError",
    "NebulaCourseDataProvider",
]
