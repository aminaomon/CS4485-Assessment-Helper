# Shared Supabase development database

This guide connects a local Assessment Helper checkout to the team's shared
Supabase PostgreSQL database. The website still runs locally on each developer's
computer; the course catalog, accounts, workflow records, and demo data are
shared through PostgreSQL.

> **Important:** A change made while using this database is visible to the
> entire team. Do not delete records, run experimental data commands, seed a
> second set of demo records, or run tests against this database.

## Access and secrets

1. Accept the invitation to the team's Supabase project.
2. In Supabase, open the project and select **Connect**.
3. Select **Session pooler**. Do not use the Framework/Next.js setup panel.
4. Get the database password privately from the project owner. Keep all
   credentials out of GitHub, Discord, screenshots, and this file.

The Session pooler connection string has this general form:

```text
postgresql://USER:PASSWORD@HOST:PORT/DATABASE
```

Do not paste that whole string into `.env`. Copy each part to the matching
variable below.

## Configure a local checkout

From the repository root, update the code and activate the virtual environment:

```bash
git pull --ff-only origin main
source .venv/bin/activate
```

Create `.env` from `.env.example` only if you do not already have one. Never
commit `.env`.

```bash
cp .env.example .env
open -e .env
```

Keep your own `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, and `DJANGO_ALLOWED_HOSTS`.
Replace the database section using the exact values from Supabase's **Session
pooler** dialog:

```text
POSTGRES_DB=postgres
POSTGRES_USER=postgres.<project-ref>
POSTGRES_PASSWORD="<shared-database-password>"
POSTGRES_HOST=<Supabase-session-pooler-host>
POSTGRES_PORT=5432
PGSSLMODE=require
```

`POSTGRES_USER` must begin with `postgres.` for a Session pooler connection.
The host normally ends in `.pooler.supabase.com`. Do not type the angle brackets
literally.

## Verify and run

Run these commands from the repository root:

```bash
python manage.py check
python manage.py shell -c 'from django.db import connection; cursor = connection.cursor(); cursor.execute("SELECT 1"); print(cursor.fetchone()); cursor.close()'
python manage.py migrate
python manage.py runserver
```

The connection check must print `(1,)`. If port 8000 is already in use, start a
separate local web server on port 8001:

```bash
python manage.py runserver 8001
```

Open `http://127.0.0.1:8000/` (or `http://127.0.0.1:8001/`). The app runs
locally, but its data comes from the shared Supabase database.

## Shared data already initialized

The project owner has already applied migrations and populated the shared
database with the fictional demo accounts, demo foundation/matching data, and
the reviewed Fall 2026 CourseBook catalog import. Team members should **not**
run any of the following against the shared database:

```bash
python manage.py seed_demo_users
python manage.py seed_foundation
python manage.py seed_observer_demo
python manage.py import_coursebook_catalog ...
python manage.py test
```

The first three commands would modify shared demo data; the import would repeat
the catalog operation; and Django's test runner creates temporary test
databases. If the shared database ever needs to be reset or re-imported,
coordinate with the project owner first.

## Demo access

Use the team's privately shared demo password with these existing accounts:

- `demo.admin` — administrator; can view the complete course catalog.
- `demo.committee` — Assessment Committee workflow.
- `demo.faculty` and `demo.faculty2` — faculty workflows.
- `demo.observer1` through `demo.observer5` — observer matching workflow.

Faculty and observer accounts deliberately see only their assigned teaching
records. The complete imported CourseBook catalog is visible from the
administrator's Courses & Sections page.

## Troubleshooting

- **`password authentication failed for user "postgres"`:** the Session pooler
  username is incomplete. Set `POSTGRES_USER` to the exact
  `postgres.<project-ref>` value Supabase displays.
- **Cannot connect:** confirm `PGSSLMODE=require`, the pooler host, port `5432`,
  and the database password. Re-copy values from Supabase rather than guessing.
- **`That port is already in use`:** run `python manage.py runserver 8001`.
- **Courses are not visible to a faculty user:** that is expected unless that
  user has a teaching assignment. Sign in as `demo.admin` to view the entire
  imported catalog.
