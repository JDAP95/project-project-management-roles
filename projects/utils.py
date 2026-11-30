from django.core.exceptions import ValidationError

from django.db import transaction

from django.db.models import Count, Q

from .models import Project


# ==========================================================
# PROJECT PROGRESS
# ==========================================================


@transaction.atomic
def update_project_progress(project):

    """
    Recalculate and persist project progress based on the
    percentage of completed tasks.

    All tasks have the same weight.

    Projects without tasks have zero progress.

    This operation does not modify the project status.
    """

    from tasks.models import Task

    # ======================================================
    # PROJECT VALIDATION
    # ======================================================

    if project.pk is None or project._state.adding:

        raise ValidationError(
            "Project progress requires a saved project."
        )

    # ======================================================
    # CURRENT PROJECT
    # ======================================================

    current_project = (
        Project.objects.select_for_update()
        .filter(pk=project.pk)
        .first()
    )

    if current_project is None:

        raise ValidationError(
            "The project does not exist."
        )

    # ======================================================
    # TASK AGGREGATION
    # ======================================================

    statistics = Task.objects.filter(
        project_id=current_project.pk,
    ).aggregate(
        total_tasks=Count("pk"),
        completed_tasks=Count(
            "pk",
            filter=Q(status=Task.Status.DONE),
        ),
    )

    total_tasks = statistics["total_tasks"]

    completed_tasks = statistics["completed_tasks"]

    # ======================================================
    # PROGRESS CALCULATION
    # ======================================================

    calculated_progress = (
        (completed_tasks / total_tasks) * 100.0
        if total_tasks > 0
        else 0.0
    )

    # ======================================================
    # PROGRESS VALIDATION
    # ======================================================

    progress_field = Project._meta.get_field("progress")

    calculated_progress = progress_field.clean(
        calculated_progress,
        current_project,
    )

    # ======================================================
    # SELECTIVE PERSISTENCE
    # ======================================================

    if current_project.progress != calculated_progress:

        current_project.progress = calculated_progress

        current_project.save(
            update_fields=[
                "progress",
                "updated_at",
            ],
        )

    # ======================================================
    # INSTANCE SYNCHRONIZATION
    # ======================================================

    project.progress = current_project.progress

    project.updated_at = current_project.updated_at

    return current_project.progress