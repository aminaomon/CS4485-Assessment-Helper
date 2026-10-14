Assessment Helper

  UT Dallas CS Project - Faculty Supervisor: Prof. Priya Narayanasami

  Unified system for teaching evaluations, course histories, and assessment-observation workflows. Replaces
  spreadsheets/emails/manual tracking.

  Objectives
  • Centralize teacher profiles, course metadata, teaching history
  • Automate evaluation scheduling, observer matching, observation tracking
  • Provide teacher and Assessment Committee dashboards
  • Integrate UTD Course Book for historical teaching data (PoC)

  Core Features (MVP)
  1. Teacher profiles: focus areas, level, evaluation cycle
  2. Courses: sections, schedules, historical instructors
  3. Course Book integration for history
  4. Evaluation eligibility/scheduling from hiring-level rules (configurable)
  5. Assessment sign-up -> observer recommendation -> matching -> confirmation
  6. Observation agreement + submission tracking
  7. Teacher dashboard + Assessment Committee dashboard
  8. KPIs: eligibility accuracy, overdue count, participation, observer utilization, avg observations, match accuracy,
     list sufficiency, survey completion, missing observations
  9. Executive reports: due for evaluation (by hire level), unmatched faculty, outstanding observations

  Workflow
  Data -> Eligibility -> Sign-Up -> Recommend -> Match -> Confirm -> Agree -> Observe -> Submit -> Report

  Status / Open Questions
  Hiring-level rules, matching algorithm, workflow states, auth/roles, survey/observation forms, Course Book API
  details, report formats are not finalized. Keep rules configurable, don't hardcode assumptions. See project
  requirements doc.

  Course Milestones Fall 2026
  • Oct 9: Proposal due
  • Dec 4: Poster/slide/script + sponsor approval
  • Dec 9: Final report
  • Dec 11: Senior Design Day


## Django foundation — Week 6

The overview above describes the planned product. The implementation currently
contains only the Django foundation: five empty application scaffolds,
environment-driven PostgreSQL settings, and a process-only `/health/` endpoint.
No business models, custom user model, login flow, or dashboards are implemented.

### Ownership and paths

All commands below run from the repository root, alongside `manage.py`.

| Path | Responsibility |
| --- | --- |
| `config/settings.py`, `config/urls.py`, `config/asgi.py`, `config/wsgi.py` | Giuseppe: project foundation and configuration |
| `accounts/` | Hadi: authentication, sessions, roles, permission tests |
| `faculty/` | Yash: faculty profiles and agreed account links |
| `courses/` | Yash: semesters, courses, sections, meetings, teaching assignments |
| `evaluations/` | Yash: evaluation cycles; workflow per agreed requirements |
| `observations/` | Observation models/workflow after team agreement |

Aastha owns the mock course-data provider; Amina owns the frontend and dashboard
integration; Hannah owns faculty workflow requirements and acceptance criteria.
Their features are not implemented by this scaffold.

Teammate handoffs: [Hadi](docs/README_HADI.md) and [Yash](docs/README_YASH.md).
The original implementation brief remains in [ZED_HANDOFF.md](ZED_HANDOFF.md).

### Prerequisites

- Python 3.10–3.14; Python 3.12 or 3.13 is a straightforward team choice.
- Django 5.2 LTS (requirements keep upgrades within the 5.2 series; 5.2.8+
  supports Python 3.14).
- PostgreSQL 14+ installed and running locally, with `psql` available on PATH.
- Dependencies in `requirements.txt`: Django, Psycopg 3 with binary wheels, and
  one environment loader (`python-dotenv`).

