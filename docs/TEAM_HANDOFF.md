# Team handoff

The team code combines authentication, the teaching database, provider imports
and the Faculty workspace. This guide shows how to run it locally and where
each teammate can continue. The [Week 7 guide](WEEK7_FACULTY_MANAGEMENT.md)
contains the current schema diagram, contribution map and combined demo.
The [October 20 assignment checklist](WEEK7_ASSIGNMENTS.md) connects Yash's
deliverables to that integration and records the remaining policy decisions.

## What is working

- Django login/logout, Faculty/Assessment Committee/Administrator Groups,
  protected dashboards and explicit account-to-Faculty links.
- PostgreSQL models and migrations for Faculty, Semester, Course, Section,
  SectionMeeting, TeachingAssignment and EvaluationCycle.
- Aastha's CourseBook JSON and backend Nebula providers, connected through a
  separate database import service. Local catalog import does not require
  instructor identities to be invented.
- Repeatable fictional teaching data, co-teaching and evaluation cycles.
- Amina's Faculty Home, Profile & Teaching History, Evaluation Sign-Up,
  navigation and account-state screens, with Faculty data scoped to the
  signed-in person's explicit account link.
- Current-semester cycle selection, course/section validation
  and a reviewed CourseBook teaching-import command.

Use the checks at the end of this guide for the code you are running. The
PostgreSQL GitHub workflow also checks migrations, repeated seeding and the
suite. The [Week 6 database guide](WEEK6_DATABASE.md) records the foundation
constraints and its earlier acceptance checks.

## Update your checkout

Run these commands from the repository root, where manage.py lives.

1. Inspect your branch and local changes:

   ~~~text
   git status --short --branch
   ~~~

2. Save unfinished work before switching branches. Commit a coherent change
   on your existing branch, or temporarily stash unfinished tracked and
   untracked files:

   ~~~text
   git stash push -u -m "work before faculty management update"
   git stash list
   ~~~

3. Start new work from the updated main branch:

   ~~~text
   git fetch origin
   git switch main
   git pull --ff-only origin main
   git switch -c yourname/faculty-task
   ~~~

   The last command uses an example new branch name; choose an unused name
   for your task. If you are continuing your existing branch instead, stay
   on that branch after saving work, fetch, then run:

   ~~~text
   git merge origin/main
   ~~~

4. If you stashed work, restore the intended stash on the branch where that
   work belongs with git stash apply. Inspect the result and resolve any
   conflicts before removing the stash. A failed fast-forward or merge
   needs review; do not discard local work to make the command succeed.

5. Activate your environment and update dependencies/migrations:

   ~~~text
   python -m pip install -r requirements.txt
   python manage.py check
   python manage.py migrate
   python manage.py makemigrations --check --dry-run
   ~~~

