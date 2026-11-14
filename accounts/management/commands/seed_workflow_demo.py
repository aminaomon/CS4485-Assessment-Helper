"""Move the fictional demo faculty through every evaluation workflow stage.

    python manage.py seed_foundation && python manage.py seed_demo_users
    python manage.py seed_observer_demo
    python manage.py seed_workflow_demo

Development only. Gives each committee and faculty screen realistic content:
varied fictional classes with class numbers and meeting times, a completed
evaluation with a signed report and surveys, a submitted form awaiting
reflection, a scheduled observation, an overdue/missed observation, faculty
alerts, and all semester deadlines. Safe to re-run: records are updated, not
duplicated.
"""
from datetime import date, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts import roles
from accounts.models import CommitteeAlert
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle, ObservationReport, SurveyResponse
from evaluations.cycles import next_due_date
from faculty.models import Faculty
from observations.models import ObserverRequest

SURVEY_ANSWERS = {
    "signup_ease": "4", "navigation_ease": "4", "document_access": "Yes", "notifications": "5",
    "forms_ease": "4", "status_tracking": "Yes", "technical_issues": "No", "technical_details": "",
    "satisfaction": "5", "worked_well": "Scheduling around my class times was straightforward.",
    "improvements": "Show the observer's notes sooner after the visit.",
}


# Fictional classes (code, title, section, class number, weekdays, start, end, room) per faculty member.
DEMO_CLASSES = {
    "Taylor Morgan": [("CS", "3345", "Data Structures and Introduction to Algorithmic Analysis", "001", "90110", ("monday", "wednesday"), time(10), time(11, 15), "ECSS 2.306")],
    "Avery Chen": [("CS", "4348", "Operating Systems Concepts", "001", "90120", ("tuesday", "thursday"), time(13), time(14, 15), "ECSW 1.315")],
    "Morgan Patel": [("CS", "1337", "Computer Science I", "001", "90130", ("monday", "wednesday"), time(8, 30), time(9, 45), "ECSS 2.412")],
    "Riley Okafor": [("SE", "4351", "Requirements Engineering", "001", "90140", ("tuesday", "thursday"), time(10), time(11, 15), "ECSN 2.120")],
    "Casey Romero": [("CS", "2336", "Computer Science II", "001", "90150", ("friday",), time(9), time(11, 45), "ECSS 2.311")],
    "Jamie Novak": [("CS", "4485", "Computer Science Project", "001", "90160", ("monday", "wednesday"), time(14, 30), time(15, 45), "ECSW 3.250")],
    "Jordan Lee": [("CS", "4485", "Computer Science Project", "002", "90161", ("tuesday", "thursday"), time(16), time(17, 15), "ECSW 3.250"),
                   ("CS", "3345", "Data Structures and Introduction to Algorithmic Analysis", "002", "90111", ("friday",), time(13), time(15, 45), "ECSS 2.306")],
}


def seed_classes(semester, people):
    """Create the fictional classes above and return each person's first class."""
    first = {}
    for name, classes in DEMO_CLASSES.items():
        if name not in people:
            continue
        for prefix, number, title, section_number, class_number, days, start, end, room in classes:
            course, _ = Course.objects.update_or_create(
                source_provider="workflow_demo", source_id=f"demo-{prefix.lower()}{number}",
                defaults={"subject_prefix": prefix, "course_number": number, "title": title,
                          "course_level": int(number[0]), "department": "Computer Science", "school": "ECS"})
            section, _ = Section.objects.update_or_create(
                course=course, semester=semester, number=section_number,
                defaults={"class_number": class_number, "location": room, "modality": "In Person"})
            for day in days:
                SectionMeeting.objects.update_or_create(section=section, weekday=day, defaults={
                    "start_time": start, "end_time": end, "starts_on": semester.starts_on,
                    "ends_on": semester.ends_on, "timezone": "America/Chicago"})
            TeachingAssignment.objects.get_or_create(faculty=people[name], section=section)
            first.setdefault(name, course)
    return first


def shift_years(day, years):
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # February 29
        return day.replace(year=day.year + years, day=28)


