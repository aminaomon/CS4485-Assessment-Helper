# Assessment Helper

UT Dallas CS project. Faculty Supervisor: Prof. Priya Narayanasami.
A system for faculty evaluations, teaching history, and observation workflows.

Implemented so far: authentication and role dashboards, account-to-Faculty links,
the PostgreSQL teaching/evaluation schema, a reviewed provider import service,
fictional seed data, Faculty Home and Evaluation Sign-Up views, Faculty Profile &
Teaching History, and Figma-aligned account-state screens for login, password
changes, access denied, and unlinked Faculty accounts.

## Current working scope

| Capability | What currently works |
| --- | --- |
| Authentication and authorization | Django login, logout, password change, role-based dashboards, and server-side denial of unauthorized or unlinked Faculty accounts |
| Faculty workspace | Home, profile/teaching history, and evaluation sign-up query the signed-in Faculty member's own PostgreSQL records |
| Evaluation sign-up | A Faculty member chooses one course and a preferred observation day. The choice is saved on that faculty member's Assessment |
| Workflow status | Faculty Home and the committee views show the Assessment status, next action, and observer-request state |
| Course catalog import | A reviewed local CourseBook JSON export imports courses, sections, recurring meetings, and source metadata into PostgreSQL |
| Demo data | Repeatable fictional accounts, teaching assignments, meetings, and evaluation cycles can be created with the seed commands |

Observer requests can be sent, accepted, and declined. The evaluation form and
signature pages explain those later steps. They do not collect a form submission
or a signature yet, and the app does not send notification email.

Course data currently enters through approved local CourseBook-format JSON
(including approved scraper output). The backend-only Nebula adapter remains in
the codebase and uses `NEBULA_API_KEY` only on the server, but its production
access and endpoint contract must be revalidated before it is used for an
authenticated import. Both providers use the same reviewed import boundary; see
the [course-data contract](docs/COURSE_DATA_PROVIDER.md).

## Start here

The [October 26 to 30 workflow handoff](docs/WORKFLOW_OCT26_30.md) covers the
enrollment and eligibility verification, status recovery fixes, observer request
record checks, and the limits that affect the demo.

