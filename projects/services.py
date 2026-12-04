from django.core.exceptions import ValidationError
from django.db import transaction

from assignments.services import create_assignment
from messaging.services import get_or_create_public_chat

from roles.models import Role

from .models import Project


# ==========================================================
# PROJECT CREATION
# ==========================================================


@transaction.atomic
def create_project(*, project, user):

    """
    Creates a project with its manager assignment
    and public chat.

    The caller is responsible for authorization.
    """

    if (
        not isinstance(project, Project)
        or not project._state.adding
        or project.pk is not None
    ):

        raise ValidationError(
            "A new project instance is required."
        )

    manager_role = Role.objects.filter(
        code=Role.MANAGER_CODE,
        is_active=True,
    ).first()

    if manager_role is None:

        raise ValidationError(
            f"The {Role.MANAGER_CODE} role is unavailable."
        )

    project.created_by = user

    project.full_clean()

    project.save(
        force_insert=True,
    )

    create_assignment(
        user=user,
        project=project,
        role=manager_role,
    )

    get_or_create_public_chat(
        project=project,
    )

    return project