from django.db.models import F, Q

from users.models import User
from projects.models import Project
from roles.models import Role
from messaging.models import Chat, Message


# ==========================================================
# GENERAL PERMISSIONS
# ==========================================================


def is_active_authenticated_user(user):
    """Checks whether the user is authenticated and active."""

    return (
        user is not None
        and user.is_authenticated
        and user.is_active
    )


def is_active_superuser(user):
    """Checks whether the user is an active superuser."""

    return (
        is_active_authenticated_user(user)
        and user.is_superuser
    )


def can_access_admin(user):
    """Checks whether the user can access Django Admin."""

    return (
        is_active_superuser(user)
        and user.is_staff
    )


def is_manager(user):
    """Checks whether the user has an active manager account."""

    return (
        is_active_authenticated_user(user)
        and user.account_type == User.AccountType.MANAGER
    )


def is_member(user):
    """Checks whether the user has an active member account."""

    return (
        is_active_authenticated_user(user)
        and user.account_type == User.AccountType.MEMBER
    )


def can_manage_projects(user):
    """Checks whether the user can manage projects in principle."""

    return (
        is_active_superuser(user)
        or is_manager(user)
    )

# ==========================================================
# MEMBER PERMISSIONS
# ==========================================================


def get_manageable_members(user, queryset):
    """
    Returns ordinary members that the user is authorized
    to manage.

    Business rules:
        - Only active managers and superusers are authorized.
        - Target accounts must be ordinary members.
        - Staff and superuser accounts are excluded.
        - Managers can only manage their own members.
        - Superusers can manage all ordinary members.
        - Both active and inactive members are included.

    Preserves the supplied queryset and does not perform
    database writes.
    """

    if not can_manage_projects(user):

        return queryset.none()

    queryset = queryset.filter(
        account_type=User.AccountType.MEMBER,
        is_superuser=False,
        is_staff=False,
    )

    if not is_active_superuser(user):

        queryset = queryset.filter(
            created_by=user,
        )

    return queryset

# ==========================================================
# PROJECT PERMISSIONS
# ==========================================================


def get_accessible_projects(user, queryset):
    """Returns the projects accessible to the given user."""

    if not is_active_authenticated_user(user):
        return queryset.none()

    if is_active_superuser(user):
        return queryset

    if is_manager(user):
        return queryset.filter(
            created_by=user,
        )

    if is_member(user):
        return queryset.filter(
            assignments__user=user,
        ).distinct()

    return queryset.none()


def get_manageable_projects(user, queryset):
    """Returns the projects manageable by the given user."""

    if not is_active_authenticated_user(user):
        return queryset.none()

    if is_active_superuser(user):
        return queryset

    if not is_manager(user):
        return queryset.none()

    return queryset.filter(
        created_by=user,
        assignments__user=user,
        assignments__role__code=Role.MANAGER_CODE,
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
        project__in=accessible_projects,
    )


def get_manageable_assignments(user, queryset):
    """Returns the assignments that the given user can manage."""

    manageable_projects = get_manageable_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=manageable_projects,
    ).exclude(
        role__code__iexact=Role.MANAGER_CODE,
    ).exclude(
        user_id=F("project__created_by_id"),
    )


def get_assignable_users(user):
    """Returns the active members that the given user can assign."""

    queryset = User.objects.filter(
        account_type=User.AccountType.MEMBER,
        is_active=True,
        is_superuser=False,
        is_staff=False,
    )

    if not is_active_authenticated_user(user):
        return queryset.none()

    if is_active_superuser(user):
        return queryset.order_by("username")

    if not is_manager(user):
        return queryset.none()

    return queryset.filter(
        created_by=user,
    ).order_by("username")


def get_assignable_roles(user):
    """Returns the active roles available for manual assignment."""

    queryset = Role.objects.filter(
        is_active=True,
    ).exclude(
        code__iexact=Role.MANAGER_CODE,
    )

    if not can_manage_projects(user):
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
        project__in=accessible_projects,
    )


def get_manageable_tasks(user, queryset):
    """Returns the tasks that the given user can fully manage."""

    manageable_projects = get_manageable_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=manageable_projects,
    )


def get_updatable_tasks(user, queryset):
    """Returns the tasks whose progress the given user can update."""

    if not is_active_authenticated_user(user):
        return queryset.none()

    if is_active_superuser(user):
        return queryset

    if is_manager(user):
        return get_manageable_tasks(
            user=user,
            queryset=queryset,
        )

    if not is_member(user):
        return queryset.none()

    accessible_tasks = get_accessible_tasks(
        user=user,
        queryset=queryset,
    )

    return accessible_tasks.filter(
        assigned_to=user,
    )


def get_task_assignable_users(user, project):
    """Returns the active users available for task assignment."""

    queryset = User.objects.filter(
        is_active=True,
    )

    if not can_manage_projects(user):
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


# ==========================================================
# MESSAGING PERMISSIONS
# ==========================================================


def get_accessible_chats(user, queryset):
    """Returns the public and private chats accessible to the user."""

    if not is_active_authenticated_user(user):
        return queryset.none()

    accessible_projects = get_accessible_projects(
        user=user,
        queryset=Project.objects.all(),
    )

    return queryset.filter(
        project__in=accessible_projects,
    ).filter(
        Q(is_private=False)
        | Q(
            is_private=True,
            participants=user,
        )
    ).distinct()


def get_accessible_messages(user, queryset):
    """Returns the messages belonging to accessible chats."""

    accessible_chats = get_accessible_chats(
        user=user,
        queryset=Chat.objects.all(),
    )

    return queryset.filter(
        chat__in=accessible_chats,
    )


def can_create_private_chat(user, project):
    """Checks whether the user can create a private chat."""

    if not is_active_authenticated_user(user):
        return False

    if project is None or project.pk is None:
        return False

    return get_accessible_projects(
        user=user,
        queryset=Project.objects.filter(pk=project.pk),
    ).exists()


def get_chat_assignable_users(user, project):
    """Returns the active project members available for private chats."""

    queryset = User.objects.filter(
        is_active=True,
    )

    if not can_create_private_chat(
        user=user,
        project=project,
    ):
        return queryset.none()

    return queryset.filter(
        assignments__project=project,
    ).exclude(
        pk=user.pk,
    ).distinct().order_by("username")


def can_send_message(user, chat):
    """Checks whether the user can send messages to the chat."""

    if not is_active_authenticated_user(user):
        return False

    if chat is None or chat.pk is None:
        return False

    return get_accessible_chats(
        user=user,
        queryset=Chat.objects.filter(pk=chat.pk),
    ).exists()


def can_read_message(user, message):
    """Checks whether the user can access the message."""

    if not is_active_authenticated_user(user):
        return False

    if message is None or message.pk is None:
        return False

    return get_accessible_messages(
        user=user,
        queryset=Message.objects.filter(pk=message.pk),
    ).exists()