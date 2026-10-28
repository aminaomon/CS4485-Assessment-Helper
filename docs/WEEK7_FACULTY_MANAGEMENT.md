# Week 7 faculty management

The October 18-23 work connects the teaching schema, reviewed instructor
mapping and current-cycle selection to the team's Faculty pages. Use this guide
to explain the database relationships and present the combined demo.

The [October 20 assignment checklist and rules handoff](WEEK7_ASSIGNMENTS.md)
maps every Yash assignment to code, checks and the presentation. It also records
the policy decisions that still need review with Hannah.

## Schema to show

```mermaid
erDiagram
    User ||--o| FacultyAccountLink : has
    Faculty ||--o| FacultyAccountLink : identifies
    Faculty ||--o{ TeachingAssignment : teaches
    Section ||--o{ TeachingAssignment : has
    Course ||--o{ Section : offers
    Semester ||--o{ Section : contains
    Section ||--o{ SectionMeeting : meets
    Faculty ||--o{ EvaluationCycle : has
    Semester ||--o{ EvaluationCycle : contains

    User {
        int id PK
        string username
    }
    FacultyAccountLink {
        int account_id PK,FK
        bigint faculty_id FK,UK
    }
    Faculty {
        bigint id PK
        string display_name
        string department
        string school
        string rank
        date last_completed_evaluation
    }
    Semester {
        bigint semester_id PK
        string code UK
        date starts_on
        date ends_on
        datetime signup_deadline
    }
    Course {
        bigint course_id PK
        string source_provider
        string source_id
        string subject_prefix
        string course_number
        string title
        int course_level
        string department
        string school
        datetime source_checked_at
    }
    Section {
        bigint section_id PK
        bigint course_id FK
        bigint semester_id FK
        string number
        string class_number
        string location
        string modality
        string activity_type
        string enrollment_status
        string source_provider
        string source_id
        datetime source_checked_at
    }
    SectionMeeting {
        bigint meeting_id PK
        bigint section_id FK
        string weekday
        time start_time
        time end_time
        date starts_on
        date ends_on
        string timezone
    }
    TeachingAssignment {
        bigint assignment_id PK
        bigint faculty_id FK
        bigint section_id FK
    }
    EvaluationCycle {
        bigint cycle_id PK
        bigint faculty_id FK
        bigint semester_id FK
        date due_date
        string status
    }
```

The diagram shows stored relationships; the model files define nullability,
validation and constraints. `User` is Django's existing account model. Roles
use Django Groups.

| Relationship or field | Behavior to explain |
| --- | --- |
| Account to Faculty | An explicit one-to-one link identifies the signed-in person. Missing links deny access; usernames, names and email addresses are not fallback identity matches. |
| Course to Section | A course is the catalog record. A section is one numbered offering in one semester. The course/semester/section-number combination is unique. |
| TeachingAssignment | One Faculty/Section pair is unique. Two instructors can each have a link to the same section, so co-teaching does not duplicate the section. |
| SectionMeeting | Recurring weekday, local clock times, recurrence dates and IANA timezone have separate fields. Unknown schedules stay unknown. |
| Source identities | Provider namespace and source ID are paired and unique within each course/section table. They are separate from local primary keys. |
| EvaluationCycle | One record per Faculty/semester stores an explicit `due`, `active` or `complete` state. The recorded due date can be unknown. |
| Referenced rows | Domain foreign keys protect referenced Faculty, Course, Section and Semester rows from deletion. Deleting an account removes its account-link row. |

## Code and contribution map

