import math

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import models
from django.db.models import Q, F
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator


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
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return self.username