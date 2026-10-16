# Assessment Helper — Zed Implementation Handoff

This is the original foundation assignment. The current implementation and
teammate steps are in [the team handoff](docs/TEAM_HANDOFF.md). The course-data
plan is scraping; the earlier API plan is superseded. This historical brief
does not describe the current completion state of authentication or models.

**Owner:** Giuseppe Galiazzi (Django/backend foundation)  
**Sprint:** Week 6, October 12–16, 2026  
**Target date:** Friday, October 16, 2026  
**Repository:** https://github.com/aminaomon/CS4485-Assessment-Helper

## Your assignment (read this first)

You are Zed's coding agent working on the team's existing Assessment Helper repository. **Implement Giuseppe's foundation task**, not the rest of the application. Inspect the repository *before* writing or moving files. Preserve all teammates' work. Make the Django project boot, establish the designated Django apps, configure PostgreSQL using environment variables, and document exactly how Hadi and Yash can continue development.

**Important:** The repository's current source contents have **not** been verified when this handoff was written. You must determine what exists, adapt to its structure, and avoid duplicate projects and destructive rewrites. A folder's existence, database hosting choice, or completed feature must not be assumed.

### Source requirements and team responsibilities

From *Assessment Helper — Week 6 Work Assignments* (Oct. 12–16):

- **Giuseppe:** Django project/application structure, PostgreSQL configuration, core modules, coordination with database and auth.
- **Yash:** Django/PostgreSQL models, migrations, relationships, and fictional seed data. Priority: Faculty, Semester, Course, Section, TeachingAssignment, SectionMeeting, EvaluationCycle, plus account/faculty linking.
- **Hadi:** Django login/logout/session handling, Faculty / Assessment Committee / Administrator roles, protected views and basic permission testing.
- **Aastha:** Mock course-data adapter/provider.
- **Amina:** Frontend shell, dashboards, navigation, integration.
- **Hannah:** Faculty workflow requirements and acceptance criteria.

