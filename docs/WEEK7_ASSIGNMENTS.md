# Week 7 assignments and rules handoff

The [October 20 meeting minutes](https://docs.google.com/document/d/1vSX8lqv0mqeehw42d57iGWpROX5HBb7NC_7GTlZ1MPw/edit)
assign Yash the teaching models, history integration, account mapping and
evaluation-cycle support. This checklist connects each assignment to working
code and the Friday presentation. The work is on `yash/week7-faculty-management`.

## Assignment checklist

| Assignment from the minutes | Result and evidence | Status |
| --- | --- | --- |
| Finalize Course, Semester, Section, SectionMeeting and TeachingAssignment | All five [models](../courses/models.py) and their migrations are present. [Model checks](../courses/test_models.py) cover identities, required values, relationships, protected references, meeting times and semester bounds. Week 7 validated the existing foundation against the integrated Faculty pages. | Technical work complete |
| Support Aastha with Teaching History Retrieval | The [reviewed teaching command](../courses/management/commands/import_coursebook_teaching.py) attaches explicit Faculty mappings to her existing `coursebook_json` catalog records. [Acceptance checks](../courses/test_reviewed_teaching_import.py) execute catalog import, teaching import and authenticated history retrieval. They cover multiple semesters, co-teachers, repeat imports, invalid mappings and rollback. | Local JSON integration complete; live API access is separate |
| Work with Hadi on Faculty Account Mapping | Faculty views use his existing [account link](../accounts/models.py) and [identity lookup](../accounts/faculty_link.py). [Account tests](../accounts/tests.py) and [import-to-Faculty checks](../courses/test_reviewed_teaching_import.py) verify linked identity, missing links and separation between accounts. | Existing mapping integrated and verified |
| Finalize evaluation-cycle rules with Hannah | The rules matrix below records implemented behavior and the remaining policy decisions. The [cycle service](../evaluations/services.py) handles saved current-term records without inferring rank-based eligibility. | Technical contract complete; joint policy confirmation pending |
| Support Giuseppe with evaluation-cycle implementation | `current_cycle_for_faculty()` supplies a reusable lookup. The [Faculty views](../accounts/views.py) use it for home, profile and sign-up context. [Acceptance checks](../accounts/test_faculty_management.py) cover dates, overlaps, missing records, stored status and course/section validation. | Service and Faculty integration complete |
| Support co-taught sections, historical teaching assignments and current evaluation status | Two TeachingAssignment rows can reference the same Section. History retains prior offerings while sign-up uses the current cycle's semester. The model, import and Faculty checks exercise these relationships. | Technical work complete |
| Provide an updated schema artifact and a concrete Friday result | The [schema diagram and contribution map](WEEK7_FACULTY_MANAGEMENT.md#schema-to-show), populated Faculty pages and [combined demo](../scripts/demo_faculty_management.py) show the relationships and current-cycle result. | Ready to present |

Integration with a teammate's code does not establish a joint meeting or review.
The remaining policy confirmation is part of the assignment, so the checklist
keeps it open until Hannah and the team settle the conflicting requirements.

## Implemented rules

| Topic | Current behavior | Evidence |
| --- | --- | --- |
| Faculty identity | Resolve the authenticated account through its explicit FacultyAccountLink. Missing links deny access. Names and email addresses do not substitute for a link. | [Identity lookup](../accounts/faculty_link.py), [account tests](../accounts/tests.py) |
| Course and offering | Course holds catalog identity. Section holds one numbered offering in a Semester. Each Faculty/Section teaching pair is unique, so a section can have multiple co-teachers. | [Models](../courses/models.py), [model tests](../courses/test_models.py) |
| Current cycle | Select the linked Faculty's saved cycle whose semester contains the local date, including both boundary days. No match leaves no selected cycle. Multiple matches require committee review. | [Service](../evaluations/services.py), [Faculty tests](../accounts/test_faculty_management.py) |
| Cycle status | Display the saved `due`, `active` or `complete` value. An unknown due date or missing current record does not establish eligibility or overdue status. | [Cycle model](../evaluations/models.py), [cycle tests](../evaluations/test_models.py) |
| Sign-up preview | Accept one current-term course and one to three distinct owned sections from that course. Reject another Faculty's sections, past/future terms, wrong-course IDs and duplicates. A complete cycle or missing current data disables selection. | [Faculty views](../accounts/views.py), [Faculty tests](../accounts/test_faculty_management.py) |
| Deadlines | Display `Semester.signup_deadline` separately from `EvaluationCycle.due_date`. An unset deadline stays unset. | [Faculty views](../accounts/views.py), [Faculty tests](../accounts/test_faculty_management.py) |

The sign-up page reviews section selections and displays their recurring
schedules. It does not save enrollment, change cycle status or select exact
dated observation appointments. The minutes call for up to three preferred
observation times. A section may have several recurring meetings, so section
IDs alone cannot represent that completed workflow.

## Decisions for the policy review

| Decision | Source evidence | What needs confirmation |
| --- | --- | --- |
| Evaluation frequency | The retained process says assistant professors are evaluated once per calendar year; Spring 2025 permits Spring or Fall 2026. Associate/full professors use a two-calendar-year rule; its Spring 2025 example is due Spring 2027 and overdue Fall 2027. The proposal and original Q&A use Spring-and-Fall wording. | Which source governs frequency, and how Fall evaluations, promotions, first evaluations and unknown history affect the next cycle. |
| Authority to change cycles | The revised Q&A assigns cycle changes to the Assessment Committee. The older original Q&A describes professor configuration. | Confirm the revised authority before implementing a cycle-editing interface. Faculty views currently read saved cycles. |
| Preferred times and visibility | October 20 assigns Hannah the course-first workflow, up to three preferred times and visibility before/after sign-up. | Define whether a preference identifies a recurring meeting or a dated appointment, how it is saved and what each actor sees after submission. |
| Deadline enforcement | The process separates sign-up, observation and feedback deadlines. Current models record a sign-up deadline and an evaluation due date. | Specify each stage's cutoff and permitted actions after it passes. Displaying a recorded date does not supply these rules. |
| Observer eligibility | The process/revised Q&A use department and course level. The proposal/original Q&A use school and a two-year teaching-history window. | Resolve the conflict before deriving eligible observers from teaching history. |
| AC survey editing | The revised Q&A permits AC edits to the blank observation-form template and preserves signed observations. October 20 separately assigns Hannah the survey-editing workflow. | Define survey fields, edit permissions, template versions and the lock point. Observation-form authority alone does not settle survey editing. |

These decisions are ready for review. They are not recorded as Hannah's
approval, and the implementation does not generate automatic evaluation cycles
from the unresolved policy.

Hadi's [observer-request permission matrix](OBSERVER_REQUEST_PERMISSIONS.md)
provides a separate complete draft with proposed workflow defaults. Those
defaults are implementation proposals, so they do not establish client
approval of the conflicting frequency or eligibility requirements above.

Hannah's current [weekly report](https://docs.google.com/document/d/1iZnbZYxaWICVvP9bgGWWWUAfxHNQcGVfHtHY-LpYlJg/edit)
records Figma updates to pre-sign-up restrictions, AC survey permissions and
the post-completion survey. The report does not specify the resulting rules or
resolve evaluation frequency. Those reported design updates should be reviewed
alongside this matrix before implementing the next workflow.

Requirements were checked against the current
[Week 7 folder](https://drive.google.com/drive/folders/1yF5b9oxmtNPToYhfVb76Bn520x_OLF9Z)
and its October 20 minutes on October 22, 2026. The
[proposal](https://drive.google.com/file/d/1ghaVmdv4Kw326MnO1NpCyZ5TL3IVsLES/view)
and [original Q&A](https://drive.google.com/file/d/1hgufXwSQqtG2Q11-rfh-imy6sjTwV4ga/view)
are older shared evidence. The retained `process_explanation_to_all.docx`
snapshot, Evaluation Cycle and AC sections, and revised
`Q_A_09_18_based on questions from Team 10.docx`, P05-25 and P45-72, supply the
process and revised-Q&A rules above. The original and revised Q&A are distinct
documents. Conflicting wording remains visible for the policy review.

## Friday presentation

1. Open the [schema and code map](WEEK7_FACULTY_MANAGEMENT.md#schema-to-show).
   Point to Course, Semester, Section, SectionMeeting and TeachingAssignment.
   Explain how one shared Section has two teaching links.
2. Start `scripts/Start Faculty Demo.cmd`. The launcher checks the reviewed
   teaching command in a temporary test database, runs the combined terminal
   checks and opens the Faculty app.
3. Show Login, Faculty Home, Profile & Teaching History and Evaluation Sign-Up.
   Identify the historical course, current offerings and saved cycle status.
4. Show the second Faculty account's separate history and shared co-taught
   section. Show the wrong-role and unlinked-account error screens.
5. Open the [cycle service](../evaluations/services.py) and
   [teaching command](../courses/management/commands/import_coursebook_teaching.py)
   to connect the visible result to Yash's code. Finish with the open decisions
   above when discussing the next workflow step.

The [full walkthrough](WEEK7_FACULTY_MANAGEMENT.md#combined-presentation)
contains setup, fictional account names and the rollback checks. Credentials
remain in the local ignored environment file.
