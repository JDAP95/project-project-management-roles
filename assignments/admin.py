from django.contrib import admin

from assignments.models import Assignment


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    model = Assignment

    list_display = (
        "user",
        "role",
        "project",
        "is_project_owner",
        "is_system_role",
        "created_at",
        "updated_at",
    )

    list_filter = (
        "role",
        "project",
        "created_at",
    )

    search_fields = (
        "user__username",
        "user__email",
        "role__code",
        "role__name",
        "project__name",
    )

    ordering = (
        "project__name",
        "user__username",
    )

    list_select_related = (
        "user",
        "role",
        "project",
    )

    readonly_fields = (
        "user",
        "role",
        "project",
        "created_at",
        "updated_at",
    )

    fieldsets = (
        (
            "Assignment Information",
            {
                "fields": (
                    "user",
                    "role",
                    "project",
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
    # DISPLAY METHODS
    # ======================================================

    @admin.display(
        boolean=True,
        description="Project Owner",
    )
    def is_project_owner(self, obj):
        return obj.user_id == obj.project.created_by_id

    @admin.display(
        boolean=True,
        description="System Role",
    )
    def is_system_role(self, obj):
        return obj.role.is_reserved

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