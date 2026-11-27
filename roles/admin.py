from django.contrib import admin

from .models import Role
from .forms import RoleForm


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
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
        return (
            request.user.is_active
            and request.user.is_superuser
        )

    def has_change_permission(self, request, obj=None):
        if not (
            request.user.is_active
            and request.user.is_superuser
        ):
            return False

        if obj is not None and obj.is_reserved:
            return False

        return True

    def has_delete_permission(self, request, obj=None):
        if not (
            request.user.is_active
            and request.user.is_superuser
        ):
            return False

        if obj is not None:
            if obj.is_reserved:
                return False

            if obj.assignments.exists():
                return False

        return True

    # ======================================================
    # ADMIN ACTIONS
    # ======================================================

    def get_actions(self, request):
        actions = super().get_actions(request)

        actions.pop("delete_selected", None)

        return actions