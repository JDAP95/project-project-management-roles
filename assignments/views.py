from django.db import IntegrityError, transaction
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from users.models import User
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
    can_manage_projects,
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


class AssignmentPersistenceMixin:
    http_method_names = ["get", "post", "head", "options"]

    def get_current_manager(self):
        user = User.objects.filter(pk=self.request.user.pk).first()
        if not can_manage_projects(user):
            raise PermissionDenied("You are not allowed to manage assignments.")
        return user

    def get_current_assignment(self, user):
        allowed = get_manageable_assignments(
            user=user, queryset=Assignment.objects.filter(pk=self.object.pk)
        )
        return get_object_or_404(
            Assignment.objects.select_for_update().filter(
                pk__in=allowed.values("pk")
            ), pk=self.object.pk
        )

    def add_validation_errors(self, form, error):
        if hasattr(error, "error_dict"):
            for field, errors in error.error_dict.items():
                target = field if field in form.fields and not form.fields[field].disabled else None
                for item in errors:
                    form.add_error(target, item)
        else:
            form.add_error(None, error)

    def add_integrity_error(self, form):
        form.add_error(None, "The assignment could not be saved or deleted due to a data integrity conflict.")


class AssignmentCreate(ManagerRequiredMixin, AssignmentPersistenceMixin, CreateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        assigned_user = form.cleaned_data["user"]
        project = form.cleaned_data["project"]
        role = form.cleaned_data["role"]
        try:
            with transaction.atomic():
                user = self.get_current_manager()
                if not get_manageable_projects(user=user, queryset=Project.objects.filter(pk=project.pk)).exists():
                    raise PermissionDenied("You are not allowed to manage this project.")
                if not get_assignable_users(user).filter(pk=assigned_user.pk).exists():
                    raise ValidationError({"user": "This user is no longer available for assignment."})
                if not get_assignable_roles(user).filter(pk=role.pk).exists():
                    raise ValidationError({"role": "This role is no longer available for assignment."})
                assignment = Assignment(user=assigned_user, project=project, role=role)
                assignment.full_clean()
                assignment.save()
            self.object = assignment
            return HttpResponseRedirect(self.get_success_url())
        except ValidationError as error:
            self.add_validation_errors(form, error)
        except IntegrityError:
            if Assignment.objects.filter(user=assigned_user, project=project).exists():
                form.add_error("user", "This user is already assigned to this project.")
            else:
                self.add_integrity_error(form)
        return self.form_invalid(form)


class AssignmentUpdate(AssignmentManagementMixin, AssignmentPersistenceMixin, UpdateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = self.get_current_manager()
                assignment = self.get_current_assignment(user)
                role = form.cleaned_data["role"]
                if not get_assignable_roles(user).filter(pk=role.pk).exists():
                    raise ValidationError({"role": "This role is no longer available for assignment."})
                assignment.role = role
                assignment.full_clean()
                assignment.save(update_fields=["role", "updated_at"])
            self.object = assignment
            form.instance = assignment
            return HttpResponseRedirect(self.get_success_url())
        except ValidationError as error:
            self.add_validation_errors(form, error)
        except IntegrityError:
            self.add_integrity_error(form)
        return self.form_invalid(form)


class AssignmentDelete(AssignmentManagementMixin, AssignmentPersistenceMixin, DeleteView):
    model = Assignment
    template_name = "assignments/assignment_delete.html"
    success_url = reverse_lazy("assignments:list")

    def get_assigned_tasks(self):
        return Task.objects.filter(
            project_id=self.object.project_id,
            assigned_to_id=self.object.user_id,
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        count = self.get_assigned_tasks().count()
        context["assigned_tasks_count"] = count
        context["can_delete_assignment"] = count == 0
        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = self.get_current_manager()
                assignment = self.get_current_assignment(user)
                success_url = self.get_success_url()
                assignment.delete()  # Calls validate_deletion() in the model.
            return HttpResponseRedirect(success_url)
        except ProtectedError:
            form.add_error(None, "This assignment is referenced by protected records.")
        except ValidationError as error:
            self.add_validation_errors(form, error)
        except IntegrityError:
            self.add_integrity_error(form)
        return self.form_invalid(form)
