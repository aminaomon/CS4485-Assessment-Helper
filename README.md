# Assessment Helper

UT Dallas CS project. Faculty Supervisor: Prof. Priya Narayanasami.
A system for faculty evaluations, teaching history, and observation workflows.

Implemented so far: authentication and role dashboards, account-to-Faculty links,
the PostgreSQL teaching/evaluation schema, a reviewed provider import service,
fictional seed data, Faculty Home and Evaluation Sign-Up views, Faculty Profile &
Teaching History, and Figma-aligned account-state screens for login, password
changes, access denied, and unlinked Faculty accounts.

Course data can enter through local CourseBook-format JSON (including approved
scraper output) or the backend-only Nebula adapter. Both feed the same reviewed
provider/import boundary; see the [course-data contract](docs/COURSE_DATA_PROVIDER.md).
The Nebula endpoint paths and response fields must be validated against the
live Swagger contract before an authenticated import.

## Start here

| What you need | Where to start |
| --- | --- |
| Understand the foundation and each teammate's next step | [Team handoff](docs/TEAM_HANDOFF.md) |
| Aastha: connect provider records to the database | [Runnable fixture import and mappings](docs/TEAM_HANDOFF.md#aastha-provider-to-database-handoff) |
| Set up a local checkout | [Setup below](#setup) and [Python environment](VENV_SETUP.md) |
| Update an existing branch without losing work | [Updating your checkout](docs/TEAM_HANDOFF.md#update-your-checkout) |
| Inspect tables, validation and the demo | [Database guide](docs/WEEK6_DATABASE.md) |
| Present the Week 6 browser and rollback demo | [Live demo](docs/LIVE_DEMO.md) |
| Present Week 7 Faculty Management and Yash's code | [Schema, mappings and combined demo](docs/WEEK7_FACULTY_MANAGEMENT.md) |
| Run locally without ChatGPT and show backend SQL | [Independent demo and SQL guide](docs/INDEPENDENT_DEMO.md) |
| Review Yash's October 20 assignments and remaining policy decisions | [Assignment checklist and rules handoff](docs/WEEK7_ASSIGNMENTS.md) |
| See the provider's input/output contract | [Course data provider](docs/COURSE_DATA_PROVIDER.md) |

The existing provider, Faculty model and account links are already integrated.
Use the team handoff for current integration steps; the original
[foundation brief](ZED_HANDOFF.md) describes the earlier assignment.

## Setup

Requires Python 3.10–3.14 and local PostgreSQL 14+. Dependencies include Django
5.2 LTS. The test suite uses Python 3.12 and Django 5.2 in local and CI checks.
Use Python 3.12 to match the development setup used by the team.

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

The current test suite contains 169 tests covering the foundation plus Faculty
Management routing, profile/teaching-history rendering, Evaluation Sign-Up access,
role isolation, login/password states, access denied behavior, and unlinked
Faculty safety checks.

Week 7 checks also cover reviewed local instructor mappings, catalog reuse,
co-teaching, import rollback, current-semester cycle selection and sign-up
course/section validation. See [the Week 7 guide](docs/WEEK7_FACULTY_MANAGEMENT.md)
for code locations and the schema diagram.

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
due dates in this dataset are fictional demo values.

## Faculty Management UI

The Faculty workspace is now connected to Django/PostgreSQL and styled to match
the project Figma concepts. The signed-in Faculty account is always scoped to its
linked `Faculty` record; another Faculty member's teaching or evaluation data is
not exposed through these views.

Current Faculty routes:

| Page | Route | Current behavior |
| --- | --- | --- |
| Faculty Home | `/dashboard/faculty/` | Shows the current evaluation-cycle summary, next action, profile summary, and an Observation Requests placeholder |
| Evaluation Sign-Up | `/dashboard/faculty/evaluation-signup/` | Lets Faculty choose a linked course and select up to three observation section/meeting options |
| Profile & Teaching History | `/dashboard/faculty/profile/` | Shows Faculty details, teaching assignments, schedules, locations, modalities, and evaluation-cycle history |
| Login | `/accounts/login/` | Figma-aligned Django authentication screen |
| Change Password | `/accounts/password/change/` | Uses Django password validation with the Figma-aligned account UI |

The Faculty sidebar currently connects **Home**, **Evaluation sign-up**, and
**Profile & teaching history**. **Observation requests** remains a visual
placeholder until the Observer Matching/Observation Workflow work is implemented.

### Evaluation Sign-Up status

The Evaluation Sign-Up page currently validates the Faculty's course/section
choices and enforces the maximum of three selected sections. It uses only teaching
assignments linked to the signed-in Faculty. The selection is not yet persisted to
a dedicated evaluation-signup/workflow model; database persistence belongs to the
next workflow integration step.

The server requires a saved course ID and one to three distinct sections from
that course in the current cycle's semester. Historical and future assignments
remain visible in Profile & Teaching History. A missing or overlapping current
cycle needs review, rather than being treated as a future or historical cycle.
Sign-up displays `Semester.signup_deadline` separately from the evaluation due date.

### Combined Faculty demo

On Windows, run `scripts/Start Faculty Demo.cmd` after setup. It verifies the
reviewed teaching command in a separate test database, verifies the fictional
accounts and teaching data, checks valid and rejected selections,
proves backend denials, then opens <http://127.0.0.1:8768/dashboard/faculty/>.
It preserves database records and temporary terminal sessions. The browser
uses normal local login sessions. The launcher identifies its own app process
and reloads changed source by restarting that process; it refuses an unknown
listener on the selected port.

On any supported platform, use `python scripts/demo_faculty_management.py`
for the terminal checks and `python manage.py runserver` for the browser.
The [combined walkthrough](docs/WEEK7_FACULTY_MANAGEMENT.md#combined-presentation)
shows Hadi's authentication, Yash's schema/mappings, Aastha's provider and
Amina's Faculty screens, with each contribution identified.

### Account-state behavior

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
| `observations/` | Observation workflow after team agreement |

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
