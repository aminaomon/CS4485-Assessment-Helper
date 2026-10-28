# Evaluation Enrollment Backend — Implementation Plan

**Branch:** `kerk/new-work` (from `main` at `55e0b75`)
**Deadline:** October 30, 2026, 1:00 PM
**Owners:** Giuseppe and Yash; Hadi for workflow authorization
**Status:** Implemented and validated; one commit per card on this branch only.

**October 28 requirement update:** Signup now selects a **course and one preferred
observation date**, using a month calendar. This supersedes the section-selection
requirements in the original plan below. Existing section selections remain as
historical data; new signups do not choose or write section selections. See the
current implementation handoff and revision notes in Sections 10–11.

Implementation uses the proposed defaults below: `due` and `active` cycles are
eligible; the existing cycle is authoritative for rank/history; aware signup
deadlines are inclusive. Candidate ranking and list generation remain deferred.
Committee actions use the committee account role without requiring a faculty
link. These assumptions do not change seeded data.

## 1. Goal and scope

Implement the backend required for a faculty member to enroll in an evaluation, persist that enrollment, track its initial workflow states, and store observer requests securely.

This plan covers these five Trello cards:

1. Implement Faculty Evaluation Eligibility Check
2. Implement Evaluation Enrollment Backend
3. Implement Evaluation Status Tracking
4. Implement Observer Request Records
5. Enforce Workflow Authorization Rules

**In scope:** eligibility decisions, `Assessment` persistence, section validation, controlled status transitions, `ObserverRequest` persistence, backend authorization, migrations, and automated tests.

**Out of scope:** redesigning the faculty profile or signup page, changing course imports, selecting five observer candidates, sending emails, building observer-request UI, scheduling observations, forms, signatures, and computing faculty evaluation frequency from rank/history **unless the team confirms that calculation is required here**.

Amina's signup layout stays intact. On successful form validation, its POST handler will call the new enrollment service instead of only setting `signup_submitted = True`.

## 2. Existing implementation

- `EvaluationCycle` represents a faculty member's evaluation cycle for a semester. Current cycle statuses: `due`, `active`, `complete`.
- `/dashboard/faculty/evaluation-signup/` already validates course selection, 1–3 sections, and teaching-assignment ownership, but does not persist an assessment.
- `FacultyAccountLink` and `get_faculty_for_user` associate signed-in faculty accounts with `Faculty` records.
- Existing role and ownership tests reject unrelated faculty, non-faculty roles, logged-out users, and unlinked faculty accounts.
- No `Assessment` or `ObserverRequest` model exists yet; `observations/models.py` is empty.
- `docs/OBSERVER_REQUEST_PERMISSIONS.md` is Hadi's draft source for role/state permissions.

Reuse these protections and data relationships rather than replacing them.

## 3. Decisions to confirm before implementation

**Rules adopted for this implementation:** The proposed defaults are used on
this branch; this records implementation assumptions, not additional team
approval. The rules are centralized in the services and authorization module.

| Decision | Proposed rule | Owner / action |
|---|---|---|
| Cycle eligibility | Current-semester cycle must be `due` or `active`; `complete` is blocked | **Confirm with Hadi/Yash:** Hadi's draft starts at `active`, but Taylor's seeded cycle is `due` |
| Rank/history | The existing `EvaluationCycle` is authoritative; this feature does not recalculate eligibility from rank/history | **Confirm with Yash:** Trello explicitly mentions level/history |
| Deadline | Signups and edits are allowed through `signup_deadline` (inclusive); no deadline means no date restriction | Confirm date/datetime field and timezone behavior |
| Duplicate policy | Exactly one `Assessment` per cycle; a second creation is rejected, but its selected sections can be edited while `signed_up` and before the deadline | Confirm whether cancelled enrollments may ever be reopened; no automatic re-enrollment in this scope |
| Permissions | Observee owns signup/edit; observer may respond to their request; Assessment Committee operations follow Hadi's matrix | **Confirm with Hadi:** committee accounts must not be required to have a `FacultyAccountLink` unless that is how current auth is designed |
| Candidate selection | Backend accepts a specific faculty ID; ranking/picking the five candidates belongs to a later feature | Confirmed scope assumption |

