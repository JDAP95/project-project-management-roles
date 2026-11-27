from django.contrib import admin

from core.admin_mixins import SuperuserModelAdmin

from .models import Role
from .forms import RoleForm


@admin.register(Role)
class RoleAdmin(SuperuserModelAdmin):

    model = Role
    form = RoleForm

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

    readonly_fields = (
        "created_at",
        "updated_at",
    )

    ordering = ("name",)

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

        if obj is not None and obj.is_reserved:
            return False

        return True

    def has_delete_permission(self, request, obj=None):

        if not super().has_delete_permission(request, obj):
            return False

        if obj is not None:

            if obj.is_reserved:
                return False

            if obj.assignments.exists():
                return False

        return True