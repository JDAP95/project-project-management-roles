from django.core.exceptions import ValidationError

from django.utils import timezone

from .models import Task


# ==========================================================
# TASK LIFECYCLE
# ==========================================================


def update_task_lifecycle(task: Task) -> Task:
    """
    Updates task timestamps according to its current status.

    Business rules:
        - Preserve the original start date.
        - Initialize the start date when required.
        - Initialize the completion date when required.
        - Clear the completion date when a task is reopened.
        - Reject unsupported task statuses.

    This function modifies the task instance in memory.

    It does not validate the complete model, persist changes
    to the database, or manage database transactions.

    The caller is responsible for authorization, complete
    model validation, and persistence.
    """

    # ======================================================
    # STATUS VALIDATION
    # ======================================================

    if task.status not in Task.Status.values:

        raise ValidationError(
            {
                "status": "Invalid task status.",
            },
        )

    now = timezone.now()

    # ======================================================
    # IN PROGRESS
    # ======================================================

    if task.status == Task.Status.IN_PROGRESS:

        if task.started_at is None:

            task.started_at = now

        task.completed_at = None

    # ======================================================
    # DONE
    # ======================================================

    elif task.status == Task.Status.DONE:

        if task.started_at is None:

            task.started_at = now

        if task.completed_at is None:

            task.completed_at = now

    # ======================================================
    # TODO OR BLOCKED
    # ======================================================

    elif task.status in (
        Task.Status.TODO,
        Task.Status.BLOCKED,
    ):

        task.completed_at = None

    return task