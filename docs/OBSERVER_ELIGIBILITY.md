# Observer eligibility

`observations/eligibility.py` builds an academic candidate pool from saved Faculty,
Course and TeachingAssignment records. It returns every qualifying person in the
pool supplied by the caller, together with exclusion and review reasons. It does
not write to the database.

## Current sprint contract

The November 2-6 cards name same-school matching, course-level eligibility and a
two-year teaching-history rule. This implementation makes that contract explicit:

- The observee's Faculty record and selected Course must have the same known
  school. A candidate's Faculty record and qualifying historical Course must also
  match that school. Whitespace and case are normalized; names are not inferred
  from a department or subject prefix.
- A qualifying TeachingAssignment must point to a Course with the same reviewed
  `course_level` as the selected Course. Missing or zero levels require review.
  The matcher never calculates a level from the course number.
- The assignment's Semester must overlap the inclusive window from two calendar
  years before `as_of` through `as_of`. A term that starts in the future does not
  qualify. On February 29, the cutoff in a non-leap year is February 28. Semester
  overlap is the available evidence; it does not establish continuous employment
  or exact personal teaching dates.
- The observee is excluded. Multiple qualifying assignments produce one candidate
  decision with the qualifying assignment IDs as evidence.

The organization rule is a required `EligibilityPolicy` argument. Use
`EligibilityPolicy(organization="school")` for the current sprint contract.
`organization="department"` supports the alternative wording in the revised Q&A;
it is never selected automatically. The older source conflict remains a team and
client policy question. This implementation does not establish joint approval.

## Calling the service

```python
from datetime import date

from observations.eligibility import (
    EligibilityPolicy,
    assess_observer_eligibility,
)

# Resolve these saved records and the reviewed observer pool in the calling layer.
result = assess_observer_eligibility(
    observee,
    selected_course,
    reviewed_candidate_pool,
    as_of=date(2026, 11, 4),
    policy=EligibilityPolicy(organization="school"),
)
academic_candidate_ids = result.eligible_ids
review_decisions = result.review_required
```

The caller supplies saved Faculty objects, including an empty pool when
appropriate. The service refreshes persisted metadata, removes duplicate Faculty
IDs and preserves first-seen order. Passing every Faculty record is a population
decision for the calling workflow, not a default in this service.

Each decision has a `faculty_id`, `status`, `reasons`,
`evidence_assignment_ids` and `schedule_status`. The status is `eligible`,
`ineligible` or `review_required`. Known disqualifying facts produce an exclusion;
missing evidence that could change the decision requires review. A proven
qualifying assignment can establish eligibility even when other history rows are
incomplete. The result also exposes `eligible`, `ineligible`, `review_required`
and `eligible_ids` properties.

## Integration with the rest of matching

`schedule_status` is `not_checked`. Academic eligibility alone cannot establish
availability or permission to send an invitation. The calling workflow must
resolve proposed observation slots against saved meetings and verify observer-pool
membership, current permissions and invitation rules.

The full pool can contain zero, fewer than five or more than five people. Giuseppe's
selection work can consume `eligible_ids` after the remaining checks. Candidate
persistence, random-five selection, shortage handling, UI and access controls stay
with their assigned owners. This module does not change `candidates_ready`,
ObserverRequest creation, response deadlines or any existing view.

## Verification

Run the fictional acceptance dataset and regression checks on the configured
PostgreSQL test database:

```text
python manage.py test observations.test_eligibility --noinput
python manage.py test --noinput
python manage.py makemigrations --check --dry-run
```

The labeled dataset is `observations/fixtures/observer_eligibility_cases.json`.
The tests load this custom case format into an isolated test database; it is not
a Django `loaddata` fixture. Its expected outcomes are fixed independently of the matcher. The cases cover
organization and level differences, recent and old history, date boundaries,
missing evidence, self exclusion and repeated teaching links. Additional tests
check pool size, deduplication, saved-record refresh, query growth and absence of
database writes. Results on fictional records verify the documented rules; real
recommendation accuracy still depends on reviewed data and the remaining matching
steps.

## Requirement sources

- Current assignment screenshots supplied by Yash on November 4, 2026, titled
  Observer Matching, November 2-6.
- [Project proposal](https://drive.google.com/file/d/1ghaVmdv4Kw326MnO1NpCyZ5TL3IVsLES/view),
  System Users and Workflows: same school and relevant teaching in the last two
  years. Refreshed November 4, 2026.
- [Original Q&A](https://drive.google.com/file/d/1hgufXwSQqtG2Q11-rfh-imy6sjTwV4ga/view),
  Q8: same school, course-number level and ambiguous two-year duration wording.
  Refreshed November 4, 2026.
- Retained process and revised Team 10 Q&A, referenced by
  [the retained policy handoff](https://github.com/aminaomon/CS4485-Assessment-Helper/blob/e9ecff964aad759c236b539a1a838d27d703bc1d/docs/WEEK7_ASSIGNMENTS.md): same department, same level,
  availability and self exclusion. The policy conflict remains explicit.
