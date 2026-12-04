from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Assignment


# ==========================================================
# ASSIGNMENT CREATION
# ==========================================================


@transaction.atomic
def create_assignment(*, user, project, role):

    """Creates and validates a project assignment."""

    assignment = Assignment(
        user=user,
        project=project,
        role=role,
    )

    assignment.full_clean()

    assignment.save(
        force_insert=True,
    )

    return assignment


# ==========================================================
# ASSIGNMENT UPDATE
# ==========================================================


@transaction.atomic
def update_assignment_role(*, assignment, role):

    """Updates the role of an existing assignment."""

    if (
        not isinstance(assignment, Assignment)
        or assignment.pk is None
        or assignment._state.adding
    ):

        raise ValidationError(
            "A persisted assignment is required."
        )

    current_assignment = (
        Assignment.objects.select_for_update()
        .get(pk=assignment.pk)
    )

    current_assignment.role = role

    current_assignment.full_clean()

    current_assignment.save(
        update_fields=[
            "role",
            "updated_at",
        ],
    )

    return current_assignment