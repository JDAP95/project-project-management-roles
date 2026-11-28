from django.contrib import admin

from core.admin_mixins import SuperuserModelAdmin

from .models import Role
from .forms import RoleForm


# ==========================================================
# ROLE ADMINISTRATION
# ==========================================================


@admin.register(Role)
class RoleAdmin(SuperuserModelAdmin):

    model = Role
    form = RoleForm

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

    list_display = (
        "code",
        "name",
        "description",
        "is_active",
        "is_system_role",
        "created_at",
        "updated_at",
    )

    list_filter = (
        "is_active",
    )

    search_fields = (
        "code",
        "name",
        "description",
    )

    ordering = ("name",)

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    # ======================================================
    # FIELDSETS
    # ======================================================

    fieldsets = (
        (
            "Role Information",
            {
                "fields": (
                    "code",
                    "name",
                    "description",
                    "is_active",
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
        description="System Role",
    )
    def is_system_role(self, obj):

        return obj.is_reserved

    # ======================================================
    # ADMIN PERMISSIONS
    # ======================================================

    def has_change_permission(self, request, obj=None):

        if not super().has_change_permission(request, obj):

            return False

        return obj is None or not obj.is_reserved

    def has_delete_permission(self, request, obj=None):

        if not super().has_delete_permission(request, obj):

            return False

        if obj is None:

            return True

        return (
            not obj.is_reserved
            and not obj.assignments.exists()
        )