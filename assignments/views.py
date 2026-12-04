import logging

from django.db import IntegrityError, transaction
from django.core.exceptions import NON_FIELD_ERRORS, PermissionDenied, ValidationError
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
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

from .services import (
    create_assignment,
    update_assignment_role,
)

from users.security import (
    validate_current_actor_credentials,
)

from core.permissions import (
    can_manage_projects,
    get_accessible_assignments,
    get_manageable_assignments,
    get_manageable_projects,
    get_assignable_users,
    get_assignable_roles,
)

from users.models import User
from projects.models import Project
from tasks.models import Task

from .models import Assignment
from .forms import AssignmentForm


logger = logging.getLogger(__name__)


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
# ASSIGNMENT PERSISTENCE
# ==========================================================


class AssignmentPersistenceMixin:

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_current_manager(self):

        user = User.objects.filter(
            pk=self.request.user.pk,
        ).first()

        if not can_manage_projects(user):

            raise PermissionDenied(
                "You are not allowed to manage assignments."
            )

        validate_current_actor_credentials(
            actor=self.request.user,
            current_actor=user,
        )

        return user

    def get_current_project(self, user, pk, *, lock=True):

        allowed = get_manageable_projects(
            user=user,
            queryset=Project.objects.all(),
        )

        queryset = Project.objects.filter(
            pk__in=allowed.values("pk"),
        )

        if lock:
            queryset = queryset.select_for_update()

        return get_object_or_404(
            queryset,
            pk=pk,
        )

    def get_current_assignment(
        self,
        user,
        pk,
        project_pk,
        *,
        lock=True,
    ):

        # Always acquire the project lock first.
        project = self.get_current_project(
            user,
            project_pk,
            lock=lock,
        )

        allowed = get_manageable_assignments(
            user=user,
            queryset=Assignment.objects.filter(
                project_id=project.pk,
            ),
        )

        queryset = Assignment.objects.filter(
            pk__in=allowed.values("pk"),
            project_id=project.pk,
        )

        if lock:
            queryset = queryset.select_for_update()

        assignment = get_object_or_404(
            queryset,
            pk=pk,
        )

        assignment.project = project

        return assignment

    def get_current_assignable_user(self, manager, pk):

        assigned_user = get_assignable_users(
            manager,
        ).filter(
            pk=pk,
        ).first()

        if assigned_user is None:

            raise ValidationError({
                "user": (
                    "This user is no longer "
                    "available for assignment."
                ),
            })

        return assigned_user

    def get_current_assignable_role(self, manager, pk):

        role = get_assignable_roles(
            manager,
        ).filter(
            pk=pk,
        ).first()

        if role is None:

            raise ValidationError({
                "role": (
                    "This role is no longer "
                    "available for assignment."
                ),
            })

        return role

    def add_validation_errors(self, form, error):

        if hasattr(error, "error_dict"):

            for field, errors in error.error_dict.items():

                target = (
                    field
                    if field in form.fields
                    and not form.fields[field].disabled
                    else None
                )

                for item in errors:

                    form.add_error(
                        target,
                        item,
                    )

        else:

            form.add_error(None, error)

    def add_integrity_error(self, form):

        logger.warning("Assignment integrity conflict in %s.", self.__class__.__name__)

        form.add_error(
            None,
            "The assignment could not be saved or "
            "deleted due to a data integrity conflict.",
        )


    def rebuild_invalid_form(self, form, manager):

        previous_errors = form.errors.as_data()
        kwargs = self.get_form_kwargs()

        if issubclass(self.get_form_class(), AssignmentForm):
            kwargs["user"] = manager

        refreshed_form = self.get_form_class()(**kwargs)
        refreshed_form.is_valid()

        for field, errors in previous_errors.items():
            target = (
                field if field in refreshed_form.fields
                and not refreshed_form.fields[field].disabled
                else None
            )
            error_key = target if target is not None else NON_FIELD_ERRORS

            for error in errors:
                if error not in refreshed_form.errors.as_data().get(error_key, []):
                    refreshed_form.add_error(target, error)

        return refreshed_form


