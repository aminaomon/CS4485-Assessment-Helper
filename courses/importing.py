"""Import reviewed provider records using explicit semester and identity mappings."""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import Course, Section, SectionMeeting, Semester, TeachingAssignment


@dataclass(frozen=True)
class ImportResult:
    courses: int
    sections: int
    teaching_assignments: int
    meetings: int


@dataclass(frozen=True)
class CatalogImportResult:
    courses: int
    sections: int
    meetings: int


def _schedule(record, timezone_name):
    days = record.days.strip().lower()
    times = record.times.strip()
    unknown = {"", "tba", "tbd", "arranged"}
    time_tokens = tuple(
        token.strip().lower()
        for token in times.replace("\u2013", "-").replace("\u2014", "-").replace(";", "-").split("-")
    )
    unknown_time = bool(time_tokens) and all(token in unknown for token in time_tokens)
    if days in unknown:
        if not unknown_time:
            raise ValidationError("Known meeting times need explicit weekdays.")
        return ()
    weekdays = tuple(dict.fromkeys(day.strip() for day in days.split(",")))
    if not set(weekdays) <= set(SectionMeeting.Weekday.values):
        raise ValidationError("Use reviewed full weekday names separated by commas.")
    if unknown_time:
        return tuple((day, None, None, None) for day in weekdays)
    if not timezone_name:
        raise ValidationError("Known meeting times need an explicit source timezone.")
    try:
        ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValidationError("Unknown meeting timezone.") from exc
    intervals = []
    for interval in times.split(";"):
        parts = interval.replace("\u2013", "-").replace("\u2014", "-").split("-")
        if len(parts) != 2:
            raise ValidationError("Each meeting time must contain one start/end interval.")
        clock_times = []
        for part in parts:
            for pattern in ("%I:%M %p", "%H:%M"):
                try:
                    clock_times.append(datetime.strptime(part.strip().upper(), pattern).time())
                    break
                except ValueError:
                    continue
            else:
                raise ValidationError("Unsupported meeting time; review the source value.")
        start, end = clock_times
        if start >= end:
            raise ValidationError("Meeting start must precede its end on the same day.")
        intervals.append((start, end))
    if len(intervals) == 1:
        assignments = ((day, *intervals[0]) for day in weekdays)
    elif len(weekdays) == 1:
        assignments = ((weekdays[0], start, end) for start, end in intervals)
    elif len(intervals) == len(weekdays):
        assignments = ((day, start, end) for day, (start, end) in zip(weekdays, intervals))
    else:
        raise ValidationError("Meeting intervals must match the listed weekdays, or use one weekday.")
    return tuple((day, start, end, timezone_name) for day, start, end in assignments)


def _persist(model, lookup, values):
    obj = model.objects.filter(**lookup).first() or model(**lookup)
    for name, value in values.items():
        setattr(obj, name, value)
    obj.full_clean()
    obj.save()
    return obj


@transaction.atomic
def import_course_catalog(provider, *, semesters, source_provider, timezone_name=None):
    """Import reviewed course/section data without inventing Faculty records.

    This is the appropriate first step for a CourseBook export that contains
    display names but no verified stable Faculty identities. The full
    ``import_course_data`` path can later add reviewed teaching assignments.
    """
    if not source_provider or not source_provider.strip():
        raise ValidationError("A source provider namespace is required.")
    source_provider = source_provider.strip()
    records = tuple(provider.get_sections())
    section_ids = set()
    course_metadata = {}
    prepared = []
    for record in records:
        section_id = record.section_address.strip()
        if not section_id or section_id in section_ids:
            raise ValidationError("Each section needs a distinct, nonempty source ID.")
        section_ids.add(section_id)
        semester = semesters.get(record.course.term)
        if not isinstance(semester, Semester) or not semester.pk:
            raise ValidationError(f"Review semester mapping for {record.course.term!r}.")
        semester.full_clean()
        course_id = record.course.source_id.strip()
        if not course_id:
            raise ValidationError("Each course needs a distinct, nonempty source ID.")
        metadata = (
            record.course.course_prefix.strip().upper(), record.course.course_number.strip(),
            record.course.title.strip(), record.course.department.strip() or None,
            record.course.school.strip() or None,
        )
        if course_id in course_metadata and course_metadata[course_id] != metadata:
            raise ValidationError("Conflicting metadata for one source course.")
        course_metadata[course_id] = metadata
        prepared.append((record, semester, course_id, _schedule(record, timezone_name)))

    checked_at = timezone.now()
    courses = {}
    for course_id, (prefix, number, title, department, school) in course_metadata.items():
        accepted = Course.objects.filter(source_provider=source_provider, source_id=course_id).first()
        if accepted and (accepted.subject_prefix != prefix or accepted.course_number != number):
            raise ValidationError("An accepted course identity cannot be relabeled.")
        courses[course_id] = _persist(
            Course, {"source_provider": source_provider, "source_id": course_id},
            dict(subject_prefix=prefix, course_number=number, title=title,
                 department=department, school=school, source_checked_at=checked_at),
        )

    meeting_count = 0
    for record, semester, course_id, schedule in prepared:
        section = Section.objects.filter(
            source_provider=source_provider, source_id=record.section_address.strip(),
        ).first()
        if section and (
            section.course_id != courses[course_id].pk or section.semester_id != semester.pk
            or section.number != record.section.strip()
        ):
            raise ValidationError("An accepted section identity cannot be reassigned.")
        section = _persist(
            Section,
            {"source_provider": source_provider, "source_id": record.section_address.strip()},
            dict(course=courses[course_id], semester=semester,
                 number=record.section.strip(), class_number=record.class_number.strip() or None,
                 location=record.location.strip() or None, modality=record.modality.strip() or None,
                 activity_type=record.activity_type.strip() or None,
                 enrollment_status=record.enrollment_status.strip() or None,
                 source_checked_at=checked_at),
        )
        existing = set(SectionMeeting.objects.filter(section=section).values_list(
            "weekday", "start_time", "end_time", "timezone",
        ))
        expected = set(schedule)
        if existing and existing != expected:
            raise ValidationError("Existing section schedule differs; reconcile before refresh.")
        for day, start, end, zone in schedule:
            _persist(
                SectionMeeting, dict(section=section, weekday=day, start_time=start,
                                     end_time=end, timezone=zone), {},
            )
            meeting_count += 1
    return CatalogImportResult(len(courses), len(prepared), meeting_count)


