from django.contrib import admin

from .models import Course, Section, SectionMeeting, Semester, TeachingAssignment


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):
    list_display = ("code", "starts_on", "ends_on", "signup_deadline")
    search_fields = ("code",)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("subject_prefix", "course_number", "title", "department", "course_level", "source_provider")
    search_fields = ("subject_prefix", "course_number", "title", "source_id")
    list_filter = ("subject_prefix", "school", "source_provider")


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("course", "number", "class_number", "semester", "modality", "source_provider")
    list_filter = ("semester", "course__subject_prefix", "modality", "source_provider")
    search_fields = ("number", "source_id", "course__subject_prefix", "course__course_number")
    autocomplete_fields = ("course", "semester")
    list_select_related = ("course", "semester")


@admin.register(SectionMeeting)
class SectionMeetingAdmin(admin.ModelAdmin):
    list_display = ("section", "weekday", "start_time", "end_time", "timezone")
    list_filter = ("weekday", "section__semester")
    autocomplete_fields = ("section",)
    search_fields = ("section__number", "section__course__subject_prefix", "section__course__course_number")
    list_select_related = ("section__course", "section__semester")


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("faculty", "section")
    list_filter = ("section__semester",)
    search_fields = ("faculty__display_name", "section__course__subject_prefix", "section__course__course_number")
    autocomplete_fields = ("faculty", "section")
    list_select_related = ("faculty", "section__course", "section__semester")
