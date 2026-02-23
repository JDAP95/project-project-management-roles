from django import forms
from .models import Task
from users.models import User
from assignments.models import Assignment


class TaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ["title", "description", "project", "status", "priority", "estimated_hours", "actual_hours", "started_at", "completed_at", "assigned_to"]
    
    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop('project', None)
        super().__init__(*args, **kwargs)
        if self.project:
            # Asignamos el proyecto como inicial
            self.fields['project'].initial = self.project
            # Hacemos que el campo sea readonly (deshabilitado)
            self.fields['project'].disabled = True
            self.fields['assigned_to'].queryset = User.objects.filter(
                assignments__project=self.project
            )

    def clean_assigned_to(self):
        user = self.cleaned_data.get('assigned_to')
        if user and not Assignment.objects.filter(user=user, project=self.project).exists():
            raise forms.ValidationError("Usuario no pertenece al proyecto")
        return user