from django.contrib import admin

from .models import EvaluationCycle


@admin.register(EvaluationCycle)
class EvaluationCycleAdmin(admin.ModelAdmin):
    list_display = ("faculty", "semester", "status", "due_date")
    list_filter = ("semester", "status")
    search_fields = ("faculty__display_name", "semester__code")
    autocomplete_fields = ("faculty", "semester")
    list_select_related = ("faculty", "semester")
