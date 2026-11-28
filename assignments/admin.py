from django.contrib import admin

from core.admin_mixins import ReadOnlyModelAdmin

from .models import Assignment


# ==========================================================
# ASSIGNMENT ADMINISTRATION
# ==========================================================


@admin.register(Assignment)
class AssignmentAdmin(ReadOnlyModelAdmin):

    model = Assignment

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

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

    # ======================================================
    # QUERY OPTIMIZATION
    # ======================================================

    list_select_related = (
        "user",
        "role",
        "project",
    )

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "user",
        "role",
        "project",
        "created_at",
        "updated_at",
    )

    # ======================================================
    # FIELDSETS
    # ======================================================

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