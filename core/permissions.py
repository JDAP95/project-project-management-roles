from django.db.models import F

from users.models import User
from projects.models import Project
from roles.models import Role


# ==========================================================
# PROJECT PERMISSIONS
# ==========================================================


def get_accessible_projects(user, queryset):
    """Returns the projects accessible to the given user."""

    if not user.is_authenticated:
        return queryset.none()

    if user.is_superuser:
        return queryset

    if user.account_type == User.AccountType.MANAGER:
        return queryset.filter(created_by=user)

    return queryset.filter(
        assignments__user=user
    ).distinct()


def get_manageable_projects(user, queryset):
    """Returns the projects manageable by the given user."""

    if not user.is_authenticated:
        return queryset.none()

    if user.is_superuser:
        return queryset

    if user.account_type != User.AccountType.MANAGER:
        return queryset.none()

    return queryset.filter(
        created_by=user,
        assignments__user=user,
        assignments__role__code="MANAGER",
        assignments__role__is_active=True,
    ).distinct()


# ==========================================================
# ASSIGNMENT PERMISSIONS
# ==========================================================


def get_accessible_assignments(user, queryset):
    """Returns the assignments accessible to the given user."""

    accessible_projects = get_accessible_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=accessible_projects
    )


def get_manageable_assignments(user, queryset):
    """Returns the assignments that the given user can manage."""

    manageable_projects = get_manageable_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=manageable_projects
    ).exclude(
        role__code="MANAGER"
    ).exclude(
        user_id=F("project__created_by_id")
    )


def get_assignable_users(user):
    """Returns the active members that the given user can assign."""

    queryset = User.objects.filter(
        account_type=User.AccountType.MEMBER,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    )

    if not user.is_authenticated:
        return queryset.none()

    if user.is_superuser:
        return queryset.order_by("username")

    if user.account_type != User.AccountType.MANAGER:
        return queryset.none()

    return queryset.filter(
        created_by=user
    ).order_by("username")


def get_assignable_roles(user):
    """Returns the active roles available for manual assignment."""

    queryset = Role.objects.filter(
        is_active=True
    ).exclude(
        code="MANAGER"
    )

    if not user.is_authenticated:
        return queryset.none()

    if user.is_superuser:
        return queryset.order_by("name")

    if user.account_type != User.AccountType.MANAGER:
        return queryset.none()

    return queryset.order_by("name")


# ==========================================================
# TASK PERMISSIONS
# ==========================================================


def get_accessible_tasks(user, queryset):
    """Returns the tasks accessible to the given user."""

    accessible_projects = get_accessible_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=accessible_projects
    )


def get_manageable_tasks(user, queryset):
    """Returns the tasks that the given user can fully manage."""

    manageable_projects = get_manageable_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=manageable_projects
    )


def get_updatable_tasks(user, queryset):
    """Returns the tasks whose progress the given user can update."""

    if not user.is_authenticated:
        return queryset.none()

    if not user.is_active:
        return queryset.none()

    if user.is_superuser:
        return queryset

    if user.account_type == User.AccountType.MANAGER:
        return get_manageable_tasks(
            user=user,
            queryset=queryset,
        )

    accessible_tasks = get_accessible_tasks(
        user=user,
        queryset=queryset,
    )

    return accessible_tasks.filter(
        assigned_to=user
    )


def get_task_assignable_users(user, project):
    """Returns the active users available for task assignment."""

    queryset = User.objects.filter(
        is_active=True,
    )

    if not user.is_authenticated:
        return queryset.none()

    if not user.is_active:
        return queryset.none()

    if project is None or project.pk is None:
        return queryset.none()

    can_manage_project = get_manageable_projects(
        user=user,
        queryset=Project.objects.filter(pk=project.pk),
    ).exists()

    if not can_manage_project:
        return queryset.none()

    return queryset.filter(
        assignments__project=project,
        assignments__role__is_active=True,
    ).distinct().order_by("username")