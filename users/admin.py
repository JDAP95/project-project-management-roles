import logging
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin, GroupAdmin
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group

from django.contrib import messages

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)

from django.db import (
    IntegrityError,
    OperationalError,
    router,
    transaction,
)

from django.shortcuts import redirect
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters

from users.security import (
    validate_current_actor_credentials,
)

from users.models import User
from users.forms import UserModelValidationMixin

from users.services import (
    change_user_status,
    UserStatusConflictError,
)

from core.permissions import can_access_admin

from core.admin_mixins import (
    SuperuserAdminMixin,
    NoBulkActionsAdminMixin,
)

logger = logging.getLogger(__name__)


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
    # ADMIN USER PERSISTENCE
    # ======================================================

    def save_model(self, request, obj, form, change):

        if not change:

            raise PermissionDenied(
                "Administrative account creation is disabled."
            )

        using = router.db_for_write(
            self.model,
            instance=obj,
        )

        with transaction.atomic(using=using):

            # ==============================================
            # CURRENT ACTOR AND TARGET
            # ==============================================

            users = {
                user.pk: user
                for user in (
                    User.objects
                    .using(using)
                    .select_for_update()
                    .filter(
                        pk__in=(
                            request.user.pk,
                            obj.pk,
                        ),
                    )
                    .order_by("pk")
                )
            }

            current_actor = users.get(request.user.pk)
            current_user = users.get(obj.pk)

            if (
                current_actor is None
                or not can_access_admin(current_actor)
            ):

                raise PermissionDenied(
                    "Administrative privileges are required."
                )

            validate_current_actor_credentials(
                actor=request.user,
                current_actor=current_actor,
            )

            if current_user is None:

                raise UserStatusConflictError(
                    "The user account no longer exists."
                )

            # ==============================================
            # CHANGED FIELD DETECTION
            # ==============================================

            changed_fields = set(form.changed_data)

            status_changed = (
                "is_active" in changed_fields
            )

            requested_status = obj.is_active

            # ==============================================
            # SELF-PRIVILEGE PROTECTION
            # ==============================================

            if (
                obj.pk == request.user.pk
                and changed_fields.intersection({
                    "is_active",
                    "is_staff",
                    "is_superuser",
                })
            ):

                raise PermissionDenied(
                    "You cannot modify your own "
                    "administrative privileges."
                )

            # ==============================================
            # CONTROLLED EDITABLE FIELDS
            # ==============================================

            editable_fields = {
                "username",
                "first_name",
                "last_name",
                "email",
                "is_staff",
                "is_superuser",
                "last_login",
                "date_joined",
                "job_title",
                "timezone",
                "productivity_score",
            }

            update_fields = (
                changed_fields & editable_fields
            )

            # ==============================================
            # PRESERVE CURRENT PERSISTED VALUES
            # ==============================================

            for field in obj._meta.concrete_fields:

                if (
                    not field.primary_key
                    and field.name not in update_fields
                ):

                    setattr(
                        obj,
                        field.attname,
                        getattr(
                            current_user,
                            field.attname,
                        ),
                    )

            # ==============================================
            # SUPERUSER PRIVILEGE INTEGRITY
            # ==============================================

            if (
                current_user.is_superuser
                and not obj.is_superuser
                and obj.account_type
                == User.AccountType.MEMBER
            ):

                if (
                    obj.created_by_id is None
                    or current_user.created_users.exists()
                ):

                    raise ValidationError(
                        "Superuser privileges cannot "
                        "be removed from this account."
                    )

            # ==============================================
            # ORDINARY FIELD PERSISTENCE
            # ==============================================

            if update_fields:

                obj.full_clean()

                obj.save(
                    using=using,
                    update_fields=(
                        update_fields | {"updated_at"}
                    ),
                )

            # ==============================================
            # CONTROLLED STATUS TRANSITION
            # ==============================================

            if status_changed:

                change_user_status(
                    actor=request.user,
                    user_id=obj.pk,
                    is_active=requested_status,
                    administrative=True,
                )

            # ==============================================
            # SYNCHRONIZE ADMIN INSTANCE
            # ==============================================

            obj.refresh_from_db(using=using)

    # ======================================================
    # ADMIN CHANGE FORM ERROR HANDLING
    # ======================================================

    def changeform_view(
        self,
        request,
        object_id=None,
        form_url="",
        extra_context=None,
    ):

        try:

            return super().changeform_view(
                request,
                object_id,
                form_url,
                extra_context,
            )

        except ValidationError:

            self.message_user(
                request,
                "The account could not be updated "
                "because its data is invalid.",
                level=messages.ERROR,
            )

        except (
            UserStatusConflictError,
            IntegrityError,
        ):

            logger.warning(
                "Administrative account persistence conflict."
            )

            self.message_user(
                request,
                "The account could not be updated "
                "because of a data conflict.",
                level=messages.ERROR,
            )

        except OperationalError:

            logger.error(
                "Database operation failed during "
                "administrative account update."
            )

            self.message_user(
                request,
                "The account could not be updated "
                "at this time.",
                level=messages.ERROR,
            )

        return redirect(request.path)

    # ======================================================
    # ADMIN PASSWORD PERSISTENCE
    # ======================================================

    @method_decorator(sensitive_post_parameters())
    def user_change_password(
        self,
        request,
        id,
        form_url="",
    ):

        if request.method in (
            "GET",
            "HEAD",
            "OPTIONS",
            "TRACE",
        ):

            return super().user_change_password(
                request,
                id,
                form_url,
            )

        using = router.db_for_write(self.model)

        try:

            with transaction.atomic(using=using):

                current_actor = (
                    User.objects
                    .using(using)
                    .select_for_update()
                    .filter(pk=request.user.pk)
                    .first()
                )

                if not can_access_admin(current_actor):

                    raise PermissionDenied(
                        "Administrative privileges "
                        "are required."
                    )

                validate_current_actor_credentials(
                    actor=request.user,
                    current_actor=current_actor,
                )

                return super().user_change_password(
                    request,
                    id,
                    form_url,
                )

        except (
            ValidationError,
            IntegrityError,
            OperationalError,
        ):

            logger.warning(
                "Administrative password "
                "persistence conflict."
            )

            self.message_user(
                request,
                "The password could not be updated. "
                "Reload the account and try again.",
                level=messages.ERROR,
            )

            return redirect(request.path)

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


# ==========================================================
# GROUP ADMINISTRATION
# ==========================================================


admin.site.unregister(Group)


@admin.register(Group)
class CustomGroupAdmin(
    NoBulkActionsAdminMixin,
    SuperuserAdminMixin,
    GroupAdmin,
):

    pass