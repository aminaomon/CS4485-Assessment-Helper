from django.contrib import admin

from .models import FacultyAccountLink, SecurityEvent


@admin.register(FacultyAccountLink)
class FacultyAccountLinkAdmin(admin.ModelAdmin):
    list_display = ("account", "faculty")
    search_fields = ("account__username", "account__email", "faculty__display_name")
    autocomplete_fields = ("faculty",)


@admin.register(SecurityEvent)
class SecurityEventAdmin(admin.ModelAdmin):
    """Read-only: the log is evidence, so nobody edits or deletes rows here."""

    list_display = ("created_at", "username", "event", "path", "ip_address")
    list_filter = ("event",)
    search_fields = ("username", "path")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
