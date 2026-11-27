from django.db import models
from django.conf import settings
from django.core.validators import MinValueValidator
from django.db.models import Q, F

from projects.models import Project


class Task(models.Model):

    class Status(models.TextChoices):
        TODO = "todo", "To Do"
        IN_PROGRESS = "in_progress", "In Progress"
        BLOCKED = "blocked", "Blocked"
        DONE = "done", "Done"

    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    title = models.CharField(max_length=200)

    description = models.TextField(blank=True)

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

    estimated_hours = models.FloatField(
        validators=[MinValueValidator(0)],
    )

    actual_hours = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )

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

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(estimated_hours__gte=0),
                name="task_estimated_hours_non_negative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(actual_hours__isnull=True)
                    | Q(actual_hours__gte=0)
                ),
                name="task_actual_hours_non_negative",
            ),
            models.CheckConstraint(
                condition=(
                    Q(completed_at__isnull=True)
                    | Q(started_at__isnull=True)
                    | Q(completed_at__gte=F("started_at"))
                ),
                name="task_valid_completion_date",
            ),
        ]

    def __str__(self):
        return f"{self.title} ({self.project.name})"