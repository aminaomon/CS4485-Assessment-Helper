from django.contrib import admin

from .models import FacultyAccountLink


@admin.register(FacultyAccountLink)
class FacultyAccountLinkAdmin(admin.ModelAdmin):
    list_display = ("account", "faculty")
    search_fields = ("account__username", "account__email", "faculty__display_name")
    autocomplete_fields = ("faculty",)
