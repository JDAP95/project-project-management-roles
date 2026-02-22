from django import forms
from .models import Project
from django.contrib.auth.forms import UserCreationForm
from roles.models import Role
from users.models import User


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = [
            "name",
            "description",
            "status",
            "start_date",
            "end_date",
            "estimated_hours",
            "actual_hours",
            "progress"    
        ]


class ProjectUserCreateForm(UserCreationForm):
    role = forms.ModelChoiceField(queryset=Role.objects.exclude(code="MANAGER")) 
    class Meta:
        model = User
        fields = ("username", "email", "job_title", "password1", "password2")