from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import views

app_name = "accounts"

urlpatterns = [
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(redirect_authenticated_user=True),
        name="login",
    ),
    # Django 5 LogoutView accepts POST only (CSRF-protected).
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    # Signed-in users change their own password. Django keeps this session
    # signed in and ends the account's other sessions.
    path(
        "accounts/password/change/",
        auth_views.PasswordChangeView.as_view(
            template_name="accounts/password_change_form.html",
            success_url=reverse_lazy("accounts:password_change_done"),
        ),
        name="password_change",
    ),
    path(
        "accounts/password/change/done/",
        auth_views.PasswordChangeDoneView.as_view(
            template_name="accounts/password_change_done.html",
        ),
        name="password_change_done",
    ),
    path("", views.dashboard, name="dashboard"),
    path("dashboard/faculty/", views.faculty_dashboard, name="faculty_dashboard"),
    path(
        "dashboard/faculty/evaluation-signup/",
        views.faculty_evaluation_signup,
        name="faculty_evaluation_signup",
    ),
    path(
        "dashboard/faculty/profile/",
        views.faculty_profile,
        name="faculty_profile",
    ),
    path("dashboard/committee/", views.committee_dashboard, name="committee_dashboard"),
    path("dashboard/admin/", views.admin_dashboard, name="admin_dashboard"),
]
