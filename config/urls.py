"""Project routes. accounts.urls owns login/logout and the role dashboards."""
from django.contrib import admin
from django.urls import include, path

from .views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health, name="health"),
    path("evaluations/", include("evaluations.urls")),
    path("", include("accounts.urls")),
]
