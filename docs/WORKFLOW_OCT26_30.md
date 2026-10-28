# Evaluation workflow handoff for October 26 to 30

The enrollment, eligibility, status and observer-request backend runs against
PostgreSQL. This update builds on the shared implementation and retains the latest main-branch audit fixes.
It fixes workflow recovery, request history protection and committee reporting.

## Assigned work

| Trello task shared with Giuseppe | Result |
| --- | --- |
| Implement Evaluation Enrollment Backend | Verified the existing course and preferred-day signup, explicit edits, duplicate protection and transaction locks. Faculty can select only their own current-semester course on a meeting day. |
| Implement Faculty Evaluation Eligibility Check | Verified the existing current-cycle, completion, recent-history and inclusive signup-deadline checks, including forged requests. |
| Implement Evaluation Status Tracking | Fixed overdue recovery and committee-review recovery; made the command use the same permissions and transition checks as HTTP; corrected committee totals and next-action links. |
| Implement Observer Request Records | Protected the original creator, send time and deadline from model-save changes; rejected responses dated before sending; verified response, expiration and request-history behavior. |

The first two features were already in main. They were checked as part of this
work; they are not new implementations in this branch.

## Workflow fixes

An ordinary Committee account can resume an overdue assessment at
`observation_scheduled`, `form_pending` or `signature_pending`. Previously,
resuming at signature pending required both Committee membership and ownership
of that assessment. Recovery preserves the accepted observer request.

Committee review (`needs_ac`) can return to `candidates_ready` or be cancelled
by the Committee. The cycle page exposes the recovery action. Faculty owners
cannot resolve Committee review themselves.

The status command now requires an actor and the expected saved status:

```text
python manage.py set_evaluation_status --cycle-id 1 --actor demo.committee --expected-status observer_assigned --status observation_scheduled
```

Use an actual local cycle ID. This example requires an accepted request and an
assessment currently at `observer_assigned`. Invalid jumps, wrong roles and
stale status values fail without changing the record. Observer request states
must be changed through request actions.

Committee counts include completed Assessments and completed cycles. Completed
and cancelled assessments stay out of the active count. Both missed signup and
saved workflow overdue states appear in the overdue count. These views do not
rewrite cycle status or faculty evaluation history.

## Demo

1. Set up the environment and migrations using the repository README. Run
   `python manage.py seed_demo_users` and choose a local password, then run
   `python manage.py seed_foundation`.
2. Sign in as `demo.faculty`. Open Evaluation sign-up, choose the fictional
   CS 3300 course and an available future class day, then submit.
3. Show the saved course, day and Sign-up complete status. Reload the page and
   show that the signup remains saved and can be edited explicitly.
4. Sign in as `demo.committee`. Open Manage cycles and mark that assessment's
   candidates ready, then flag it for review. Use Return to candidates
   to return to candidates ready.
5. The existing observer-request API can create a request from the owner account.
   Sign in as the addressed Faculty user to accept or decline. Use the test suite
   to demonstrate duplicate prevention, wrong-user denial and stale response
   handling without manually changing database rows.

API routes are defined in `evaluations/urls.py`:

| Route | Purpose |
| --- | --- |
| `GET /evaluations/eligibility/` | Signed-in Faculty eligibility and available course dates |
| `POST /evaluations/enroll/` | Save a signup or explicitly edit one |
| `GET/POST /evaluations/<assessment_id>/status/` | Read status or apply an authorized transition |
| `GET/POST /evaluations/<assessment_id>/observer-requests/` | Read request history or send a request |
| `GET/POST /evaluations/observer-requests/<request_id>/` | Read or answer a request |

## Verification

Run these from the repository root with the virtual environment active:

```text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
```

Tests cover enrollment ownership and date validation, deadline boundaries,
duplicate enrollment, PostgreSQL concurrency, legacy-schema reconciliation,
request permissions and history, valid status transitions and committee counts.
All 317 tests passed on October 28 using Python 3.12, Django 5.2.18 and
PostgreSQL 16.15. System checks passed and no migration drift was found.
No schema migration is needed for this update.

## Limits that affect the team demo

Form and review pages still provide guidance. They do not save evaluation
answers or capture signatures. A status change alone is not evidence that a
form was submitted or signed. Notification email and an eligible-candidate
selection engine are outside this update. The request service rejects self
requests but does not verify membership in a generated candidate list.

The current code retains the permissions document's seven-day request expiry.
The older process material says 48 hours; the team must reconcile that policy.
Eligibility retains the current cycle and recent-history rules. Rank-specific
frequency changes need a confirmed team rule. The Figma reference could not be
opened through the connected account, so visual parity with it is unverified.
