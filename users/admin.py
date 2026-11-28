from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.forms import UserChangeForm

from django.core.exceptions import ValidationError

from users.models import User
from users.forms import UserModelValidationMixin

from core.admin_mixins import (
    SuperuserAdminMixin,
    NoBulkActionsAdminMixin,
)


# ==========================================================
# ADMIN USER CHANGE FORM
# ==========================================================


class AdminUserChangeForm(
    UserModelValidationMixin,
    UserChangeForm,
):

    class Meta(UserChangeForm.Meta):

        model = User
        fields = "__all__"

    def clean(self):

        cleaned_data = super().clean()

        if self.instance.pk is None:

            return cleaned_data

        original_user = User.objects.filter(
            pk=self.instance.pk,
        ).first()

        if original_user is None:

            raise ValidationError(
                "The user account no longer exists."
            )

        is_superuser = cleaned_data.get(
            "is_superuser",
            original_user.is_superuser,
        )

        # ==================================================
        # SUPERUSER PRIVILEGE INTEGRITY
        # ==================================================

        if (
            original_user.is_superuser
            and not is_superuser
            and original_user.account_type
            == User.AccountType.MEMBER
        ):

            if original_user.created_by_id is None:

                raise ValidationError(
                    "Superuser privileges cannot be removed "
                    "from a member account without a creator."
                )

            if original_user.created_users.exists():

                raise ValidationError(
                    "Superuser privileges cannot be removed "
                    "because this account has created "
                    "other users."
                )

        return cleaned_data


# ==========================================================
# USER ADMINISTRATION
# ==========================================================


@admin.register(User)
class CustomUserAdmin(
    NoBulkActionsAdminMixin,
    SuperuserAdminMixin,
    UserAdmin,
):

    model = User

    form = AdminUserChangeForm

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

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

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "account_type",
        "created_by",
        "last_activity",
        "created_at",
        "updated_at",
    )

    # ======================================================
    # FIELDSETS
    # ======================================================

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

        return tuple(dict.fromkeys(readonly_fields))