@transaction.atomic
def import_course_data(
    provider, *, semesters, faculty_by_name, catalog_ids, source_provider,
    timezone_name=None,
):
    """Accept a complete reviewed batch, or leave existing records unchanged.

    ``catalog_ids`` explicitly maps each provider CourseRecord.source_id to a
    stable catalog ID in ``source_provider``. This lets the caller deliberately
    combine term-specific CourseBook IDs into a reviewed catalog identity.
    Faculty mappings are explicit saved Faculty objects, never display-name
    lookups. Missing rows never delete accepted data. Changed catalog identity,
    instructor sets or schedules require reconciliation before a refresh.
    """
    if not source_provider or not source_provider.strip():
        raise ValidationError("A source provider namespace is required.")
    source_provider = source_provider.strip()
    records = tuple(provider.get_sections())
    identities = set()
    course_metadata = {}
    prepared = []
    for record in records:
        address = record.section_address.strip()
        if not address or address in identities:
            raise ValidationError("Each section needs a distinct, nonempty source ID.")
        identities.add(address)
        semester = semesters.get(record.course.term)
        if not isinstance(semester, Semester) or not semester.pk:
            raise ValidationError(f"Review semester mapping for {record.course.term!r}.")
        semester.full_clean()
        catalog_id = catalog_ids.get(record.course.source_id)
        if not catalog_id or not str(catalog_id).strip():
            raise ValidationError("Each provider course needs an explicit catalog ID mapping.")
        catalog_id = str(catalog_id).strip()
        metadata = (
            record.course.course_prefix.strip().upper(),
            record.course.course_number.strip(), record.course.title.strip(),
            record.course.department.strip() or None, record.course.school.strip() or None,
        )
        if catalog_id in course_metadata and course_metadata[catalog_id] != metadata:
            raise ValidationError("Conflicting metadata for one mapped catalog course.")
        course_metadata[catalog_id] = metadata
        instructors = []
        for name in record.instructor_names:
            faculty = faculty_by_name.get(name)
            if faculty is None or not faculty.pk:
                raise ValidationError(f"Review Faculty identity mapping for {name!r}.")
            faculty.full_clean()
            instructors.append(faculty)
        if not instructors or len({item.pk for item in instructors}) != len(instructors):
            raise ValidationError("Each section needs distinct explicitly mapped instructors.")
        prepared.append((record, semester, catalog_id, instructors, _schedule(record, timezone_name)))

    checked_at = timezone.now()
    courses = {}
    for catalog_id, (prefix, number, title, department, school) in course_metadata.items():
        accepted = Course.objects.filter(source_provider=source_provider, source_id=catalog_id).first()
        if accepted and (accepted.subject_prefix != prefix or accepted.course_number != number):
            raise ValidationError("An accepted catalog identity cannot be relabeled.")
        courses[catalog_id] = _persist(
            Course, {"source_provider": source_provider, "source_id": catalog_id},
            dict(subject_prefix=prefix, course_number=number, title=title,
                 department=department, school=school, source_checked_at=checked_at),
        )
    assignment_count = meeting_count = 0
    for record, semester, catalog_id, instructors, schedule in prepared:
        section = Section.objects.filter(
            source_provider=source_provider, source_id=record.section_address.strip(),
        ).first()
        if section and (
            section.course_id != courses[catalog_id].pk or section.semester_id != semester.pk
            or section.number != record.section.strip()
        ):
            raise ValidationError("An accepted section identity cannot be reassigned.")
        section = _persist(
            Section,
            {"source_provider": source_provider, "source_id": record.section_address.strip()},
            dict(course=courses[catalog_id], semester=semester,
                 number=record.section.strip(), class_number=record.class_number.strip() or None,
                 location=record.location.strip() or None, modality=record.modality.strip() or None,
                 activity_type=record.activity_type.strip() or None,
                 enrollment_status=record.enrollment_status.strip() or None,
                 source_checked_at=checked_at),
        )
        existing = set(SectionMeeting.objects.filter(section=section).values_list(
            "weekday", "start_time", "end_time", "timezone",
        ))
        expected = set(schedule)
        if existing and existing != expected:
            raise ValidationError("Existing section schedule differs; reconcile before refresh.")
        accepted_faculty = set(TeachingAssignment.objects.filter(section=section).values_list("faculty_id", flat=True))
        if accepted_faculty and accepted_faculty != {faculty.pk for faculty in instructors}:
            raise ValidationError("Existing section instructors differ; reconcile before refresh.")
        for day, start, end, zone in schedule:
            _persist(
                SectionMeeting, dict(section=section, weekday=day, start_time=start,
                                     end_time=end, timezone=zone), {},
            )
            meeting_count += 1
        for faculty in instructors:
            _persist(TeachingAssignment, dict(faculty=faculty, section=section), {})
            assignment_count += 1
    return ImportResult(len(courses), len(prepared), assignment_count, meeting_count)
