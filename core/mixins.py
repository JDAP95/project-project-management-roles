from django.contrib.auth.mixins import (
    UserPassesTestMixin,
    LoginRequiredMixin,
)

from users.models import User
from projects.models import Project

from .permissions import (
    is_active_authenticated_user,
    is_active_superuser,
    can_manage_projects,
    get_accessible_projects,
    get_manageable_projects,
    get_accessible_assignments,
    get_manageable_assignments,
    get_accessible_tasks,
    get_manageable_tasks,
    get_updatable_tasks,
    get_accessible_chats,
    get_accessible_messages,
    can_create_private_chat,
)


# ==========================================================
# ACCOUNT PERMISSIONS
# ==========================================================


class ActiveUserRequiredMixin(LoginRequiredMixin):
    """Restricts access to authenticated and active users."""

    def dispatch(self, request, *args, **kwargs):
        if not is_active_authenticated_user(request.user):
            return self.handle_no_permission()

        return super().dispatch(request, *args, **kwargs)


class SuperuserRequiredMixin(UserPassesTestMixin):
    """Restricts access to active superusers."""

    def test_func(self) -> bool:
        return is_active_superuser(
            self.request.user
        )


class ManagerRequiredMixin(UserPassesTestMixin):
    """Restricts access to active managers and superusers."""

    def test_func(self) -> bool:
        return can_manage_projects(
            self.request.user
        )


# ==========================================================
# MEMBER PERMISSIONS
# ==========================================================


class MemberManagementMixin(ManagerRequiredMixin):
    """Restricts member management to their creator or a superuser."""

    def get_queryset(self):
        user = self.request.user

        queryset = super().get_queryset().filter(
            account_type=User.AccountType.MEMBER,
            is_superuser=False,
            is_staff=False,
        )

        if not can_manage_projects(user):
            return queryset.none()

        if not is_active_superuser(user):
            queryset = queryset.filter(
                created_by=user,
            )

        return queryset


# ==========================================================
# PROJECT PERMISSIONS
# ==========================================================


class ProjectManagerRequiredMixin(ManagerRequiredMixin):
    """Restricts access to authorized project managers."""

    def get_project(self):
        raise NotImplementedError(
            "Subclasses must implement get_project()."
        )

    def test_func(self) -> bool:
        if not super().test_func():
            return False

        project = self.get_project()

        if project is None or project.pk is None:
            return False

        return get_manageable_projects(
            user=self.request.user,
            queryset=Project.objects.filter(
                pk=project.pk,
            ),
        ).exists()


class ProjectAccessMixin(ActiveUserRequiredMixin):
    """Restricts project access according to account type and ownership."""

    def get_queryset(self):
        return get_accessible_projects(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


class ProjectManagementMixin(ManagerRequiredMixin):
    """Restricts project management to its owner or a superuser."""

    def get_queryset(self):
        return get_manageable_projects(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


# ==========================================================
# ASSIGNMENT PERMISSIONS
# ==========================================================


class AssignmentAccessMixin(ActiveUserRequiredMixin):
    """Restricts access to assignments in accessible projects."""

    def get_queryset(self):
        return get_accessible_assignments(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


class AssignmentManagementMixin(ManagerRequiredMixin):
    """Restricts assignment management to authorized managers."""

    def get_queryset(self):
        return get_manageable_assignments(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


# ==========================================================
# TASK PERMISSIONS
# ==========================================================


class TaskAccessMixin(ActiveUserRequiredMixin):
    """Restricts access to tasks in accessible projects."""

    def get_queryset(self):
        return get_accessible_tasks(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


class TaskManagementMixin(ManagerRequiredMixin):
    """Restricts full task management to authorized managers."""

    def get_queryset(self):
        return get_manageable_tasks(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


class TaskProgressMixin(ActiveUserRequiredMixin):
    """Restricts task progress updates to authorized users."""

    def get_queryset(self):
        return get_updatable_tasks(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


# ==========================================================
# MESSAGING PERMISSIONS
# ==========================================================


class PrivateChatCreateMixin(UserPassesTestMixin):
    """Restricts private chat creation to authorized project users."""

    def get_project(self):
        raise NotImplementedError(
            "Subclasses must implement get_project()."
        )

    def test_func(self) -> bool:
        user = self.request.user

        if not is_active_authenticated_user(user):
            return False

        project = self.get_project()

        return can_create_private_chat(
            user=user,
            project=project,
        )


class ChatAccessMixin(ActiveUserRequiredMixin):
    """Restricts access to authorized public and private chats."""

    def get_queryset(self):
        return get_accessible_chats(
            user=self.request.user,
            queryset=super().get_queryset(),
        )


class MessageAccessMixin(ActiveUserRequiredMixin):
    """Restricts access to messages in accessible chats."""

    def get_queryset(self):
        return get_accessible_messages(
            user=self.request.user,
            queryset=super().get_queryset(),
        )