from django.db import IntegrityError, transaction
from django.core.exceptions import PermissionDenied
from django.urls import reverse_lazy

from django.views.generic import (
    ListView,
    CreateView,
    UpdateView,
    DeleteView,
)

from core.mixins import (
    ManagerRequiredMixin,
    AssignmentAccessMixin,
    AssignmentManagementMixin,
)

from core.permissions import (
    get_accessible_assignments,
    get_manageable_assignments,
    get_manageable_projects,
    get_assignable_users,
    get_assignable_roles,
)

from projects.models import Project
from tasks.models import Task

from .models import Assignment
from .forms import AssignmentForm


# ==========================================================
# ASSIGNMENT LIST
# ==========================================================


class AssignmentList(AssignmentAccessMixin, ListView):

    model = Assignment
    template_name = "assignments/assignment_list.html"
    context_object_name = "assignments"

    def get_filters(self):
        """Returns valid assignment filters."""

        filters = {}

        for field in ("user", "project", "role"):

            value = self.request.GET.get(field)

            if value:
                try:
                    value = int(value)

                    if 0 < value <= 9223372036854775807:
                        filters[f"{field}_id"] = value

                except (ValueError, TypeError):
                    continue

        return filters

    def get_queryset(self):

        queryset = super().get_queryset().select_related(
            "user",
            "role",
            "project",
        )

        return queryset.filter(
            **self.get_filters()
        ).order_by(
            "project__name",
            "user__username",
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user

        # Accessible assignments without GET filters
        base_qs = get_accessible_assignments(
            user=user,
            queryset=Assignment.objects.all(),
        )

        # Available users
        context["users"] = (
            base_qs.values(
                "user__id",
                "user__username",
            )
            .distinct()
            .order_by("user__username")
        )

        # Available projects
        context["projects"] = (
            base_qs.values(
                "project__id",
                "project__name",
            )
            .distinct()
            .order_by("project__name")
        )

        # Available roles
        context["roles"] = (
            base_qs.values(
                "role__id",
                "role__name",
            )
            .distinct()
            .order_by("role__name")
        )

        # Selected filters
        filters = self.get_filters()

        context["user_filter"] = filters.get("user_id", "")
        context["project_filter"] = filters.get("project_id", "")
        context["role_filter"] = filters.get("role_id", "")

        # Assignment creation permission
        context["can_create_assignment"] = (
            get_manageable_projects(
                user=user,
                queryset=Project.objects.all(),
            ).exists()
        )

        # Assignments that can be edited or deleted
        context["manageable_assignment_ids"] = set(
            get_manageable_assignments(
                user=user,
                queryset=self.object_list,
            ).values_list(
                "pk",
                flat=True,
            )
        )

        return context


# ==========================================================
# ASSIGNMENT CREATE
# ==========================================================


class AssignmentCreate(ManagerRequiredMixin, CreateView):

    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user

        return kwargs

    def form_valid(self, form):

        user = self.request.user

        assigned_user = form.cleaned_data["user"]
        project = form.cleaned_data["project"]
        role = form.cleaned_data["role"]

        try:

            with transaction.atomic():

                # Revalidate project management permission
                can_manage_project = get_manageable_projects(
                    user=user,
                    queryset=Project.objects.filter(
                        pk=project.pk,
                    ),
                ).exists()

                if not can_manage_project:
                    raise PermissionDenied(
                        "You are not allowed to manage this project."
                    )

                # Revalidate assignable user
                if not get_assignable_users(user).filter(
                    pk=assigned_user.pk,
                ).exists():

                    form.add_error(
                        "user",
                        "This user is no longer available "
                        "for assignment.",
                    )

                    return self.form_invalid(form)

                # Revalidate assignable role
                if not get_assignable_roles(user).filter(
                    pk=role.pk,
                ).exists():

                    form.add_error(
                        "role",
                        "This role is no longer available "
                        "for assignment.",
                    )

                    return self.form_invalid(form)

                return super().form_valid(form)

        except IntegrityError:

            duplicate_exists = Assignment.objects.filter(
                user=assigned_user,
                project=project,
            ).exists()

            if duplicate_exists:

                form.add_error(
                    "user",
                    "This user is already assigned to this project.",
                )

                return self.form_invalid(form)

            raise


# ==========================================================
# ASSIGNMENT UPDATE
# ==========================================================


class AssignmentUpdate(AssignmentManagementMixin, UpdateView):

    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user

        return kwargs

    @transaction.atomic
    def form_valid(self, form):

        user = self.request.user

        # Revalidate assignment management permission
        can_manage_assignment = get_manageable_assignments(
            user=user,
            queryset=Assignment.objects.filter(
                pk=self.object.pk,
            ),
        ).exists()

        if not can_manage_assignment:
            raise PermissionDenied(
                "You are not allowed to modify this assignment."
            )

        # Revalidate the selected role
        role = form.cleaned_data["role"]

        if not get_assignable_roles(user).filter(
            pk=role.pk,
        ).exists():

            form.add_error(
                "role",
                "This role is no longer available for assignment.",
            )

            return self.form_invalid(form)

        # Only the role can be modified
        self.object = form.save(commit=False)

        self.object.save(
            update_fields=[
                "role",
                "updated_at",
            ],
        )

        from django.http import HttpResponseRedirect

        return HttpResponseRedirect(
            self.get_success_url()
        )


# ==========================================================
# ASSIGNMENT DELETE
# ==========================================================


class AssignmentDelete(AssignmentManagementMixin, DeleteView):

    model = Assignment
    template_name = "assignments/assignment_delete.html"
    success_url = reverse_lazy("assignments:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_assigned_tasks(self):
        """Returns tasks assigned to this member in the project."""

        return Task.objects.filter(
            project_id=self.object.project_id,
            assigned_to_id=self.object.user_id,
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        assigned_tasks_count = self.get_assigned_tasks().count()

        context["assigned_tasks_count"] = assigned_tasks_count

        context["can_delete_assignment"] = (
            assigned_tasks_count == 0
        )

        return context

    @transaction.atomic
    def form_valid(self, form):

        # Revalidate assignment management permission
        can_manage_assignment = get_manageable_assignments(
            user=self.request.user,
            queryset=Assignment.objects.filter(
                pk=self.object.pk,
            ),
        ).exists()

        if not can_manage_assignment:
            raise PermissionDenied(
                "You are not allowed to delete this assignment."
            )

        # Prevent deletion while tasks remain assigned
        if self.get_assigned_tasks().exists():

            form.add_error(
                None,
                "This assignment cannot be deleted because the "
                "member still has tasks assigned in this project. "
                "Reassign or unassign those tasks first.",
            )

            return self.form_invalid(form)

        return super().form_valid(form)