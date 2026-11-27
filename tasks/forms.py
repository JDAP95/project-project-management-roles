from django import forms

from .models import Task
from users.models import User
from projects.models import Project

from core.permissions import (
    get_manageable_projects,
    get_manageable_tasks,
    get_updatable_tasks,
    get_task_assignable_users,
)


# ==========================================================
# TASK MANAGEMENT FORM
# ==========================================================


class TaskForm(forms.ModelForm):
    """Allows authorized managers to create and manage tasks."""

    class Meta:
        model = Task

        fields = [
            "title",
            "description",
            "project",
            "status",
            "priority",
            "estimated_hours",
            "actual_hours",
            "due_date",
            "assigned_to",
        ]

        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 4}
            ),
            "estimated_hours": forms.NumberInput(
                attrs={"min": 0, "step": "any"}
            ),
            "actual_hours": forms.NumberInput(
                attrs={"min": 0, "step": "any"}
            ),
            "due_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
        }

    def __init__(self, *args, **kwargs):

        self.current_user = kwargs.pop("user")
        self.project = kwargs.pop("project")

        super().__init__(*args, **kwargs)

        self.is_update = self.instance.pk is not None

        # Protect the project during creation and update.
        self.fields["project"].queryset = get_manageable_projects(
            user=self.current_user,
            queryset=Project.objects.filter(pk=self.project.pk),
        )

        self.fields["project"].initial = self.project
        self.fields["project"].disabled = True
        self.fields["project"].help_text = (
            "The project cannot be modified."
        )

        # Allow only authorized and active project members.
        assignable_users = get_task_assignable_users(
            user=self.current_user,
            project=self.project,
        )

        self.fields["assigned_to"].queryset = assignable_users
        self.fields["assigned_to"].required = False
        self.fields["assigned_to"].empty_label = "Unassigned"
        self.fields["assigned_to"].help_text = (
            "Select an active member of this project "
            "or leave the task unassigned."
        )

        # Preserve an existing assignee even if they are
        # no longer eligible to receive new tasks.
        if self.is_update and self.instance.assigned_to_id:
            self.fields["assigned_to"].queryset = (
                User.objects.filter(pk=self.instance.assigned_to_id).distinct()
                | assignable_users
            ).distinct().order_by("username")

    def clean_title(self):

        title = self.cleaned_data["title"].strip()

        if not title:
            raise forms.ValidationError(
                "The task title cannot be empty."
            )

        return title

    def clean_project(self):

        project = self.cleaned_data["project"]

        if project.pk != self.project.pk:
            raise forms.ValidationError(
                "The task project cannot be modified."
            )

        if self.is_update and project.pk != self.instance.project_id:
            raise forms.ValidationError(
                "An existing task cannot be moved to another project."
            )

        return project

    def clean_assigned_to(self):

        assigned_user = self.cleaned_data.get("assigned_to")

        if assigned_user is None:
            return None

        # Allow the current assignee to remain unchanged.
        if (
            self.is_update
            and assigned_user.pk == self.instance.assigned_to_id
        ):
            return assigned_user

        can_assign_user = get_task_assignable_users(
            user=self.current_user,
            project=self.project,
        ).filter(pk=assigned_user.pk).exists()

        if not can_assign_user:
            raise forms.ValidationError(
                "This user cannot be assigned to this task."
            )

        return assigned_user

    def clean(self):

        cleaned_data = super().clean()

        can_manage_project = get_manageable_projects(
            user=self.current_user,
            queryset=Project.objects.filter(pk=self.project.pk),
        ).exists()

        if not can_manage_project:
            raise forms.ValidationError(
                "You do not have permission to manage this project."
            )

        if self.is_update:

            can_manage_task = get_manageable_tasks(
                user=self.current_user,
                queryset=Task.objects.filter(pk=self.instance.pk),
            ).exists()

            if not can_manage_task:
                raise forms.ValidationError(
                    "You do not have permission to manage this task."
                )

        return cleaned_data


# ==========================================================
# TASK PROGRESS FORM
# ==========================================================


class TaskProgressForm(forms.ModelForm):
    """Allows authorized users to update task progress."""

    class Meta:
        model = Task

        fields = [
            "status",
            "actual_hours",
        ]

        widgets = {
            "actual_hours": forms.NumberInput(
                attrs={"min": 0, "step": "any"}
            ),
        }

        help_texts = {
            "status": (
                "Update the current status of your task."
            ),
            "actual_hours": (
                "Enter the total hours spent working on this task."
            ),
        }

    def __init__(self, *args, **kwargs):

        self.current_user = kwargs.pop("user")

        super().__init__(*args, **kwargs)

    def clean(self):

        cleaned_data = super().clean()

        if self.instance.pk is None:
            raise forms.ValidationError(
                "Task progress can only be updated "
                "for existing tasks."
            )

        can_update_task = get_updatable_tasks(
            user=self.current_user,
            queryset=Task.objects.filter(pk=self.instance.pk),
        ).exists()

        if not can_update_task:
            raise forms.ValidationError(
                "You do not have permission to update this task."
            )

        return cleaned_data