"""Login lockout and the security activity log (Hadi: extra security work)."""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import roles, security
from .models import SecurityEvent

PASSWORD = "fictional-Test-pass-42"
LOGIN = reverse("accounts:login")
SECURITY = reverse("accounts:admin_security")
UNLOCK = reverse("accounts:admin_security_unlock")
Event = SecurityEvent.Event


def make_user(username, *role_names):
    user = get_user_model().objects.create_user(username=username, password=PASSWORD)
    user.groups.set(Group.objects.get(name=name) for name in role_names)
    return user


class LockoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user("taylor", roles.FACULTY)
        cls.admin = make_user("boss", roles.ADMINISTRATOR)

    def sign_in(self, password, username="taylor"):
        return self.client.post(LOGIN, {"username": username, "password": password})

    def fail(self, times, username="taylor"):
        for _ in range(times):
            self.sign_in("wrong-password", username)

    def assert_signed_in(self, response):
        self.assertEqual(response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_four_wrong_passwords_do_not_lock(self):
        self.fail(4)
        self.assert_signed_in(self.sign_in(PASSWORD))

    def test_five_wrong_passwords_lock_even_the_right_password(self):
        self.fail(5)
        response = self.sign_in(PASSWORD)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertContains(response, "Too many failed sign-in attempts")

    def test_lock_matches_username_case_insensitively(self):
        self.fail(5, "TAYLOR")
        self.assertTrue(security.is_locked("taylor"))

    def test_lock_also_covers_the_django_admin_login(self):
        get_user_model().objects.filter(pk=self.admin.pk).update(is_staff=True)
        self.fail(5, "boss")
        self.client.post(reverse("admin:login"), {"username": "boss", "password": PASSWORD})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_tries_while_locked_are_blocked_and_do_not_extend_the_lock(self):
        self.fail(5)
        until = security.locked_until("taylor")
        self.fail(3)
        self.assertEqual(security.locked_until("taylor"), until)
        self.assertEqual(SecurityEvent.objects.filter(event=Event.LOGIN_FAILED).count(), 5)
        self.assertEqual(SecurityEvent.objects.filter(event=Event.LOGIN_BLOCKED).count(), 3)

    def test_lock_ends_after_fifteen_minutes(self):
        self.fail(5)
        later = timezone.now() + security.LOCKOUT_WINDOW + timedelta(seconds=1)
        self.assertFalse(security.is_locked("taylor", now=later))
        with mock.patch("django.utils.timezone.now", return_value=later):
            self.assert_signed_in(self.sign_in(PASSWORD))

    def test_successful_sign_in_resets_the_count(self):
        self.fail(4)
        self.assert_signed_in(self.sign_in(PASSWORD))
        self.client.logout()
        self.fail(1)
        self.assertFalse(security.is_locked("taylor"))

    def test_unknown_usernames_lock_the_same_way(self):
        # Same behaviour for real and made-up names, so the page doesn't reveal which exist.
        self.fail(5, "nobody")
        self.assertContains(self.sign_in(PASSWORD, "nobody"), "Too many failed sign-in attempts")

    def test_administrator_can_unlock(self):
        self.fail(5)
        self.client.force_login(self.admin)
        page = self.client.get(SECURITY)
        self.assertEqual([row["username"] for row in page.context["locked"]], ["taylor"])
        self.client.post(UNLOCK, {"username": "taylor"})
        self.assertFalse(security.is_locked("taylor"))
        self.assertTrue(SecurityEvent.objects.filter(event=Event.UNLOCKED, username="taylor",
                                                     detail="Unlocked by boss").exists())
        self.client.logout()
        self.assert_signed_in(self.sign_in(PASSWORD))

    def test_only_administrators_can_unlock(self):
        make_user("jordan", roles.FACULTY)
        self.fail(5, "jordan")
        committee = make_user("committee", roles.ASSESSMENT_COMMITTEE)
        for user in (self.user, committee):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.post(UNLOCK, {"username": "jordan"}).status_code, 403)
        self.assertTrue(security.is_locked("jordan"))


class ActivityLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user("taylor", roles.FACULTY)
        cls.admin = make_user("boss", roles.ADMINISTRATOR)

    def events(self, username="taylor"):
        return list(SecurityEvent.objects.filter(username=username).order_by("pk").values_list("event", flat=True))

    def test_sign_in_wrong_password_and_sign_out_are_recorded(self):
        self.client.post(LOGIN, {"username": "taylor", "password": "nope"})
        self.client.post(LOGIN, {"username": "taylor", "password": PASSWORD})
        self.client.post(reverse("accounts:logout"))
        self.assertEqual(self.events(), [Event.LOGIN_FAILED, Event.LOGIN_SUCCESS, Event.LOGOUT])
        row = SecurityEvent.objects.get(event=Event.LOGIN_SUCCESS)
        self.assertEqual((row.user, row.ip_address, row.path), (self.user, "127.0.0.1", LOGIN))

    def test_passwords_are_never_stored(self):
        self.client.post(LOGIN, {"username": "taylor", "password": "secret-typo-123"})
        stored = " ".join(str(value) for row in SecurityEvent.objects.values() for value in row.values())
        self.assertNotIn("secret-typo-123", stored)

    def test_blocked_page_visit_is_recorded(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(SECURITY).status_code, 403)
        row = SecurityEvent.objects.get(event=Event.PERMISSION_DENIED)
        self.assertEqual((row.username, row.path), ("taylor", SECURITY))

    def test_password_change_is_recorded(self):
        self.client.force_login(self.user)
        self.client.post(reverse("accounts:password_change"), {
            "old_password": PASSWORD, "new_password1": "Another-pass-9182", "new_password2": "Another-pass-9182",
        })
        self.assertIn(Event.PASSWORD_CHANGED, self.events())

    def test_only_administrators_can_open_the_log(self):
        committee = make_user("committee", roles.ASSESSMENT_COMMITTEE)
        for user in (self.user, committee):
            self.client.force_login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(SECURITY).status_code, 403)
        self.client.logout()
        self.assertRedirects(self.client.get(SECURITY), f"{LOGIN}?next={SECURITY}", fetch_redirect_response=False)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(SECURITY).status_code, 200)

    def test_log_filters_by_event_and_username(self):
        self.client.post(LOGIN, {"username": "taylor", "password": "nope"})
        self.client.post(LOGIN, {"username": "someone", "password": "nope"})
        self.client.force_login(self.admin)
        page = self.client.get(SECURITY, {"event": "login_failed", "q": "tay"})
        self.assertEqual([row.username for row in page.context["page_obj"]], ["taylor"])
        self.assertEqual(page.context["failed_count"], 2)

    def test_log_cannot_be_edited_in_django_admin(self):
        superuser = get_user_model().objects.create_superuser("root", "root@example.edu", PASSWORD)
        row = security.record(Event.LOGIN_FAILED, username="taylor")
        self.client.force_login(superuser)
        self.assertEqual(self.client.get(reverse("admin:accounts_securityevent_changelist")).status_code, 200)
        self.assertEqual(self.client.post(reverse("admin:accounts_securityevent_delete", args=[row.pk]), {"post": "yes"}).status_code, 403)
        self.assertTrue(SecurityEvent.objects.filter(pk=row.pk).exists())