| What you need | Where to start |
| --- | --- |
| Understand the foundation and each teammate's next step | [Team handoff](docs/TEAM_HANDOFF.md) |
| Aastha: connect provider records to the database | [Runnable fixture import and mappings](docs/TEAM_HANDOFF.md#aastha-provider-to-database-handoff) |
| Set up a local checkout | [Setup below](#setup) and [Python environment](VENV_SETUP.md) |
| Update an existing branch without losing work | [Updating your checkout](docs/TEAM_HANDOFF.md#update-your-checkout) |
| Inspect tables, validation and the demo | [Database guide](docs/WEEK6_DATABASE.md) |
| Review Faculty mappings and the earlier demo | [Week 7 Faculty guide](docs/WEEK7_FACULTY_MANAGEMENT.md) and [independent demo](docs/INDEPENDENT_DEMO.md) |
| Present the Week 6 browser and rollback demo | [Live demo](docs/LIVE_DEMO.md) |
| See the provider's input/output contract | [Course data provider](docs/COURSE_DATA_PROVIDER.md) |

The existing provider, Faculty model and account links are already integrated.
Use the team handoff for current integration steps; the original
[foundation brief](ZED_HANDOFF.md) describes the earlier assignment.

## Setup

Requires Python 3.10–3.14 and local PostgreSQL 14+. Dependencies include Django
5.2 LTS. Use Python 3.12 to match the development setup used by the team.

1. Follow [VENV_SETUP.md](VENV_SETUP.md) to create your Python environment.
2. On a new setup, copy `.env.example` to `.env`. Keep your existing `.env`
   when updating a configured checkout:

   ```powershell
   # Windows PowerShell
   Copy-Item .env.example .env
   ```

   ```bash
   # macOS / Linux
   cp .env.example .env
   ```

3. Generate a local secret and paste it into `DJANGO_SECRET_KEY` in `.env`, quoted:

   ```text
   python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
   ```

4. Start PostgreSQL and connect as your installation's administrator:

   ```text
   psql -h localhost -U postgres -d postgres
   ```

   Create your own local role/database once, if they do not already exist:

   ```sql
   CREATE ROLE assessment_helper LOGIN;
   \password assessment_helper
   CREATE DATABASE assessment_helper OWNER assessment_helper;
   -- Local development only: Django tests create a separate test database.
   ALTER ROLE assessment_helper CREATEDB;
   \q
   ```

5. Set `POSTGRES_PASSWORD` in `.env` to the password you entered. Match the other
   `POSTGRES_*` values to your database. Each teammate uses their own database;
   `.env` and `.venv` stay out of Git. Shell environment values override `.env`.

## Check and run

From the repository root, with your virtual environment active:

```text
python manage.py check
python manage.py shell -c "from django.db import connection; c = connection.cursor(); c.execute('SELECT 1'); print(c.fetchone()); c.close()"
python manage.py runserver
```

The database check should print `(1,)`. Visit <http://127.0.0.1:8000/health/>
for `{"status": "ok"}`. Stop the server with Ctrl+C. `/health/` checks the web
process; `SELECT 1` checks PostgreSQL. `/` redirects to the login page or to your role's dashboard.

### PostgreSQL with Docker (optional)

Instead of installing PostgreSQL in step 4, fill in `.env` and run
`docker compose up -d --wait db`. This starts PostgreSQL 16 on
`127.0.0.1:${POSTGRES_PORT}` and uses the `POSTGRES_*` values from `.env`.
Stop it with `docker compose down`.

## Migrations, demo users and tests

```text
python manage.py migrate
python manage.py seed_demo_users
python manage.py seed_foundation
python manage.py test
```

After pulling an updated `main` branch, run migrations before starting the app
or tests. This project includes course-data migrations in addition to the
authentication and evaluation schema:

```text
git pull origin main
python manage.py migrate
python manage.py test
```

The test suite covers the foundation plus Faculty Management routing,
profile and teaching history, evaluation sign-up, assessment status changes,
observer requests, committee and administrator screens, role isolation, and
unlinked Faculty checks. Run `python manage.py test` after migrating.

The Yash branch also retains the reviewed instructor-mapping importer, its
rollback tests, and the local Faculty demo scripts. The current enrollment
flow uses a course and preferred day; older section-picker descriptions in
the Week 7 material describe the earlier interface.

`seed_demo_users` asks for one password and uses it for all the fictional
accounts: `demo.faculty`, `demo.faculty2`, `demo.committee`, `demo.admin` and
`demo.unlinked`. Sign in at <http://127.0.0.1:8000/accounts/login/>.

Accounts are created by an Administrator in `/admin/` (there is no public sign-up).
The admin gives the person a temporary password, and they change it with the
**Change password** link in the account menu.

`seed_foundation` can run before or after the login seed. It creates two
fictional semesters, two courses, four sections (including one co-taught
section), five teaching links, eight recurring meetings and two evaluation
cycles. Running it again preserves the same records. Semester windows and
due dates in this dataset are fictional demo values. They are separate from
any real CourseBook catalog import.

## Faculty Management UI

The Faculty workspace is now connected to Django/PostgreSQL and styled to match
the project Figma concepts. The signed-in Faculty account is always scoped to its
linked `Faculty` record; another Faculty member's teaching or evaluation data is
not exposed through these views.

Current Faculty routes:

| Page | Route | Current behavior |
| --- | --- | --- |
| Faculty Home | `/dashboard/faculty/` | Shows the current assessment status, next action, preferred day, and incoming observer requests |
| Evaluation Sign-Up | `/dashboard/faculty/evaluation-signup/` | Saves one course and a preferred observation day for the signed-in Faculty's current cycle |
| Observation requests | `/dashboard/faculty/observation-requests/` | Shows invitations addressed to the signed-in Faculty member and the state of their own request |
| Profile & Teaching History | `/dashboard/faculty/profile/` | Shows Faculty details, teaching assignments, schedules, locations, modalities, and evaluation-cycle history |
| Committee | `/dashboard/committee/` | Cycle tracking, observer assignments, and reports for the Assessment Committee |
| Administration | `/dashboard/admin/` | Faculty, accounts, courses, and catalog import screens |
| Login | `/accounts/login/` | Figma-aligned Django authentication screen |
| Change Password | `/accounts/password/change/` | Uses Django password validation with the Figma-aligned account UI |

The Faculty sidebar connects **Home**, **Evaluation sign-up**, **Observation
requests**, **Profile & teaching history**, **Evaluation form**, and
**Evaluation review**.

### Evaluation status

Sign-up checks that the course belongs to the signed-in Faculty and that the
preferred day falls in the cycle's semester. A successful sign-up creates or
updates one `Assessment` for that cycle. The cycle itself stays **Due**,
**Active**, or **Complete**. The visible workflow status is the Assessment
status: **Sign-up complete**, **Candidates ready**, **Observer requested**,
**Observer confirmed**, **Observation scheduled**, **Form pending**,
**Signature pending**, **Complete**, **Overdue**, **Committee review needed**,
or **Cancelled**.

A reviewer can apply a permitted transition using an existing account:

```text
python manage.py set_evaluation_status --cycle-id 1 --actor demo.committee --expected-status observer_assigned --status observation_scheduled
```

The command uses the same permissions, transition rules and request consistency
checks as the web endpoints. It rejects skipped steps and stale statuses.
Committee review can return to candidates ready or cancel the signup. The
committee can also resume overdue work at a supported post-assignment step.

### Account-state behavior

For a local Faculty walkthrough, run `python scripts/demo_faculty_management.py`
after seeding the fictional accounts and foundation data. On Windows,
`scripts/Start Faculty Demo.cmd` runs the setup checks and opens the local app.
See the [independent demo guide](docs/INDEPENDENT_DEMO.md) for its database and
process controls. The script exercises the current saved course/day signup.

- Invalid login attempts remain on the login page with a safe error message.
- Password changes use Django's built-in password validators and keep the signed-in
  session active after a successful change.
- Unauthorized role access renders the custom **Access denied** 403 page.
- A Faculty-role account with no `FacultyAccountLink` renders the custom
  **Faculty profile not linked** page and cannot read another Faculty member's data.
- **Return to sign in** on the unlinked-Faculty page performs a POST logout and
  redirects safely back to the login page instead of looping to the Faculty dashboard.

The Faculty dashboard and profile views query PostgreSQL for the signed-in
account's own teaching assignments and evaluation cycles. Unlinked accounts remain
denied. Use [the team handoff](docs/TEAM_HANDOFF.md) for provider integration,
teammate entry points and the difference between seeding and importing. The
[database guide](docs/WEEK6_DATABASE.md) explains constraints and demo checks.

## CourseBook catalog import

An approved local CourseBook-format JSON export can now populate PostgreSQL
without relying on live Nebula access. The importer writes courses, sections,
class numbers, departments, locations, modalities, enrollment status, source
identifiers, and recurring meeting rows. Keep real exports outside Git, for
example under the ignored `data/coursebook_exports/` directory.

Always validate a new export first:

```text
python manage.py import_coursebook_catalog --term 26f \
  --input data/coursebook_exports/coursebook-26f.json --dry-run
```

If validation succeeds, repeat the same command without `--dry-run` to save
the catalog. The verified 26f CourseBook export used during development
contains 71 courses, 228 sections, and 416 meeting rows. Imports intentionally
do not create real Faculty records or teaching assignments from display names;
those links require reviewed Faculty identities. See the
[Course Data Provider guide](docs/COURSE_DATA_PROVIDER.md) for field mappings,
schedule handling, and the later reviewed-instructor workflow.

After importing, verify the local database with:

```text
python manage.py shell -c 'from courses.models import Course, Section, SectionMeeting; print(Course.objects.filter(source_provider="coursebook_json", source_id__endswith=".26f").count(), Section.objects.filter(source_provider="coursebook_json", semester__code="26f").count(), SectionMeeting.objects.filter(section__source_provider="coursebook_json", section__semester__code="26f").count())'
```

For the verified 26f export, the expected output is `71 228 416`. Catalog rows
will not automatically appear in a Faculty profile until reviewed
`TeachingAssignment` records connect those sections to a Faculty identity.

**Auth decision (from ER Figure A3):** Django's built-in `auth.User` is the
Account, and Django Groups are the roles (Faculty, Assessment Committee,
Administrator). `accounts.FacultyAccountLink` links one account to exactly one
`faculty.Faculty` record. There is no custom `AUTH_USER_MODEL`. Yash owns the
domain migrations, and Hadi owns the `accounts` migrations.

## Where to work

| Location | Owner / purpose |
| --- | --- |
| `config/`, `manage.py` | Giuseppe: project configuration |
| `accounts/` | Hadi: authentication/roles; Faculty-facing templates and integration also live here |
| `faculty/`, `courses/`, `evaluations/` | Yash: models and migrations |
| `observations/` | Observer requests, response deadlines, and request actions |

Aastha owns provider adapters and source mapping, Amina the frontend and Faculty
Management UI integration, and Hannah workflow requirements. The
[team handoff](docs/TEAM_HANDOFF.md#where-each-teammate-continues) links these
areas to the actual files, existing interfaces and remaining work.

## Common setup problems

- Missing environment variable: fill the named value in root `.env`.
- `psql` missing or connection refused: install/start PostgreSQL and check host/port.
- Role/database missing or login failed: check your local database and `POSTGRES_*` values.
- Tests cannot create their database: grant `CREATEDB` to your local development
  role as shown above. The test runner uses a separate database.
- A provider import reports a mapping or schedule conflict: use the
  [mapping checklist and conflict rules](docs/TEAM_HANDOFF.md#mapping-checklist)
  before retrying.