# ==========================================================
# ASSIGNMENT CREATE
# ==========================================================


class AssignmentCreate(
    ManagerRequiredMixin,
    AssignmentPersistenceMixin,
    CreateView,
):

    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user

        return kwargs

    def form_valid(self, form):

        assigned_user_pk = form.cleaned_data["user"].pk
        project_pk = form.cleaned_data["project"].pk
        role_pk = form.cleaned_data["role"].pk

        try:

            with transaction.atomic():

                manager = self.get_current_manager()

                project = self.get_current_project(
                    manager,
                    project_pk,
                )

                assigned_user = (
                    self.get_current_assignable_user(
                        manager,
                        assigned_user_pk,
                    )
                )

                role = self.get_current_assignable_role(
                    manager,
                    role_pk,
                )

                assignment = create_assignment(
                    user=assigned_user,
                    project=project,
                    role=role,
                )
                self.object = assignment

                success_url = self.get_success_url()

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            manager = self.get_current_manager()

            self.get_current_project(
                manager,
                project_pk,
                lock=False,
            )

            if Assignment.objects.filter(
                user_id=assigned_user_pk,
                project_id=project_pk,
            ).exists():

                logger.warning("Assignment integrity conflict; an assignment already exists.")

                form.add_error(
                    "user",
                    "This user is already assigned "
                    "to this project.",
                )

            else:

                self.add_integrity_error(form)

        else:

            self.object = assignment
            form.instance = assignment

            return HttpResponseRedirect(
                success_url,
            )

        manager = self.get_current_manager()
        self.object = None

        return self.form_invalid(self.rebuild_invalid_form(form, manager))


# ==========================================================
# ASSIGNMENT UPDATE
# ==========================================================


class AssignmentUpdate(
    AssignmentManagementMixin,
    AssignmentPersistenceMixin,
    UpdateView,
):

    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user

        return kwargs

    def form_valid(self, form):

        assignment_pk = self.object.pk
        project_pk = self.object.project_id
        role_pk = form.cleaned_data["role"].pk

        try:

            with transaction.atomic():

                manager = self.get_current_manager()

                assignment = self.get_current_assignment(
                    manager,
                    assignment_pk,
                    project_pk,
                )

                role = self.get_current_assignable_role(
                    manager,
                    role_pk,
                )

                assignment = update_assignment_role(
                    assignment=assignment,
                    role=role,
                )

                success_url = self.get_success_url()

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        else:

            self.object = assignment
            form.instance = assignment

            return HttpResponseRedirect(
                success_url,
            )

        manager = self.get_current_manager()

        self.object = self.get_current_assignment(
            manager,
            assignment_pk,
            project_pk,
            lock=False,
        )

        refreshed_form = self.rebuild_invalid_form(form, manager)

        self.object = self.get_current_assignment(
            manager, assignment_pk, project_pk, lock=False,
        )

        return self.form_invalid(refreshed_form)


# ==========================================================
# ASSIGNMENT DELETE
# ==========================================================


class AssignmentDelete(
    AssignmentManagementMixin,
    AssignmentPersistenceMixin,
    DeleteView,
):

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

        assignment_pk = self.object.pk
        project_pk = self.object.project_id

        try:

            with transaction.atomic():

                manager = self.get_current_manager()

                assignment = self.get_current_assignment(
                    manager,
                    assignment_pk,
                    project_pk,
                )

                success_url = self.get_success_url()

                # Calls validate_deletion() in the model.
                assignment.delete()

        except (ProtectedError, RestrictedError):

            form.add_error(
                None,
                "This assignment is referenced "
                "by protected records.",
            )

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        else:

            return HttpResponseRedirect(
                success_url,
            )

        manager = self.get_current_manager()

        self.object = self.get_current_assignment(
            manager,
            assignment_pk,
            project_pk,
            lock=False,
        )

        return self.form_invalid(self.rebuild_invalid_form(form, manager))