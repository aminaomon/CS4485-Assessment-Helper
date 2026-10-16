# Assessment Helper

UT Dallas CS project — Faculty Supervisor: Prof. Priya Narayanasami.
A system for faculty evaluations, teaching history, and observation workflows.
Implemented so far: authentication and role dashboards, account-to-Faculty links,
the PostgreSQL teaching/evaluation schema, a reviewed provider import service,
fictional seed data, and faculty-owned teaching history on the dashboard.

## Setup

Requires Python 3.10–3.14 and local PostgreSQL 14+. Dependencies include Django
5.2 LTS. The foundation was checked with Python 3.14.4.

1. Follow [VENV_SETUP.md](VENV_SETUP.md) to create your Python environment.
2. Copy `.env.example` to `.env`:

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

`seed_demo_users` asks for one password and uses it for all the fictional
accounts: `demo.faculty`, `demo.faculty2`, `demo.committee`, `demo.admin` and
`demo.unlinked`. Sign in at <http://127.0.0.1:8000/accounts/login/>.

Accounts are created by an Administrator in `/admin/` (there is no public sign-up).
The admin gives the person a temporary password, and they change it with the
**Change password** link in the page header.

`seed_foundation` can run before or after the login seed. It creates two
fictional semesters, two courses, four sections (including one co-taught
section), five teaching links, eight recurring meetings and two evaluation
cycles. Running it again preserves the same records. Semester windows and
due dates in this dataset are fictional demo values.

The faculty dashboard queries PostgreSQL for the signed-in account's own
teaching assignments and evaluation cycles. Unlinked accounts remain denied.
See [the database guide and demo](docs/WEEK6_DATABASE.md) for the model map,
provider contract, checks and remaining policy questions.

**Auth decision (from ER Figure A3):** Django's built-in `auth.User` is the
Account, and Django Groups are the roles (Faculty, Assessment Committee,
Administrator). `accounts.FacultyAccountLink` links one account to exactly one
`faculty.Faculty` record. There is no custom `AUTH_USER_MODEL`. Yash owns the
domain migrations, and Hadi owns the `accounts` migrations.

## Where to work

| Location | Owner / purpose |
| --- | --- |
| `config/`, `manage.py` | Giuseppe: project configuration |
| `accounts/` | Hadi: authentication and roles |
| `faculty/`, `courses/`, `evaluations/` | Yash: models and migrations |
| `observations/` | Observation workflow after team agreement |

Aastha owns mock course data, Amina the frontend, and Hannah workflow requirements.
See [Hadi's handoff](docs_Hadi_Yash/README_HADI.md),
[Yash's handoff](docs_Hadi_Yash/README_YASH.md), and the
[original brief](ZED_HANDOFF.md) for details.

## Common setup problems

- Missing environment variable: fill the named value in root `.env`.
- `psql` missing or connection refused: install/start PostgreSQL and check host/port.
- Role/database missing or login failed: check your local database and `POSTGRES_*` values.