The current course-data plan uses scraping, with fictional fixtures available
while collection/output integration is completed. See the
[provider contract](docs/COURSE_DATA_PROVIDER.md#scraper-output-integration).
The original Week 5 notes also required authentication and ER design to
coordinate on faculty-to-user linkage; that integration is now documented in
the current team handoff.

Reference material:
- Week 5 report: https://docs.google.com/document/d/1bQs8Y4yCezxPRy-VHZLSEY6YMLklldRK4MslQsRbDzk/edit
- ER diagrams: https://drive.google.com/file/d/1FdnAT4XRpuq5NnPggTeBg1S7pPDXH7ka/view
- Hannah's survey notes: https://drive.google.com/file/d/1xz2UpaIjY-lZ-53BrN0dMA4U6BTKCyZi/view
- Oct. 13 Week 6 assignment PDF was shared with Giuseppe in the chat.

## 0. Safety / repository audit (required before editing)

1. Inspect root files, subfolders, README, branch and current Git status (`git status --short --branch`), build/dependency files, Django `manage.py`, project settings, and any existing migrations, models, tests or `.env.example`.
2. Record findings in your final summary, including the actual relative path for `manage.py` and settings. **If an existing Django project is present, extend it; do not nest a second project.**
3. Use an isolated working branch when appropriate, e.g. `giuseppe/django-foundation`, respecting repo/team workflow. Do **not** force-push, overwrite teammate work, or commit private files.
4. If critical decisions are ambiguous (existing conflicting project, divergent frameworks, user-model strategy), document the blocker and ask for confirmation rather than rewriting a working codebase.
5. Never assume an online PostgreSQL database exists. The agreed tentative development approach is local PostgreSQL, with configuration ready to point at a hosted instance later. A remote production deployment is **out of scope**.

## 1. What to implement

### A. Establish a single runnable Django project

- Prefer the repository's established conventions. If there is no existing backend, create one clean Django 5.2 LTS project (unless the repo already pins a compatible version; preserve that choice). Pick a clearly named backend/config location, and avoid a confusing duplicate `assessment_helper/assessment_helper/` layout where possible.
- Provide `manage.py`, a standard Django settings package/module, URL configuration and WSGI/ASGI entrypoints that Django normally generates.
- Configure the installed Django apps; verify importability with `python manage.py check`.
- Do **not** redesign or replace the existing frontend. A simple health/index endpoint is optional and should not conflict with teammate routes.

### B. Establish these app boundaries

Create app scaffolds **only when not already present**:

- `accounts` — home for Hadi's auth/role integration (do not implement all auth behavior yourself).
- `faculty` — faculty profiles and links to accounts (models owned by Yash; account strategy shared with Hadi).
- `courses` — semesters, courses, sections, section meetings, teaching assignments (Yash owns models).
- `evaluations` — evaluation cycles and core assessment workflow (Yash owns models).
- `observations` — observer assignments, observation forms and related workflow (models/workflow after team agreement).

Use standard Django app structure: `apps.py`, `models.py`, `views.py`, `admin.py`, `tests.py` (or consistent test package) and `migrations/__init__.py`. Import/install apps so they show in Django's app registry. **Empty `models.py` files are correct at this stage.** Do not fabricate entities and fields to make the scaffold look complete.

Suggested *logical* layout (adjust to existing repo):

```text
repo/
├── README.md
├── .gitignore
├── .env.example
├── requirements.txt          # or existing dependency manager
├── manage.py                 # or backend/manage.py if repo uses backend/
├── config/                   # settings.py, urls.py, asgi.py, wsgi.py
├── accounts/
├── faculty/
├── courses/
├── evaluations/
├── observations/
└── docs/
    ├── README_HADI.md
    └── README_YASH.md
```

### C. Configure PostgreSQL using environment variables

- Use the PostgreSQL Django backend (`django.db.backends.postgresql`) and a maintained Psycopg 3 driver (`psycopg`, suitable for the team's Python environment). Prefer existing packages/config if already present.
- Support **local development first**, using environment-driven connection settings so changing host/credentials later does not require code changes. A typical `.env.example` interface is:

```dotenv
DJANGO_SECRET_KEY=replace-with-local-development-secret
DJANGO_DEBUG=true
DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost
POSTGRES_DB=assessment_helper
POSTGRES_USER=assessment_helper
POSTGRES_PASSWORD=replace-with-local-db-password
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
```

- Use consistent names in settings and documentation. You may use `python-dotenv`, `django-environ`, or a dependency already in the repo, but don't install multiple redundant env libraries.
- `.env` and actual credentials must be ignored by Git. Commit only `.env.example`; do **not** put actual passwords or secrets in code, tests, README, commits, screenshots or logs.
- Provide clear setup instructions for PostgreSQL database creation/credentials, and note that each developer can use their own local DB with the same Django models and migrations. Changing `POSTGRES_HOST` to a hosted endpoint is a later decision.
- Do not silently fall back to SQLite: PostgreSQL is the assigned target. If PostgreSQL isn't installed/running in the current environment, identify that as an external prerequisite; still run non-database checks and give exact follow-up commands.

### D. Establish testable developer setup

Create or update repository-level `README.md` **without deleting existing useful content**. Include:

1. Project purpose and module ownership.
2. Supported Python/Django/PostgreSQL prerequisites.
3. Environment creation, dependency installation, `.env` setup, local database creation, Django checks, database connectivity test and dev server startup for **Windows PowerShell** first, plus Mac/Linux alternatives if straightforward.
4. How `migrate` and `makemigrations` work, and why **Yash owns domain migrations**.
5. The authentication/user-model decision gate below.
6. Clear links to `docs/README_HADI.md` and `docs/README_YASH.md`.
7. Configuration and troubleshooting (missing PostgreSQL, missing env vars, role does not exist, database does not exist).

Include a small repeatable smoke test, either in a documented command or test file, for: Django checks; app registry; PostgreSQL `SELECT 1` connectivity; and dev server startup. Only call a check "passed" if it actually ran successfully.

### E. Authentication schema decision: coordinate before migrations

**This is the highest-risk dependency between Hadi and Yash.** Django's swappable user model is much easier to choose *before* initial auth migrations. Do not run first-time auth/database migrations or create an `accounts.User` model on a guess.

Ask Hadi + Yash to confirm in writing:

- Use Django's built-in `auth.User` plus `Group`/permissions and a `FacultyAccountLink`/profile relation? **Or** adopt a custom `AUTH_USER_MODEL` **before initial migrations**?
- Who owns account/role link models and faculty-to-account relations, and in which app do they live?
- Are Faculty / Assessment Committee / Administrator permission roles represented as Django Groups, new tables, or both?

The project's ER notes refer to Django authentication and user-to-faculty links but **do not settle these implementation details**. Until confirmed, scaffold `accounts` without a custom user model; demonstrate database connectivity without applying irreversible schema decisions. If the project has already migrated a user model, preserve it and report that constraint.

## 2. Ownership boundaries / explicitly NOT in this task

**Do not implement for Giuseppe unless required to boot:**

- Yash's real business models, model migrations, constraints, fictional seed data.
- Hadi's finished login/logout implementation, custom auth model, roles, role permissions, protected dashboard flows.
- Aastha's course-data scraping, parsing and provider-output integration.
- Amina's dashboard implementation or a React rewrite.
- Surveys, observer matching algorithms, signed observation forms, deployment infrastructure, CI/CD or production hosting.

Prefer minimal scaffold now so teammates can implement independently with limited merge conflicts.

## 3. Required team handoff README files

Produce these two files **inside the actual repository** and reconcile their paths/commands with whatever you built:

- `docs/README_HADI.md` — use the companion `README_HADI.md` provided with this handoff package as a starting point. It must explain auth entry points, app ownership, user-model decision gate, role requirements, how to launch the app, where to add auth tests, and which pieces **are not implemented yet**.
- `docs/README_YASH.md` — use the companion `README_YASH.md` as a starting point. It must explain Django app/model ownership, approved ER diagram as source of truth, migration workflow, PostgreSQL local setup, testing, account/faculty coordination and pending schema decisions.

Do not merely paste generic docs: ensure each file matches the *actual* directory structure and decisions you made.

## 4. Suggested implementation sequence for Zed

1. Audit repo/current Git state and identify framework, Django files and active branch.
2. If needed, add dependency metadata and initialize Django within the existing repo.
3. Scaffold only missing apps and register them in `INSTALLED_APPS`.
4. Wire PostgreSQL env-driven settings, `.env.example`, `.gitignore`, and local setup instructions.
5. Provide README.md and both teammate docs.
6. Run: `python manage.py check` and an app-discovery check.
7. If PostgreSQL exists and credentials are available, run a database connection smoke test using `django.db.connection` and `SELECT 1`. Do not require domain migrations for this.
8. Start Django and confirm startup; report warnings separately. Do not run initial migrations until user-model ownership is resolved unless the repository already has a settled user-model/migration setup.
9. Review diff and `git status`, run available project tests, fix real failures, and prepare a small commit/PR on a safe branch if permitted.
10. Report changed files, commands executed, *actual* pass/fail/not-run outcomes, remaining blockers and precise next steps for Hadi and Yash.

Example test commands (run from the directory containing `manage.py`, with the correct Python environment):

```powershell
python manage.py check
python manage.py shell -c "from django.apps import apps; print([name for name in ('accounts','faculty','courses','evaluations','observations') if apps.is_installed(name)])"
python manage.py shell -c "from django.db import connection; connection.ensure_connection(); print('PostgreSQL connection OK')"
python manage.py runserver
```

If the app-registry call uses dotted app config names, adjust the test appropriately. Database connection success **does not imply** migrations are ready or auth/user modeling has been approved.

## 5. Definition of done — Friday target

- [ ] One Django project exists in the actual repo; there is no duplicate scaffold.
- [ ] Django starts successfully and `manage.py check` passes.
- [ ] The five core Django app boundaries exist and are installed.
- [ ] PostgreSQL is configured through noncommitted environment values.
- [ ] A real PostgreSQL connection test passes **if DB service + credentials are available**; otherwise the missing dependency and exact test command are documented and this requirement stays open.
- [ ] Existing teammate files are preserved; no real domain models or auth workflow are claimed complete.
- [ ] Root README and `docs/README_HADI.md` + `docs/README_YASH.md` exist with real repo commands.
- [ ] Hadi/Yash have a documented user-model/migration decision gate.
- [ ] Git diff is reviewed, no `.env` or secrets are committed, and a clear handoff summary is supplied.

## 6. Final response format (Zed agent)

Return these sections:

**Repository audit:** what was already there; paths and branch.  
**Implemented:** changed/added files, summarized precisely.  
**Validation:** command → passed / failed / not run, with reasons.  
**Blockers / decisions:** PostgreSQL availability/credentials; Django user-model choice; unconfirmed ER changes.  
**Handoff:** exact pointers to the root README, Hadi README, Yash README; recommended Git/PR next action.  
**Outside scope:** features deliberately left to the other owners.

**Do not state that anything was tested, deployed, pushed, or merged unless you actually performed that action.**
