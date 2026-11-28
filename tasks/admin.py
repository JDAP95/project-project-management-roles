from django.contrib import admin

from core.admin_mixins import ReadOnlyModelAdmin

from .models import Task


# ==========================================================
# TASK ADMINISTRATION
# ==========================================================


@admin.register(Task)
class TaskAdmin(ReadOnlyModelAdmin):

    model = Task

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

    list_display = (
        "title",
        "project",
        "status",
        "priority",
        "assigned_to",
        "created_by",
        "estimated_hours",
        "actual_hours",
        "due_date",
        "started_at",
        "completed_at",
        "created_at",
        "updated_at",
    )

    list_filter = (
        "status",
        "priority",
        "project",
        "due_date",
        "created_at",
        "completed_at",
    )

    search_fields = (
        "title",
        "description",
        "project__name",
        "assigned_to__username",
        "created_by__username",
    )

    ordering = (
        "-created_at",
    )

    # ======================================================
    # QUERY OPTIMIZATION
    # ======================================================

    list_select_related = (
        "project",
        "assigned_to",
        "created_by",
    )

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "title",
        "description",
        "project",
        "status",
        "priority",
        "assigned_to",
        "created_by",
        "estimated_hours",
        "actual_hours",
        "due_date",
        "started_at",
        "completed_at",
        "created_at",
        "updated_at",
    )

    # ======================================================
    # FIELDSETS
    # ======================================================

    fieldsets = (
        (
            "Task Information",
            {
                "fields": (
                    "title",
                    "description",
                    "project",
                    "status",
                    "priority",
                ),
            },
        ),
        (
            "Assignment Information",
            {
                "fields": (
                    "assigned_to",
                    "created_by",
                ),
            },
        ),
        (
            "Time and Resources",
            {
                "fields": (
                    "estimated_hours",
                    "actual_hours",
                    "due_date",
                ),
            },
        ),
        (
            "Task Lifecycle",
            {
                "fields": (
                    "started_at",
                    "completed_at",
                ),
            },
        ),
        (
            "Audit Information",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
            },
        ),
    )