**Do not silently invent faculty-rank rules or change seeded data to make the demo pass.** If `due` is disallowed, update the test fixture or seed through an agreed migration instead.

## 4. Data model and invariants

### `Assessment` — `evaluations/models.py`

| Field | Purpose |
|---|---|
| `faculty` → `Faculty` | Observee; must equal `cycle.faculty` |
| `cycle` → `EvaluationCycle` | Unique / one assessment per cycle |
| `teaching_assignments` → `TeachingAssignment` (many-to-many) | Selected sections (1–3) |
| `status` | Starts at `signed_up`; uses a defined set of states |
| `created_at`, `updated_at` | Audit timestamps |

**Validation:** All 1–3 selected assignments must belong to the observee, belong to the same selected course, and match the cycle's semester. Do not rely on the dropdown or view validation alone; enforce this in the service. The assessment's selected course can be derived from the validated assignments rather than stored redundantly.

**Database:** Enforce one assessment per cycle with `OneToOneField` or an equivalent unique constraint. Enforce the assignment count/ownership/cross-table consistency in application code. Save the assessment and its many-to-many rows in one transaction.

### `ObserverRequest` — `observations/models.py`

| Field | Purpose |
|---|---|
| `assessment` → `Assessment` | Evaluation being observed |
| `candidate` → `Faculty` | Proposed observer; cannot equal assessment observee |
| `status` | `pending`, `accepted`, `declined`, `cancelled`, `expired` |
| `created_by` → user account | Account that initiated the request |
| `sent_at`, `answered_at`, `expires_at` | Lifecycle timestamps |

**Database:** Allow at most **one request with status `pending` or `accepted` combined** for an assessment (conditional unique constraint). Keep declined/cancelled/expired requests for history. Never change a request's assessment or candidate after creation. Validate the observee/candidate relationship in the service (it crosses tables).

## 5. Workflow and status rules

These are **assessment** states (separate from `EvaluationCycle.status` and `ObserverRequest.status`):

- `signed_up`: enrollment saved; sections may still be edited before the deadline.
- `candidates_ready`: an authorized operation has prepared the assessment for an observer request. Candidate-picking UI is not part of this work.
- `requested`: one observer request is pending.
- `observer_assigned`: an observer accepted.
- `needs_ac`: the Assessment Committee must resolve an observer-selection issue.
- `cancelled`: assessment ended before the observer stage completed; no new assessment is automatically created.

The next phases (`observation_scheduled`, `form_pending`, `signature_pending`, `complete`, `overdue`) are **reserved for later implementation**, not valid destinations in this feature.

| From | To | Trigger / guard |
|---|---|---|
| New | `signed_up` | Eligible faculty submits a valid first signup |
| `signed_up` | `candidates_ready` | Authorized committee/system action; not triggered by signup |
| `signed_up` | `cancelled` | Observee cancellation, subject to Hadi's permissions matrix |
| `candidates_ready` | `requested` | Authorized request creation; request is `pending` |
| `requested` | `observer_assigned` | That request is accepted |
| `requested` | `candidates_ready` | Pending request is declined/cancelled/expired; no active request remains |
| `candidates_ready` | `needs_ac` | Authorized committee/system escalation |

All other transitions are rejected until explicitly added. In particular, never jump directly from `signed_up` to `observer_assigned`, `complete`, or `overdue`. Keep status changes and corresponding observer-request changes in the **same database transaction** so the two records cannot disagree.

**Important:** The transitions above are a proposed initial contract; reconcile their actor permissions with `docs/OBSERVER_REQUEST_PERMISSIONS.md` before enabling those operations.

## 6. Implementation sequence — one commit per Trello card

### Commit 1 — Faculty eligibility check

**Card:** Implement Faculty Evaluation Eligibility Check
**Primary owners:** Yash, Giuseppe

Create a reusable eligibility service that accepts a faculty record and a reference date/time and returns a structured result (for example, `allowed`, `reason`, `cycle`). Determine the current semester from the application's existing semester logic; do not hardcode Fall 2026.

Rules:

