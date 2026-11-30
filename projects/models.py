import math

from django.conf import settings

from django.core.exceptions import ValidationError

from django.core.validators import (
    MinValueValidator,
    MaxValueValidator,
)

from django.db import models, router

from django.db.models import Q, F

from django.db.models.functions import Trim


# ==========================================================
# PROJECT VALIDATORS
# ==========================================================


def validate_finite_number(value):

    if not math.isfinite(value):

        raise ValidationError(
            "The value must be a finite number.",
            code="invalid_finite_number",
        )


# ==========================================================
# PROJECT MODEL
# ==========================================================


class Project(models.Model):

    # ======================================================
    # PROJECT STATUS
    # ======================================================

    class Status(models.TextChoices):

        PLANNED = "planned", "Planned"

        ACTIVE = "active", "Active"

        ON_HOLD = "on_hold", "On Hold"

        COMPLETED = "completed", "Completed"

    # Backward compatibility
    STATUS_CHOICES = Status.choices

    # ======================================================
    # PROJECT INFORMATION
    # ======================================================

    name = models.CharField(
        max_length=150,
    )

    description = models.TextField(
        blank=True,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PLANNED,
    )

    # ======================================================
    # PROJECT PLANNING
    # ======================================================

    start_date = models.DateField()

    end_date = models.DateField(
        null=True,
        blank=True,
    )

    # ======================================================
    # TIME MANAGEMENT
    # ======================================================

    estimated_hours = models.FloatField(
        validators=[
            MinValueValidator(0.0),
            validate_finite_number,
        ],
    )

    actual_hours = models.FloatField(
        null=True,
        blank=True,
        validators=[
            MinValueValidator(0.0),
            validate_finite_number,
        ],
    )

    # ======================================================
    # PROJECT PROGRESS
    # ======================================================

    # Automatically calculated from completed project tasks.
    progress = models.FloatField(
        default=0.0,
        editable=False,
        validators=[
            MinValueValidator(0.0),
            MaxValueValidator(100.0),
            validate_finite_number,
        ],
    )

    # ======================================================
    # PROJECT OWNERSHIP
    # ======================================================

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_projects",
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

    class Meta:

        constraints = [

            models.CheckConstraint(
                condition=~Q(name=""),
                name="project_name_not_empty",
            ),

            models.CheckConstraint(
                condition=Q(
                    name=Trim(F("name")),
                ),
                name="project_name_normalized",
            ),

            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "planned",
                        "active",
                        "on_hold",
                        "completed",
                    ],
                ),
                name="project_valid_status",
            ),

            models.CheckConstraint(
                condition=(
                    Q(end_date__isnull=True)
                    | Q(end_date__gte=F("start_date"))
                ),
                name="project_valid_date_range",
            ),

            models.CheckConstraint(
                condition=Q(
                    estimated_hours__gte=0,
                ),
                name="project_estimated_hours_non_negative",
            ),

            models.CheckConstraint(
                condition=(
                    Q(actual_hours__isnull=True)
                    | Q(actual_hours__gte=0)
                ),
                name="project_actual_hours_non_negative",
            ),

            models.CheckConstraint(
                condition=(
                    Q(progress__gte=0)
                    & Q(progress__lte=100)
                ),
                name="project_valid_progress",
            ),
        ]

    # ======================================================
    # NORMALIZATION
    # ======================================================

    def normalize_fields(self):

        if isinstance(self.name, str):

            self.name = self.name.strip()

        if isinstance(self.description, str):

            self.description = self.description.strip()

    # ======================================================
    # FULL MODEL VALIDATION
    # ======================================================

    def full_clean(
        self,
        exclude=None,
        validate_unique=True,
        validate_constraints=True,
    ):

        self.normalize_fields()

        return super().full_clean(
            exclude=exclude,
            validate_unique=validate_unique,
            validate_constraints=validate_constraints,
        )

    # ======================================================
    # BUSINESS RULE VALIDATION
    # ======================================================

    def clean(self):

        super().clean()

        self.normalize_fields()

        errors = {}

        # --------------------------------------------------
        # PROJECT NAME
        # --------------------------------------------------

        if not self.name:

            errors["name"] = (
                "The project name cannot be empty."
            )

        # --------------------------------------------------
        # DATE RANGE
        # --------------------------------------------------

        if (
            self.start_date is not None
            and self.end_date is not None
        ):

            try:

                if self.end_date < self.start_date:

                    errors["end_date"] = (
                        "The end date cannot be earlier "
                        "than the start date."
                    )

            except TypeError:

                # Invalid field types are handled
                # by Django's field validation.
                pass

        # --------------------------------------------------
        # PROJECT OWNER
        # --------------------------------------------------

        database = router.db_for_write(
            type(self),
            instance=self,
        )

        if self.created_by_id is None:

            errors["created_by"] = (
                "The project must have an owner."
            )

        else:

            UserModel = (
                self._meta
                .get_field("created_by")
                .remote_field.model
            )

            owner = (
                UserModel.objects.using(database)
                .filter(pk=self.created_by_id)
                .first()
            )

            if owner is None:

                errors["created_by"] = (
                    "The project owner does not exist."
                )

            elif not (
                owner.is_superuser
                or owner.account_type
                == UserModel.AccountType.MANAGER
            ):

                errors["created_by"] = (
                    "Only managers and superusers "
                    "can own projects."
                )

        # --------------------------------------------------
        # OWNER IMMUTABILITY
        # --------------------------------------------------

        if self.pk is not None:

            original = (
                type(self).objects.using(database)
                .filter(pk=self.pk)
                .values("created_by_id")
                .first()
            )

            if (
                original is not None
                and original["created_by_id"]
                != self.created_by_id
            ):

                errors["created_by"] = (
                    "The project owner cannot be modified."
                )

        # --------------------------------------------------
        # VALIDATION RESULT
        # --------------------------------------------------

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return self.name