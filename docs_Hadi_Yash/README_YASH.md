# Yash — Database Models & Migrations Handoff

**Project:** Assessment Helper  
**Sprint:** Week 6 (October 12–16, 2026)  
**Your assignment:** Build the approved ER design using Django ORM models and PostgreSQL migrations; add fictional seed data.

Giuseppe has set up the Django/PostgreSQL foundation. Business models remain
your assignment. Commands run from the repository root alongside `manage.py`;
settings are in `config/settings.py`.

## Foundation now available

- A runnable Django project and backend app scaffolds (`faculty`, `courses`, `evaluations`, `observations`, `accounts`).
- Django PostgreSQL connection configured by environment variables (see [root README](../README.md)); no local service or actual credentials are supplied.
- Registered apps in `INSTALLED_APPS` and initial app migration packages.
- **No assumed business schema:** An empty `models.py` is an intentional handoff point, not a missing deliverable.

## Source of truth for the schema

Use the team's approved/most-current **ER Diagrams.pdf**, not guessed columns:
https://drive.google.com/file/d/1FdnAT4XRpuq5NnPggTeBg1S7pPDXH7ka/view

The supplied handoff describes teaching data, observation workflows, account links
and potential survey/appointment extensions. The source PDF has not been fetched
or independently verified during foundation setup. **Resolve unapproved
extensions or conflicting diagrams with the team before implementing them.**

The October 13 Week 6 assignment prioritizes:

- **Faculty**
- **Semester**
- **Course**
- **Section**
- **TeachingAssignment**
- **SectionMeeting**
- **EvaluationCycle**
- Account/faculty linking needed for the next sprint

You are also responsible for foreign keys, uniqueness and validation rules derived from the approved ER diagram, migrations, and **fictional** sample data.

## Suggested app ownership (confirm with team)

| Django app | Logical models to own |
| --- | --- |
| `faculty` | `Faculty`; faculty/account link after coordination with Hadi |
| `courses` | `Semester`, `Course`, `Section`, `SectionMeeting`, `TeachingAssignment` |
| `evaluations` | `EvaluationCycle`, `Assessment` when requirements finalized |
| `observations` | `ObserverAssignment`, templates/forms/etc. when in scope |
| `accounts` | Django user / roles integration owned jointly with Hadi |

This is a **proposed placement**, not an authorization to invent fields. Respect actual files if repo has already chosen a different structure. Coordinate cross-app relations and avoid circular imports; use model string references as appropriate.

The actual apps are root-level `faculty/`, `courses/`, `evaluations/`,
`observations/`, and `accounts/`. Add approved models to each app's `models.py`,
registrations to `admin.py`, and behavior tests to `tests.py`. Each app has
`migrations/__init__.py`, with no generated migrations or models yet.

## Auth schema decision before initial migrations

Coordinate with **Hadi and Giuseppe** on built-in Django `auth.User` vs custom `AUTH_USER_MODEL` before the first auth migration. Confirm who owns `FacultyAccountLink`/account role joins. Changing a user model after initial migrations is risky. If migrations already exist, inspect the existing user model and preserve it.

**Written decision:** use the built-in `auth.User`. The roles are Django
Groups. `FacultyAccountLink` lives in `accounts` (Hadi's app). Hadi also added
`faculty.Faculty` with exactly the Figure A1 fields, plus
`faculty/migrations/0001_initial.py`, because the link needs it. Build on that
migration rather than replacing it. Record the outcome here,
in [Hadi's handoff](README_HADI.md), and in the root README. 
Use `settings.AUTH_USER_MODEL` for approved user relationships rather than
hardcoding imports of a user implementation.

## PostgreSQL / migration workflow

Follow root README to create/start your own local PostgreSQL instance and fill `.env`. The *same models/migration files* can be applied against each developer's local database; **do not commit DB binaries or secrets**.

Once the user-model decision is finalized and models exist, run from the directory containing `manage.py`:

```powershell
python manage.py check
python manage.py makemigrations faculty courses evaluations observations
# Coordinate accounts migrations with Hadi before applying anything.
python manage.py migrate
python manage.py showmigrations
python manage.py test
```

Inspect generated migrations before committing; commit migration source files with your model changes. Avoid manual `CREATE TABLE` statements for app models unless the team explicitly agreed to a custom migration strategy.

Before the decision gate, run the root README's app-discovery and PostgreSQL
`SELECT 1` checks; neither requires schema creation. Its PowerShell-first setup
creates a local login role/database and documents all `POSTGRES_*` variables.
Database tests may require local `CREATEDB` permission, as described there.

For test/seed data, use a documented Django fixture or a repeatable management command with fictional faculty/course records. Do not require live Nebula access, unauthorized scraping or real faculty data for the sprint demo.

## ER-specific considerations from the shared document

- Distinguish local primary keys from external `source_id` fields.
- Keep `Semester.starts_on` / `Semester.ends_on` separate.
- Support faculty co-teaching through `TeachingAssignment` rather than assuming one instructor per section.
- Follow the diagram's uniqueness/relationship constraints; e.g. one evaluation cycle per faculty/semester and a unique faculty/section teaching pair.
- Keep workflow extensions (surveys, appointments, signature rules) separate until their requirements are confirmed.

These are notes carried forward from the supplied handoff, not verified schema
decisions. Check each field and constraint against the latest approved diagram
before implementation.

## You are done when

- [ ] Priority models reflect the latest agreed ER diagram.
- [ ] Foreign keys, unique constraints, and relevant validation are implemented and tested.
- [ ] Migration files are generated, reviewed and applied successfully to PostgreSQL.
- [ ] Fictional seed data works without a live course provider.
- [ ] Auth/account linking coordinates with Hadi's chosen user model.
- [ ] Any unresolved policy/schema questions are written down rather than guessed.

## Open coordination items

- Yash + Hadi: account/faculty link and roles.
- Yash + Giuseppe: model locations, migrations and database config.
- Yash + Aastha: shape of mock course/section/teaching-history data.

**Current implementation status:** Five installed app scaffolds and PostgreSQL
environment settings exist. Business models, constraints, generated migrations,
seed data and account links are not implemented. No PostgreSQL service/client or
real credentials were available during setup; database connectivity is still open.
