from django.contrib import admin

from projects.models import Project
from projects.forms import ProjectForm


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    model = Project
    form = ProjectForm

    list_display = (
        "name",
        "status",
        "start_date",
        "end_date",
        "estimated_hours",
        "actual_hours",
        "progress",
        "created_by",
        "created_at",
        "updated_at",
    )

    list_filter = (
        "status",
        "start_date",
        "end_date",
        "created_at",
    )

    search_fields = (
        "name",
        "description",
        "created_by__username",
        "created_by__email",
    )

    ordering = ("-created_at",)

    list_select_related = ("created_by",)

    readonly_fields = (
        "created_by",
        "created_at",
        "updated_at",
    )

    fieldsets = (
        (
            "Project Information",
            {
                "fields": (
                    "name",
                    "description",
                    "status",
                    "created_by",
                ),
            },
        ),
        (
            "Planning",
            {
                "fields": (
                    "start_date",
                    "end_date",
                ),
            },
        ),
        (
            "Progress and Resources",
            {
                "fields": (
                    "estimated_hours",
                    "actual_hours",
                    "progress",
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
        return (
            request.user.is_active
            and request.user.is_superuser
        )

    def has_delete_permission(self, request, obj=None):
        return False

    # ======================================================
    # ADMIN ACTIONS
    # ======================================================

    def get_actions(self, request):
        actions = super().get_actions(request)

        actions.pop("delete_selected", None)

        return actions