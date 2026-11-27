from django.contrib.auth.mixins import (
    UserPassesTestMixin,
    LoginRequiredMixin,
)

from users.models import User
from projects.models import Project

from .permissions import (
    get_accessible_projects,
    get_manageable_projects,
    get_accessible_assignments,
    get_manageable_assignments,
    get_accessible_tasks,
    get_manageable_tasks,
    get_updatable_tasks,
)


# ==========================================================
# ACCOUNT PERMISSIONS
# ==========================================================


class SuperuserRequiredMixin(UserPassesTestMixin):
    """Restricts access to superusers."""

    def test_func(self) -> bool:
        user = self.request.user

        return user.is_authenticated and user.is_superuser


class ManagerRequiredMixin(UserPassesTestMixin):
    """Restricts access to managers and superusers."""

    def test_func(self) -> bool:
        user = self.request.user

        return user.is_authenticated and (
            user.is_superuser
            or user.account_type == User.AccountType.MANAGER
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

        if not user.is_superuser:
            queryset = queryset.filter(created_by=user)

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

        return get_manageable_projects(
            user=self.request.user,
            queryset=Project.objects.filter(pk=project.pk),
        ).exists()


class ProjectAccessMixin(LoginRequiredMixin):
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


class AssignmentAccessMixin(LoginRequiredMixin):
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


class TaskAccessMixin(LoginRequiredMixin):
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


class TaskProgressMixin(LoginRequiredMixin):
    """Restricts task progress updates to authorized users."""

    def get_queryset(self):
        return get_updatable_tasks(
            user=self.request.user,
            queryset=super().get_queryset(),
        )