import math

from django.conf import settings

from django.core.exceptions import ValidationError

from django.core.validators import MinValueValidator

from django.db import models, router

from django.db.models import Q, F

from django.db.models.functions import Trim

from projects.models import Project


# ==========================================================
# CUSTOM VALIDATORS
# ==========================================================


def validate_finite_hours(value):

    if not math.isfinite(value):

        raise ValidationError(
            "The number of hours must be finite.",
            code="invalid_finite_hours",
        )


# ==========================================================
# TASK MODEL
# ==========================================================


class Task(models.Model):

    # ======================================================
    # ENUMERATIONS
    # ======================================================

    class Status(models.TextChoices):

        TODO = "todo", "To Do"

        IN_PROGRESS = "in_progress", "In Progress"

        BLOCKED = "blocked", "Blocked"

        DONE = "done", "Done"

    class Priority(models.TextChoices):

        LOW = "low", "Low"

        MEDIUM = "medium", "Medium"

        HIGH = "high", "High"

    # ======================================================
    # TASK INFORMATION
    # ======================================================

    title = models.CharField(
        max_length=200,
    )

    description = models.TextField(
        blank=True,
    )

    project = models.ForeignKey(
        Project,
        related_name="tasks",
        on_delete=models.CASCADE,
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.TODO,
    )

    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.MEDIUM,
    )

    # ======================================================
    # TIME TRACKING
    # ======================================================

    estimated_hours = models.FloatField(
        validators=[
            MinValueValidator(0),
            validate_finite_hours,
        ],
    )

    actual_hours = models.FloatField(
        null=True,
        blank=True,
        validators=[
            MinValueValidator(0),
            validate_finite_hours,
        ],
    )

    # ======================================================
    # TASK LIFECYCLE
    # ======================================================

    started_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    due_date = models.DateField(
        null=True,
        blank=True,
    )

    # ======================================================
    # USER RELATIONSHIPS
    # ======================================================

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_tasks",
    )

    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_tasks",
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

            # ----------------------------------------------
            # TITLE VALIDATION
            # ----------------------------------------------

            models.CheckConstraint(
                condition=~Q(title=""),
                name="task_title_not_empty",
            ),

            models.CheckConstraint(
                condition=Q(
                    title=Trim(F("title")),
                ),
                name="task_title_normalized",
            ),

            # ----------------------------------------------
            # STATUS AND PRIORITY
            # ----------------------------------------------

            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "todo",
                        "in_progress",
                        "blocked",
                        "done",
                    ],
                ),
                name="task_valid_status",
            ),

            models.CheckConstraint(
                condition=Q(
                    priority__in=[
                        "low",
                        "medium",
                        "high",
                    ],
                ),
                name="task_valid_priority",
            ),

            # ----------------------------------------------
            # HOURS VALIDATION
            # ----------------------------------------------

            models.CheckConstraint(
                condition=Q(
                    estimated_hours__gte=0,
                ),
                name="task_estimated_hours_non_negative",
            ),

            models.CheckConstraint(
                condition=(
                    Q(actual_hours__isnull=True)
                    | Q(actual_hours__gte=0)
                ),
                name="task_actual_hours_non_negative",
            ),

            # ----------------------------------------------
            # DATE VALIDATION
            # ----------------------------------------------

            models.CheckConstraint(
                condition=(
                    Q(completed_at__isnull=True)
                    | (
                        Q(started_at__isnull=False)
                        & Q(
                            completed_at__gte=F(
                                "started_at",
                            ),
                        )
                    )
                ),
                name="task_valid_completion_date",
            ),

            # ----------------------------------------------
            # LIFECYCLE VALIDATION
            # ----------------------------------------------

            models.CheckConstraint(
                condition=(
                    ~Q(status="in_progress")
                    | Q(started_at__isnull=False)
                ),
                name="task_in_progress_requires_start",
            ),

            models.CheckConstraint(
                condition=(
                    ~Q(status="done")
                    | (
                        Q(started_at__isnull=False)
                        & Q(completed_at__isnull=False)
                    )
                ),
                name="task_done_requires_dates",
            ),

            models.CheckConstraint(
                condition=(
                    Q(status="done")
                    | Q(completed_at__isnull=True)
                ),
                name="task_completion_requires_done",
            ),
        ]

    # ======================================================
    # FIELD NORMALIZATION
    # ======================================================

    def normalize_fields(self):

        if isinstance(self.title, str):

            self.title = self.title.strip()

        if isinstance(self.description, str):

            self.description = self.description.strip()

    # ======================================================
    # COMPLETE MODEL VALIDATION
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

        def add_error(field, message):

            errors.setdefault(
                field,
                [],
            ).append(message)

        database = router.db_for_write(
            type(self),
            instance=self,
        )

        UserModel = (
            self._meta
            .get_field("assigned_to")
            .remote_field.model
        )

        # --------------------------------------------------
        # TITLE VALIDATION
        # --------------------------------------------------

        if not self.title:

            add_error(
                "title",
                "The task title cannot be empty.",
            )

        # --------------------------------------------------
        # CURRENT DATABASE STATE
        # --------------------------------------------------

        original = None

        if self.pk is not None:

            original = (
                type(self).objects.using(database)
                .filter(pk=self.pk)
                .values(
                    "project_id",
                    "created_by_id",
                    "assigned_to_id",
                    "started_at",
                )
                .first()
            )

        is_creation = original is None

        # --------------------------------------------------
        # PROJECT VALIDATION
        # --------------------------------------------------

        project = (
            Project.objects.using(database)
            .filter(pk=self.project_id)
            .first()
        )

        if project is None:

            add_error(
                "project",
                "A valid project is required.",
            )

        # --------------------------------------------------
        # IMMUTABLE RELATIONSHIPS
        # --------------------------------------------------

        if original is not None:

            if self.project_id != original["project_id"]:

                add_error(
                    "project",
                    "The task project cannot be modified.",
                )

            if (
                self.created_by_id
                != original["created_by_id"]
            ):

                add_error(
                    "created_by",
                    "The task creator cannot be modified.",
                )

            if (
                original["started_at"] is not None
                and self.started_at
                != original["started_at"]
            ):

                add_error(
                    "started_at",
                    "The original task start date "
                    "cannot be modified.",
                )

        # --------------------------------------------------
        # TASK CREATOR VALIDATION
        # --------------------------------------------------

        if is_creation:

            creator = (
                UserModel.objects.using(database)
                .filter(pk=self.created_by_id)
                .first()
            )

            if creator is None:

                add_error(
                    "created_by",
                    "A valid task creator is required.",
                )

            elif not creator.is_active:

                add_error(
                    "created_by",
                    "The task creator must be active.",
                )

            elif not (
                creator.is_superuser
                or creator.account_type
                == UserModel.AccountType.MANAGER
            ):

                add_error(
                    "created_by",
                    "Only managers and superusers "
                    "can create tasks.",
                )

            elif (
                project is not None
                and not creator.is_superuser
                and creator.pk != project.created_by_id
            ):

                add_error(
                    "created_by",
                    "The task creator must be "
                    "the project owner or a superuser.",
                )

        # --------------------------------------------------
        # ASSIGNED USER VALIDATION
        # --------------------------------------------------

        if (
            self.assigned_to_id is not None
            and project is not None
        ):

            from assignments.models import Assignment

            assignment = (
                Assignment.objects.using(database)
                .select_related(
                    "user",
                    "role",
                )
                .filter(
                    project_id=self.project_id,
                    user_id=self.assigned_to_id,
                )
                .first()
            )

            if assignment is None:

                add_error(
                    "assigned_to",
                    "The assigned user must belong "
                    "to the task project.",
                )

            else:

                assignee_changed = (
                    is_creation
                    or self.assigned_to_id
                    != original["assigned_to_id"]
                )

                if assignee_changed:

                    if not assignment.user.is_active:

                        add_error(
                            "assigned_to",
                            "The assigned user must be active.",
                        )

                    if not assignment.role.is_active:

                        add_error(
                            "assigned_to",
                            "The assigned user must have "
                            "an active project role.",
                        )

        # --------------------------------------------------
        # TASK LIFECYCLE VALIDATION
        # --------------------------------------------------

        if self.status == self.Status.IN_PROGRESS:

            if self.started_at is None:

                add_error(
                    "started_at",
                    "An in-progress task must have "
                    "a start date.",
                )

        if self.status == self.Status.DONE:

            if self.started_at is None:

                add_error(
                    "started_at",
                    "A completed task must have "
                    "a start date.",
                )

            if self.completed_at is None:

                add_error(
                    "completed_at",
                    "A completed task must have "
                    "a completion date.",
                )

        elif self.completed_at is not None:

            add_error(
                "completed_at",
                "Only completed tasks can have "
                "a completion date.",
            )

        # --------------------------------------------------
        # CHRONOLOGICAL VALIDATION
        # --------------------------------------------------

        if self.completed_at is not None:

            if self.started_at is None:

                add_error(
                    "started_at",
                    "A completion date requires "
                    "a start date.",
                )

            else:

                try:

                    if self.completed_at < self.started_at:

                        add_error(
                            "completed_at",
                            "The completion date cannot "
                            "be earlier than the start date.",
                        )

                except TypeError:

                    add_error(
                        "completed_at",
                        "The task dates cannot be compared.",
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

        return f"{self.title} ({self.project.name})"