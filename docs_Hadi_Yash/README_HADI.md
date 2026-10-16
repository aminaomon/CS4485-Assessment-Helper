# Hadi — Authentication & Authorization Handoff

**Project:** Assessment Helper  
**Sprint:** Week 6 (October 12–16, 2026)  
**Your assignment:** Django authentication, Faculty / Assessment Committee / Administrator roles, secured views and permission tests.

Authentication is implemented and merged. Hadi owns this area as the rest of
the team connects to it. Commands run beside root `manage.py`; settings are in
`config/settings.py`. Start with the [current team handoff](../docs/TEAM_HANDOFF.md)
for setup, provider/database integration and teammate entry points.

## Foundation now available

- One Django project with root `manage.py`, `config/` settings and ASGI/WSGI entrypoints.
- An installed `accounts` Django app.
- Environment-based PostgreSQL settings; [root README](../README.md) shows local setup.
- Implemented Faculty/course/evaluation-cycle models, with observation workflow
  still in later scope.

Login/logout, Groups, protected role dashboards and FacultyAccountLink are
implemented. The account model remains Django's built-in auth.User.

## User model and migrations

The existing auth/Faculty migrations are committed and applied. Preserve that
history and coordinate schema changes with Yash and Giuseppe; new account or
role tables would duplicate the current implementation.

**Written decision (follows ER Figure A3):** use the built-in `auth.User` with
no custom `AUTH_USER_MODEL`. The roles are Django Groups named `Faculty`,
`Assessment Committee` and `Administrator`; migration
`accounts/0002_create_role_groups` creates them. `accounts.FacultyAccountLink`
uses the account as its primary key and has a unique `faculty`, which gives a
1:0..1 link in both directions.

## Authentication contract to preserve

- Keep login, logout and sessions on Django's password/session infrastructure.
- Keep the three access roles: **Faculty**, **Assessment Committee Member**, **Administrator**.
- Protect routes/views so users cannot enter another role's pages by typing a URL.
- Coordinate with Amina so successful logins route to the corresponding dashboard; placeholder pages are acceptable during foundation sprint.
- Keep faculty-to-account identity mapping consistent with Yash's ER design.
- Test three fictional users, one per role, and test unauthorized access denial (not just UI visibility).

The Week 6 demo wants fictional users to log in and reach their appropriate view; complete pages are not necessary for this week's foundation integration.

## Where your code should go

- `accounts/` — your primary home for auth views, URLs, forms/services and any approved role mapping.
- `config/urls.py` mounts the existing `accounts/urls.py`. Login/logout, root
  dashboard routing and all three role dashboards are already wired, alongside
  `/health/` and Django's `/admin/`.
- `faculty/` — coordinate account-to-faculty links with Yash; do not independently create competing models.
- `accounts/tests.py` — login/logout, role-based access, and session tests.

The apps live at the repository root; there is no `backend/` directory.
`accounts/views.py` provides routing and guarded dashboards; `accounts/models.py`
and `accounts/admin.py` implement the Faculty link and its admin registration.
Auth URLs and templates exist. The Faculty dashboard now receives its own
teaching assignments and evaluation cycles from PostgreSQL.

## Local development flow

Follow root `README.md` for the environment and PostgreSQL setup. Apply the
committed migrations before running the application:

```powershell
python manage.py check
python manage.py migrate
python manage.py test
python manage.py runserver
```

Document role creation/seeding steps for fictional demo users. Never commit passwords, `.env` files or live account data.

The root README includes the PostgreSQL `SELECT 1` check. The health endpoint
checks the web process only; normal application/login use needs PostgreSQL,
applied migrations and accounts. Local database tests also need a role with
CREATEDB, as described in setup.

## You are done when

- [x] User-model / role-storage decision is documented and compatible with Yash's work.
- [x] Login/logout and sessions work with Django password hashing.
- [x] Faculty, Assessment Committee and Administrator access restrictions work.
- [x] Fictional test accounts demonstrate correct routing; unauthorized routes are blocked.
- [x] Tests and README instructions are updated.

## Open coordination items

- Hadi + Yash: role representation, account/faculty link, migration dependencies.
- Hadi + Amina: route names and dashboards.
- Hadi + Giuseppe: settings changes and auth app registration.

**Current implementation status:** implemented and merged into main:

| Piece | Where |
| --- | --- |
| Login / logout (POST-only), 8-hour sessions, Django password hashing | `accounts/urls.py`, `config/settings.py` |
| Change password at `/accounts/password/change/` (header link; needs the old password, applies Django's password rules, signs out the account's other sessions) | `accounts/urls.py`, `accounts/templates/accounts/password_change_*.html` |
| Role constants and lookup | `accounts/roles.py` |
| `@role_required(...)` server-side guard (anonymous users go to login; wrong role gets 403) | `accounts/decorators.py` |
| `/` sends each user to the dashboard for their highest role | `accounts/views.py` |
| Placeholder dashboards and 403 page (Amina can restyle these) | `accounts/templates/` |
| `FacultyAccountLink` and `get_faculty_for_user()` (no name or email guessing; a missing link shows a safe 403 page) | `accounts/models.py`, `accounts/faculty_link.py` |
| Fictional demo users | `python manage.py seed_demo_users` |
| Administrator group gets Django-admin permissions for `auth`, `accounts`, `faculty`, `courses` after every `migrate` (Administrator users also need **Staff status**) | `accounts/permissions.py`, `accounts/apps.py` |
| 39 tests covering auth, roles, links, admin access and password change | `accounts/tests.py` |

`faculty.Faculty` remains the link target, with its original `id` preserved and
unknown last evaluation dates allowed. Yash owns domain schema changes; Hadi
owns account links and role behavior.
