from django import forms
from .models import Task


class TaskForm(forms.ModelForm):
    class Meta:
        model = Task
        fields = ["title", "description", "project", "status", "priority", "estimated_hours", "actual_hours", "started_at", "completed_at"]