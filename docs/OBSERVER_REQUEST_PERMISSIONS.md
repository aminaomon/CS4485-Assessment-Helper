# Observer request permissions (draft)

**Status:** Complete draft (Hadi). Hannah confirms the decisions in section 6.
Yash and Amina should review the states and actions before modeling or UI work.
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
- Current app: Evaluation Sign-Up lets Faculty pick up to three of their own
  sections. It is not saved yet.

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

## 3. States (proposed)

**Assessment (observer stage)**

| State | Meaning |
| --- | --- |
| `signed_up` | Observee submitted sign-up (course + up to three sections) |
| `candidates_ready` | System produced the candidate list (≤5 eligible faculty) |
| `requested` | A request is waiting for one candidate's answer |
| `observer_assigned` | A candidate accepted; one `ObserverAssignment` exists |
| `needs_ac` | No eligible candidates left, or a deadline passed, so the AC must act |
| `cancelled` | Assessment withdrawn before observation |

**Observer request**

| State | Meaning |
| --- | --- |
| `pending` | Sent, waiting for the candidate |
| `accepted` | Candidate agreed and became the assigned observer |
| `declined` | Candidate said no |
| `cancelled` | Withdrawn by the observee or the AC before an answer |
| `expired` | No answer by the response deadline |

**Proposed:** only one `pending` request per assessment at a time, and never
more than one `accepted`.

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
| Sign up (choose course + up to 3 own sections) | Observee | Cycle `active`, before `Semester.signup_deadline` | Assessment → `signed_up` |
| Edit sign-up | Observee | `signed_up` and before signup deadline | Updates sections |
| Generate candidate list | System (AC can re-run) | `signed_up` | → `candidates_ready`, or `needs_ac` if 0 eligible |
| Send request to a candidate | Observee (decision 1) | `candidates_ready`, no `pending` request, candidate in own list, candidate ≠ observee | Request `pending`, assessment → `requested` |
| Accept request | That requested candidate only | Request `pending` and not expired | Request `accepted`, create `ObserverAssignment`, assessment → `observer_assigned` |
| Decline request | That requested candidate only | Request `pending` | Request `declined`, assessment → `candidates_ready` (or `needs_ac` if none left) |
| Cancel own pending request | Observee | Request `pending` | Request `cancelled`, assessment → `candidates_ready` |
| Cancel any request | AC member | Request `pending` | Same as above |
| Reassign / replace observer | AC member only | `observer_assigned`, before observation happens | Old assignment ended; AC sends a new request or assigns directly (decision 6) |
| Assign observer directly (skip request) | AC member only | `candidates_ready` or `needs_ac` | Allowed (decision 6) |
| Withdraw assessment | Observee before `observer_assigned` (decision 9); AC any time before observation | See left | Assessment → `cancelled`, pending request `cancelled` |
| Expire unanswered request | System | 7 days without answer (decision 3) | Request `expired`, assessment → `candidates_ready` / `needs_ac` |
| Edit roles/accounts/faculty data | Administrator | Any time | Not a workflow action. Admin does **not** accept/send/cancel requests (decision 8) |

### 4.3 Always denied

- Acting on an assessment where you are not the observee, requested observer or
  assigned observer (unless AC), even by changing ids in the URL or form.
- Requesting yourself as observer, or someone not on the candidate list.
- Answering a request addressed to someone else.
- Accepting, declining or cancelling a request that is not `pending`.
- Any workflow action by a Faculty account with no `FacultyAccountLink`.
- Changes after the assessment is `cancelled`, or after the observation is
  recorded (later stage).

## 5. Status-dependent changes (summary)

| Moving into… | What changes |
| --- | --- |
| `requested` | Observee can no longer send another request, only cancel it. The candidate gains view + accept/decline |
| `observer_assigned` | Observee loses cancel/withdraw. Only the AC can reassign. The assigned observer gains access to the observee's section times |
| `declined` / `expired` / `cancelled` (request) | That candidate loses access to the assessment details |
| `needs_ac` | Only the AC can move the assessment forward |
| `cancelled` (assessment) | Read-only for everyone. AC/Admin can view history |

## 6. Decisions used in this matrix

Where the proposal and ER notes are silent, this draft uses the defaults below
so the matrix is complete and implementable now. Hannah confirms them with the
professor during review. Changing one only changes the listed rows.

| # | Question | Decision in this draft | Why |
| --- | --- | --- | --- |
| 1 | Who sends requests? | Observee picks from their five candidates | Matches "faculty signup and matching"; keeps the AC workload low |
| 2 | One request at a time or several? | One at a time | Avoids two people accepting; fits one `ObserverAssignment` |
| 3 | Response deadline | 7 days, then `expired` | Keeps the cycle moving before the observation deadline |
| 4 | Can the observee see who declined? | No, they only see "declined, pick another" | Protects colleagues' privacy |
| 5 | Fewer than five / zero eligible | Show whoever qualifies; zero goes to `needs_ac` | Proposal lists this edge case; the AC resolves it |
| 6 | Can the AC assign directly? | Yes, only from `candidates_ready` or `needs_ac` | Needed when requests keep failing |
| 7 | Change observer after assignment | AC only | Prevents the observee from shopping for observers |
| 8 | Administrator in the workflow | View only | ER: Administrator manages accounts and data, AC manages cycles |
| 9 | Observee withdraw after acceptance | No; ask the AC | Protects the observer's commitment |
| 10 | Candidate sees teaching details before accepting | Yes: course, section and meeting times only | They need the schedule to decide; nothing else |

## 7. Notes for implementation

**Yash (models):** an `ObserverRequest` record (assessment, candidate faculty,
status, sent/answered/expires timestamps, created_by). Also an Assessment
status field with the states in section 3. Constraints: at most one `pending`
and one `accepted` per assessment, and candidate ≠ observee.

**Hadi / Giuseppe (Workflow Authorization):** one check per action, for example
`can_send_request(user, assessment, candidate)`. Each check:
1. requires the right account role (`@role_required`),
2. resolves the user's Faculty record via `get_faculty_for_user()`,
3. checks their workflow role on that assessment/request,
4. checks the current state,
5. otherwise returns 403. Never rely on hiding buttons.

Each action gets tests for: allowed user + allowed state, wrong person,
wrong state, other roles, and logged-out users.

**Amina (UI):** show actions only when the check allows them, but the server
check is what enforces it.
