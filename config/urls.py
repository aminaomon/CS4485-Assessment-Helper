"""Project routes. Hadi can mount accounts.urls here when auth is ready."""
from django.contrib import admin
from django.urls import path

from .views import health

urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/", health, name="health"),
]
