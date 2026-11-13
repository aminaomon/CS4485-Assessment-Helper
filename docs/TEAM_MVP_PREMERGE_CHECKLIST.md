# Assessment Helper — Team MVP Pre-Merge QA Checklist

**Branch to test:** `amina/mvp-completion-20261110`  
**Target:** `main`, only **after** every blocking defect is closed.  
**Environment:** Fictional data and local PostgreSQL only. Never test against a live university database.  
**Source of truth:** Sponsor's *process explanation* and the approved Figma survey/evaluation designs; see `docs/MVP_QA_HANDOFF.md`. Figma Make wording still requires human cross-check.

> One team member should coordinate the overall test run, but every team member must log into at least one role and record results. Mark tests **Pass**, **Fail**, **Blocked**, or **Not applicable** rather than assuming code coverage guarantees a correct screen.

## A. Setup — every tester

- [ ] Clone the repository or open the existing checkout in VS Code.
- [ ] Save local changes; run `git fetch origin`, then `git switch amina/mvp-completion-20261110` (or `git switch --track origin/amina/mvp-completion-20261110` if the branch is not local yet).
- [ ] Run `git pull --ff-only` and `git branch --show-current`; verify the name above. **Do not push or merge to `main`.**
- [ ] Activate a Python environment: PowerShell `.\.venv\Scripts\Activate.ps1`; install dependencies using `python -m pip install -r requirements.txt`.
- [ ] Keep the local `.env` and its credentials private. Configure PostgreSQL; if using Docker Desktop, run `docker compose up -d --wait db`. Never use `docker compose down -v` unless intentionally discarding test data.
- [ ] Run `python manage.py check`, `python manage.py makemigrations --check --dry-run`, and `python manage.py migrate`.
- [ ] For a **fresh fictional database only**, use `python manage.py seed_foundation`, `python manage.py seed_demo_users` (prompts for password), and `python manage.py seed_observer_demo`. **Repeated seed_demo_users resets demo passwords.**
- [ ] Run `python manage.py test --noinput`. Record the number of tests and failures.
- [ ] Start `python manage.py runserver`; open `http://127.0.0.1:8000/accounts/login/`. Confirm login works.
- [ ] Browser QA CI: inspect **Actions → Real browser MVP QA** on the branch. This is an additional Chromium test, not a replacement for visual comparison.

### Fictional logins

| Account | Use |
|---|---|
| `demo.faculty` | Observee signup, final selection, review, survey |
| `demo.faculty2` | An additional Faculty / Observer account |
| `demo.observer1` to `demo.observer5` | Observer candidates and responses |
| `demo.committee` | Assessment Committee controls, deadlines, matching, reports |
| `demo.admin` | User roles, faculty/course management, security and imports |

Use the password set by `seed_demo_users`. A user may need a *fresh* fictional cycle in the correct open semester to repeat the end-to-end workflow. Avoid mutating existing completed demo records as a workaround.

## B. Primary sponsor workflow — highest priority (P0)

- [ ] **AC:** Confirm the Fall 2026 fictional semester, correct evaluation cycles, deadlines and chosen observation template.
- [ ] **Observee:** Sign up for a teaching course; select **one, two, then up to three** actual class date/time options. Reject a fourth, a past date and a date not taught.
- [ ] **Observee:** Verify one enrollment per semester; reload, sign out, sign in and confirm dates persist.
- [ ] **AC:** Mark the signup **Candidates ready**; recommended observers must satisfy same department, same course level, semester observer-pool membership and actual conflict-free timetable.
- [ ] **AC:** Check the shortage alert with fewer than five recommendations and the empty state with zero. The system must never pad the list with ineligible faculty.
- [ ] **Observee:** Select **multiple** recommended observers and send invitations. Verify observer accounts receive them.
- [ ] **Observer 1:** Verify the three proposed times display as **separate selectable rows**. Choose a conflict-free date; select **Confirm availability**.
- [ ] **Observer 2:** Decline without having to pick a time. It must not require a radio selection.
- [ ] **Observee:** See pending, accepted and declined invitation states in **Responses to your invitations**; select **one accepted observer**.
- [ ] **Observer 2:** Confirm unselected offers are closed; they cannot accept again or submit the selected observer's report.
- [ ] **AC:** Confirm the observation is scheduled.
- [ ] **Selected observer:** Open **My Observations**, submit approved criterion ratings, required comments, optional PDF evidence and authenticated typed-name signature.
- [ ] **Observee:** Open the reflection; actual observer ratings/comments (not sample paragraphs) must display on evaluation review. Sign acknowledgment, even if disagreeing with ratings.
- [ ] **AC:** Verify the cycle is complete, both signature timestamps are saved, and all related views show the final status.
- [ ] **Both roles:** Complete post-observation surveys. Log out/in and confirm each submitted survey remains completed.
- [ ] **AC:** Confirm KPI counts move appropriately after a completed assessment, confirmed observer, survey and missed observation.

