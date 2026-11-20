"""Who must act next, worked out from the cycle instead of stored on a notice."""
from datetime import timedelta
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.utils import timezone

from evaluations.next_step import next_step_for_cycle, viewer_needs_action


def person(name="Dana Smith", pk=1):
    return SimpleNamespace(pk=pk, display_name=name)


def cycle(status="due", faculty=None):
    faculty = faculty or person()
    semester = SimpleNamespace(pk=2, signup_deadline=None, feedback_deadline=None)
    return SimpleNamespace(
        pk=4, status=status, faculty=faculty, faculty_id=faculty.pk,
        semester=semester, semester_id=semester.pk,
    )


def assessment(status, pk=9):
    return SimpleNamespace(pk=pk, status=status)


def offer(status, name="Avery Chen", pk=8):
    return SimpleNamespace(status=status, candidate=person(name, pk), candidate_id=pk)


class NextStepTests(SimpleTestCase):
    def step(self, **kwargs):
        row = cycle()
        return next_step_for_cycle(
            kwargs.get("cycle", row),
            kwargs.get("assessment", None),
            kwargs.get("offers", []),
            kwargs.get("accepted", None),
            kwargs.get("surveys", set()),
            linked=kwargs.get("linked", True),
            today=kwargs.get("today"),
        )

    def test_each_stage_names_the_actor(self):
        self.assertEqual(self.step().code, "propose_times")
        self.assertEqual(self.step().actor, "faculty")
        self.assertIn("Dana Smith", self.step().waiting_text)

        late = cycle()
        late.semester.signup_deadline = timezone.now() - timedelta(days=1)
        overdue_signup = self.step(cycle=late)
        self.assertEqual((overdue_signup.code, overdue_signup.actor), ("signup_overdue", "committee"))

        self.assertEqual(self.step(assessment=assessment("signed_up")).code, "mark_candidates_ready")
        self.assertEqual(self.step(assessment=assessment("candidates_ready")).code, "coordinate_observer")
        pending = self.step(assessment=assessment("candidates_ready"), offers=[offer("pending"), offer("pending", "Sam Ray", 9)])
        self.assertEqual(pending.code, "confirm_availability")
        self.assertEqual(pending.waiting_text, "Waiting on 2 observers")
        self.assertEqual(self.step(assessment=assessment("candidates_ready"), offers=[offer("accepted")]).code, "select_observer")
        self.assertEqual(self.step(assessment=assessment("candidates_ready"), offers=[offer("declined")]).code, "invite_more")
        self.assertEqual(self.step(assessment=assessment("requested")).code, "respond_request")
        self.assertEqual(self.step(assessment=assessment("observer_assigned")).code, "confirm_schedule")

        held = SimpleNamespace(selected_option={"date": "2099-01-02"})
        upcoming = self.step(assessment=assessment("observation_scheduled"), accepted=held, today=timezone.localdate())
        self.assertEqual(upcoming.code, "observation_upcoming")
        self.assertFalse(upcoming.actionable)
        self.assertIn("Observation on Jan 2", upcoming.waiting_text)
        self.assertNotIn("%-", upcoming.waiting_text)

        ready = self.step(assessment=assessment("observation_scheduled"))
        self.assertEqual(ready.code, "submit_form")
        self.assertEqual(self.step(assessment=assessment("form_pending")).code, "reflection")
        self.assertEqual(self.step(assessment=assessment("signature_pending")).code, "sign")

        missing = self.step(assessment=assessment("complete"), surveys=set())
        self.assertEqual(missing.code, "survey")
        self.assertTrue(missing.observee_pending)
        done = self.step(assessment=assessment("complete"), surveys={"observee-4"})
        self.assertEqual(done.code, "done")
        self.assertFalse(done.actionable)

        self.assertEqual(self.step(cycle=cycle(status="complete"), assessment=assessment("signed_up")).code, "done")
        self.assertEqual(self.step(assessment=assessment("overdue")).actor, "committee")
        self.assertEqual(self.step(assessment=assessment("needs_ac")).code, "needs_ac")
        self.assertEqual(self.step(assessment=assessment("cancelled")).actor, "none")

        unlinked = self.step(linked=False)
        self.assertIn("no account linked", unlinked.waiting_text)

    def test_viewer_needs_action_follows_the_hat_they_are_wearing(self):
        signed = self.step(assessment=assessment("signed_up"))
        self.assertTrue(viewer_needs_action(
            signed, audience="committee", viewer_faculty_id=None, cycle_faculty_id=1,
        ))
        self.assertFalse(viewer_needs_action(
            signed, audience="committee", viewer_faculty_id=1, cycle_faculty_id=1,
        ))
        self.assertFalse(viewer_needs_action(
            signed, audience="observee", viewer_faculty_id=1, cycle_faculty_id=1,
        ))
        propose = self.step()
        self.assertTrue(viewer_needs_action(
            propose, audience="observee", viewer_faculty_id=1, cycle_faculty_id=1,
        ))
        confirm = self.step(assessment=assessment("candidates_ready"), offers=[offer("pending")])
        self.assertTrue(viewer_needs_action(
            confirm, audience="observer", viewer_faculty_id=8, cycle_faculty_id=1, pending_offer=True,
        ))
        self.assertFalse(viewer_needs_action(
            confirm, audience="observer", viewer_faculty_id=8, cycle_faculty_id=1, pending_offer=False,
        ))
        upcoming = self.step(
            assessment=assessment("observation_scheduled"),
            accepted=SimpleNamespace(selected_option={"date": "2099-01-02"}),
            today=timezone.localdate(),
        )
        self.assertFalse(viewer_needs_action(
            upcoming, audience="observer", viewer_faculty_id=8, cycle_faculty_id=1, is_observer=True,
        ))
