# Course Data Provider Contract

## Purpose

This module gives Assessment Helper a stable backend interface for courses,
sections, and faculty teaching history. It supports a local CourseBook-format
JSON adapter for development/scraper output and a backend-only Nebula adapter
for approved production use. Collection and parsing of source pages remain
separate from database import; neither adapter changes Django models or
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
source for local development tests and demos.

## Nebula provider

`NebulaCourseDataProvider` sends requests to `https://api.utdnebula.com` with
the provisioned key in the `x-api-key` request header. The key is read from
`NEBULA_API_KEY` only on the Django backend; it must never be committed, logged,
returned to a browser, or pasted into chat. Set it in your local `.env` after
rotating any key that was exposed.

```text
COURSE_DATA_PROVIDER=nebula
NEBULA_API_BASE_URL=https://api.utdnebula.com
NEBULA_API_KEY=your-new-private-key
NEBULA_COURSE_PATH=/course
NEBULA_SECTION_PATH=/section
```

The API's published README confirms the base URL and `x-api-key` header. The
route paths and response fields must be rechecked in production Swagger before
the first authenticated request; the defaults are configuration values, not an
assumption that an old endpoint map is still current. The adapter accepts common
list response envelopes (`data`, `results`, or `items`) and maps provider fields
to the same internal record types used by the mock provider.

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
