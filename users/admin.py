from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from users.models import User

from core.admin_mixins import (
    SuperuserAdminMixin,
    NoBulkActionsAdminMixin,
)


@admin.register(User)
class CustomUserAdmin(
    NoBulkActionsAdminMixin,
    SuperuserAdminMixin,
    UserAdmin,
):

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

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    # ======================================================
    # SUPERUSER PROTECTION
    # ======================================================

    def get_readonly_fields(self, request, obj=None):

        readonly_fields = list(
            super().get_readonly_fields(request, obj)
        )

        if obj is not None and obj.pk == request.user.pk:

            readonly_fields.extend(
                (
                    "is_active",
                    "is_staff",
                    "is_superuser",
                )
            )

        return tuple(readonly_fields)