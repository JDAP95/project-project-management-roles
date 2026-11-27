from django import forms

from .models import Assignment
from projects.models import Project
from users.models import User
from roles.models import Role

from core.permissions import (
    get_manageable_projects,
    get_manageable_assignments,
    get_assignable_users,
    get_assignable_roles,
)


class AssignmentForm(forms.ModelForm):

    user = forms.ModelChoiceField(
        queryset=User.objects.none()
    )

    role = forms.ModelChoiceField(
        queryset=Role.objects.none()
    )

    project = forms.ModelChoiceField(
        queryset=Project.objects.none()
    )

    class Meta:
        model = Assignment

        fields = [
            "user",
            "role",
            "project",
        ]

    def __init__(self, *args, **kwargs):
        self.current_user = kwargs.pop("user")

        super().__init__(*args, **kwargs)

        # Determine whether this is an existing assignment
        self.is_update = self.instance.pk is not None

        # Authorized projects
        self.fields["project"].queryset = get_manageable_projects(
            user=self.current_user,
            queryset=Project.objects.all(),
        ).order_by("name")

        # Active and authorized members
        self.fields["user"].queryset = get_assignable_users(
            user=self.current_user,
        )

        # Active roles excluding MANAGER
        self.fields["role"].queryset = get_assignable_roles(
            user=self.current_user,
        )

        # Protect immutable fields during updates
        if self.is_update:

            self.fields["user"].queryset = User.objects.filter(
                pk=self.instance.user_id,
            )

            self.fields["project"].queryset = Project.objects.filter(
                pk=self.instance.project_id,
            )

            self.fields["user"].disabled = True
            self.fields["project"].disabled = True

            self.fields["user"].help_text = (
                "The assigned user cannot be modified."
            )

            self.fields["project"].help_text = (
                "The project cannot be modified."
            )

    def clean(self):
        cleaned_data = super().clean()

        user = cleaned_data.get("user")
        role = cleaned_data.get("role")
        project = cleaned_data.get("project")

        if not all([user, role, project]):
            return cleaned_data

        # Validate project management permissions
        can_manage_project = get_manageable_projects(
            user=self.current_user,
            queryset=Project.objects.filter(pk=project.pk),
        ).exists()

        if not can_manage_project:
            self.add_error(
                "project",
                "You do not have permission to manage this project.",
            )

        # Validate existing assignment permissions
        if self.is_update:

            can_manage_assignment = get_manageable_assignments(
                user=self.current_user,
                queryset=Assignment.objects.filter(
                    pk=self.instance.pk,
                ),
            ).exists()

            if not can_manage_assignment:
                raise forms.ValidationError(
                    "You do not have permission to modify this assignment."
                )

        # Validate user permissions when creating an assignment
        else:

            can_assign_user = get_assignable_users(
                user=self.current_user,
            ).filter(pk=user.pk).exists()

            if not can_assign_user:
                self.add_error(
                    "user",
                    "You cannot assign this user.",
                )

        # Validate role permissions
        can_assign_role = get_assignable_roles(
            user=self.current_user,
        ).filter(pk=role.pk).exists()

        if not can_assign_role:
            self.add_error(
                "role",
                "This role cannot be assigned.",
            )

        # Prevent duplicate assignments
        existing_assignments = Assignment.objects.filter(
            user=user,
            project=project,
        )

        if self.is_update:
            existing_assignments = existing_assignments.exclude(
                pk=self.instance.pk,
            )

        if existing_assignments.exists():
            self.add_error(
                "user",
                "This user is already assigned to this project.",
            )

        return cleaned_data