from django.contrib.auth import views as auth_views
from django.urls import path, reverse_lazy

from . import committee_review_views, faculty_figma_views, faculty_workflow_views, observation_report_views, notification_views, committee_controls_views, views, workspace_views
from .forms import LockoutAuthenticationForm

app_name = "accounts"

urlpatterns = [
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(redirect_authenticated_user=True, authentication_form=LockoutAuthenticationForm),
        name="login",
    ),
    # Django 5 LogoutView accepts POST only (CSRF-protected).
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password/reset/", auth_views.PasswordResetView.as_view(
        template_name="accounts/password_reset_form.html", email_template_name="accounts/password_reset_email.txt",
        subject_template_name="accounts/password_reset_subject.txt", success_url=reverse_lazy("accounts:password_reset_done")), name="password_reset"),
    path("accounts/password/reset/done/", auth_views.PasswordResetDoneView.as_view(template_name="accounts/password_reset_done.html"), name="password_reset_done"),
    path("accounts/password/reset/<uidb64>/<token>/", views.AuditedPasswordResetConfirmView.as_view(template_name="accounts/password_reset_confirm.html", success_url=reverse_lazy("accounts:password_reset_complete")), name="password_reset_confirm"),
    path("accounts/password/reset/complete/", auth_views.PasswordResetCompleteView.as_view(template_name="accounts/password_reset_complete.html"), name="password_reset_complete"),
    path(
        "accounts/password/change/",
        views.AuditedPasswordChangeView.as_view(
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
    path("dashboard/faculty/my-evaluations/", faculty_figma_views.faculty_my_evaluations, name="faculty_my_evaluations"),
    path("dashboard/faculty/my-observations/", faculty_figma_views.faculty_my_observations, name="faculty_my_observations"),
    path("dashboard/faculty/observer-report/<int:assessment_id>/", observation_report_views.observer_report, name="observer_report"),
    path("dashboard/faculty/assessment/<int:assessment_id>/missed/", observation_report_views.report_missed, name="report_missed"),
    path("dashboard/documents/<int:assessment_id>/<str:document>/", observation_report_views.download_observation_document, name="download_observation_document"),
    path("dashboard/faculty/evaluation-signup/", faculty_figma_views.faculty_evaluation_signup, name="faculty_evaluation_signup"),
    path("dashboard/faculty/profile/", views.faculty_profile, name="faculty_profile"),
    path("dashboard/faculty/observation-requests/", views.faculty_observation_requests, name="faculty_observation_requests"),
    path("dashboard/faculty/choose-observers/", views.faculty_invite_observers, name="faculty_invite_observers"),
    path("dashboard/faculty/observation-requests/<int:request_id>/respond/", views.faculty_observation_request_action, name="faculty_observation_request_action"),
    path("dashboard/faculty/offers/<int:offer_id>/respond/", views.faculty_offer_response, name="faculty_offer_response"),
    path("dashboard/faculty/offers/<int:offer_id>/select/", views.faculty_select_observer, name="faculty_select_observer"),
    path("dashboard/notifications/", notification_views.inbox, name="notifications"),
    path("dashboard/notifications/<int:notice_id>/read/", notification_views.mark_read, name="notification_read"),
    path("help/", workspace_views.help_guidance, name="help"),
    path("dashboard/faculty/evaluation-form/", faculty_workflow_views.evaluation_document, {"document": "form"}, name="evaluation_form"),
    path("dashboard/faculty/evaluation-review/", faculty_workflow_views.evaluation_document, {"document": "review"}, name="evaluation_review"),
    path("dashboard/committee/", workspace_views.committee_overview, name="committee_dashboard"),
    path("dashboard/committee/cycles/", workspace_views.committee_cycles, name="committee_cycles"),
    path("dashboard/committee/cycles/sync/", workspace_views.committee_sync_cycles, name="committee_sync_cycles"),
    path("dashboard/committee/cycles/new/", workspace_views.cycle_edit, name="committee_cycle_create"),
    path("dashboard/committee/cycles/<int:cycle_id>/", workspace_views.cycle_edit, name="committee_cycle_edit"),
    path("dashboard/committee/faculty/", committee_review_views.committee_faculty, name="committee_faculty"),
    path("dashboard/committee/assessments/<int:assessment_id>/status/", workspace_views.committee_transition, name="committee_transition"),
    path("dashboard/committee/assessments/<int:assessment_id>/coordinate/", workspace_views.committee_coordinate_observer, name="committee_coordinate_observer"),
    path("dashboard/committee/assignments/", workspace_views.committee_assignments, name="committee_assignments"),
    path("dashboard/committee/assignments/<int:request_id>/cancel/", workspace_views.committee_cancel_request, name="committee_cancel_request"),
    path("dashboard/committee/reports/", workspace_views.committee_reports, name="committee_reports"),
    path("dashboard/committee/survey/<int:semester_id>/", workspace_views.survey_edit, name="committee_survey"),
    path("dashboard/committee/templates/<int:semester_id>/", committee_controls_views.edit_template, name="committee_template"),
    path("dashboard/committee/deadlines/<int:semester_id>/", committee_controls_views.edit_deadlines, name="committee_deadlines"),
    path("dashboard/committee/reminders/<int:semester_id>/", committee_controls_views.send_reminders, name="committee_send_reminders"),
    path("dashboard/admin/", workspace_views.administrator_dashboard, name="admin_dashboard"),
    path("dashboard/admin/faculty/", workspace_views.admin_faculty, name="admin_faculty"),
    path("dashboard/admin/assessments/<int:assessment_id>/observers/", workspace_views.admin_observer_recommendations, name="admin_observer_recommendations"),
    path("dashboard/admin/faculty/new/", workspace_views.faculty_edit, name="admin_faculty_create"),
    path("dashboard/admin/faculty/<int:faculty_id>/", workspace_views.faculty_detail, name="admin_faculty_detail"),
    path("dashboard/admin/faculty/<int:faculty_id>/edit/", workspace_views.faculty_edit, name="admin_faculty_edit"),
    path("dashboard/admin/accounts/", workspace_views.admin_accounts, name="admin_accounts"),
    path("dashboard/admin/accounts/new/", workspace_views.account_edit, name="admin_account_create"),
    path("dashboard/admin/accounts/<int:account_id>/", workspace_views.account_edit, name="admin_account_edit"),
    path("dashboard/admin/courses/", workspace_views.admin_courses, name="admin_courses"),
    path("dashboard/admin/courses/new/", workspace_views.course_edit, name="admin_course_create"),
    path("dashboard/admin/courses/<int:course_id>/", workspace_views.course_detail, name="admin_course_detail"),
    path("dashboard/admin/courses/<int:course_id>/edit/", workspace_views.course_edit, name="admin_course_edit"),
    path("dashboard/admin/imports/", workspace_views.admin_imports, name="admin_imports"),
    path("dashboard/admin/security/", workspace_views.admin_security, name="admin_security"),
    path("dashboard/admin/security/unlock/", workspace_views.admin_security_unlock, name="admin_security_unlock"),
]