**Stop-ship failures:** No observer recommendation when valid candidates exist; wrong department/course level; time conflict accepted; more than one selected observer; missing signature accepted as complete; observer feedback replaced with sample text; survey responses disappear on logout; unauthorized account accesses another faculty's records.

## C. Faculty and Observer screens — visual and interaction checks

- [ ] Sidebar and top bar match established typography, spacing and colors.
- [ ] **Requests to observe** shows pending and accepted invitations **without** a contradictory "no active requests" message.
- [ ] Distinct time options each occupy one clickable bordered row, with untruncated date, time and location.
- [ ] Radio selection is obvious; keyboard Tab/Space navigation works; a checked option remains selected until submitted.
- [ ] Decline works even if no valid time exists. Confirm availability is disabled in that case with a clear reason.
- [ ] Accepted candidate is labeled **available, not yet selected**; confirmed observer appears under **My Observations**.
- [ ] Responses to own invitations show correct observee/candidate names and chosen time; buttons only appear in valid workflow states.
- [ ] Calendar can change month; highlighted course meetings correspond to the actual linked section; no stale date persists when switching courses.
- [ ] Survey modal opens, radio choices display, required answers validate, Submit closes/redirects appropriately, and reopening cannot duplicate a survey.
- [ ] Evaluation form/overview properly disabled until prerequisites are met; errors are close to the field/action that caused them.
- [ ] Profile, Change Password, Forgotten Password, Notifications and Help pages open without 404/500 errors.
- [ ] Observer can report an observation issue; supporting PDF upload is private and inaccessible to unrelated accounts.

## D. Committee dashboard and Reports — visual and metric QA (P1)

- [ ] KPI cards form **3 columns × 2 rows** on wider desktops, **2 columns** on medium screens, **1 column** on phones.
- [ ] Each KPI card has equal height and aligned title, large value, progress bar (rates only), and explanatory count/definition.
- [ ] Both **Overview** and **Reports** use the **same six KPI cards** and colors; switching semester changes both consistently.
- [ ] Participation = signups / due cycles. Verify displayed numerator and denominator against the faculty records.
- [ ] Observer utilization = **distinct confirmed** observers / signups; count changes after selection, not when a candidate merely accepts an invitation.
- [ ] Recommendation sufficiency = verified matches relative to five per course-linked signup; shortage labels are clear.
- [ ] Survey completion now counts both roles: surveys received ÷ surveys expected from completed evaluations (one observee + one per accepted observer), shown with separate observee/observer counts on the overview and Manage survey. **Confirm this definition with the sponsor.**
- [ ] Unmatched = assessments with no confirmed observer. Missing observations counts explicitly reported issues, **not** automatic overdue detection.
- [ ] Reports includes rank-level due/outstanding totals and outstanding-share progress bars.
- [ ] Reports explains formulas and flags **Eligibility accuracy: not measurable** without independent labeled test results; do not show fabricated accuracy.
- [ ] Export CSV works and contains the selected semester; no misleading truncated records.
- [ ] Tables scroll *inside* their containers on narrow screens rather than causing whole-page horizontal scroll.
- [ ] Deadline management edits save; reminder controls create recipient-specific in-app notifications.
- [ ] Editable evaluation template criteria appear on the Observer's form for the chosen semester.
- [ ] AC can identify and review evaluations with fewer than five observer matches.
- [ ] No nested-card overflow, overlapping KPI labels, giant white-space gaps, or inconsistent heading order.

## E. Administrator / security / data QA (P1)

