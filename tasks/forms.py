from django import forms

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
    NON_FIELD_ERRORS,
)

from .models import Task

from .services import update_task_lifecycle

from users.models import User
from projects.models import Project

from core.permissions import (
    can_manage_projects,
    get_manageable_projects,
    get_manageable_tasks,
    get_updatable_tasks,
    get_task_assignable_users,
)


# ==========================================================
# TASK MODEL VALIDATION MIXIN
# ==========================================================


class TaskModelValidationMixin:

    # ======================================================
    # LIFECYCLE PREPARATION
    # ======================================================

    def _post_clean(self):

        status = self.cleaned_data.get("status")

        if not self.errors and status in Task.Status.values:

            self.instance.status = status

            update_task_lifecycle(
                self.instance,
            )

        super()._post_clean()

    # ======================================================
    # MODEL VALIDATION ERRORS
    # ======================================================

    def _update_errors(self, errors):

        if hasattr(errors, "error_dict"):

            mapped_errors = {}

            for field, field_errors in errors.error_dict.items():

                target_field = (
                    field
                    if field in self.fields
                    and not self.fields[field].disabled
                    else NON_FIELD_ERRORS
                )

                mapped_errors.setdefault(
                    target_field,
                    [],
                ).extend(field_errors)

            errors = ValidationError(
                mapped_errors,
            )

        super()._update_errors(errors)


# ==========================================================
# TASK MANAGEMENT FORM
# ==========================================================


class TaskForm(
    TaskModelValidationMixin,
    forms.ModelForm,
):
    """Allows authorized managers to create and manage tasks."""

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    class Meta:

        model = Task

        fields = (
            "title",
            "description",
            "project",
            "status",
            "priority",
            "estimated_hours",
            "actual_hours",
            "due_date",
            "assigned_to",
        )

        widgets = {

            "description": forms.Textarea(
                attrs={"rows": 4},
            ),

            "estimated_hours": forms.NumberInput(
                attrs={
                    "min": 0,
                    "step": "any",
                },
            ),

            "actual_hours": forms.NumberInput(
                attrs={
                    "min": 0,
                    "step": "any",
                },
            ),

            "due_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
        }

    # ======================================================
    # INITIALIZATION
    # ======================================================

    def __init__(self, *args, **kwargs):

        self.current_user = kwargs.pop("user")

        self.project = kwargs.pop("project")

        super().__init__(*args, **kwargs)

        self.is_update = not self.instance._state.adding

        # --------------------------------------------------
        # ACCOUNT AUTHORIZATION
        # --------------------------------------------------

        if not can_manage_projects(self.current_user):

            raise PermissionDenied(
                "You are not allowed to manage tasks."
            )

        # --------------------------------------------------
        # PROJECT AUTHORIZATION
        # --------------------------------------------------

        manageable_projects = get_manageable_projects(
            user=self.current_user,
            queryset=Project.objects.filter(
                pk=self.project.pk,
            ),
        )

        if not manageable_projects.exists():

            raise PermissionDenied(
                "You are not allowed to manage this project."
            )

        # --------------------------------------------------
        # EXISTING TASK AUTHORIZATION
        # --------------------------------------------------

        if self.is_update:

            if self.instance.project_id != self.project.pk:

                raise PermissionDenied(
                    "The task does not belong "
                    "to this project."
                )

            can_manage_task = get_manageable_tasks(
                user=self.current_user,
                queryset=Task.objects.filter(
                    pk=self.instance.pk,
                ),
            ).exists()

            if not can_manage_task:

                raise PermissionDenied(
                    "You are not allowed to manage this task."
                )

        # --------------------------------------------------
        # NEW TASK INITIALIZATION
        # --------------------------------------------------

        else:

            self.instance.project = self.project

            self.instance.created_by = self.current_user

        # --------------------------------------------------
        # IMMUTABLE PROJECT FIELD
        # --------------------------------------------------

        self.fields["project"].queryset = (
            manageable_projects
        )

        self.fields["project"].initial = (
            self.project.pk
        )

        self.initial["project"] = self.project.pk

        self.fields["project"].disabled = True

        self.fields["project"].help_text = (
            "The project cannot be modified."
        )

        # --------------------------------------------------
        # ASSIGNABLE PROJECT MEMBERS
        # --------------------------------------------------

        assignable_users = get_task_assignable_users(
            user=self.current_user,
            project=self.project,
        )

        # Preserve the existing assignee even if they
        # are no longer eligible for new assignments.

        if self.is_update and self.instance.assigned_to_id:

            assignable_users = User.objects.filter(

                pk__in=assignable_users.values("pk"),

            ) | User.objects.filter(

                pk=self.instance.assigned_to_id,

            )

        self.fields["assigned_to"].queryset = (
            assignable_users
            .distinct()
            .order_by("username")
        )

        self.fields["assigned_to"].required = False

        self.fields["assigned_to"].empty_label = (
            "Unassigned"
        )

        self.fields["assigned_to"].help_text = (
            "Select an active member of this project "
            "or leave the task unassigned."
        )

    # ======================================================
    # PROJECT VALIDATION
    # ======================================================

    def clean_project(self):

        project = self.cleaned_data["project"]

        if project.pk != self.project.pk:

            raise forms.ValidationError(
                "The task project cannot be modified."
            )

        if (
            self.is_update
            and project.pk != self.instance.project_id
        ):

            raise forms.ValidationError(
                "An existing task cannot be moved "
                "to another project."
            )

        return project

    # ======================================================
    # ASSIGNED USER VALIDATION
    # ======================================================

    def clean_assigned_to(self):

        assigned_user = self.cleaned_data.get(
            "assigned_to",
        )

        if assigned_user is None:

            return None

        # Preserve the current assignee.

        if (
            self.is_update
            and assigned_user.pk
            == self.instance.assigned_to_id
        ):

            return assigned_user

        # Validate new assignments.

        can_assign_user = get_task_assignable_users(
            user=self.current_user,
            project=self.project,
        ).filter(
            pk=assigned_user.pk,
        ).exists()

        if not can_assign_user:

            raise forms.ValidationError(
                "This user cannot be assigned to this task."
            )

        return assigned_user

    # ======================================================
    # FORM AUTHORIZATION
    # ======================================================

    def clean(self):

        cleaned_data = super().clean()

        if not can_manage_projects(self.current_user):

            raise forms.ValidationError(
                "You are not allowed to manage tasks."
            )

        can_manage_project = get_manageable_projects(
            user=self.current_user,
            queryset=Project.objects.filter(
                pk=self.project.pk,
            ),
        ).exists()

        if not can_manage_project:

            raise forms.ValidationError(
                "You do not have permission "
                "to manage this project."
            )

        if self.is_update:

            can_manage_task = get_manageable_tasks(
                user=self.current_user,
                queryset=Task.objects.filter(
                    pk=self.instance.pk,
                    project_id=self.project.pk,
                ),
            ).exists()

            if not can_manage_task:

                raise forms.ValidationError(
                    "You do not have permission "
                    "to manage this task."
                )

        return cleaned_data