| Area | Code to open | Responsibility in the combined work |
| --- | --- | --- |
| Faculty and teaching schema | [Faculty](../faculty/models.py), [courses](../courses/models.py), [cycles](../evaluations/models.py) | Yash's database work supplies the identities, semester offerings, teaching links, meetings and stored cycle records. Aastha's course metadata migration extends the offering data. |
| Login, roles and account identity | [account link](../accounts/models.py), [identity lookup](../accounts/faculty_link.py), [roles](../accounts/roles.py), [decorators](../accounts/decorators.py) | Hadi's authentication and explicit account mapping identify whose records the views can retrieve. |
| Provider and catalog import | [providers](../courses/providers/), [import service](../courses/importing.py), [catalog command](../courses/management/commands/import_coursebook_catalog.py) | Aastha's adapters and catalog integration normalize source data and persist reviewed course/section metadata. |
| Reviewed teaching import | [teaching command](../courses/management/commands/import_coursebook_teaching.py) | Yash's Week 7 handoff attaches reviewed instructor identities through the existing importer, including co-teachers. |
| Current cycle and course selection | [cycle service](../evaluations/services.py), [Faculty views](../accounts/views.py) | Yash's Week 7 integration selects the cycle for the current semester and validates semester ownership and course/section correspondence on the server. |
| Faculty screens and navigation | [templates](../accounts/templates/accounts/), [styles](../accounts/static/accounts/) | Amina's Faculty Home, Profile/Teaching History, Evaluation Sign-Up and account-state screens present the data and connect the routes. |
| Walkthrough checks | [Faculty Management demo](../scripts/demo_faculty_management.py), [foundation demo](../scripts/demo_foundation.py) | The scripts connect the login, ownership, teaching data and rollback behavior to a repeatable presentation. |

The starting team code is commit `d9c1564`. Its history includes Aastha's
provider/catalog work and Amina's Faculty UI integration. The Week 7 changes
extend those interfaces. They do not establish that Yash authored those
teammates' features.

## Current cycle and deadline behavior

The current-cycle service considers only the linked Faculty member's cycle
records. A record is current when its semester contains the local
date, including the first and last day. One matching record selects the cycle.
No match shows no current cycle. Overlapping matches require committee review
and leave the current cycle unselected. A later future term cannot replace
the current term merely because it sorts first.

The profile keeps prior teaching assignments and evaluation cycles visible.
Evaluation Sign-Up uses only assignments in the selected current cycle's
semester. The server checks the course primary key, one to three distinct
section primary keys, the Faculty link, semester and course correspondence.
The page reviews the selection without saving an enrollment or changing the
cycle status. Persistent enrollment belongs to the process-workflow work.
A complete cycle, missing current cycle or missing current-term teaching
assignments leaves the sign-up controls unavailable.

`Semester.signup_deadline` is the separate, timezone-aware sign-up deadline.
`EvaluationCycle.due_date` is a recorded evaluation due date. The UI does not
substitute one for the other. An absent deadline stays unset; a past recorded
date does not automatically change the stored cycle state.

## Review instructor mappings

The catalog command can load approved course data before instructor identities
are reconciled. The teaching command adds the reviewed Faculty links to the
same `coursebook_json` records:

```text
python manage.py import_coursebook_teaching --term 26f --input data/coursebook_exports/coursebook-26f.json --faculty-map data/coursebook_exports/faculty-map.json --catalog-map data/coursebook_exports/catalog-map.json --timezone America/Chicago --dry-run
```

The faculty map is a JSON object whose exact source instructor names map to
existing positive integer Faculty primary keys. Look up and review the actual
local IDs before writing the file; the values below are only an example:

```json
{"Taylor Morgan": 1, "Jordan Lee": 2}
```

The catalog map connects provider course IDs to reviewed catalog IDs. To
attach teaching links to an unchanged catalog imported by Aastha's command,
retain that catalog's source IDs:

```json
{"cs.3300.26f": "cs.3300.26f"}
```

The command requires an existing reviewed Semester and imports only the
requested term. It creates no Faculty, accounts, account links, semesters or
cycles. Review the dry-run result, then repeat without `--dry-run` to save the
batch. A missing mapping, conflicting accepted identity, instructor set or
schedule rejects the batch atomically. A dry run rolls back row changes;
PostgreSQL sequences can still advance if new rows were attempted.

