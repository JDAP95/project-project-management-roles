from django.utils import timezone

from .models import Task


# ==========================================================
# TASK LIFECYCLE
# ==========================================================


def update_task_lifecycle(task: Task) -> Task:
    """Updates task timestamps according to its current status."""

    now = timezone.now()

    if task.status == Task.Status.IN_PROGRESS:

        if task.started_at is None:
            task.started_at = now

        task.completed_at = None

    elif task.status == Task.Status.DONE:

        if task.started_at is None:
            task.started_at = now

        if task.completed_at is None:
            task.completed_at = now

    elif task.status == Task.Status.BLOCKED:

        task.completed_at = None

    elif task.status == Task.Status.TODO:

        task.completed_at = None

    return task