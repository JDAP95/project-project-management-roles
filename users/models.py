import math

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import models, router, transaction
from django.db.models import Q, F
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.utils.crypto import salted_hmac

from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import password_changed
from django.views.decorators.debug import sensitive_variables

from users.security import (
    PROTECTED_SECURITY_FIELDS,
    validate_initial_session_version,
    validate_protected_update_fields,
)

from users.managers import UserManager


# ==========================================================
# VALIDATORS
# ==========================================================


def validate_timezone(value):

    try:
        ZoneInfo(value)

    except (ZoneInfoNotFoundError, ValueError):

        raise ValidationError(
            "Enter a valid IANA timezone.",
            code="invalid_timezone",
        )


def validate_productivity_score(value):

    if not math.isfinite(value):

        raise ValidationError(
            "Productivity score must be a finite number.",
            code="invalid_productivity_score",
        )


# ==========================================================
# USER MODEL
# ==========================================================


class User(AbstractUser):

    # ======================================================
    # MANAGER
    # ======================================================

    objects = UserManager()

    # ======================================================
    # SECURITY CONSTANTS
    # ======================================================

    PROTECTED_SECURITY_FIELDS = PROTECTED_SECURITY_FIELDS

    # ======================================================
    # ACCOUNT TYPES
    # ======================================================

    class AccountType(models.TextChoices):

        MANAGER = "manager", "Manager"
        MEMBER = "member", "Member"

    # ======================================================
    # ACCOUNT INFORMATION
    # ======================================================

    account_type = models.CharField(
        max_length=10,
        choices=AccountType.choices,
        default=AccountType.MEMBER,
    )

    created_by = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="created_users",
    )

    # ======================================================
    # SESSION SECURITY
    # ======================================================

    session_version = models.PositiveBigIntegerField(
        default=0,
        editable=False,
    )

    # ======================================================
    # PROFESSIONAL INFORMATION
    # ======================================================

    job_title = models.CharField(
        max_length=50,
        blank=True,
    )

    timezone = models.CharField(
        max_length=64,
        default="UTC",
        validators=[
            validate_timezone,
        ],
    )

    last_activity = models.DateTimeField(
        null=True,
        blank=True,
    )

    productivity_score = models.FloatField(
        default=0.0,
        validators=[
            MinValueValidator(0.0),
            validate_productivity_score,
        ],
    )

    # ======================================================
    # AUDIT INFORMATION
    # ======================================================

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    # ======================================================
    # DATABASE CONSTRAINTS
    # ======================================================

    class Meta(AbstractUser.Meta):

        default_manager_name = "objects"
        base_manager_name = "objects"

        constraints = [
            models.CheckConstraint(
                condition=Q(
                    account_type__in=["manager", "member"],
                ),
                name="user_valid_account_type",
            ),
            models.CheckConstraint(
                condition=(
                    ~Q(account_type="manager")
                    | Q(created_by__isnull=True)
                ),
                name="user_manager_without_creator",
            ),
            models.CheckConstraint(
                condition=(
                    Q(is_superuser=True)
                    | ~Q(account_type="member")
                    | Q(created_by__isnull=False)
                ),
                name="user_member_requires_creator",
            ),
            models.CheckConstraint(
                condition=(
                    Q(created_by__isnull=True)
                    | ~Q(created_by=F("id"))
                ),
                name="user_cannot_create_itself",
            ),
            models.CheckConstraint(
                condition=Q(
                    productivity_score__gte=0,
                ),
                name="user_productivity_non_negative",
            ),
        ]

    # ======================================================
    # MODEL VALIDATION
    # ======================================================

    def clean(self):

        super().clean()

        errors = {}

        if (
            self.account_type == self.AccountType.MANAGER
            and self.created_by_id is not None
        ):

            errors["created_by"] = (
                "Manager accounts cannot have a creator."
            )

        if (
            self.account_type == self.AccountType.MEMBER
            and not self.is_superuser
            and self.created_by_id is None
        ):

            errors["created_by"] = (
                "Member accounts must have a creator."
            )

        if self.created_by_id is not None:

            if (
                self.pk is not None
                and self.created_by_id == self.pk
            ):

                errors["created_by"] = (
                    "A user cannot be their own creator."
                )

            else:

                creator = User.objects.filter(
                    pk=self.created_by_id,
                ).first()

                if creator is None:

                    errors["created_by"] = (
                        "The account creator does not exist."
                    )

                elif not (
                    creator.is_superuser
                    or creator.account_type
                    == self.AccountType.MANAGER
                ):

                    errors["created_by"] = (
                        "Only managers and superusers "
                        "can create member accounts."
                    )

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # PASSWORD PREPARATION
    # ======================================================

    @sensitive_variables()
    def _prepare_password_transition(self):

        if self._state.adding:

            return

        if hasattr(self, "_expected_password_state"):

            return

        if {
            "password",
            "session_version",
        }.intersection(self.get_deferred_fields()):

            raise ValidationError(
                "Password changes require fully "
                "loaded security credentials."
            )

        self._expected_password_state = (
            self.password,
            self.session_version,
        )

    @sensitive_variables()
    def set_password(self, raw_password):

        self._prepare_password_transition()

        super().set_password(raw_password)

        self._password_transition_pending = True

    def set_unusable_password(self):

        self._prepare_password_transition()

        super().set_unusable_password()

        self._password_transition_pending = True

    # ======================================================
    # PASSWORD HASH VERIFICATION
    # ======================================================

    @sensitive_variables()
    def check_password(self, raw_password):

        def setter(password):

            self.set_password(password)

            # A hash upgrade is not a user-requested
            # password change.
            self._password = None

            self.save(update_fields=["password"])

        return check_password(
            raw_password,
            self.password,
            setter,
        )

    @sensitive_variables()
    async def acheck_password(self, raw_password):

        from asgiref.sync import sync_to_async

        return await sync_to_async(
            self.check_password,
            thread_sensitive=True,
        )(raw_password)

    # ======================================================
    # PERSISTENCE PROTECTION
    # ======================================================

    def _validate_initial_session_version(self):

        validate_initial_session_version(self.session_version)

    def _validate_protected_update_fields(self, update_fields):

        validate_protected_update_fields(
            update_fields,
        )

    def _get_unprotected_update_fields(self):

        deferred_fields = self.get_deferred_fields()

        return frozenset(
            field.attname
            for field in self._meta.concrete_fields
            if (
                not field.primary_key
                and not field.generated
                and field.name
                not in self.PROTECTED_SECURITY_FIELDS
                and field.attname
                not in self.PROTECTED_SECURITY_FIELDS
                and field.attname
                not in deferred_fields
            )
        )

    # ======================================================
    # CONTROLLED PASSWORD PERSISTENCE
    # ======================================================

    @sensitive_variables()
    def _persist_password_transition(self, *, using):

        if not getattr(
            self,
            "_password_transition_pending",
            False,
        ):

            raise ValidationError(
                "Password changes must use "
                "a controlled operation."
            )

        expected_state = getattr(
            self,
            "_expected_password_state",
            None,
        )

        if expected_state is None:

            raise ValidationError(
                "The original password state is unavailable."
            )

        expected_password, expected_version = expected_state

        updated_rows = (
            type(self).objects
            .using(using)
            ._transition_password(
                user_id=self.pk,
                expected_password=expected_password,
                expected_session_version=expected_version,
                new_password=self.password,
            )
        )

        if updated_rows != 1:

            raise ValidationError(
                "The password or security state has "
                "changed. Reload the account and try again.",
                code="password_transition_conflict",
            )

        persisted = (
            type(self).objects
            .using(using)
            .get(pk=self.pk)
        )

        self.password = persisted.password
        self.updated_at = persisted.updated_at

        if self._password is not None:

            password_changed(
                self._password,
                self,
            )

        self._password = None
        self._password_transition_pending = False

        del self._expected_password_state

    @sensitive_variables()
    def save(
        self,
        *,
        force_insert=False,
        force_update=False,
        using=None,
        update_fields=None,
    ):

        # ==================================================
        # NORMALIZE UPDATE FIELDS
        # ==================================================

        if update_fields is not None:

            update_fields = frozenset(update_fields)

        if force_insert and (
            force_update or update_fields is not None
        ):

            raise ValueError(
                "Cannot force both insert and updating "
                "in model saving."
            )

        if update_fields is not None and not update_fields:

            return

        # ==================================================
        # NEW ACCOUNT
        # ==================================================

        if self._state.adding:

            if force_update or update_fields is not None:

                raise ValueError(
                    "New accounts must be inserted, "
                    "not updated."
                )

            self._validate_initial_session_version()

            result = super().save(
                force_insert=True,
                using=using,
            )

            self._password_transition_pending = False

            return result

        # ==================================================
        # EXISTING ACCOUNT
        # ==================================================

        if force_insert:

            raise ValueError(
                "Existing accounts cannot be inserted again."
            )

        password_pending = getattr(
            self,
            "_password_transition_pending",
            False,
        )

        # ==================================================
        # UPDATE FIELD VALIDATION
        # ==================================================

        if update_fields is not None:

            password_requested = (
                "password" in update_fields
            )

            ordinary_fields = (
                update_fields - {"password"}
            )

            self._validate_protected_update_fields(
                ordinary_fields,
            )

        else:

            password_requested = password_pending

            ordinary_fields = (
                self._get_unprotected_update_fields()
            )

        if password_requested and not password_pending:

            raise ValidationError(
                "Password changes must use "
                "set_password() or set_unusable_password()."
            )

        # ==================================================
        # ORDINARY PERSISTENCE
        # ==================================================

        if not password_requested:

            if not ordinary_fields:

                return

            return super().save(
                force_update=force_update,
                using=using,
                update_fields=ordinary_fields,
            )

        # ==================================================
        # CONTROLLED PASSWORD PERSISTENCE
        # ==================================================

        using = using or router.db_for_write(
            type(self),
            instance=self,
        )

        if self._state.db != using:

            raise ValidationError(
                "Unsupported password database context."
            )

        with transaction.atomic(using=using):

            self._persist_password_transition(
                using=using,
            )

            ordinary_fields = (
                ordinary_fields - {"updated_at"}
            )

            if ordinary_fields:

                return super().save(
                    force_update=force_update,
                    using=using,
                    update_fields=ordinary_fields,
                )

    # ======================================================
    # SESSION AUTHENTICATION
    # ======================================================

    def _get_session_auth_hash(self, secret=None):

        key_salt = (
            "users.models.User.get_session_auth_hash"
        )

        value = (
            f"{self.session_version}:{self.password}"
        )

        return salted_hmac(
            key_salt,
            value,
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return self.username