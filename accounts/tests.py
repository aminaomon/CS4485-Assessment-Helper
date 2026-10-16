import datetime
from io import StringIO

from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse

from faculty.models import Faculty

from . import roles
from .faculty_link import FacultyLinkMissing, get_faculty_for_user
from .models import FacultyAccountLink

PASSWORD = "fictional-Test-pass-42"
User = get_user_model()

FACULTY_URL = reverse("accounts:faculty_dashboard")
COMMITTEE_URL = reverse("accounts:committee_dashboard")
ADMIN_URL = reverse("accounts:admin_dashboard")
LOGIN_URL = reverse("accounts:login")
LOGOUT_URL = reverse("accounts:logout")
HOME_URL = reverse("accounts:dashboard")


def make_faculty(name, **extra):
    fields = dict(
        department="Computer Science", rank="Assistant Professor",
        last_completed_evaluation=datetime.date(2025, 1, 1),
    )
    fields.update(extra)
    return Faculty.objects.create(display_name=name, **fields)


def make_user(username, *role_names, faculty=None, **extra):
    user = User.objects.create_user(username=username, password=PASSWORD, **extra)
    user.groups.set(Group.objects.get(name=name) for name in role_names)
    if faculty is not None:
        FacultyAccountLink.objects.create(account=user, faculty=faculty)
    return user


class RoleGroupsTests(TestCase):
    def test_migration_creates_three_role_groups(self):
        self.assertEqual(
            set(Group.objects.values_list("name", flat=True)) & set(roles.ALL_ROLES),
            set(roles.ALL_ROLES),
        )


