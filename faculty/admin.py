from django.contrib import admin

from .models import Faculty


@admin.register(Faculty)
class FacultyAdmin(admin.ModelAdmin):
    list_display = ("display_name", "department", "school", "rank", "last_completed_evaluation")
    list_filter = ("department", "school", "rank")
    search_fields = ("display_name",)
