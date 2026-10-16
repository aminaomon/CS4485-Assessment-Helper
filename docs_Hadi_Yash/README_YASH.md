# Database handoff

The Foundation schema is implemented. Apply the committed migrations with
`python manage.py migrate`, then run `python manage.py seed_demo_users` and
`python manage.py seed_foundation` for fictional development data.

| App | Records |
| --- | --- |
| faculty | Existing Faculty, with unknown last evaluation dates allowed |
| accounts | Hadi's existing FacultyAccountLink, auth.User and role Groups |
| courses | Semester, Course, Section, SectionMeeting, TeachingAssignment |
| evaluations | EvaluationCycle, one per faculty member and semester |

Faculty keeps its existing `id`. The new domain records have the named keys
from the ER dictionary. Existing authentication migrations are preserved.

The initial courses migration depends on faculty/0002; evaluations depends
on courses/0001 and faculty/0002. Django determines the application order.
Database constraints protect required identities, parent links, uniqueness,
status/weekday values and local date/time intervals. Cross-record semester
bounds, IANA timezones and aware timestamps are checked by `full_clean()` in
the importer and Django admin; direct ORM writers must also validate.

Aastha's original provider at commit ab2d7fbed49cf2f944a0690f32f476cb8f7c7c08
is integrated with its author history preserved. `courses.importing` accepts
explicit semester, Faculty and catalog mappings. It rejects conflicting
accepted identities, instructor sets and schedules and rolls back a failed
batch. It does not guess faculty identity or delete absent source rows.

Read the [team handoff](../docs/TEAM_HANDOFF.md) for teammate entry points and
the runnable provider-import example. [WEEK6_DATABASE.md](../docs/WEEK6_DATABASE.md)
covers the demo and verification details. Aastha's planned scraper feeds the
existing provider/import boundary; its output needs reviewed source mappings.
Matching policy, observation forms/signing and surveys remain separate work.
The current schema stores evaluation cycles. It does not decide when a faculty
member must be evaluated.
