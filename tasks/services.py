from django.core.exceptions import ValidationError

from django.db import transaction

from django.utils import timezone

from projects.models import Project
from projects.utils import update_project_progress

from .models import Task


# ==========================================================
# TASK PERSISTENCE CONFIGURATION
# ==========================================================


TASK_EDITABLE_FIELDS = (
    "title",
    "description",
    "status",
    "priority",
    "estimated_hours",
    "actual_hours",
    "due_date",
    "assigned_to",
)


TASK_LIFECYCLE_FIELDS = (
    "started_at",
    "completed_at",
    "updated_at",
)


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

    if task.status not in Task.Status.values:

        raise ValidationError({
            "status": "Invalid task status.",
        })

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


# ==========================================================
# PERSISTENCE HELPERS
# ==========================================================


def _get_locked_project(project_id) -> Project:
    """
    Retrieve and lock an existing project.

    Must be called inside an active transaction.
    """

    if project_id is None:

        raise ValidationError({
            "project": "The task must belong to a project.",
        })

    project = (
        Project.objects.select_for_update()
        .filter(pk=project_id)
        .first()
    )

    if project is None:

        raise ValidationError({
            "project": "The project does not exist.",
        })

    return project


def _get_locked_task(
    task_pk,
    project: Project,
) -> Task:
    """
    Retrieve and lock an existing task.

    The project must already be locked.
    """

    if task_pk is None:

        raise ValidationError(
            "Only saved tasks can be retrieved."
        )

    task = (
        Task.objects.select_for_update()
        .filter(
            pk=task_pk,
            project_id=project.pk,
        )
        .first()
    )

    if task is None:

        raise ValidationError(
            "The task does not exist in this project."
        )

    task.project = project

    return task


def _get_persistence_fields(update_fields):
    """
    Return validated task fields allowed for persistence.
    """

    if update_fields is None:

        return set(TASK_EDITABLE_FIELDS)

    if isinstance(update_fields, (str, bytes, bytearray)):

        raise ValidationError(
            "Update fields must be a collection of field names."
        )

    try:
        iterator = iter(update_fields)
    except TypeError as error:
        raise ValidationError(
            "Update fields must be a collection of field names."
        ) from error

    fields = set()

    for field in iterator:
        if not isinstance(field, str):
            raise ValidationError(
                "Update fields must contain only field names."
            )
        fields.add(field)

    invalid_fields = (
        fields - set(TASK_EDITABLE_FIELDS)
    )

    if invalid_fields:

        raise ValidationError(
            "One or more task fields cannot be modified."
        )

    if not fields:

        raise ValidationError(
            "At least one editable task field is required."
        )

    return fields


# ==========================================================
# TASK PERSISTENCE
# ==========================================================


@transaction.atomic
def persist_task(
    task: Task,
    *,
    update_fields=None,
) -> Task:
    """
    Validate and persist a task and recalculate its
    project progress when required.

    Lock order:
        1. Project
        2. Existing Task

    The caller is responsible for authorization and
    field-level permissions.

    Task persistence and project progress recalculation
    belong to the same database transaction.

    Returns the persisted task instance.
    """

    if not isinstance(task, Task):
        raise ValidationError("A Task instance is required.")

    is_new = task._state.adding

    # ======================================================
    # FIELD VALIDATION
    # ======================================================

    fields = _get_persistence_fields(
        update_fields,
    )

    if is_new and update_fields is not None:

        raise ValidationError(
            "Update fields cannot be specified "
            "when creating a task."
        )

    # ======================================================
    # PROJECT LOCK
    # ======================================================

    project = _get_locked_project(
        task.project_id,
    )

    previous_status = None

    # ======================================================
    # NEW TASK
    # ======================================================

    if is_new:

        current_task = task

        current_task.project = project

        # Lifecycle timestamps are managed by the service.
        current_task.started_at = None
        current_task.completed_at = None

    # ======================================================
    # EXISTING TASK
    # ======================================================

    else:

        current_task = _get_locked_task(
            task.pk,
            project,
        )

        previous_status = current_task.status

        if task.created_by_id != current_task.created_by_id:

            raise ValidationError({
                "created_by": (
                    "The task creator cannot be modified."
                ),
            })

        if (
            previous_status != task.status
            and "status" not in fields
        ):

            raise ValidationError({
                "status": (
                    "A modified status must be included "
                    "in the persisted fields."
                ),
            })

        for field in fields:

            if field == "assigned_to":

                current_task.assigned_to_id = (
                    task.assigned_to_id
                )

            else:

                setattr(
                    current_task,
                    field,
                    getattr(task, field),
                )

    # ======================================================
    # TASK LIFECYCLE
    # ======================================================

    update_task_lifecycle(
        current_task,
    )

    # ======================================================
    # MODEL VALIDATION
    # ======================================================

    current_task.full_clean()

    # ======================================================
    # TASK PERSISTENCE
    # ======================================================

    if is_new:

        current_task.save(
            force_insert=True,
        )

    else:

        fields.update(
            TASK_LIFECYCLE_FIELDS,
        )

        current_task.save(
            update_fields=fields,
        )

    # ======================================================
    # PROJECT PROGRESS
    # ======================================================

    completion_changed = (
        (previous_status == Task.Status.DONE)
        != (current_task.status == Task.Status.DONE)
    )

    if is_new or completion_changed:

        update_project_progress(
            project,
        )

    return current_task


# ==========================================================
# TASK DELETION
# ==========================================================


@transaction.atomic
def delete_task(task: Task) -> None:
    """
    Delete an existing task and recalculate project progress.

    Lock order:
        1. Project
        2. Task

    The caller is responsible for authorization.

    Task deletion and project progress recalculation
    belong to the same database transaction.
    """

    # ======================================================
    # TASK VALIDATION
    # ======================================================

    if not isinstance(task, Task):
        raise ValidationError("A Task instance is required.")

    if task.pk is None or task._state.adding:

        raise ValidationError(
            "Only saved tasks can be deleted."
        )

    # ======================================================
    # PROJECT LOCK
    # ======================================================

    project = _get_locked_project(
        task.project_id,
    )

    # ======================================================
    # TASK LOCK
    # ======================================================

    current_task = _get_locked_task(
        task.pk,
        project,
    )

    # ======================================================
    # TASK DELETION
    # ======================================================

    current_task.delete()

    # ======================================================
    # PROJECT PROGRESS
    # ======================================================

    update_project_progress(
        project,
    )