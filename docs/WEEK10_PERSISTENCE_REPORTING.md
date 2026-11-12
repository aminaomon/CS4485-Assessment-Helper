# Week 10 persistence and reporting

This work checks the merged MVP's database and reporting paths and fixes two persistence gaps. It starts from main `b9b9d8f`. It does not claim authorship of the team's existing MVP implementation.

## Assigned observation templates

When an observer is confirmed, the assessment saves its criteria, rating maximum, template identity and timestamps in `observation_template_snapshot`. Both the observer page and report validation use that saved copy. Committee edits apply to later assignments. The assignment and committee edit paths serialize on the same semester lock.

Migration `0013` preserves existing data:

- Assigned assessments without a report freeze the current semester template and identify it as `legacy_current_template`. The earlier assignment-time version is unavailable.
- Existing reports retain their saved rating labels. Their original scale was never stored, so the snapshot records `maximum_rating: null` and `source: legacy_report`.
- Assessments awaiting assignment remain unbound until an observer is confirmed.

Report-page reads do not create or change snapshots. The migration does not rewrite saved ratings, comments or signatures.

## Completion and final records

The generic status endpoint cannot replace signed report submission or finalize an evaluation. Form and signature stages require the confirmed observer's saved signed report. The signature stage also requires all saved reflection fields. Completion requires both signatures and a matching acknowledgment timestamp.

The authenticated acknowledgment service completes the assessment and cycle together and updates faculty completion history. Reflection POSTs lock and reload the assessment before checking its state or saving, so a stale request cannot change a completed record.

## Verification

All checks used fictional records on loopback PostgreSQL. The shared Supabase database and local `.env` were not changed.

- Unchanged main baseline: 382 tests passed.
- Focused persistence, reporting and workflow checks: 40 passed, including 26 new regressions.
- Full suite after the fixes: 408 tests passed.
- A real populated-database upgrade from migration `0012` to `0013` preserved historical reports, froze pending assigned forms and left future assignments unbound. System checks, migration history and model drift checks passed.
- Independent review found no actionable defect in the changes.

The cross-role acceptance test uses the app's signup, committee preparation, observee invitation, observer response, final selection, scheduling, signed report, reflection, acknowledgment and both survey endpoints. It verifies saved results after new sessions and rejects duplicate surveys. This is automated endpoint acceptance; a coordinated shared-database browser demo remains a separate check.

The reporting fixture verifies 4 due cycles, 3 signups and 1 distinct confirmed observer: participation is 75%, utilization is 33.3%, and 1 observee survey gives 33.3% survey completion. It checks semester isolation, zero denominators, rank totals, unmatched and explicitly missed records, available-offer exclusion, recommendation caps, matching Overview/Reports values, and CSV completeness and formula escaping.

## Review and team integration

Run the focused checks against a disposable local PostgreSQL database:

```text
python manage.py test evaluations.test_template_snapshots evaluations.test_status_prerequisites evaluations.test_metrics evaluations.test_week10_end_to_end evaluations.test_workflow_completion evaluations.test_mvp_integration --noinput
```

After team review and integration, coordinate application of migration `0013` to the shared database. Do not run Django tests or reseed the shared database. This branch does not deploy a migration to Supabase.

The existing KPI definitions remain unchanged: observee surveys supply the current survey rate; observer surveys are stored separately; eligibility accuracy remains unavailable without independently reviewed outcomes. The unused `semester_kpis.overdue` helper still excludes active overdue cycles. The visible Overview overdue list uses its own saved-cycle calculation. Team policy decisions and shared-demo acceptance remain open.

## Friday explanation

I tested the database and reporting parts of the merged MVP. I fixed assigned evaluations changing when the semester template was edited and blocked status updates that could skip the report or signatures. I added checks for KPI arithmetic, CSV exports and the full invitation-to-surveys workflow. The local suite passes 408 tests. The changes are on my Week 10 branch for team review; the shared database still needs a coordinated migration and demo.