See Django's [supported Python versions](https://docs.djangoproject.com/en/5.2/releases/5.2/)
and [PostgreSQL requirements](https://docs.djangoproject.com/en/5.2/ref/databases/#postgresql-notes).
Each developer uses their own local database with the same reviewed models and
migration files. No hosted database or deployment is configured.

### Windows PowerShell setup

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
notepad .env
```

Paste the generated secret into `DJANGO_SECRET_KEY` in `.env` (quote it), and
replace `POSTGRES_PASSWORD` with a local password of your choice. Keep the key
and password private. `.env` and `.venv` are ignored by Git. If PowerShell blocks
activation, use `.\.venv\Scripts\python.exe` instead of `python` in commands;
activation is optional.

### Create your local PostgreSQL database

Start the PostgreSQL service using your operating system's service manager.
Connect using the administrator created during PostgreSQL installation:

```powershell
psql -h localhost -U postgres -d postgres
```

At the `psql` prompt, run the following once for a new local role/database.
`\password` prompts privately: enter the same password you chose for `.env`.
Do not recreate an existing role/database or drop anyone's data.

```sql
CREATE ROLE assessment_helper LOGIN;
\password assessment_helper
CREATE DATABASE assessment_helper OWNER assessment_helper;
\q
```

The example `.env` expects this role and database on `localhost:5432`. Change
`POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, and
`POSTGRES_PORT` to match your own installation. A hosted endpoint can be chosen
later by changing the environment, with any provider-specific TLS requirements
configured at that time.

On Linux, administrator access may instead use `sudo -u postgres psql`.
On macOS, use the administrator account from your PostgreSQL installation if
there is no `postgres` role.

### macOS / Linux setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Edit `.env` with your preferred editor, then follow the PostgreSQL setup above.

### Repeatable smoke checks (PowerShell or bash)

```powershell
python manage.py check
python manage.py shell -c "from django.apps import apps; names = ('accounts','faculty','courses','evaluations','observations'); assert all(apps.is_installed(name) for name in names); print('All five apps installed')"
python manage.py shell -c "from django.db import connection; cursor = connection.cursor(); cursor.execute('SELECT 1'); assert cursor.fetchone() == (1,); cursor.close(); print('PostgreSQL SELECT 1 OK')"
python manage.py runserver --noreload
```

In another terminal, visit `http://127.0.0.1:8000/health/` or run:

```powershell
curl.exe http://127.0.0.1:8000/health/
```

Use `curl` on macOS/Linux. The response is `{"status": "ok"}`. Stop the server
with Ctrl+C. `/health/` checks that Django can serve a request; it does not check
PostgreSQL. Use `SELECT 1` separately to verify the database without migrations.
No frontend route is mounted at `/` yet. `/admin/` requires migrated auth tables
and an account; it is not part of the foundation smoke test.

`runserver` checks migration state at startup, so it needs a reachable PostgreSQL
database even before migrations are applied. Unapplied-migration warnings are
expected at this stage: do not run `migrate` to dismiss them before the decision
below. If PostgreSQL is unavailable, `check` and app discovery still work with
filled environment values. For a process-only startup check without PostgreSQL
or migration checks, use this temporary development server:

```powershell
python -c "from wsgiref.simple_server import make_server; from config.wsgi import application; make_server('127.0.0.1', 8000, application).serve_forever()"
```

Then request `/health/` and stop with Ctrl+C. This temporary server is for the
foundation smoke check only. Normal development uses `manage.py runserver`.

### Required decision before initial migrations

**Pending: Hadi and Yash must confirm these choices in writing with Giuseppe.**

1. Use built-in `auth.User` plus Groups/permissions and a faculty link/profile,
   or select a custom `AUTH_USER_MODEL` before initial migrations?
2. Who owns account/role links and faculty-to-account relations, and in which app?
3. Are Faculty, Assessment Committee, and Administrator roles stored as Django
   Groups, new tables, or both?

Django's default user infrastructure is installed so the project imports, but
this is not a final schema decision. There is no custom user model and no
project migration beyond the empty packages. Do not run initial auth/database
migrations, `createsuperuser`, or database-backed auth tests until agreement.
Record the decision here and in both teammate handoffs before proceeding.

After agreement, Yash owns domain model migrations; Hadi coordinates any custom
user/role migrations and their dependencies with Yash. `makemigrations` generates
versioned schema-change files from models; `migrate` applies those files to the
selected database. Review migration source alongside the model change.

```powershell
# Only after the user-model and ownership decisions are recorded:
python manage.py makemigrations faculty courses evaluations observations
# Hadi generates accounts migrations as needed for the approved strategy.
python manage.py migrate
python manage.py showmigrations
python manage.py test
```

Django database tests create a separate test database. If needed on your own
local instance, an administrator can grant `CREATEDB` to the development role:
`ALTER ROLE assessment_helper CREATEDB;`. Do not grant this on a shared or hosted
database without agreement. Current `tests.py` files are empty extension points;
a zero-test result does not validate auth or business behavior.

### Configuration and troubleshooting

Environment variables already set in the shell take precedence over root `.env`.
Settings require nonempty `DJANGO_SECRET_KEY`, `POSTGRES_DB`, `POSTGRES_USER`, and
`POSTGRES_PASSWORD`; missing values produce an error naming the variable.
`DJANGO_DEBUG` defaults to false, hosts to `127.0.0.1,localhost`, PostgreSQL host
to `localhost`, and port to `5432`. The template enables debug for local use.
There is no SQLite fallback.

| Symptom | Next step |
| --- | --- |
| `psql` not found / PostgreSQL missing | Install PostgreSQL 14+ and its command-line tools; add the executable directory to PATH. |
| Connection refused | Start the local PostgreSQL service and check host/port. |
| Missing environment variable | Copy `.env.example` to root `.env`, fill its values, and check shell overrides. |
| Role does not exist | Create your local login role or correct `POSTGRES_USER`. |
| Password authentication failed | Match `.env` to the password assigned with `\password`. |
| Database does not exist | Create the local database owned by your role or correct `POSTGRES_DB`. |
| Auth/session table missing | Check the decision gate; apply reviewed migrations only after agreement. |

No PostgreSQL client/service or real database credentials were available during
foundation setup. Database connectivity and normal `runserver` startup remain
open until those prerequisites are supplied. No schema was created.

### Foundation validation recorded during setup

Using Python 3.14.4, Django 5.2.18, Psycopg 3.3.6, and python-dotenv 1.2.4
in the ignored `.venv`, with temporary environment values:

- `python manage.py check`: passed, no issues.
- App registry: passed, all five apps installed and no domain models registered.
- WSGI/ASGI entrypoint imports: passed.
- Temporary WSGI server plus HTTP GET `/health/`: passed, HTTP 200; server stopped.
- `python manage.py test`: discovered zero tests; no test database was created.
- PostgreSQL connection / `SELECT 1`: connection failed at `127.0.0.1:5432`
  (connection refused); the query could not run.
- `python manage.py runserver --noreload`: failed during database connection for
  its migration-state check; not counted as successful startup.
- No `makemigrations`, `migrate`, or deployment were performed during validation.
