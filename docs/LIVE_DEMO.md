# Week 6 live demo

Use the existing fictional local database to show the tables, co-teaching,
account ownership and import rollback. The demo does not collect live course
data or keep import changes.

## Prepare once

Follow the [README setup](../README.md#setup), activate your environment and
run these commands from the repository root:

```text
python manage.py migrate
python manage.py seed_demo_users
python manage.py seed_foundation
```

The login seed asks you to choose a local demo password. It resets the fictional
accounts when repeated, so skip both seeds if this database is already ready.
Keep your password and ignored `.env` private. The seed's semester windows and
evaluation due dates are fictional.

## Show the browser

Start `python manage.py runserver` and open
<http://127.0.0.1:8000/accounts/login/>. Use your local demo password.

1. Sign in as `demo.faculty`. Taylor Morgan sees CS 3300 sections 001 and 003,
   historical CS 4400 and an evaluation cycle.
2. Log out and sign in as `demo.faculty2`. Jordan Lee sees sections 002 and 003.
   Taylor's CS 4400 history is absent because the view filters by the account's
   explicit Faculty link.
3. Optionally sign in as `demo.admin`, open `/admin/` and inspect Courses,
   Sections and Teaching assignments. Section 003 has two teaching links.
   The committee and administrator dashboard pages are still shells.

Hadi owns authentication and account links. The database work reuses that
identity when retrieving the signed-in person's teaching records.

## Show the database and rollback

From the repository root, run this in a second terminal. It uses your
configured local database and locates the committed fixture automatically:

```text
python scripts/demo_foundation.py
```

On Windows, you can call the virtual environment directly:

```powershell
& .\.venv\Scripts\python.exe scripts/demo_foundation.py
```

The script shows:

- Applied migrations and counts for all seven domain models.
- The actual account-to-Faculty IDs, each person's teaching assignments and
  the co-taught section.
- Aastha's committed three-section fixture passed through the import service:
  two courses, three sections, three teaching links and six meetings. These
  are processed batch counts; the complete seed has four sections, five links
  and eight meetings.
- A deliberately rejected batch. Both CS 3300 source rows receive the same
  temporary title, then section 001 incorrectly names Jordan as its instructor.
  The script confirms a title update ran before the instructor conflict and
  that the entire failed batch rolled back.
- Full row-and-field comparisons for Faculty, Semester, Course, Section,
  SectionMeeting, TeachingAssignment and EvaluationCycle, plus the account-link
  IDs. A final `PASS` means the outer rollback also restored the original values.

The script requires the existing fictional seed and blocks inserts before
execution, avoiding PostgreSQL sequence changes on an incomplete dataset.
It does not reseed, change accounts or print passwords, session data or database
credentials. A missing seed or pending migration stops the demo with instructions.

The current integrated suite contains 98 tests. The foundation change added
55 model, import and demo tests; the suite also includes Hadi's authentication
coverage and Aastha's four original provider tests. This command is a focused
demonstration, not a rerun of the full suite.

The planned collection method is scraping. This demo uses local JSON and
does not establish that scraper output or real-source coverage is complete.
See [the team handoff](TEAM_HANDOFF.md) for source mappings and later workflow work.
