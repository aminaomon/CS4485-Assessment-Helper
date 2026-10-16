# Week 6 database foundation

The Foundation work converts the teaching-data part of the ER design into
PostgreSQL tables and connects fictional data to the existing Faculty login.
Hadi's Faculty/account implementation and Aastha's provider are retained.

## Models and relationships

| Record | Purpose and enforced identity |
| --- | --- |
| Faculty | Existing faculty record and `id`; unknown last evaluation may be null |
| Semester | Separate start/end dates; unique semester code |
| Course | Catalog metadata; local key separate from provider/identifier pair |
| Section | One course offering in a semester; unique course/semester/number |
| SectionMeeting | One recurring weekday and local interval; timezone stored separately |
| TeachingAssignment | Faculty/section join; unique pair supports co-teaching |
| EvaluationCycle | One faculty/semester cycle; explicit due, active or complete status |
| FacultyAccountLink | Existing one-to-one account/Faculty mapping |

Referenced domain records use protected deletion. PostgreSQL checks reject
blank required identifiers, incomplete provider pairs, invalid weekdays and
statuses, negative course levels and reversed local intervals. Unknown times
stay null. `full_clean()` additionally checks recurrence dates against the
offering's semester, recognized IANA timezones and aware event timestamps.
The importer and Django admin run that validation; ordinary model `save()`
and bulk updates do not run it automatically.

## Provider integration

Aastha's provider implementation and four original tests are from commit
ab2d7fbed49cf2f944a0690f32f476cb8f7c7c08. Her provider returns neutral records
without ORM or network calls. The new `import_course_data()` service takes:

- A provider implementing `get_sections()`.
- An explicit mapping from term strings to saved Semester records.
- An explicit mapping from source instructor names to saved Faculty records.
- A mapping from each provider course ID to a stable catalog ID within a
  supplied provider namespace.
- A confirmed timezone when meeting clock times are known.

CourseBook's generated `cs.3300.26f` identifies a course in a term. The caller
must deliberately map term-specific IDs to one catalog identity, separate
from local database keys. The fictional seed uses namespace `mock_coursebook`
and explicit IDs `demo-cs3300` and `demo-cs4400`. Faculty department/rank are kept from the
reviewed Faculty record, not inferred from a provider department string.
Course school is separate metadata. Missing modality is not treated as Lecture.

An import is transactional. Duplicate or blank section IDs, missing mappings,
conflicting metadata and invalid schedules fail the whole batch, preserving
accepted data and freshness. Changed catalog prefix/number, section identity,
instructor sets or existing schedules require explicit reconciliation. Rows
absent from a batch are preserved. This foundation service does not claim a
complete historical refresh or implement instructor removals.

## Local demo

After configuring your own ignored `.env` and starting PostgreSQL:

```text
python manage.py check
python manage.py migrate
python manage.py seed_demo_users
python manage.py seed_foundation
python manage.py runserver
```

The login seed prompts for a password. It creates five fictional accounts.
The domain seed can run first or last; it preserves existing Faculty IDs and
does not alter account links or an existing evaluation cycle's state.

1. Sign in as `demo.faculty`. Show Taylor Morgan's own courses and cycle.
2. Show CS 3300 section 003, which Taylor and Jordan co-teach.
3. Log out and sign in as `demo.faculty2`. Jordan sees sections 002 and 003,
   while Taylor's separate historical CS 4400 section is absent.
4. Show `demo.unlinked` receives the existing safe denial page.
5. Use an Administrator account in Django admin to inspect the teaching tables.
   Evaluation-cycle editing permissions have not been broadened.

The dataset has two semesters, two catalog courses, four sections, five
teaching links, eight recurring meetings and two evaluation cycles. Its
semester windows and November 20 due dates are fictional. They do not set
UTD's calendar or decide evaluation eligibility.

## Verification

```text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --noinput
python manage.py seed_foundation
python manage.py seed_foundation
python manage.py test --noinput
```

On October 15, 2026, the complete 89-test suite passed on Windows/Python 3.12
with Django 5.2.18 and an isolated PostgreSQL 16.15 instance. A real upgrade
from Hadi's accounts/Faculty migration state preserved the account links.
The six new tables exist in PostgreSQL, with 32 constraints including keys
and checks. Repeated seeding preserved all row counts and primary keys.
Four role-login checks and an actual browser Faculty login passed. GitHub
Actions repeats migrations, double seeding and the suite on PostgreSQL 16.

The tests cover ownership/roles, co-teaching, database constraints, unknown
values, duplicate rejection, import rollback/freshness, stable identities and
seed order. A portability repair replaces `/dev/null` with `StringIO` in two
existing authentication tests so those checks also run on Windows.

## Remaining policy work

The Foundation schema does not resolve the conflicting school/department and
two-year-history wording, evaluation frequency, first-evaluation/promotion
policy, observer selection, signatures or survey scope. Those decisions do
not block the fictional foundation demo. Matching, observation forms and
surveys remain in their later sprints. The team's course-data plan is scraping;
the collection workflow and its output mapping remain separate from this
foundation. The existing schema/import boundary can accept normalized provider
records without a migration solely for the source choice. See the
[scraper output contract](COURSE_DATA_PROVIDER.md#scraper-output-integration).

Sources: [October 13 work assignments](https://docs.google.com/document/d/1Rr22xlQYRREcz-w46xUkNBfzKvIdanph0FUHAkTZ8U8/edit),
[shared ER diagrams](https://drive.google.com/file/d/1FdnAT4XRpuq5NnPggTeBg1S7pPDXH7ka/view),
the saved Week 5 core dictionary and Aastha's original provider commit above.
