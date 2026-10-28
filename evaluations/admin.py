from django.contrib import admin

from .models import EvaluationCycle, EvaluationSignup


@admin.register(EvaluationCycle)
class EvaluationCycleAdmin(admin.ModelAdmin):
    list_display = ("faculty", "semester", "status", "due_date")
    list_filter = ("semester", "status")
    search_fields = ("faculty__display_name", "semester__code")
    autocomplete_fields = ("faculty", "semester")
    list_select_related = ("faculty", "semester")


@admin.register(EvaluationSignup)
class EvaluationSignupAdmin(admin.ModelAdmin):
    list_display = ("evaluation_cycle", "submitted_at", "section_count")
    list_select_related = ("evaluation_cycle__faculty", "evaluation_cycle__semester")
    filter_horizontal = ("sections",)
    search_fields = ("evaluation_cycle__faculty__display_name", "evaluation_cycle__semester__code")

    @admin.display(description="Selected sections")
    def section_count(self, signup):
        return signup.sections.count()
