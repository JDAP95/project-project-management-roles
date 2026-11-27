from django.contrib.auth.mixins import UserPassesTestMixin, LoginRequiredMixin
from .permissions import get_accessible_projects, get_manageable_projects

from users.models import User
from assignments.models import Assignment

class SuperuserRequiredMixin(UserPassesTestMixin):
    def test_func(self) -> bool:
        user = self.request.user
        return user.is_autenticated and user.is_superuser


class ManagerRequiredMixin(UserPassesTestMixin):
    """Restricts access to managers and superusers."""

    def test_func(self) -> bool:
        user = self.request.user

        return user.is_authenticated and (
            user.is_superuser
            or user.account_type == User.AccountType.MANAGER
        )


class ProjectManagerRequiredMixin(UserPassesTestMixin):
    """Restricts access to project managers and superusers."""

    def get_project(self):
        raise NotImplementedError(
            "Subclasses must implement get_project()."
        )

    def test_func(self) -> bool:
        user = self.request.user

        if not user.is_authenticated:
            return False

        if user.is_superuser:
            return True

        return Assignment.objects.filter(
            user=user,
            project=self.get_project(),
            role__code="MANAGER",
            role__is_active=True,
        ).exists()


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