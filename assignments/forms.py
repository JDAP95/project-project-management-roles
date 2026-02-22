from django import forms
from .models import Assignment
from projects.models import Project
from users.models import User
from roles.models import Role


class AssignmentForm(forms.ModelForm):
    project = forms.ModelChoiceField(queryset=Project.objects.none())
    user = forms.ModelChoiceField(queryset=User.objects.none())

    class Meta:
        model = Assignment
        fields = ["user", "role", "project"]

    def __init__(self, *args, **kwargs):
        current_user = kwargs.pop("user")  # pasamos request.user desde la view
        super().__init__(*args, **kwargs)

        manager_role = Role.objects.get(code="MANAGER")
        projects_as_manager = Project.objects.filter(
            assignments__user=current_user,
            assignments__role=manager_role
        ).distinct()
        self.fields["project"].queryset = projects_as_manager
        self.fields["user"].queryset = User.objects.filter(
            assignments__project__in=projects_as_manager
        ).exclude(
            id=current_user.id
        ).distinct()