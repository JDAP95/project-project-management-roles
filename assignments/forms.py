from django import forms

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
    NON_FIELD_ERRORS,
)

from .models import Assignment

from projects.models import Project
from users.models import User
from roles.models import Role

from core.permissions import (
    can_manage_projects,
    get_manageable_projects,
    get_manageable_assignments,
    get_assignable_users,
    get_assignable_roles,
)


# ==========================================================
# ASSIGNMENT FORM
# ==========================================================


class AssignmentForm(forms.ModelForm):

    # ======================================================
    # FORM FIELDS
    # ======================================================

    user = forms.ModelChoiceField(
        queryset=User.objects.none(),
    )

    role = forms.ModelChoiceField(
        queryset=Role.objects.none(),
    )

    project = forms.ModelChoiceField(
        queryset=Project.objects.none(),
    )

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    class Meta:

        model = Assignment

        fields = (
            "user",
            "role",
            "project",
        )

    # ======================================================
    # INITIALIZATION
    # ======================================================

    def __init__(self, *args, **kwargs):

        self.current_user = kwargs.pop("user")

        super().__init__(*args, **kwargs)

        # --------------------------------------------------
        # ACCOUNT AUTHORIZATION
        # --------------------------------------------------

        if not can_manage_projects(self.current_user):

            raise PermissionDenied(
                "You are not allowed to manage assignments."
            )

        # --------------------------------------------------
        # ASSIGNMENT OPERATION
        # --------------------------------------------------

        self.is_update = not self.instance._state.adding

        # --------------------------------------------------
        # AUTHORIZED PROJECTS
        # --------------------------------------------------

        self.fields["project"].queryset = (
            get_manageable_projects(
                user=self.current_user,
                queryset=Project.objects.all(),
            ).order_by("name")
        )

        # --------------------------------------------------
        # AUTHORIZED USERS
        # --------------------------------------------------

        self.fields["user"].queryset = (
            get_assignable_users(
                user=self.current_user,
            )
        )

        # --------------------------------------------------
        # AUTHORIZED ROLES
        # --------------------------------------------------

        self.fields["role"].queryset = (
            get_assignable_roles(
                user=self.current_user,
            )
        )

        # --------------------------------------------------
        # EXISTING ASSIGNMENT PROTECTION
        # --------------------------------------------------

        if self.is_update:

            can_manage_assignment = (
                get_manageable_assignments(
                    user=self.current_user,
                    queryset=Assignment.objects.filter(
                        pk=self.instance.pk,
                    ),
                ).exists()
            )

            if not can_manage_assignment:

                raise PermissionDenied(
                    "You are not allowed to modify "
                    "this assignment."
                )

            self.fields["user"].queryset = (
                User.objects.filter(
                    pk=self.instance.user_id,
                )
            )

            self.fields["project"].queryset = (
                Project.objects.filter(
                    pk=self.instance.project_id,
                )
            )

            self.fields["user"].disabled = True

            self.fields["project"].disabled = True

            self.fields["user"].help_text = (
                "The assigned user cannot be modified."
            )

            self.fields["project"].help_text = (
                "The project cannot be modified."
            )

    # ======================================================
    # AUTHORIZATION VALIDATION
    # ======================================================

    def clean(self):

        cleaned_data = super().clean()

        user = cleaned_data.get("user")

        role = cleaned_data.get("role")

        project = cleaned_data.get("project")

        # --------------------------------------------------
        # ACCOUNT AUTHORIZATION
        # --------------------------------------------------

        if not can_manage_projects(self.current_user):

            raise forms.ValidationError(
                "You are not allowed to manage assignments."
            )

        # --------------------------------------------------
        # REQUIRED FIELDS
        # --------------------------------------------------

        if not all((user, role, project)):

            return cleaned_data

        # --------------------------------------------------
        # PROJECT AUTHORIZATION
        # --------------------------------------------------

        can_manage_project = (
            get_manageable_projects(
                user=self.current_user,
                queryset=Project.objects.filter(
                    pk=project.pk,
                ),
            ).exists()
        )

        if not can_manage_project:

            self.add_error(
                "project",
                "You do not have permission "
                "to manage this project.",
            )

        # --------------------------------------------------
        # EXISTING ASSIGNMENT AUTHORIZATION
        # --------------------------------------------------

        if self.is_update:

            can_manage_assignment = (
                get_manageable_assignments(
                    user=self.current_user,
                    queryset=Assignment.objects.filter(
                        pk=self.instance.pk,
                    ),
                ).exists()
            )

            if not can_manage_assignment:

                raise forms.ValidationError(
                    "You do not have permission "
                    "to modify this assignment."
                )

        # --------------------------------------------------
        # NEW ASSIGNMENT AUTHORIZATION
        # --------------------------------------------------

        else:

            can_assign_user = (
                get_assignable_users(
                    user=self.current_user,
                ).filter(
                    pk=user.pk,
                ).exists()
            )

            if not can_assign_user:

                self.add_error(
                    "user",
                    "You cannot assign this user.",
                )

        # --------------------------------------------------
        # ROLE AUTHORIZATION
        # --------------------------------------------------

        can_assign_role = (
            get_assignable_roles(
                user=self.current_user,
            ).filter(
                pk=role.pk,
            ).exists()
        )

        if not can_assign_role:

            self.add_error(
                "role",
                "This role cannot be assigned.",
            )

        return cleaned_data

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

            errors = ValidationError(mapped_errors)

        super()._update_errors(errors)