# Course Data Provider Contract

## Purpose

This module gives Assessment Helper a stable backend interface for courses,
sections, and faculty teaching history while the Nebula API is unavailable. It
does not make network requests and it does not change Django models or
migrations owned by Yash.

## Current provider

`CourseBookJSONProvider` reads a local JSON payload shaped like the supplied
CourseBook v11 export:

```json
{
  "report_data": [
    {
      "section_address": "cs3300.001.26f",
      "course_prefix": "cs",
      "course_number": "3300",
      "section": "001",
      "title": "Software Engineering Foundations",
      "instructors": "Taylor Morgan",
      "term": "26f"
    }
  ]
}
```

It exposes three provider-neutral operations:

| Operation | Result |
| --- | --- |
| `get_courses(term=...)` | Unique course records for a term |
| `get_sections(term=..., course_prefix=..., course_number=...)` | Section records filtered by course metadata |
| `get_faculty_teaching_history(name)` | Section-level history for an instructor name |

Only required workflow metadata is exposed: term, course identity, section,
instructor name, department/school, meeting details, source identifier, and
enrollment status. The current export's `activity_type` (for example, Lecture)
is kept separate from `modality`; a modality is left blank unless a future
approved source provides one. Textbooks, syllabi, assistants, and student
information are not surfaced.

## Using the supplied export locally

Do not commit the supplied CourseBook export; it contains real instructor names.
Store it under the ignored `data/coursebook_exports/` directory and create the
provider in backend/service code:

```python
from courses.providers import CourseBookJSONProvider

provider = CourseBookJSONProvider(
    "data/coursebook_exports/cb11-export-2026-10-15.json"
)
sections = provider.get_sections(term="26f", course_prefix="CS")
```

The committed fixture in `courses/fixtures/` is entirely fictional and is the
source for tests and demos.

## Future Nebula adapter

When access is approved, add a `NebulaCourseDataProvider` that returns the same
`CourseRecord`, `SectionRecord`, and `TeachingHistoryRecord` types. Django views
and service code should depend on those types rather than on Nebula response
keys. This keeps provider-specific credentials, request logic, and error
handling isolated from the rest of the application.

## Integration handoff

The database integration is implemented in
[courses/importing.py](../courses/importing.py). It consumes the existing
provider records and writes Course, Section, SectionMeeting and
TeachingAssignment through explicit saved Faculty/semester/catalog mappings.
The provider itself still performs no database writes or network calls.

Start with the [team handoff's runnable fixture import](TEAM_HANDOFF.md#aastha-provider-to-database-handoff)
for the exact arguments, mapping responsibilities, seed-versus-import choice
and transaction/conflict behavior. Real exports require reviewed identities,
term dates and timezone; the fictional development path is already available.
