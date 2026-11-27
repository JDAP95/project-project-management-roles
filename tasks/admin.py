from django.contrib import admin

from tasks.models import Task


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    model = Task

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

    ordering = ("-created_at",)

    list_select_related = (
        "project",
        "assigned_to",
        "created_by",
    )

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

    # ======================================================
    # ADMIN PERMISSIONS
    # ======================================================

    def has_module_permission(self, request):
        return (
            request.user.is_active
            and request.user.is_superuser
        )

    def has_view_permission(self, request, obj=None):
        return (
            request.user.is_active
            and request.user.is_superuser
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    # ======================================================
    # ADMIN ACTIONS
    # ======================================================

    def get_actions(self, request):
        return {}