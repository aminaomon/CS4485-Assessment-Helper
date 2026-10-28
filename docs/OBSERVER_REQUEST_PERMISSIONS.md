# Observer request permissions

**Status:** Complete draft (Hadi).
**Trello:** Observer Request Permissions → feeds Workflow Authorization.

This is the permission matrix for the observer-request stage: what each person
may view or do, and in which workflow state. Rules marked **Proposed** are not
in the proposal or ER notes. Each uses the default in
[Decisions](#6-decisions-used-in-this-matrix), so the matrix is complete as written.

## 1. Sources

- Project proposal: Observer/Observee are workflows, not account types.
  Observer eligibility is same school, relevant course level, taught within two
  years. When more than five faculty qualify, five are picked at random. Edge
  cases include fewer than five eligible, unavailable options, and level or
  role changes.
- ER notes: "Up to five candidates lead to one selected observer."
  `ObserverAssignment` allows one observer per assessment. The AC manages
  evaluation cycles. Administrators manage accounts, faculty and course data.
  Observer selection, request handling and appointment changes are listed as
  open team decisions.
- Current app: `EvaluationCycle.status` holds the real workflow statuses
  (`signup_due`, `signup_complete`, `observer_requested`, `scheduled`,
  `form_pending`, `signature_pending`, `complete`, `overdue`). Evaluation
  Sign-Up saves up to three of the faculty member's own sections and moves the
  cycle from `signup_due` to `signup_complete`; a second sign-up is denied.

## 2. Who is involved

Everyone signs in with the existing roles (Faculty, Assessment Committee,
Administrator). The workflow roles below come from the assessment, not from
the account.

| Workflow role | Who | Derived from |
| --- | --- | --- |
| **Observee** | Faculty member being evaluated | Owner of the Assessment (its TeachingAssignment's faculty) |
| **Candidate** | One of up to five eligible faculty | Listed in the assessment's candidate list |
| **Requested observer** | Candidate who has a request waiting for them | Pending request addressed to them |
| **Assigned observer** | Candidate who accepted | `ObserverAssignment` for the assessment |
| **AC member** | Assessment Committee role | Account role |
| **Administrator** | Administrator role | Account role |
| **Other faculty** | Any Faculty user not in this assessment | Account role only |

An account resolves to a Faculty record only through `FacultyAccountLink`
(`get_faculty_for_user`). Every workflow check below starts from that record.

## 3. States

**Evaluation cycle status** (already in the app, `EvaluationCycle.status`).
This matrix covers the observer-request part of this flow:

| Status | Meaning for observer requests |
| --- | --- |
| `signup_due` | Sign-up is open. No requests yet |
| `signup_complete` | Sign-up saved. Candidate list (≤5 eligible faculty) is available, and the observee may send a request |
| `observer_requested` | A request is pending, **or** one was accepted and the observation time is being confirmed |
| `scheduled` | Observer assigned and time confirmed. Observer-request stage is over |
| `form_pending`, `signature_pending`, `complete` | Later stages. No observer-request actions |
| `overdue` | A deadline passed. Faculty actions are frozen; only the AC can act |

**Observer request status** (new; one record per request sent):

| Status | Meaning |
| --- | --- |
| `pending` | Sent, waiting for the candidate |
| `accepted` | Candidate agreed and became the assigned observer |
| `declined` | Candidate said no |
| `cancelled` | Withdrawn by the observee or the AC before an answer |
| `expired` | No answer by the response deadline |

**Needs AC** is a condition, not a status: the cycle is `signup_complete` and
no eligible candidates are left. The AC dashboard flags it; only the AC can move
it forward.

Rules: only one `pending` request per cycle at a time, and never more than one
`accepted`.

## 4. Permission matrix

Legend: ✅ allowed · 👁 view only · — denied (server returns 403).
"Own" means the assessment where the user is the observee.

### 4.1 Viewing

| What | Observee | Requested observer | Assigned observer | Other faculty | AC member | Admin |
| --- | --- | --- | --- | --- | --- | --- |
| Own assessment status | 👁 own | — | — | — | 👁 all | 👁 all |
| Candidate list | 👁 own (**Proposed**: names only, no eligibility details) | — | — | — | 👁 all | 👁 all |
| A request sent to me | — | 👁 | 👁 | — | 👁 all | 👁 all |
| Observee's selected sections and meeting times | 👁 own | 👁 | 👁 | — | 👁 all | 👁 all |
| Who declined | — (decision 4) | — | — | — | 👁 all | 👁 all |
| Request history/audit | 👁 own | — | — | — | 👁 all | 👁 all |

### 4.2 Actions and the states that allow them

| Action | Who | Allowed when | Result |
| --- | --- | --- | --- |
| Sign up (course + up to 3 own sections) | Observee | `signup_due` | Cycle → `signup_complete` (**implemented**) |
| Sign up again | — | Never: denied once `signup_complete` | Withdraw first (below), then sign up again (**implemented**) |
| Generate candidate list | System (AC can re-run) | `signup_complete` | Candidates listed, or "needs AC" if none |
| Send request to a candidate | Observee (decision 1) | `signup_complete`, no `pending` request, candidate on own list, candidate ≠ observee | Request `pending`, cycle → `observer_requested` |
| Accept request | That requested candidate only | Request `pending`, cycle `observer_requested`, not expired | Request `accepted`; candidate becomes the assigned observer; cycle stays `observer_requested` until the time is confirmed |
| Decline request | That requested candidate only | Request `pending` | Request `declined`, cycle → `signup_complete` (needs AC if no candidates left) |
| Cancel own pending request | Observee | Request `pending` | Request `cancelled`, cycle → `signup_complete` |
| Cancel any pending request | AC member | Request `pending` | Same as above |
| Confirm observation time | Assigned observer + observee (appointment process) | Request `accepted`, cycle `observer_requested` | Cycle → `scheduled` |
| Reassign / replace observer | AC member only | `observer_requested` with an accepted request, or `scheduled` | Old assignment ended; AC sends a new request or assigns directly (decision 6) |
| Assign observer directly (skip request) | AC member only | `signup_complete` (including needs AC) or `overdue` | Assigned observer set, cycle → `observer_requested` (decision 6) |
| Withdraw sign-up | Observee while `signup_complete`, or `observer_requested` with only a pending request (decision 9); AC any time before `scheduled` | See left | Sign-up cleared, pending request `cancelled`, cycle → `signup_due` |
| Expire unanswered request | System | 7 days without answer (decision 3) | Request `expired`, cycle → `signup_complete` (needs AC if none left) |
| Any action while `overdue` | AC member only | `overdue` | AC decides the next status; faculty actions are denied |
| Edit roles/accounts/faculty data | Administrator | Any time | Not a workflow action. Admin does **not** send/accept/cancel requests (decision 8) |

### 4.3 Always denied

- Acting on an assessment where you are not the observee, requested observer or
  assigned observer (unless AC), even by changing ids in the URL or form.
- Requesting yourself as observer, or someone not on the candidate list.
- Answering a request addressed to someone else.
- Accepting, declining or cancelling a request that is not `pending`.
- Any workflow action by a Faculty account with no `FacultyAccountLink`.
- Any observer-request action once the cycle is `scheduled`, `form_pending`,
  `signature_pending` or `complete`, except AC reassignment while `scheduled`.
- Any faculty action while the cycle is `overdue`.

## 5. Status-dependent changes (summary)

| Moving into… | What changes |
| --- | --- |
| `signup_complete` | Sign-up locked (no second sign-up). Observee can see candidates and send one request, or withdraw |
| `observer_requested` (pending) | Observee can't send another request, only cancel it. The requested candidate gains view + accept/decline |
| `observer_requested` (accepted) | Observee loses cancel/withdraw. Only the AC can reassign. The assigned observer sees the observee's section times |
| `declined` / `expired` / `cancelled` (request) | That candidate loses access to the assessment details. Cycle returns to `signup_complete` |
| `scheduled` | Observer-request stage over. Only the AC can reassign |
| `overdue` | Faculty actions frozen. Only the AC can act |

## 6. Decisions used in this matrix

Where the proposal and ER notes are silent, this draft uses the defaults below
so the matrix is complete and implementable. If the team or professor decides
differently, only the rows that reference that decision change.

| # | Question | Decision in this draft | Why |
| --- | --- | --- | --- |
| 1 | Who sends requests? | Observee picks from their five candidates | Matches "faculty signup and matching"; keeps the AC workload low |
| 2 | One request at a time or several? | One at a time | Avoids two people accepting; fits one `ObserverAssignment` |
| 3 | Response deadline | 7 days, then `expired` | Keeps the cycle moving before the observation deadline |
| 4 | Can the observee see who declined? | No, they only see "declined, pick another" | Protects colleagues' privacy |
| 5 | Fewer than five / zero eligible | Show whoever qualifies; zero is flagged "needs AC" | Proposal lists this edge case; the AC resolves it |
| 6 | Can the AC assign directly? | Yes, from `signup_complete` (including needs AC) or `overdue` | Needed when requests keep failing |
| 7 | Change observer after assignment | AC only | Prevents the observee from shopping for observers |
| 8 | Administrator in the workflow | View only | ER: Administrator manages accounts and data, AC manages cycles |
| 9 | Observee withdraw after acceptance | No; ask the AC. Before acceptance, withdrawing returns the cycle to `signup_due` | Protects the observer's commitment; matches "no second sign-up" |
| 10 | Candidate sees teaching details before accepting | Yes: course, section and meeting times only | They need the schedule to decide; nothing else |

## 7. Notes for implementation

**Models:** the cycle statuses already exist (`EvaluationCycle.status`). Still
needed: an `ObserverRequest` record (evaluation cycle, candidate faculty, status
from section 3, sent/answered/expires timestamps, created_by). Constraints: at
most one `pending` and one `accepted` per cycle, and candidate ≠ observee.

**Hadi / Giuseppe (Workflow Authorization):** one check per action in
`accounts/workflow.py`, following the sign-up check already there
(`check_signup_allowed`), for example `check_send_request(user, cycle, candidate)`.
Each check:
1. requires the right account role (`@role_required`),
2. resolves the user's Faculty record via `get_faculty_for_user()`,
3. checks their workflow role on that assessment/request,
4. checks the current state,
5. otherwise returns 403. Never rely on hiding buttons.

Each action gets tests for: allowed user + allowed state, wrong person,
wrong state, other roles, and logged-out users.

**Amina (UI):** show actions only when the check allows them, but the server
check is what enforces it.
