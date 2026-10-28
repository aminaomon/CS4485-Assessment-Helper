from django.urls import path

from observations import views as observation_views

from . import views

app_name = "evaluations"

urlpatterns = [
    path("eligibility/", views.eligibility_api, name="eligibility"),
    path("enroll/", views.enroll_api, name="enroll"),
    path("<int:assessment_id>/status/", views.assessment_status_api, name="status"),
    path("<int:assessment_id>/observer-requests/", observation_views.observer_requests_api, name="observer_requests"),
    path("observer-requests/<int:request_id>/", observation_views.observer_request_api, name="observer_request"),
]