| Situation | May create assessment? |
|---|---|
| Current-semester cycle is `due` or `active` and deadline is open | Yes, provisionally pending the `due` decision |
| Cycle is `complete` | No |
| No cycle for current semester | No |
| Signup deadline has passed | No |

Use the check on **both GET and POST**, and return a user-readable reason. A forged POST must not bypass eligibility. Keep authorization (who the current account is) separate from business eligibility (whether this faculty member's cycle can be enrolled).

**Tests / done when:** Eligible faculty may reach signup; complete/no-cycle/expired-deadline faculty are blocked on GET and direct POST, with a useful reason and no database changes.

### Commit 2 — Assessment model and enrollment persistence

**Card:** Implement Evaluation Enrollment Backend
**Primary owners:** Giuseppe, Yash

1. Add `Assessment` and its migration using the fields and constraints in Section 4.
2. Add one enrollment service to **create** an assessment or **edit** its selected assignments. Require the current user/authorized actor and enforce the eligibility result on the server.
3. The existing signup POST calls this service after its present form checks. On success, persist the assessment and selected assignments, then keep the page's existing success behavior.
4. A new assessment always begins at `signed_up`. Never create a second assessment for the cycle. Permit editing only if the existing assessment is still `signed_up` and the deadline remains open.
5. Validate missing course, zero or more than three sections, duplicate section IDs, another faculty member's section, mixed courses, incorrect semester, mismatched faculty/cycle, and unlinked faculty accounts.
6. Use `transaction.atomic()` and database uniqueness protection so duplicate/concurrent POSTs cannot create inconsistent rows. Catch uniqueness conflicts and return a useful error.

**Tests / done when:** Posting Taylor Morgan's own Fall 2026 section creates **one** assessment connected to Taylor, her cycle, and that assignment. Valid edits change that same row. Bad or repeated creations do not add rows or leave partial many-to-many changes. Jordan Lee's section is rejected.

### Commit 3 — Assessment status tracking

**Card:** Implement Evaluation Status Tracking
**Primary owners:** Yash, Giuseppe

Define assessment status choices and one status-transition service. It must verify the current state, allowed next state, and permitted actor; it must not accept arbitrary status values from a browser request. Implement the initial transition contract from Section 5 and tests for valid and invalid moves.

An assessment's state changes only through the transition service, including when observer-request actions are added in Commit 4. Future observation/form/signature/overdue transitions remain unimplemented.

**Tests / done when:** Allowed transitions succeed and are saved. Invalid jumps and stale-state updates are rejected without changing the saved record.

### Commit 4 — Observer request records

**Card:** Implement Observer Request Records
**Primary owners:** Yash, Giuseppe

1. Add `ObserverRequest` and its migration (Section 4), including a conditional unique constraint for active requests.
2. Add services for create/read/respond or cancel; creation requires `candidates_ready` and a valid candidate faculty record who is not the observee.
3. Start requests as `pending`. Permitted request transitions are `pending → accepted | declined | cancelled | expired`. Terminal requests cannot be edited into another status in this scope.
4. Synchronize the assessment state in the same transaction: creation sets `requested`; acceptance sets `observer_assigned`; decline/cancellation/expiry returns it to `candidates_ready` if there is no active request.
5. Keep prior declined/cancelled/expired request rows for an audit trail. Do not build a candidate picker, invitation email, or observer response UI.

**Tests / done when:** A request can be created, fetched, and updated while retaining its assessment/candidate associations. A self-request, second active request, mutation of immutable relationships, illegal transition, or unpermitted actor is rejected; assessment/request statuses remain consistent.

### Commit 5 — Workflow authorization audit and integration

**Card:** Enforce Workflow Authorization Rules
**Primary owners:** Hadi, Giuseppe

Centralize and verify permissions for **enroll**, **edit signup**, **transition assessment**, **create observer request**, and **respond/cancel observer request**, using Hadi's approved role/state matrix.

- Resolve Faculty accounts through `FacultyAccountLink` for faculty-only actions.
- Confirm that a faculty user may act only on their own assessment, or on a request addressed to them when responding as the candidate.
- Check Assessment Committee permissions separately; do not assume every committee account is linked to a Faculty row.
- Enforce both actor authorization and current workflow state inside the backend services, even if views already hide controls.
- Preserve existing redirects to login for anonymous users. Return HTTP 403 for authenticated unauthorized requests; show clear form errors for invalid input/ineligible cycles; handle duplicates and workflow conflicts without leaking another faculty member's data.
- Add direct endpoint and service-level tests so later UI screens cannot accidentally bypass the rules.

**Security must not be deferred until Commit 5:** Each earlier service must already reject unauthorized actions. This final commit consolidates policy and closes coverage gaps.

**Tests / done when:** Authorized observees and requested observers can perform only their allowed actions; other faculty, committee users acting outside their permissions, unlinked faculty, and logged-out users cannot perform protected actions. Existing Hadi authorization tests remain green.

## 7. Acceptance test matrix

| Scenario | Expected result |
|---|---|
| Eligible Taylor submits one owned section | One `Assessment`, status `signed_up` |
| Taylor edits owned sections while `signed_up` and before deadline | Same assessment updated; still one row |
| Taylor creates another assessment for the same cycle | Rejected; no duplicate |
| Taylor submits Jordan's section / mixed course / wrong semester | Rejected; no partial write |
| No cycle, `complete` cycle, or passed deadline | Cannot create assessment, including direct POST |
| Unlinked faculty, another faculty, or unauthorized role | Denied |
| Illegal assessment transition | Rejected; saved status unchanged |
| Valid request from `candidates_ready` | One `pending` request; assessment becomes `requested` |
| Another `pending` or `accepted` request exists | Second active request rejected |
| Observer accepts their pending request | Request `accepted`; assessment `observer_assigned` |
| Observer declines their pending request | Request `declined`; assessment back to `candidates_ready` |
| Request targets observee or wrong observer tries to respond | Rejected |
| Concurrent duplicate enrollment/request attempts | At most one assessment / one active request |

Use Django's existing test framework and database migrations. For concurrency-sensitive rules, rely on database uniqueness as the final guarantee; tests should validate those constraints where the test database supports them.

## 8. Demo and definition of done

1. Apply migrations and run the project test suite.
2. Sign in as `demo.faculty` and visit `/dashboard/faculty/evaluation-signup/`.
3. Submit one of Taylor Morgan's own Fall 2026 sections.
4. Verify exactly one assessment exists with the correct `Faculty`, `EvaluationCycle`, and selected `TeachingAssignment` relation(s), with status `signed_up`.
5. Edit that selection while permitted; verify the same assessment is updated.
6. Submit Jordan Lee's section, an invalid course/section combination, or an unauthorized request; verify a useful denial and no additional assessment.
7. In service tests, move the assessment to `candidates_ready`, create a valid observer request, and verify `pending → accepted` produces `observer_assigned` without duplicate active requests.

**Complete when:** All five Trello acceptance criteria are satisfied, new migrations are committed, relevant tests pass, existing signup/auth tests still pass, and no unapproved changes are made to the faculty profile, course import, or signup design.

## 9. Remaining dependencies and risks

- **Decision blockers:** `due` versus `active`, whether cycle generation already accounts for rank/history, and exact role permissions in Hadi's matrix.
- **Workflow dependency:** Observer-request transitions must agree with the assessment status model; they must not be implemented as independent status updates.
- **Deadline risk:** Prioritize eligibility + persistence + authorization tests first; keep candidate selection and downstream observation workflow explicitly out of scope.
- **Integration ownership:** Yash owns model coordination, Giuseppe owns enrollment/service integration, and Hadi validates permission rules. Coordinate migrations before merging to `main`.

## 10. Implementation handoff

All work stays on `kerk/new-work`; no merge or push to `main` is part of this
implementation. Existing profile and signup redesign work was preserved in a
named stash on `kerk/evaluation-enrollment`, outside these commits.

### Enrollment and eligibility

- `evaluation_eligibility(faculty, at=...)` returns `allowed`, `reason`, and
  `cycle`. An aware datetime supplies an exact reference instant; a date means
  midnight in `TIME_ZONE`. Production HTTP handlers always use the server clock.
- `enroll(user, course_id, preferred_date, assessment_id=None, at=None)` creates a
  new assessment. Supplying its ID explicitly edits the same assessment and
  changes its course/date; repeating creation or an identical edit is an error.
- The signup form uses numeric course IDs and a month calendar. GET shows the
  saved enrollment first; `?edit=1` explicitly opens the form to change course/day.
- A unique cycle relationship and a lock on the cycle serialize simultaneous
  signup attempts. Course/date validation happens before writes, and the save
  occurs in the same transaction as its workflow checks.

### Initial workflow and permissions

- `change_assessment_status(user, assessment, new_status, expected_status=...)`
  checks both the actor and the persisted status under a row lock. The committee
  may prepare candidates or escalate to `needs_ac`; the observee or committee
  may cancel from `signed_up`. Only the initial transition table is enabled.
- Request creation belongs to the observee. Only the requested faculty account
  can accept/decline; the observee or committee can cancel a pending request.
  Committee accounts do not need a `FacultyAccountLink`. Administrator accounts
  may audit records, but have no workflow mutation privilege from that role.
- Request-related assessment states cannot be changed through the public status
  service. Observer services update both records atomically, locking assessment
  before request. The conditional database constraint permits only one request
  whose status is either `pending` or `accepted` per assessment.
- The proposed seven-day response window is stored in `expires_at`. Acceptance
  at or after that instant is rejected. A trusted maintenance command expires
  due requests and returns assessments to `candidates_ready`:

  ```bash
  python manage.py expire_observer_requests
  ```

  Scheduling this command is an operational follow-up; no scheduler is installed.
- Requested/assigned observers may read their active requests and assessment
  status. Terminal requests remove that candidate's access. Observee history
  hides the candidate ID/name for declined requests; committee/admin audit
  access retains that information.

The plan's specific-faculty-ID contract is used for requests: existence and
non-self selection are validated, and the assessment must first be prepared by
the committee. Ranking, candidate-list generation/membership validation,
`ObserverAssignment`, direct committee assignment/reassignment, withdrawal from
later states, emails, and downstream observation workflow remain deferred.
This intentionally implements the initial transition table rather than every
future action in the draft permission matrix.

### HTTP integration

All endpoints require login and retain CSRF protection. Anonymous users redirect
to login; unauthorized authenticated accounts receive 403. Input/business-rule
errors return JSON with a useful `error` and HTTP 400; stale or invalid assessment
transitions return 409. Unknown record IDs return 404.

| Endpoint | Methods | Use |
|---|---|---|
| `/evaluations/eligibility/` | GET | Current faculty eligibility |
| `/evaluations/enroll/` | POST | Create or explicitly edit signup |
| `/evaluations/<assessment_id>/status/` | GET, POST | Authorized status read/change |
| `/evaluations/<assessment_id>/observer-requests/` | GET, POST | Authorized history/create |
| `/evaluations/observer-requests/<request_id>/` | GET, POST | Read/respond/cancel |

POST bodies are JSON objects. Enrollment accepts `course_id`, `preferred_date`, and
an optional `assessment_id` for an edit. Status changes require `status` and
`expected_status`. Request creation accepts `candidate_id`; responses accept
`status`. Actor IDs, client clocks, and client-provided workflow timestamps are
not used. Request assessment/candidate changes are rejected.

### Validation

Apply the `evaluations.0002_assessment` and `observations.0001_initial` migrations
with `python manage.py migrate`, then run `python manage.py test --noinput`.
Tests cover existing signup/auth behavior, eligibility/deadline boundaries,
selection ownership, atomic rollback, constraints, stale state, role and
record-level authorization, privacy, request expiry, and concurrent duplicate
enrollment/request attempts. Concurrency tests require row-lock support and
run on PostgreSQL; they are skipped on database engines without that support.

Validation on October 28, 2026: all **202 project tests passed** on an isolated
PostgreSQL 18 instance, including the real concurrency tests. `manage.py check`
reported no issues, and `makemigrations --check --dry-run` found no pending model
changes. Both migrations were applied successfully to a fresh demo database;
the existing fictional seeds then passed signup, same-row edit, foreign-section
denial, and pending-to-accepted observer workflow checks. The application's
configured database was left untouched because its local user cannot create
test databases and it may contain work from another branch.

## 11. Course and preferred-day revision

The current signup flow asks faculty to choose one owned current-semester course
and one preferred date. The small month calendar highlights dates derived from
that course's recurring teaching meetings. Past dates, dates outside the
semester, and nonmeeting dates cannot be selected. The server independently
validates the same rules, including deadline, faculty role, and ownership checks.
Courses without known upcoming meeting dates show a schedule-confirmation
message instead of inventing availability. This is a preferred date, not a
confirmed observation booking or a Google Calendar connection.

`Assessment.course` and `Assessment.preferred_date` persist the selection. The
new `evaluations.0003_assessment_course_assessment_preferred_date_and_more`
migration derives an existing course from historical assignments when it is
unambiguous, preserves the original enrollment and its historical associations,
and leaves its preferred date empty for the faculty member to choose explicitly.
New signups do not use the legacy `teaching_assignments` relationship. The API
rejects legacy `section_ids` payloads with a clear error. Eligibility responses
also include the faculty member's own course options and available dates.

After signup, the page shows **You're already signed up**, the saved course/day,
and the current status. **Edit course or day** opens a separate **Save changes**
form while permitted. Repeated creation and identical resubmission do not create
another record, update its audit timestamp, or display a new signup confirmation.

The displayed signup deadline now comes from `Semester.signup_deadline`, with
the application timezone and time of day, rather than `EvaluationCycle.due_date`.
No deadline is invented for the seeded data. To test deadlines in the running
preview, sign in as `demo.admin`, open `/admin/courses/semester/`, choose `26f`,
and set **Signup deadline** to a future date/time. A past deadline blocks signup
and edits, including direct POSTs. Clear it afterward to return to unrestricted
signup within the semester. The preview is on port 8001 and uses its own database.

Validation: **213 tests passed** on PostgreSQL, including duplicate/concurrent
requests, authorization, calendar meeting recurrence, invalid dates, legacy
record editing, deadlines, and observer workflows. The preview migration was
checked against its existing enrollment and preserved the original record and
historical selections. A real Chromium check passed date selection, month
navigation, course-change reset, saved-enrollment behavior, and the mobile layout
at 390px, with no JavaScript errors. The original database was left untouched
during this revision; Section 12 records its subsequent compatibility upgrade.
The `main` branch remains unchanged.

## 12. Upgrading the existing port-8000 database

The local database previously used by `kerk/evaluation-enrollment` had a
different `evaluations.0002_assessment` definition and an
`observations.0001_observer_request` migration. Switching code branches does not
switch or migrate PostgreSQL schemas. Running the new course/day code against
that database caused `column assessment.course_id does not exist` on port 8000.

The local database was backed up before applying migrations. Its course/date
fields are now present, and two idempotent compatibility migrations align the
older constraints with the current model:

- `evaluations.0004_reconcile_legacy_cycle_constraint` ensures a unique cycle,
  rather than only a unique faculty/cycle pair.
- `observations.0002_reconcile_legacy_request_schema` retains historical
  observee values, permits new requests to derive the observee from their
  assessment, requires the recorded creator, and enforces one pending-or-accepted
  request combined. Conflicting records require review instead of being deleted
  or assigned invented audit information.

For another database created by that older branch, take a backup first and run:

```bash
python manage.py migrate --fake-initial
python manage.py migrate --check
```

`--fake-initial` adopts the existing observer-request table; the subsequent
compatibility migration performs the schema changes. Fresh databases continue
to use ordinary `python manage.py migrate`.

The upgrade was rehearsed against a private clone of the actual backup. The
original enrollment and its section history were preserved, and a new observer
request could be created and accepted on the upgraded clone. Both the signup
page and calendar edit page on port 8000 were verified over authenticated HTTP.
Five regression tests cover the old constraints, idempotence, preserved history,
and refusal to silently change conflicting records. The full project suite now
passes all **218 tests**, and the upgraded local database has no pending
migrations or model changes.

## 13. UI reference integration

The supplied `src.zip` contains a React prototype. Its calendar, selected-option
sidebar, status cards, progress indicators, and request-review dialogs are
adapted into the existing Django frontend. The prototype's sample faculty,
courses, dates, deadlines, observers, role switcher, and local-only workflow
state are not imported into the application.

The signup page retains the approved single preferred day. Its month grid marks
the authenticated faculty member's available course dates; the detail panel
shows meeting times, locations, and timezones from their linked teaching data.
Unknown data is labelled as unconfirmed. The sidebar reflects the actual
selection, supports removing it, and submits through the existing enrollment
service. Deadlines and duplicate protection remain server-enforced.

Faculty Home now derives its badge, course/day summary, next action, and observer
details from the persisted cycle, assessment, and accepted request. A saved
enrollment is no longer presented as a new signup. Legacy enrollments without
a preferred date are prompted to choose one rather than claiming a date exists.

`/dashboard/faculty/observation-requests/` displays active invitations addressed
to the current faculty account and the status/history of their own evaluation.
Review dialogs use the real faculty, course, preferred day, and response deadline.
Accept, decline, and cancellation forms POST to an authenticated, CSRF-protected
handler that calls `update_observer_request`; the server rechecks actor and
state permissions, expiry, and immutable relationships. Declined candidate
identities stay redacted from the observee's history, and candidates lose detail
access after declining. Empty lists render empty states without fabricated rows.

The new shared faculty shell keeps navigation consistent across signup, Home,
and observation requests, including mobile navigation. Profile/password pages
gain the working observation-requests link. This initial faculty-only scope was
subsequently expanded to the full frontend in Section 14.

Validation includes database-driven UI and authorization regression tests,
unchanged migration checks, and real Chromium checks on port 8000 for the status
dialog, Escape-key dismissal, inbox, calendar selection, meeting previews,
selected-day sidebar, removal, mobile width, and JavaScript errors. Browser
checks do not submit changes to the user's enrollment or requests.

## 14. Full frontend integration

The requested scope now includes all application screens in the supplied UI
reference. The existing Django application serves the layouts and persists
supported operations; no prototype record lists, client-side accounts, role
switchers, fixed deadlines, or arbitrary workflow-state controls are imported.

- **Faculty:** Home, calendar signup, saved-enrollment editing, observation
  invitations and history, profile/teaching history, cycle-detail dialogs, help,
  evaluation-form and acknowledgment layouts.
- **Committee:** Live semester selection, enrollment/progress counts, cycle
  records and editing, authorized initial status transitions, observer request
  oversight/cancellation, CSV reports, and persistent survey-question editing.
  Committee access does not require a faculty-account link.
- **Administration:** Live directory and metrics, faculty search/filter/detail
  views and editing, explicit account-to-faculty linking, historical teaching
  details, user/role management with password hashing and lockout protection,
  course catalog/detail/editing, and recorded import-source coverage.
- **Accounts:** Django authentication, role-aware navigation, password change
  and confirmation, token-based password recovery, invalid/expired-link states,
  access denied, and faculty-not-linked screens. Password-reset templates are
  namespaced under `accounts/` to avoid Django admin template overrides.

Evaluation-form and acknowledgment screens reflect the current backend's actual
readiness. They are read-only while post-observation records are not implemented;
forged submissions return 409 without changing the assessment. This frontend
does not invent observation completion, evaluation narratives, signatures, or
completed reports. Candidate ranking, confirmed scheduling, and multi-option
availability retain their existing scope boundaries.

The additive `evaluations.0005_surveyconfiguration` migration stores approved
questions per semester and the account that last updated them. It was applied
to the running local database. Questions start unconfigured until a committee
member saves them; there are no fabricated approved defaults.

Password recovery uses Django's standard tokens and configured email backend.
Local debug mode defaults to the console mail backend; production delivery is
configured through `DJANGO_EMAIL_BACKEND`, `EMAIL_HOST`, `EMAIL_PORT`,
`EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, and
`DEFAULT_FROM_EMAIL`. No recovery emails were sent by live browser verification;
email-flow tests use the in-memory test backend.

Validation: **249 project tests passed**, including role restrictions, account
and faculty writes, preserved links, survey persistence, reports, secure recovery,
and unavailable-workflow guards. The live browser check covers 32 screens and
role routes at desktop and mobile widths. Migration/model checks pass. Browser
checks use temporary sessions and do not submit business-record changes. All
commits remain on `kerk/new-work`; `main` is unchanged.
