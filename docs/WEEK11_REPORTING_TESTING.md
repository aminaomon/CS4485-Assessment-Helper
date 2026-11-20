# Week 11 reporting and testing

Verified November 20, 2026, on `yash/week11-reporting-integration`, based on team main `b66fefb`.

## Reporting behavior

An unfinished cycle whose saved due date has passed is overdue, whether it is still Due or already Active. The committee Overview, Evaluation cycles, Faculty list, report table and CSV use that saved fact. Completed cycles stay complete. A due date of today, a future date or an unknown date does not by itself make a cycle overdue. Existing rank and missed sign-up rules still apply.

The Missing observations count includes only records explicitly marked missed in the selected semester. An overdue evaluation alone does not establish that the observation was missed. Existing late-form and late-reflection counts remain separate.

The observer-assignment status test renders the shared table partial, checking that accepted candidates are blue and selected observers are green. Template reads specify UTF-8 so the same checks run on Windows.

## Verification

- Four new reporting regressions cover status/date boundaries, semester isolation, committee filters and CSV output, completed-cycle exclusion, and explicit missed-observation counts.
- All 28 focused reporting, committee search, record and status tests passed on local PostgreSQL 16.15.
- All 580 tests passed on Linux in 84.341 seconds at commit `95ff5b9`; [exact-commit CI](https://github.com/aminaomon/CS4485-Assessment-Helper/actions/runs/44695068914) also passed system checks, migration checks and the repeated seed.
- System checks, migration drift checks and a fresh migration passed. Repeating the fictional foundation seed preserved primary keys and stable domain fields; `source_checked_at` refreshes intentionally. Required database CHECK and UNIQUE constraints were present.
- The current 580-test Windows run has seven pre-existing date-format errors from POSIX-only `%-d` messages. The proposed portable date fix is awaiting confirmation. This run is not an all-pass result.

Run tests only with a disposable local database configured to allow Django to create its test database:

```text
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test evaluations.test_week11_reporting evaluations.test_status_tones accounts.test_due_rules accounts.test_committee_records accounts.test_committee_search --noinput
python manage.py test --noinput
```

## Integration

No schema migration is added by the reporting fixes. Shared Supabase records were not accessed or changed during verification.

[PR #13](https://github.com/aminaomon/CS4485-Assessment-Helper/pull/13) remains a separate open draft for assigned-template preservation and completion safeguards. Main already has migration `0013_cycle_early_approval`; PR #13 has a different migration 0013. Review and reconcile that migration history before integrating PR #13. This branch does not merge it.

Automated fictional workflow checks establish application behavior, not user acceptance results, actual team presentation or a course submission. Current authentication uses Django username/password sessions; Google authentication and university SSO are not integrated in this checkout.
