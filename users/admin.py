from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from users.models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    model = User

    list_display = (
        "username",
        "email",
        "job_title",
        "account_type",
        "created_by",
        "productivity_score",
        "is_superuser",
        "is_staff",
        "is_active",
    )

    list_filter = (
        "account_type",
        "is_superuser",
        "is_staff",
        "is_active",
        "groups",
    )

    search_fields = (
        "username",
        "first_name",
        "last_name",
        "email",
        "job_title",
        "created_by__username",
    )

    ordering = ("username",)

    list_select_related = ("created_by",)

    readonly_fields = (
        "account_type",
        "created_by",
        "last_activity",
        "created_at",
        "updated_at",
    )

    fieldsets = UserAdmin.fieldsets + (
        (
            "Account Information",
            {
                "fields": (
                    "account_type",
                    "created_by",
                ),
            },
        ),
        (
            "JDProTeam Information",
            {
                "fields": (
                    "job_title",
                    "timezone",
                    "last_activity",
                    "productivity_score",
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

    add_fieldsets = UserAdmin.add_fieldsets + (
        (
            "JDProTeam Information",
            {
                "fields": (
                    "email",
                    "job_title",
                    "timezone",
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