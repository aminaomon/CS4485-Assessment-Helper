# MVP completion branch — QA and faculty walkthrough

This branch implements the semester workflow described in the sponsor's process explanation. It must be reviewed against the sponsor's approved survey and observation template before merging to main. No university credentials or real student information are needed for the demo.

## Local setup

From the branch checkout, follow the root README to configure a Python virtual environment and a dedicated PostgreSQL database, then run:

```text
python -m pip install -r requirements.txt
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py seed_foundation
python manage.py seed_demo_users
python manage.py seed_observer_demo
python manage.py seed_workflow_demo   # optional: every workflow stage, varied classes, alerts
python manage.py test --noinput
python manage.py runserver
```

The `seed_demo_users` command prompts for a password. `seed_observer_demo` creates five fictional Faculty accounts whose usernames are `demo.observer1` through `demo.observer5`; it reuses the demo Faculty password unless `--password` is supplied. `seed_workflow_demo` (optional, re-runnable) moves those fictional faculty through every evaluation stage, adds varied fictional classes with class numbers, sets all semester deadlines (including the survey deadline), and adds sample faculty alerts. **Never run seed commands against real university data.** All fictional dates are for demonstrations, not actual university deadlines.

## Browser acceptance walkthrough

1. Log in as `demo.committee`. Open **Evaluation cycles**, use **Generate due faculty**, then select the current fictional semester. Open **Evaluation deadlines** and save the sign-up, observation and feedback deadlines; use **Observation criteria & ratings** to set approved criteria.
2. Log in as `demo.faculty` (observee), open **Evaluation sign-up**, choose the current course and one to three actual proposed observation times, then submit.
3. As `demo.committee`, after the sign-up deadline open **Start observer selection**. Confirm each observee sign-up shows its list of up to five eligible observers, and that observees with no or insufficient observers show an **ALERT**. Use **Notify observees their lists are ready** once. Observees then choose from the list and send requests. **Manual matching (optional)** remains as a committee fallback; it is not the main path.
4. As `demo.observer1` and another invited observer, open **Observation requests** and accept a nonconflicting time; decline using another account to cover that branch.
5. As `demo.faculty`, select one accepted observer. Verify all other invitations are closed, a single confirmed canonical ObserverRequest is recorded, and the evaluation moves to **Observation scheduled** automatically. The committee receives an FYI notice, not a confirm-schedule action.
6. Log in as the selected observer, open **My Observations**, click **Submit observer evaluation**, enter approved ratings and detailed notes, attach an optional PDF, then sign using the account's faculty profile name. Ensure it cannot be submitted by another account.
7. As `demo.faculty`, submit the reflection, open **Evaluation review**, verify the observer notes are **real saved values rather than placeholder text**, and enter the observee signature. Check both acknowledgments and the completed cycle.
8. Complete the Observer and Observee surveys, sign out and sign in, and ensure responses remain saved. On the AC dashboard, verify participation, survey, missing observations, unmatched, observer utilization, recommendation sufficiency and executive breakdown.
9. As observee, use **Report an observation issue** on a separate test cycle. Confirm that private PDF evidence is accessible only by authorized roles and the committee receives an inbox notice.
10. As AC, use **Send reminders**. Check the **Notifications** inbox on faculty accounts and optional email only after configuring a working SMTP backend; the default development email backend prints to the console.

## Validation and limitations

- Django + PostgreSQL CI is in `.github/workflows/test.yml`, running `check`, migration consistency, schema migration, repeated foundation seeding, and the full test suite.
- Institution-level SSO and live authenticated university catalog import are not part of this local MVP. Institutional email delivery requires SMTP configuration, and daily reminders require executing `python manage.py send_evaluation_reminders` with Task Scheduler or cron.
- The **Figma Make** concept link provided in project discussion cannot be read through the connected Figma Design API. The existing 11-item survey UI was retained and the answers are persisted; approval of exact wording still requires a viewable Figma Design export or approved questionnaire.
- Default evaluation form criteria are editable placeholders, not claimed sponsor-approved standards. Have the Assessment Committee save the approved criteria prior to real use.
- Signatures in this MVP are authenticated typed-name attestations with timestamps. They indicate the observation occurred; they are not cryptographic signatures.
- PDF evidence is stored under the private `MEDIA_ROOT` and delivered through permission-checked Django views. For a hosted deployment, use private persistent storage, server backups, SMTP, and configure CSRF/security settings. Do not serve `MEDIA_URL` publicly.
- KPI **eligibility accuracy** requires independent audited known-correct matching results; the app deliberately displays it as unavailable rather than inventing a percentage. Recommendation sufficiency is measured against five verified matches per sign-up.

## Release gate

Do not merge this branch to main until the full CI run reports success, browser testing for all roles passes, the sponsor has approved the survey wording/evaluation criteria, and any discovered issues are corrected.
