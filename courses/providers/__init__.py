"""Provider adapters for course and teaching-history data."""

from .base import CourseDataProvider, CourseRecord, SectionRecord, TeachingHistoryRecord
from .coursebook_json import CourseBookJSONProvider

__all__ = [
    "CourseDataProvider",
    "CourseRecord",
    "SectionRecord",
    "TeachingHistoryRecord",
    "CourseBookJSONProvider",
]