# ==========================================================
# TASK PROGRESS FORM
# ==========================================================


class TaskProgressForm(
    TaskModelValidationMixin,
    forms.ModelForm,
):
    """Allows authorized users to update task progress."""

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    class Meta:

        model = Task

        fields = (
            "status",
            "actual_hours",
        )

        widgets = {

            "actual_hours": forms.NumberInput(
                attrs={
                    "min": 0,
                    "step": "any",
                },
            ),
        }

        help_texts = {

            "status": (
                "Update the current status of your task."
            ),

            "actual_hours": (
                "Enter the total hours spent "
                "working on this task."
            ),
        }

    # ======================================================
    # INITIALIZATION
    # ======================================================

    def __init__(self, *args, **kwargs):

        self.current_user = kwargs.pop("user")

        super().__init__(*args, **kwargs)

        if (
            self.instance._state.adding
            or self.instance.pk is None
        ):

            raise ValueError(
                "TaskProgressForm requires "
                "an existing task."
            )

        can_update_task = get_updatable_tasks(
            user=self.current_user,
            queryset=Task.objects.filter(
                pk=self.instance.pk,
            ),
        ).exists()

        if not can_update_task:

            raise PermissionDenied(
                "You are not allowed to update this task."
            )

    # ======================================================
    # FORM AUTHORIZATION
    # ======================================================

    def clean(self):

        cleaned_data = super().clean()

        can_update_task = get_updatable_tasks(
            user=self.current_user,
            queryset=Task.objects.filter(
                pk=self.instance.pk,
            ),
        ).exists()

        if not can_update_task:

            raise forms.ValidationError(
                "You do not have permission "
                "to update this task."
            )

        return cleaned_data