class Command(BaseCommand):
    help = "Advance fictional demo evaluations through each workflow stage (development only)."

    @transaction.atomic
    def handle(self, *args, **options):
        semester = Semester.objects.filter(code="26f").first()
        course = Course.objects.filter(source_provider="mock_coursebook", source_id="demo-cs3300").first()
        committee = get_user_model().objects.filter(groups__name=roles.ASSESSMENT_COMMITTEE).first()
        people = {f.display_name: f for f in Faculty.objects.all()}
        needed = ("Taylor Morgan", "Avery Chen", "Morgan Patel", "Riley Okafor", "Casey Romero", "Jamie Novak")
        if semester is None or course is None or committee is None or any(name not in people for name in needed):
            raise CommandError("Run seed_foundation, seed_demo_users and seed_observer_demo first.")
        now = timezone.now()
        today = timezone.localdate()
        semester.signup_deadline = now - timedelta(days=7)
        semester.observation_deadline = now + timedelta(days=18)
        semester.feedback_deadline = now + timedelta(days=25)
        semester.survey_deadline = now + timedelta(days=28)
        semester.save()
        classes = seed_classes(semester, people)

        def meeting_options(name, *, past=False, count=2):
            """Real proposed times: dates the person's first demo class meets, in the sign-up page's exact format,
            so matching can read them (the old "08:00" placeholder matched nothing and gave zero recommendations)."""
            _, _, _, _, _, days, start, end, room = DEMO_CLASSES[name][0]
            label = f"{start.strftime('%I:%M %p').lstrip('0')}–{end.strftime('%I:%M %p').lstrip('0')}"
            step = timedelta(days=-1 if past else 1)
            day, found = today + step, []
            while len(found) < count and semester.starts_on <= day <= semester.ends_on:
                if day.strftime("%A").lower() in days:
                    found.append({"date": day.isoformat(), "time": label, "location": room})
                day += step
            if not found and past:
                return meeting_options(name, count=count)
            return sorted(found, key=lambda item: item["date"])

        def assessment(name, status, options=None, **extra):
            faculty = people[name]
            cycle, _ = EvaluationCycle.objects.get_or_create(
                faculty=faculty, semester=semester,
                defaults={"due_date": semester.ends_on, "status": EvaluationCycle.Status.ACTIVE},
            )
            cycle.status = EvaluationCycle.Status.COMPLETE if status == Assessment.Status.COMPLETE else EvaluationCycle.Status.ACTIVE
            cycle.save(update_fields=["status"])
            record, _ = Assessment.objects.get_or_create(faculty=faculty, cycle=cycle, defaults={"course": course})
            record.course = classes.get(name, course)
            record.availability_options = options if options is not None else meeting_options(name)
            record.preferred_date = date.fromisoformat(record.availability_options[0]["date"]) if record.availability_options else None
            record.status = status
            for field, value in extra.items():
                setattr(record, field, value)
            record.save()
            return record

        def accept(record, observer_name, chosen=None):
            ObserverRequest.objects.filter(assessment=record).exclude(candidate=people[observer_name]).filter(
                status__in=["pending", "accepted"]).update(status="cancelled")
            chosen = chosen or record.availability_options[0]
            row, _ = ObserverRequest.objects.get_or_create(
                assessment=record, candidate=people[observer_name],
                defaults={"created_by": committee, "status": "accepted", "answered_at": now, "selected_option": chosen},
            )
            row.status, row.selected_option = "accepted", chosen
            row.save()
            return row

        def report(record, observer_name, *, observee_signed):
            row, _ = ObservationReport.objects.update_or_create(assessment=record, defaults={
                "observer": people[observer_name],
                "ratings": {"Lesson preparation and organization": 5, "Clarity of instruction": 4,
                            "Student engagement": 4, "Learning environment": 5, "Feedback and assessment": 3},
                "comments": "Clear objectives at the start of class and good pacing. Students asked questions "
                            "throughout. Consider closing with a short recap of the key ideas.",
                "observer_signature": observer_name, "observer_signed_at": now - timedelta(days=2),
                "observee_signature": record.faculty.display_name if observee_signed else "",
                "observee_signed_at": now - timedelta(days=1) if observee_signed else None,
            })
            return row

        def survey(username, key, faculty, role):
            user = get_user_model().objects.get(username=username)
            SurveyResponse.objects.get_or_create(submitted_by=user, survey_key=key, defaults={
                "faculty": faculty, "role": role, "answers": SURVEY_ANSWERS})

        # Taylor's observation took place at the most recent class, so Avery can submit the form now.
        taylor_held = meeting_options("Taylor Morgan", past=True, count=1)
        taylor = assessment("Taylor Morgan", Assessment.Status.OBSERVATION_SCHEDULED,
                            options=taylor_held + meeting_options("Taylor Morgan", count=2))
        accept(taylor, "Avery Chen", taylor_held[0] if taylor_held else None)

        avery = assessment("Avery Chen", Assessment.Status.COMPLETE, options=meeting_options("Avery Chen", past=True),
                           reflection_strengths="Students stayed engaged during the live coding segment.",
                           reflection_growth="I will leave more time for questions at the end.",
                           acknowledged_at=now - timedelta(days=1))
        request = accept(avery, "Morgan Patel")
        report(avery, "Morgan Patel", observee_signed=True)
        survey("demo.observer1", f"observee-{avery.cycle_id}", people["Avery Chen"], "observee")
        survey("demo.observer2", f"observer-{request.pk}", people["Morgan Patel"], "observer")

        morgan = assessment("Morgan Patel", Assessment.Status.FORM_PENDING, options=meeting_options("Morgan Patel", past=True))
        accept(morgan, "Riley Okafor")
        report(morgan, "Riley Okafor", observee_signed=False)

        assessment("Riley Okafor", Assessment.Status.SIGNED_UP)
        assessment("Casey Romero", Assessment.Status.CANDIDATES_READY)
        jamie = assessment("Jamie Novak", Assessment.Status.OVERDUE, options=meeting_options("Jamie Novak", past=True), observation_missed=True,
                           observation_missed_reason="The observer could not attend because class was moved online that day.")
        accept(jamie, "Casey Romero")

        # Evaluation history consistent with the rank rules in evaluations/cycles.py:
        # Assistant Professors are due every year and Associate/Full every two years after
        # their last completed evaluation. Taylor's anniversary falls inside this semester
        # (due, not overdue); Avery just completed; Jamie's anniversary passed in the spring
        # and was never met, so Jamie is the one intentionally overdue record.
        def history(name, last, record=None):
            faculty = people[name]
            faculty.last_completed_evaluation = last
            faculty.save(update_fields=["last_completed_evaluation"])
            if record is not None:
                due = next_due_date(faculty)
                if due is not None and record.cycle.status != EvaluationCycle.Status.COMPLETE:
                    EvaluationCycle.objects.filter(pk=record.cycle_id).update(due_date=due)

        taylor_due = min(max(today + timedelta(days=7), semester.starts_on), semester.ends_on)
        history("Taylor Morgan", shift_years(taylor_due, -1), taylor)
        history("Avery Chen", today - timedelta(days=1))
        history("Jamie Novak", shift_years(semester.starts_on - timedelta(days=120), -2), jamie)

        def alert(username, faculty, category, subject, message, *, record=None, resolved_note=None):
            user = get_user_model().objects.get(username=username)
            row, _ = CommitteeAlert.objects.get_or_create(
                faculty=faculty, subject=subject,
                defaults={"submitted_by": user, "category": category, "message": message, "assessment": record})
            if resolved_note:
                row.status, row.resolved_at, row.resolved_by, row.committee_note = "resolved", now - timedelta(hours=6), committee, resolved_note
                row.save()

        alert("demo.observer4", people["Casey Romero"], CommitteeAlert.Category.OBSERVATION_NOT_HELD,
              "Observation of Jamie Novak did not take place",
              "I arrived for the scheduled visit but the class had been moved online that day. Please advise on rescheduling.",
              record=jamie)
        alert("demo.faculty", people["Taylor Morgan"], CommitteeAlert.Category.DEADLINE,
              "Question about the evaluation form deadline",
              "If my observation happens close to the deadline, is there time for my reflection?",
              record=taylor, resolved_note="Yes. Submit within a week of the observer's form; we will note it.")
        self.stdout.write(self.style.SUCCESS("Workflow demo ready: varied classes, every workflow stage, deadlines and faculty alerts."))
