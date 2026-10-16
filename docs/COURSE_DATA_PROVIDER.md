# Course Data Provider Contract

## Purpose

The team plans to collect course data through scraping. This module gives
Assessment Helper a stable backend interface for courses, sections and
faculty teaching history. The existing adapter reads local CourseBook-format
JSON; collection and parsing of source pages are separate from database import.
The adapter makes no network requests and does not change Django models or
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

## Scraper output integration

Aastha's collection workflow should feed the existing boundary:

```text
Course-page scraping -> local collected data -> provider records -> database importer
```

If the scraper produces the `report_data` shape and fields documented above,
reuse `CourseBookJSONProvider`. If its output differs, normalize it in a
provider adapter returning the existing `CourseRecord`, `SectionRecord` and
`TeachingHistoryRecord` types. Raw HTML or arbitrary JSON cannot be passed
directly to the current importer. Keep page fetching and parsing out of the
Django views and `courses.importing`.

Before importing, review stable course/section identities, term mappings,
instructor-to-Faculty mappings and schedule/timezone values with Yash. Keep
the provider namespace and catalog mappings stable across repeated scrapes.
Keep unknown optional values unknown; required fields and mapping validation
still apply. Additional scraped fields need an agreed model mapping.

The scraper and its final output format are not implemented by this database
foundation. Use the fictional fixture to develop and test the import path
while collection/output integration is completed.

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