- [ ] Admin can add/edit faculty, including rank, department, school and teaching history.
- [ ] Admin can view/edit courses and sections; imported course schedules preserve meeting dates/times.
- [ ] Accounts link to exactly one faculty record where applicable; role changes take effect.
- [ ] Faculty cannot access Committee/Admin routes; Committee cannot perform Admin-only actions.
- [ ] Faculty A cannot view/modify Faculty B's evaluation, signature, survey or private PDF uploads.
- [ ] An uninvited observer cannot accept a request or submit a report; final selection cannot be forged.
- [ ] Password reset email uses development backend, produces a valid reset link and does not reveal whether unknown accounts exist.
- [ ] Notifications are scoped to the signed-in user and idempotent (no duplicates for the same event).
- [ ] Logout invalidates the session; protected pages redirect to login.
- [ ] Bad document types and PDFs exceeding 10 MB are rejected, without exposing a storage URL publicly.
- [ ] CSV export avoids spreadsheet formula injection; test suspicious field values in a fictional database.
- [ ] Run `python manage.py send_evaluation_reminders` manually in a test database, with deadline dates configured. Real SMTP scheduling and institutional SSO are deferred from this local MVP.

## F. Responsive layout / browser matrix — every tester

Use Chrome or Edge DevTools (F12 → device toolbar) and record any overlap or clipped controls.

| Width | Must pass |
|---|---|
| 1440px desktop | Consistent 3×2 KPI layout, full navigation, aligned sections |
| ~1024px laptop/tablet | KPI grid reflows, no cramped controls, table overflow contained |
| ~768px tablet | Mobile nav is usable, modal fields visible, actions wrap cleanly |
| ~390px phone | One-column KPI cards, vertical observer times, no horizontal **page** scrolling |

- [ ] All buttons/links are operational, no dead navigation.
- [ ] Focus styles and labels are visible, forms work with keyboard only.
- [ ] Status pills do not contradict actions.
- [ ] Typography, borders, card gutters and buttons match the existing Figma-inspired design language.
- [ ] No errors in browser Console (F12) or Django terminal while navigating.

## G. Human approvals required before merging

- [ ] **Hannah / UX:** Compare the **exact 11 survey questions**, response choices and role-specific wording with the sponsor-approved Figma Make screens. The API currently cannot inspect that Make file; this is **not an automated pass**.
- [ ] **Committee / sponsor reviewer:** Approve the per-semester observer rating criteria and thresholds. Defaults are placeholders until explicitly approved.
- [ ] **Sponsor / team:** Agree on KPI definitions for survey completion (observee-only vs. both roles), missing observations, and eligibility accuracy.
- [ ] **Team:** Confirm whether the course data importer and manual faculty/department mapping are adequate for MVP; live university API and institutional SSO are intentionally deferred.
- [ ] **Team:** Decide how to handle real notification email delivery and scheduled reminders in a hosted environment.

## H. Suggested ownership and signoff

| Tester | Primary QA ownership | Evidence to attach |
|---|---|---|
| **Amina** | Cross-role walkthrough, final UI visual alignment, regression triage | Desktop/mobile screenshots and end-to-end pass record |
| **Hannah** | Faculty personas, sign-up/calendar, approved Figma questions, surveys | Figma-to-app comparison and survey answers retained after relogin |
| **Aastha** | Courses, real meeting dates, schedule conflicts, observer eligibility | Matching positive/negative cases and fixture details |
| **Yash** | Models/migrations, due cycles, KPI arithmetic, CSV/report records | SQL counts or saved query results reconciled to UI |
| **Hadi** | Authorization, account access, notifications, private uploads | Role-access matrix and rejection of unauthenticated requests |
| **Giuseppe** | Overall workflow, multi-invite selection, report/signatures, concurrency | State progression and only-one-selected-observer evidence |

Pair on the full workflow, then independently verify each assigned area. These are suggested owners, not a claim that tests have been completed.

## I. Defect reporting

Copy this for every failure:

```text
Issue ID:
Tester:
Branch / commit SHA:
Account / role:
Page URL:
Environment: Windows / Chrome or Edge / viewport width
Steps to reproduce:
Expected:
Actual:
Screenshot / console or server error:
Severity: P0 blocking | P1 before merge | P2 cosmetic
Status: Open | Fixed on branch | Retested/Pass
```

**Release gate:** No unresolved P0/P1 defects; all required sponsor behaviors demonstrated; current GitHub Actions Django/PostgreSQL and Chromium jobs green; Figma questionnaire and rating criteria approved; testers above signed off. Then create a reviewed PR to `main`. Do **not** merge before these gates.