class LoginLogoutTests(TestCase):
    def setUp(self):
        self.user = make_user("faculty1", roles.FACULTY, faculty=make_faculty("Taylor Morgan"))

    def test_password_is_hashed(self):
        self.assertNotEqual(self.user.password, PASSWORD)
        self.assertTrue(self.user.password.startswith(("pbkdf2_", "argon2", "bcrypt", "scrypt")))

    def test_login_page_renders(self):
        self.assertContains(self.client.get(LOGIN_URL), "Sign in")

    def test_valid_login_creates_session_and_routes_to_dashboard(self):
        response = self.client.post(LOGIN_URL, {"username": "faculty1", "password": PASSWORD}, follow=True)
        self.assertEqual(int(self.client.session[SESSION_KEY]), self.user.pk)
        self.assertEqual(response.redirect_chain[-1][0], FACULTY_URL)

    def test_wrong_password_is_rejected(self):
        response = self.client.post(LOGIN_URL, {"username": "faculty1", "password": "wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "didn't match")
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_inactive_user_cannot_log_in(self):
        self.user.is_active = False
        self.user.save()
        self.client.post(LOGIN_URL, {"username": "faculty1", "password": PASSWORD})
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_logout_ends_session(self):
        self.client.login(username="faculty1", password=PASSWORD)
        response = self.client.post(LOGOUT_URL)
        self.assertRedirects(response, LOGIN_URL, fetch_redirect_response=False)
        self.assertNotIn(SESSION_KEY, self.client.session)
        response = self.client.get(FACULTY_URL)
        self.assertRedirects(response, f"{LOGIN_URL}?next={FACULTY_URL}")

    def test_logout_rejects_get(self):
        self.client.login(username="faculty1", password=PASSWORD)
        self.assertEqual(self.client.get(LOGOUT_URL).status_code, 405)
        self.assertIn(SESSION_KEY, self.client.session)


class RoleAccessTests(TestCase):
    """Each role reaches only its own dashboard, even by typing the URL."""

    @classmethod
    def setUpTestData(cls):
        make_user("faculty1", roles.FACULTY, faculty=make_faculty("Taylor Morgan"))
        make_user("committee1", roles.ASSESSMENT_COMMITTEE)
        make_user("admin1", roles.ADMINISTRATOR)
        make_user("norole")

    def login(self, username):
        self.assertTrue(self.client.login(username=username, password=PASSWORD))

    def assert_access(self, username, allowed):
        self.login(username)
        for url in (FACULTY_URL, COMMITTEE_URL, ADMIN_URL):
            with self.subTest(user=username, url=url):
                expected = 200 if url == allowed else 403
                self.assertEqual(self.client.get(url).status_code, expected)

    def test_anonymous_is_redirected_to_login(self):
        for url in (HOME_URL, FACULTY_URL, COMMITTEE_URL, ADMIN_URL):
            with self.subTest(url=url):
                self.assertRedirects(
                    self.client.get(url), f"{LOGIN_URL}?next={url}", fetch_redirect_response=False
                )

    def test_faculty_access(self):
        self.assert_access("faculty1", FACULTY_URL)

    def test_committee_access(self):
        self.assert_access("committee1", COMMITTEE_URL)

    def test_administrator_access(self):
        self.assert_access("admin1", ADMIN_URL)

    def test_user_without_role_is_denied_everywhere(self):
        self.assert_access("norole", None)
        self.assertEqual(self.client.get(HOME_URL).status_code, 403)

    def test_home_routes_each_role_to_its_dashboard(self):
        for username, url in (
            ("faculty1", FACULTY_URL), ("committee1", COMMITTEE_URL), ("admin1", ADMIN_URL),
        ):
            with self.subTest(user=username):
                self.login(username)
                self.assertRedirects(self.client.get(HOME_URL), url, fetch_redirect_response=False)

    def test_multi_role_user_lands_on_highest_role_and_keeps_both(self):
        user = User.objects.get(username="faculty1")
        user.groups.add(Group.objects.get(name=roles.ASSESSMENT_COMMITTEE))
        self.login("faculty1")
        self.assertRedirects(self.client.get(HOME_URL), COMMITTEE_URL, fetch_redirect_response=False)
        self.assertEqual(self.client.get(FACULTY_URL).status_code, 200)
        self.assertEqual(self.client.get(ADMIN_URL).status_code, 403)

    def test_superuser_counts_as_administrator(self):
        User.objects.create_superuser("root", "root@example.edu", PASSWORD)
        self.assert_access("root", ADMIN_URL)

    def test_removing_role_revokes_access_on_next_request(self):
        self.login("committee1")
        self.assertEqual(self.client.get(COMMITTEE_URL).status_code, 200)
        User.objects.get(username="committee1").groups.clear()
        self.assertEqual(self.client.get(COMMITTEE_URL).status_code, 403)


class FacultyAccountLinkTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.taylor = make_faculty("Taylor Morgan")
        cls.jordan = make_faculty("Jordan Lee", rank="Associate Professor")
        cls.taylor_user = make_user("tmorgan", roles.FACULTY, faculty=cls.taylor)
        cls.jordan_user = make_user("jlee", roles.FACULTY, faculty=cls.jordan)

    def test_each_account_resolves_to_its_own_faculty(self):
        self.assertEqual(get_faculty_for_user(self.taylor_user), self.taylor)
        self.assertEqual(get_faculty_for_user(self.jordan_user), self.jordan)

    def test_resolution_is_consistent_across_logins(self):
        for _ in range(3):
            self.client.login(username="jlee", password=PASSWORD)
            response = self.client.get(FACULTY_URL)
            self.assertEqual(response.context["faculty"], self.jordan)
            self.assertContains(response, "Jordan Lee")
            self.assertNotContains(response, "Taylor Morgan")
            self.client.post(LOGOUT_URL)

    def test_missing_link_raises_and_never_guesses(self):
        # Username and display name both look like "Taylor Morgan": still no match.
        user = make_user("Taylor Morgan", roles.FACULTY, email="tmorgan@example.edu")
        with self.assertRaises(FacultyLinkMissing):
            get_faculty_for_user(user)

    def test_missing_link_shows_safe_page_not_other_faculty(self):
        make_user("unlinked", roles.FACULTY)
        self.client.login(username="unlinked", password=PASSWORD)
        response = self.client.get(FACULTY_URL)
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "isn't linked", status_code=403)
        self.assertNotContains(response, "Taylor Morgan", status_code=403)
        self.assertNotContains(response, "Jordan Lee", status_code=403)

    def test_inactive_account_does_not_resolve(self):
        self.taylor_user.is_active = False
        with self.assertRaises(FacultyLinkMissing):
            get_faculty_for_user(self.taylor_user)

    def test_one_faculty_cannot_be_linked_to_two_accounts(self):
        other = make_user("impostor", roles.FACULTY)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FacultyAccountLink.objects.create(account=other, faculty=self.taylor)

    def test_one_account_cannot_be_linked_to_two_faculty(self):
        third = make_faculty("Avery Chen")
        with self.assertRaises(IntegrityError), transaction.atomic():
            FacultyAccountLink.objects.create(account=self.taylor_user, faculty=third)

    def test_deleting_linked_faculty_is_blocked(self):
        with self.assertRaises(ProtectedError):
            self.taylor.delete()

    def test_deleting_account_removes_its_link_only(self):
        self.taylor_user.delete()
        self.assertFalse(FacultyAccountLink.objects.filter(faculty=self.taylor).exists())
        self.assertTrue(Faculty.objects.filter(pk=self.taylor.pk).exists())


class SeedDemoUsersTests(TestCase):
    def test_seed_is_idempotent_and_links_correctly(self):
        for _ in range(2):
            call_command("seed_demo_users", password=PASSWORD, stdout=StringIO())
        self.assertEqual(User.objects.filter(username__startswith="demo.").count(), 5)
        self.assertEqual(
            get_faculty_for_user(User.objects.get(username="demo.faculty")).display_name,
            "Taylor Morgan",
        )
        self.assertEqual(
            get_faculty_for_user(User.objects.get(username="demo.faculty2")).display_name,
            "Jordan Lee",
        )
        with self.assertRaises(FacultyLinkMissing):
            get_faculty_for_user(User.objects.get(username="demo.unlinked"))

    def test_three_demo_users_reach_their_dashboards(self):
        call_command("seed_demo_users", password=PASSWORD, stdout=StringIO())
        for username, url in (
            ("demo.faculty", FACULTY_URL),
            ("demo.committee", COMMITTEE_URL),
            ("demo.admin", ADMIN_URL),
        ):
            with self.subTest(user=username):
                response = self.client.post(
                    LOGIN_URL, {"username": username, "password": PASSWORD}, follow=True
                )
                self.assertEqual(response.redirect_chain[-1][0], url)
                self.assertEqual(response.status_code, 200)
                self.client.post(LOGOUT_URL)


class DjangoAdminAccessTests(TestCase):
    def test_administrator_can_manage_accounts_faculty_and_links(self):
        make_user("admin1", roles.ADMINISTRATOR, is_staff=True)
        self.client.login(username="admin1", password=PASSWORD)
        for url in (
            reverse("admin:index"),
            reverse("admin:auth_user_changelist"),
            reverse("admin:faculty_faculty_changelist"),
            reverse("admin:faculty_faculty_add"),
            reverse("admin:accounts_facultyaccountlink_changelist"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_faculty_cannot_open_django_admin(self):
        make_user("faculty1", roles.FACULTY, faculty=make_faculty("Taylor Morgan"))
        self.client.login(username="faculty1", password=PASSWORD)
        response = self.client.get(reverse("admin:faculty_faculty_changelist"))
        self.assertRedirects(
            response,
            f"{reverse('admin:login')}?next={reverse('admin:faculty_faculty_changelist')}",
            fetch_redirect_response=False,
        )


class PasswordChangeTests(TestCase):
    NEW_PASSWORD = "brand-New-pass-77"
    CHANGE_URL = reverse("accounts:password_change")

    def setUp(self):
        self.user = make_user("faculty1", roles.FACULTY, faculty=make_faculty("Taylor Morgan"))
        self.client.login(username="faculty1", password=PASSWORD)

    def change(self, old=PASSWORD, new1=NEW_PASSWORD, new2=NEW_PASSWORD, client=None):
        return (client or self.client).post(self.CHANGE_URL, {
            "old_password": old, "new_password1": new1, "new_password2": new2,
        })

    def test_anonymous_is_sent_to_login(self):
        self.client.logout()
        self.assertRedirects(
            self.client.get(self.CHANGE_URL), f"{LOGIN_URL}?next={self.CHANGE_URL}",
            fetch_redirect_response=False,
        )

    def test_every_dashboard_links_to_change_password(self):
        self.assertContains(self.client.get(FACULTY_URL), self.CHANGE_URL)

    def test_change_password_success(self):
        response = self.change()
        self.assertRedirects(
            response, reverse("accounts:password_change_done"), fetch_redirect_response=False
        )
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(self.NEW_PASSWORD))
        self.assertFalse(self.user.check_password(PASSWORD))
        # Current session stays signed in.
        self.assertEqual(self.client.get(FACULTY_URL).status_code, 200)

    def test_new_password_works_for_login_and_old_one_does_not(self):
        self.change()
        self.client.post(LOGOUT_URL)
        self.assertFalse(self.client.login(username="faculty1", password=PASSWORD))
        self.assertTrue(self.client.login(username="faculty1", password=self.NEW_PASSWORD))

    def test_wrong_old_password_is_rejected(self):
        response = self.change(old="not-my-password")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your old password was entered incorrectly")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_mismatched_new_passwords_are_rejected(self):
        response = self.change(new2="something-Else-99")
        self.assertContains(response, "The two password fields")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_weak_new_password_is_rejected(self):
        for weak in ("12345678", "password", "short"):
            with self.subTest(weak=weak):
                response = self.change(new1=weak, new2=weak)
                self.assertEqual(response.status_code, 200)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password(PASSWORD))

    def test_other_sessions_are_signed_out(self):
        other = Client()
        other.login(username="faculty1", password=PASSWORD)
        self.assertEqual(other.get(FACULTY_URL).status_code, 200)
        self.change()
        self.assertRedirects(
            other.get(FACULTY_URL), f"{LOGIN_URL}?next={FACULTY_URL}", fetch_redirect_response=False
        )

    def test_change_requires_post_with_csrf(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.login(username="faculty1", password=PASSWORD)
        self.assertEqual(self.change(client=csrf_client).status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