For a first setup, follow the [root README](../README.md#setup) and
[environment instructions](../VENV_SETUP.md). Each developer uses their own
ignored .env and PostgreSQL database. Windows activation can be replaced by
calling .venv\Scripts\python.exe directly. Existing shell environment values
override the .env file.

## Seed or import?

| Task | Use |
| --- | --- |
| Create fictional login accounts, roles and Faculty links | python manage.py seed_demo_users |
| Populate the complete fictional foundation demo | python manage.py seed_foundation |
| Import a reviewed local catalog without instructor links | python manage.py import_coursebook_catalog |
| Attach reviewed instructor identities from a local export | python manage.py import_coursebook_teaching |
| Import an approved Nebula term with reviewed identities | python manage.py import_nebula_course_data |
| Integrate a provider in backend code | courses.importing.import_course_data |

The login seed prompts for a password and creates demo.faculty, demo.faculty2,
demo.committee, demo.admin and demo.unlinked. Re-running it resets those
demo passwords, roles, Faculty defaults and links. Use it for fictional local
development data.

The foundation seed creates two semesters, two courses, four sections,
five teaching links, eight meetings and two evaluation cycles. Section 003
has Taylor Morgan and Jordan Lee as co-teachers. The command can run before
or after the login seed. It preserves existing Faculty IDs/account links and
an existing cycle's status. Demo semester windows and due dates are fictional.

The importer creates or reuses Course, Section, TeachingAssignment and
SectionMeeting records. It expects saved Faculty and Semester records; it
does not create accounts, Faculty, semesters, account links or evaluation
cycles.

## Aastha: provider-to-database handoff

The existing provider implementation and fictional fixture are integrated,
along with catalog import, metadata persistence and the Nebula adapter. Continue
editing
[courses/providers](../courses/providers/), rather than creating a second
provider layer.

The boundary is:

~~~text
Local JSON
  -> CourseBookJSONProvider.get_sections()
  -> SectionRecord (containing CourseRecord)
  -> import_course_data(provider, explicit mappings)
  -> PostgreSQL Course / Section / TeachingAssignment / SectionMeeting
~~~

The provider reads local JSON and returns records without database or network
calls. The import service owns validation, database writes and transaction
rollback. Its entry point is [courses/importing.py](../courses/importing.py).
The provider's get_courses() and get_faculty_teaching_history() remain read
helpers; this importer consumes get_sections().

The Nebula adapter makes backend network requests and returns the same record
types. Its key stays in the ignored local environment. Recheck live endpoints
and response fields before an authenticated import. The fixture demo establishes
local integration behavior, not live API coverage.

### Catalog import and reviewed teaching links

Use the catalog command first when instructor names have not been reconciled:

~~~text
python manage.py import_coursebook_catalog --term 26f --input data/coursebook_exports/coursebook-26f.json --timezone America/Chicago --dry-run
~~~

This validates courses, sections, schedules and metadata without creating
Faculty or teaching links. Repeat without `--dry-run` after reviewing the batch.
Then prepare an exact source-name-to-Faculty-ID map and a catalog-ID map. Use
the reviewed teaching command to attach those identities:

~~~text
python manage.py import_coursebook_teaching --term 26f --input data/coursebook_exports/coursebook-26f.json --faculty-map data/coursebook_exports/faculty-map.json --catalog-map data/coursebook_exports/catalog-map.json --timezone America/Chicago --dry-run
~~~

Both commands bound their batch to the requested reviewed Semester. The
teaching command uses `coursebook_json`, matching the catalog command. Keep
the catalog source IDs unchanged when attaching links to accepted sections.
Its faculty map contains exact source instructor names and existing positive
integer Faculty IDs. A co-taught section needs an explicit map for each
instructor. See [the map examples](WEEK7_FACULTY_MANAGEMENT.md#review-instructor-mappings).

A dry run rolls back row changes. PostgreSQL sequences can advance if new
inserts were attempted. Keep exports and identity maps in the ignored data
directory, and use fictional data for the classroom demo.

### Run the committed fixture through the importer

First complete setup/migrations and run both seed commands from the root
README. They supply the saved demo accounts, Faculty links and semesters
used by this example. Then open:

~~~text
python manage.py shell
~~~

Paste this Python block. It imports the committed three-section fixture
inside an outer transaction and rolls back its writes at the end:

~~~python
from pathlib import Path

from django.contrib.auth import get_user_model
from django.db import transaction

from accounts.faculty_link import get_faculty_for_user
from courses.importing import import_course_data
from courses.models import Course, Semester
from courses.providers import CourseBookJSONProvider

User = get_user_model()
provider = CourseBookJSONProvider(
    Path("courses/fixtures/mock_coursebook_export.json")
)
semesters = {
    "26f": Semester.objects.get(code="26f"),
    "26s": Semester.objects.get(code="26s"),
}
faculty_by_name = {
    "Taylor Morgan": get_faculty_for_user(
        User.objects.get(username="demo.faculty")
    ),
    "Jordan Lee": get_faculty_for_user(
        User.objects.get(username="demo.faculty2")
    ),
}
catalog_ids = {
    "cs.3300.26f": "demo-cs3300",
    "cs.4400.26s": "demo-cs4400",
}

with transaction.atomic():
    result = import_course_data(
        provider,
        semesters=semesters,
        faculty_by_name=faculty_by_name,
        catalog_ids=catalog_ids,
        source_provider="mock_coursebook",
        timezone_name="America/Chicago",
    )
    print(result)
    print(list(
        Course.objects.filter(source_provider="mock_coursebook")
        .values_list("source_id", "subject_prefix", "course_number")
    ))
    transaction.set_rollback(True)
~~~

In a plain Python shell, finish the indented block with an empty line.
The result is:

~~~text
ImportResult(courses=2, sections=3, teaching_assignments=3, meetings=6)
[('demo-cs3300', 'CS', '3300'), ('demo-cs4400', 'CS', '4400')]
~~~

These are processed batch counts, not inserted-row counts or database totals.
The fixture has three sections; the foundation seed adds the fourth,
co-taught section separately. That section stays in the database when it
is absent from an import batch.

After reviewing an import on your own development database, remove the
explicit transaction.set_rollback(True) to accept its writes. Keep the mappings
specific to that source. The demo account lookups above identify only the
known fictional dataset; real Faculty mappings need reviewed local identities.

### Mapping checklist

The importer calls provider.get_sections() without filters. Supply mappings
for every term, course and instructor it returns. Calling the provider's
get_sections(term=...) separately does not limit a later import; pass a
provider that returns the intended subset if you need a bounded batch.

| Input | Database destination / responsibility |
| --- | --- |
| CourseRecord.term, such as 26f | Map to an existing Semester with reviewed start/end dates. The label alone does not supply those dates. |
| CourseRecord.source_id, such as cs.3300.26f | Map explicitly to a stable catalog ID within source_provider. Term-specific IDs may share one catalog ID only after review. Preserve the distinction between provider IDs and local database keys. |
| CourseRecord.course_prefix/course_number/title/department/school | Become the corresponding Course fields. The importer normalizes prefix case. Course level remains unknown unless separately reviewed. |
| SectionRecord.section_address | Stored as Section.source_id in the supplied provider namespace; distinct from the local Section primary key. |
| SectionRecord.section and mapped course/semester | Identify the offered section; section numbers stay text. |
| SectionRecord.class_number/location/modality/activity_type/enrollment_status | Persist as Section metadata. Activity type and modality remain separate; unknown optional values remain blank. |
| SectionRecord.instructor_names | Exact source strings map to saved Faculty objects in faculty_by_name. No name/email fallback occurs. Semicolons split co-instructors; commas remain part of a name. |
| SectionRecord.days/times and timezone_name | Produce recurring weekday/time rows. Use reviewed full weekday names and an explicit IANA timezone for known times. |

Faculty department, school, rank, evaluation history and account identity
come from the reviewed Faculty records. A course's department/school cannot
establish those values.

The provider leaves meeting recurrence dates unknown. Agree on any additional
schema fields with Yash before adding persistence for them.

### Accepted refreshes and conflicts

- Repeated unchanged identities reuse existing records and primary keys.
  Accepted imports update successful-source timestamps. A course's title,
  department and school can refresh; its accepted prefix/number cannot
  silently change.
- An accepted section cannot move to another course/semester/number.
  Once instructors exist, a changed instructor set needs reconciliation,
  including adding a co-teacher. Once meetings exist, a changed
  weekday/time/timezone set also needs reconciliation.
- A validation or conflict failure rolls back the entire import, including
  earlier writes and freshness timestamps. Resolve the mapping/source
  discrepancy and retry the reviewed batch.
- Missing rows are preserved. This service does not delete old offerings,
  remove instructors or claim complete historical coverage.
- Empty/TBA/TBD/arranged days and times create no meetings. Known weekdays
  with unknown times create weekday rows with null clock times/timezone.
  Filling those existing unknown-time rows later is a schedule change that
  needs reconciliation. If no meeting rows existed, the first known schedule
  can be accepted.
- Known times require same-day start/end intervals, full comma-separated
  weekdays and a recognized explicit timezone. One interval can apply to all
  weekdays; one interval per weekday is mapped in source order; one weekday
  can have several intervals. Ambiguous combinations are rejected. Unknown
  data cannot establish observer availability.

Inspect the source payload and returned records before accepting a batch.
The adapter skips non-dictionary rows and treats a missing report_data key
as an empty dataset; a zero-count result does not prove the input was valid
or complete.

CourseBook-format JSON and the backend Nebula adapter feed the same importer.
Keep collection/page parsing separate from database writes. Reuse the JSON
provider when collected data matches its documented payload; otherwise add an
adapter returning the same neutral records. Review identity, term and schedule
mappings before accepting source data. See the
[provider contract](COURSE_DATA_PROVIDER.md) for both paths.

Use the fictional fixture for the professor demo. Keep real exports in the
ignored data/coursebook_exports directory. Successful fixture checks do not
establish live provider coverage or collection completeness.

## Where each teammate continues

| Teammate / area | Existing entry point and next seam |
| --- | --- |
| Aastha: providers and catalog integration | courses/providers, import_coursebook_catalog and courses/importing.py. Reuse the neutral records and review source mappings with Yash. Keep API credentials backend only. |
| Yash: domain schema and Faculty integration | faculty/models.py, courses/models.py, evaluations/models.py, evaluations/services.py and import_coursebook_teaching. Preserve Faculty.id/account links and applied migrations. Call full_clean() in new direct ORM writers, since save()/bulk updates do not run it automatically. |
| Hadi: authentication | accounts roles, decorators and faculty_link.py. Built-in auth.User/Groups and accounts.FacultyAccountLink already exist; use get_faculty_for_user() for account identity. |
| Giuseppe: backend setup | Root manage.py and config/settings.py. Keep the five existing app boundaries, PostgreSQL environment configuration and migration dependencies consistent. |
| Amina: frontend | accounts/templates/accounts, accounts/static/accounts and accounts/views.py. Retain the Faculty workspace, profile/history, signup and account-state designs. Keep ownership filtering, missing-link denial and POST/CSRF logout. |
| Hannah: workflow requirements | Define profile/signup/status/reminder behavior and acceptance criteria using the stored data. Confirm policy before adding eligibility or cycle-generation rules. |

Faculty, committee and Administrator dashboard routes are in accounts/urls.py.
Anonymous requests go to login; wrong-role requests receive 403, and an
unlinked Faculty account receives the safe missing-link page. The
Administrator Group currently receives Django-admin permissions for auth,
accounts, faculty and courses; its users also need staff status. Evaluation
and observation editing permissions have not been expanded.

The schema stores explicit due/active/complete evaluation-cycle states.
`evaluations.services.current_cycle_for_faculty` selects the linked Faculty's
cycle whose semester contains the local date. Missing or overlapping current
records leave no selected current cycle; future cycles do not hide the current
one. Profile history remains complete.

Evaluation Sign-Up saves one current-term course and a preferred meeting day
on an Assessment. Only the linked Faculty's own course dates are available.
Duplicate creates fail; explicit edits update the same signup before workflow
progression and the signup deadline. `Semester.signup_deadline` and the
recorded `EvaluationCycle.due_date` are displayed separately.

Frequency, first-evaluation/promotion rules and policy-based overdue status
remain unresolved. Observer requests and workflow statuses are implemented;
eligible-candidate selection, collected form answers, signatures and notification
email remain later work. See the [current workflow handoff](WORKFLOW_OCT26_30.md)
for the October 26 to 30 implementation and the
[Week 7 policy boundary](WEEK7_FACULTY_MANAGEMENT.md#policy-boundary) for the
earlier source conflicts.

## Validate a change

With your own PostgreSQL instance running:

~~~text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
~~~

The local development database role needs CREATEDB so Django can create its
separate test database; setup is in the root README. For focused provider and
import work, run:

~~~text
python manage.py test courses.test_providers courses.test_importing --noinput
~~~

When changing models, generate a new migration, inspect it, apply it and
include it with the model change. The [database handoff](../docs_Hadi_Yash/README_YASH.md)
records the migration dependencies; the [database guide](WEEK6_DATABASE.md)
records constraints and demo acceptance checks.