Keep real exports and mapping files under the ignored data directory. Use
fictional identities for the professor demo. See [the team handoff](TEAM_HANDOFF.md#mapping-checklist)
for refresh rules and [the provider contract](COURSE_DATA_PROVIDER.md) for
input shapes.

## Combined presentation

Complete [the setup](../README.md#setup) and migrations first. On a fresh
fictional development database, run `python manage.py seed_demo_users` and
`python manage.py seed_foundation`. The login seed resets demo passwords and
links when repeated, so reuse the existing demo setup when it is ready.

Start `python manage.py runserver`, then open
<http://127.0.0.1:8000/accounts/login/>. Use the locally chosen demo password.

On Windows, `scripts/Start Faculty Demo.cmd` runs the reviewed-teaching command
checks in a separate temporary test database, runs the terminal walkthrough,
and opens the app on port 8768. It checks process ownership and source hashes
before reusing a server, so an earlier demo cannot silently show stale code.
The local database role needs CREATEDB, as described in the setup instructions.
For the terminal demo, set `ASSESSMENT_DEMO_PASSWORD` in the ignored local
`.env` to the same password used by the seeded fictional accounts. Keep its
value out of commands, screenshots and shared files.

1. Sign in as `demo.faculty`. Explain that Hadi's account link resolves this
   account to Taylor Morgan and the server uses that identity for every query.
2. Show Amina's Faculty Home and Profile & Teaching History. Point out the
   current cycle, CS 3300 sections 001 and 003, the prior CS 4400 offering and
   the stored meeting information.
3. Open Evaluation Sign-Up. Show that current-term courses and sections are
   available while historical CS 4400 remains in history. Review a valid
   section selection and explain that enrollment storage is the next workflow.
4. Sign out and use `demo.faculty2`. Jordan Lee sees sections 002 and 003.
   Taylor's historical assignment does not appear. Section 003 is
   shared because two TeachingAssignment rows refer to the same section.
5. Use `demo.committee` to show its role dashboard. Opening the Faculty
   profile route without the Faculty role returns Access denied. Use
   `demo.unlinked` to show the Faculty profile not linked screen and its safe
   return to sign in.
6. In a terminal, run `python scripts/demo_faculty_management.py` to connect
   the visible pages to the ownership, current-term and validation checks.
   Run `python scripts/demo_foundation.py` for the separate fixture replay and
   full import rollback demonstration.

To show the new local teaching command directly, run
`python manage.py test courses.test_reviewed_teaching_import --noinput --verbosity 2`.
These acceptance checks execute the actual catalog and teaching commands in
an isolated test database, then sign in and verify the resulting Faculty
pages. They cover co-teaching, repeated imports, mapping failures and rollback.
The separate foundation script replays the older mock provider and is not
evidence that the new teaching command ran.

If the presentation date falls outside the fictional seed semester, the app
correctly shows no current cycle. Do not change actual term dates or invent an
active record to make a screenshot. The profile still shows the retained data.
The terminal demo also supports a clearly labelled replay:

```text
python scripts/demo_faculty_management.py --as-of 2026-10-22
```

The replay supplies a date to the terminal checks. The running browser still
uses the current local date.

Open the model diagram and code map after the browser walkthrough. The
explanation is: the account link identifies the Faculty record, teaching links
retrieve that person's semester offerings, meetings supply recurring schedules,
and the cycle service selects the matching calendar term. Source data reaches
those tables through Aastha's provider and the reviewed importer.

## Policy boundary

The retained primary process says assistant professors are evaluated once per
calendar year. Its example allows Spring or Fall 2026 after Spring 2025.
Associate/full professors have a two-calendar-year rule; its Spring 2025
example is due Spring 2027 and overdue beginning Fall 2027. The later proposal
says assistant professors are evaluated during Spring and Fall, which conflicts
with the annual process wording. Fall examples, promotions and unknown prior
evaluations still need a complete agreed rule.

The revised Q&A says only Assessment Committee members can modify evaluation
cycles. The process separates the sign-up, observation-period and feedback
deadlines. Current code preserves recorded states and dates; it does not
generate cycles from rank or calculate policy-based overdue status.

Observer eligibility also needs reconciliation: the primary process/Q&A use
the same department and course level, while the proposal uses school and a
two-year history window. Historical teaching data does not by itself prove
eligibility. Matching, observer requests, signatures and surveys remain later
workflow work.

Source locators: retained `process_explanation_to_all.docx` snapshot, Evaluation
Cycle and AC sections; revised `Q_A_09_18_based on questions from Team 10.docx`,
P05-25 and P66-72; current proposal, System Users and Workflows. These are
requirements evidence. Unresolved differences are not finalized policy.

## Validate changes

Run these checks with the configured development PostgreSQL instance:

```text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
python scripts/demo_faculty_management.py
python scripts/demo_foundation.py
```

Read the actual results before reporting a successful run. Keep evidence tied
to the tested commit and distinguish fictional fixture checks from a live
provider request.
