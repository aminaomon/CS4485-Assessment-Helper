# Run the Faculty demo locally

On Yash's configured Windows laptop, the complete local setup is under
`C:\Users\yashb\Desktop\Assessment Helper`. The older OneDrive Desktop path
is a junction to the same folder. Use File Explorer on Windows; Finder is the
Mac equivalent. The bundled Python environment and PostgreSQL runtime are
Windows applications, so copying this folder to a Mac requires a new local
Python environment and PostgreSQL setup from the README.

## Start from File Explorer

1. Open the Assessment Helper folder on the Desktop.
2. Double-click `Start Faculty Demo.cmd` at the top level.
3. Wait for the 20 import tests and terminal demo to pass. The launcher opens
   the Faculty app in your default browser at
   <http://127.0.0.1:8768/dashboard/faculty/>.
4. Leave the terminal window open so you can show its results. The local app
   runs in its own Python process. A normal sign-in session expires
   after eight hours, so sign in again when needed.

You can also open Chrome or Edge yourself and type that address. The local
server and database use the configured local environment.

## Start from a terminal

In PowerShell:

```powershell
Set-Location 'C:\Users\yashb\Desktop\Assessment Helper'
& '.\Start Faculty Demo.cmd'
```

To run the checks and start the app without opening a browser:

```powershell
& '.\team-repository\scripts\Start Standalone Demo.ps1' -NoBrowser
```

The launcher reuses the configured local database and accounts. It does not
reset their passwords or reseed records. It starts the bundled local
PostgreSQL instance when needed and refuses a web port owned by another app.

## Sign in

1. Double-click `Demo\Copy Demo Password.cmd` to copy the existing local demo
   password. The helper does not print it or save another copy.
2. Enter `demo.faculty` on the sign-in page and paste the password with Ctrl+V.
3. Click **Sign In**. This account maps to fictional Taylor Morgan.

The same local demo password works for these seeded accounts:

| Username | What to show |
| --- | --- |
| `demo.faculty` | Taylor: current CS 3300 sections 001/003 and historical CS 4400 |
| `demo.faculty2` | Jordan: sections 002/003, shared 003, separate teaching history |
| `demo.unlinked` | Faculty profile not linked; use Return to sign in |
| `demo.committee` | Committee dashboard; the Faculty profile URL returns Access denied |

The password source is `team-repository\.env`, named
`ASSESSMENT_DEMO_PASSWORD`. Keep that file out of screen sharing and Git.
The copy helper uses the existing value. It does not change a credential.

## Present the browser demo

Keep `Demo\Professor Cheat Sheet.pdf` open. It contains the exact clicks,
spoken lines and code files to open in order. The same folder holds the final
Week 7 report and Presentation Guide.txt.

Show Home, Profile & teaching history, then Evaluation sign-up. Choose CS 3300
and an available class day, then submit. Show the saved course, day and signup
status after reloading. If a signup already exists, use its explicit edit
action while it is still signed up. Later workflow states keep the saved
signup read-only. Sign out and show Jordan's separate history and shared
section 003. Finish with the unlinked Faculty and committee denial screens.
Return to Taylor for questions.

The browser uses fictional data stored in PostgreSQL. Sign-up saves an
Assessment with a course and preferred day; it does not confirm an appointment.
Browser submissions persist. The terminal demonstration checks an explicit
edit inside a transaction and rolls it back. Automatic evaluation frequency
still needs agreed policy.

## Show the backend code

Open `team-repository` in your editor and find these components:

| Order | File | Explain |
| --- | --- | --- |
| 1 | [courses/models.py](../courses/models.py) | Semester, Course, Section, SectionMeeting and TeachingAssignment. |
| 2 | [import_coursebook_teaching.py](../courses/management/commands/import_coursebook_teaching.py) | Reviewed Faculty/catalog mappings, one-term import and transactional dry run. |
| 3 | [evaluations/services.py](../evaluations/services.py) | Enrollment and status checks; current_cycle_for_faculty supplies profile advice. |
| 4 | [accounts/views.py](../accounts/views.py) | _faculty_context scopes teaching/profile queries; faculty_evaluation_signup uses the enrollment service. |
| 5 | [courses/test_reviewed_teaching_import.py](../courses/test_reviewed_teaching_import.py) | Import, login, rendered history and account isolation. |
| 6 | [scripts/demo_faculty_management.py](../scripts/demo_faculty_management.py) | Repeatable combined checks and rollback proof. |

Say: "Django models define the database relationships. The import command
loads reviewed data into PostgreSQL. The cycle service and Faculty views
query those records and validate each selection on the server."

## Show actual SQL and database records

Start the app first, then double-click `Demo\Show Backend SQL.cmd`. It runs
[faculty_backend.sql](../scripts/faculty_backend.sql) against the configured
PostgreSQL database and prints the demo account links, teaching history,
meeting schedules, co-teachers, current cycles and stored constraints.
The queries run in a read-only transaction and end with ROLLBACK.

Say: "These are direct PostgreSQL query results from the same local database
used by the app. TeachingAssignment joins Faculty to semester sections;
SectionMeeting stores recurring schedules; EvaluationCycle stores status."

For a live SQL prompt, double-click `Demo\Open SQL Console.cmd`. This connection
defaults to read-only transactions. Useful psql commands are:

```text
\dt
\d teaching_assignment
\d evaluation_cycle
\i 'scripts/faculty_backend.sql'
\q
```

From a terminal at the Assessment Helper folder:

```powershell
& '.\Demo\Show Backend SQL.cmd'
& '.\Demo\Open SQL Console.cmd'
```

The SQL helpers use Django's existing local database configuration. They do
not print database passwords, password hashes, session tokens or API keys.
Normal login and browser requests use the application's usual local sessions.
The SQL console uses the developer's database role. Faculty access control is
enforced in the Django views and authorization checks shown in the browser demo.

## Run checks during questions

From `team-repository`:

```powershell
.\.venv\Scripts\python.exe scripts/demo_faculty_management.py
.\.venv\Scripts\python.exe manage.py test courses.test_reviewed_teaching_import --noinput
```

The earlier 169-test PostgreSQL suite passed on commit e9ecff9. See the
[current workflow handoff](WORKFLOW_OCT26_30.md) for the latest full-suite check.
The launcher reruns the 20 reviewed-import tests and the terminal demo each
time. The local environment file, virtual
environment, database and real exports stay outside Git.
