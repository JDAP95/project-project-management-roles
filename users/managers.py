from django.db import models

from django.core.exceptions import (
    FieldDoesNotExist,
    ValidationError,
)

from django.contrib.auth.models import UserManager as DjangoUserManager
from django.utils import timezone

from users.security import (
    validate_initial_session_version,
    validate_protected_update_fields,
    validate_active_status_transition,
)

from django.views.decorators.debug import sensitive_variables


# ==========================================================
# USER QUERYSET
# ==========================================================


class UserQuerySet(models.QuerySet):

    # ======================================================
    # SECURITY VALIDATION
    # ======================================================

    def _validate_protected_update_fields(self, fields):

        validate_protected_update_fields(
            fields,
        )

    # ======================================================
    # HISTORICAL MODEL COMPATIBILITY
    # ======================================================

    def _has_session_version_field(self):

        try:

            self.model._meta.get_field(
                "session_version",
            )

        except FieldDoesNotExist:

            return False

        return True

    # ======================================================
    # CONTROLLED ACTIVE STATUS TRANSITION
    # ======================================================

    def _transition_active_status(
        self,
        *,
        user_id: int,
        expected_is_active: bool,
        expected_session_version: int,
        new_is_active: bool,
    ) -> int:
        """
        Applies a conditional active status transition.

        Deactivation increments the session version.
        Reactivation preserves the session version.

        The caller is responsible for authorization and
        transactional coordination.

        Returns the number of affected database rows.
        """

        validate_active_status_transition(
            user_id=user_id,
            expected_is_active=expected_is_active,
            expected_session_version=expected_session_version,
            new_is_active=new_is_active,
        )

        if not self._has_session_version_field():

            raise ValidationError(
                {
                    "session_version": ValidationError(
                        "The current model does not support "
                        "session version transitions.",
                        code="session_version_not_supported",
                    ),
                },
            )

        if expected_is_active == new_is_active:

            return 0

        queryset = self.filter(
            pk=user_id,
            is_active=expected_is_active,
            session_version=expected_session_version,
        )

        update_fields = {
            "is_active": new_is_active,
            "updated_at": timezone.now(),
        }

        if new_is_active is False:

            update_fields["session_version"] = (
                models.F("session_version") + 1
            )

        return super(UserQuerySet, queryset).update(
            **update_fields,
        )

    _transition_active_status.alters_data = True
    _transition_active_status.queryset_only = True

    # ======================================================
    # CONTROLLED PASSWORD TRANSITION
    # ======================================================

    @sensitive_variables()
    def _transition_password(
        self,
        *,
        user_id,
        expected_password,
        expected_session_version,
        new_password,
    ):

        queryset = self.filter(
            pk=user_id,
            password=expected_password,
            session_version=expected_session_version,
        )

        return super(UserQuerySet, queryset).update(
            password=new_password,
            updated_at=timezone.now(),
        )

    _transition_password.alters_data = True
    _transition_password.queryset_only = True

    # ======================================================
    # DIRECT UPDATE PROTECTION
    # ======================================================

    def update(self, **kwargs):

        self._validate_protected_update_fields(
            kwargs.keys(),
        )

        return super().update(**kwargs)

    update.alters_data = True

    # ======================================================
    # UPDATE OR CREATE PROTECTION
    # ======================================================

    def update_or_create(
        self,
        defaults=None,
        create_defaults=None,
        **kwargs,
    ):

        if defaults is not None:

            self._validate_protected_update_fields(
                defaults.keys(),
            )

        return super().update_or_create(
            defaults=defaults,
            create_defaults=create_defaults,
            **kwargs,
        )

    update_or_create.alters_data = True

    # ======================================================
    # BULK UPDATE PROTECTION
    # ======================================================

    def bulk_update(
        self,
        objs,
        fields,
        batch_size=None,
    ):

        fields = tuple(fields)

        self._validate_protected_update_fields(
            fields,
        )

        return super().bulk_update(
            objs,
            fields,
            batch_size=batch_size,
        )

    bulk_update.alters_data = True


    # ======================================================
    # BULK CREATE PROTECTION
    # ======================================================

    def bulk_create(
        self,
        objs,
        batch_size=None,
        ignore_conflicts=False,
        update_conflicts=False,
        update_fields=None,
        unique_fields=None,
    ):

        if update_fields is not None:

            update_fields = tuple(update_fields)

            self._validate_protected_update_fields(
                update_fields,
            )

        objs = list(objs)

        if self._has_session_version_field():

            for obj in objs:

                validate_initial_session_version(
                    obj.session_version,
                )

        return super().bulk_create(
            objs,
            batch_size=batch_size,
            ignore_conflicts=ignore_conflicts,
            update_conflicts=update_conflicts,
            update_fields=update_fields,
            unique_fields=unique_fields,
        )

    bulk_create.alters_data = True


# ==========================================================
# USER MANAGER
# ==========================================================

class UserManager(
    DjangoUserManager.from_queryset(UserQuerySet),
):

    use_in_migrations = True