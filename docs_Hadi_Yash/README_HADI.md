# Hadi — Authentication & Authorization Handoff

**Project:** Assessment Helper  
**Sprint:** Week 6 (October 12–16, 2026)  
**Your assignment:** Django authentication, Faculty / Assessment Committee / Administrator roles, secured views and permission tests.

The foundation is Giuseppe's assignment; auth functionality belongs to Hadi.
Commands run from the repository root alongside `manage.py`. Project settings
are in `config/settings.py`; routes are in `config/urls.py`.

## Foundation now available

- One Django project with root `manage.py`, `config/` settings and ASGI/WSGI entrypoints.
- An installed `accounts` Django app.
- Environment-based PostgreSQL settings; [root README](../README.md) shows local setup.
- Other app placeholders, including `faculty`, `courses`, `evaluations` and `observations`.

Do not assume login pages, roles, custom models or protected views are already implemented just because the `accounts` folder exists.

## Critical first decision: user model and migrations

**Talk with Yash and Giuseppe before creating models or running initial migrations.** Decide between:

1. Django's built-in user model plus Groups/permissions and a separate Faculty-to-user relation, or
2. a custom `AUTH_USER_MODEL`, chosen **before** the initial user/auth migrations.

Confirm who implements a FacultyAccountLink or other account/faculty join, which
app owns it, and whether roles use Django Groups, new tables, or both. Avoid
duplicate account/role tables. If migrations already exist when you start,
inspect them before proposing user-model changes. Record the agreed decision
here, in [Yash's handoff](README_YASH.md), and in the root README.

**Written decision (follows ER Figure A3):** use the built-in `auth.User` with
no custom `AUTH_USER_MODEL`. The roles are Django Groups named `Faculty`,
`Assessment Committee` and `Administrator`; migration
`accounts/0002_create_role_groups` creates them. `accounts.FacultyAccountLink`
uses the account as its primary key and has a unique `faculty`, which gives a
1:0..1 link in both directions.

## Your actual implementation tasks

- Implement login, logout and session handling using Django's secure password features (avoid custom plaintext password logic).
- Establish the three access roles: **Faculty**, **Assessment Committee Member**, **Administrator**.
- Protect routes/views so a user cannot enter another role's pages merely by typing a URL.
- Coordinate with Amina so successful logins route to the corresponding dashboard; placeholder pages are acceptable during foundation sprint.
- Keep faculty-to-account identity mapping consistent with Yash's ER design.
- Test three fictional users, one per role, and test unauthorized access denial (not just UI visibility).

The Week 6 demo wants fictional users to log in and reach their appropriate view; complete pages are not necessary for this week's foundation integration.

## Where your code should go

- `accounts/` — your primary home for auth views, URLs, forms/services and any approved role mapping.
- `config/urls.py` — create `accounts/urls.py` and mount it here when ready; coordinate edits to avoid Git conflicts. Current routes are `/health/` and Django's default `/admin/` only.
- `faculty/` — coordinate account-to-faculty links with Yash; do not independently create competing models.
- `accounts/tests.py` — login/logout, role-based access, and session tests.

The apps live at the repository root; there is no `backend/` directory.
`accounts/views.py`, `accounts/models.py`, and `accounts/admin.py` are empty
extension points; forms, services, auth URLs and templates are not created yet.

## Local development flow

Follow root `README.md` for virtual environment, dependencies, `.env` and PostgreSQL setup. After the user-model decision is settled, coordinate migration order with Yash. Suggested checks:

```powershell
python manage.py check
# Database-backed tests only after the agreed initial migrations:
python manage.py test
python manage.py runserver
```

Document role creation/seeding steps for fictional demo users. Never commit passwords, `.env` files or live account data.

Before migrations, use the root README's app-registry and PostgreSQL `SELECT 1`
checks. When PostgreSQL is not available, its temporary WSGI startup command
can serve `/health/` without database access. Normal `runserver` checks migration
state and needs PostgreSQL; unapplied-migration warnings do not authorize
running migrations. `/admin/` is not usable before auth tables/accounts exist.

## You are done when

- [ ] User-model / role-storage decision is documented and compatible with Yash's work.
- [ ] Login/logout and sessions work with Django password hashing.
- [ ] Faculty, Assessment Committee and Administrator access restrictions work.
- [ ] Three fictional test accounts demonstrate correct routing; unauthorized routes are blocked.
- [ ] Tests and README instructions are updated.

## Open coordination items

- Hadi + Yash: role representation, account/faculty link, migration dependencies.
- Hadi + Amina: route names and dashboards.
- Hadi + Giuseppe: settings changes and auth app registration.

**Current implementation status:** Implemented on branch `hadi/auth-roles`:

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

`faculty.Faculty` was added with only the ER Figure A1 fields, because the link
depends on it. Yash owns it from here.
