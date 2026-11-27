from django import forms
from .models import Project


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
            "progress",
        ]

        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 4}
            ),
            "start_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
            "end_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
            "estimated_hours": forms.NumberInput(
                attrs={"min": 0}
            ),
            "actual_hours": forms.NumberInput(
                attrs={"min": 0}
            ),
            "progress": forms.NumberInput(
                attrs={"min": 0, "max": 100}
            ),
        }

    def clean_name(self):
        name = self.cleaned_data["name"].strip()

        if not name:
            raise forms.ValidationError(
                "The project name cannot be empty."
            )

        return name

    def clean_estimated_hours(self):
        estimated_hours = self.cleaned_data["estimated_hours"]

        if estimated_hours is not None and estimated_hours < 0:
            raise forms.ValidationError(
                "Estimated hours cannot be negative."
            )

        return estimated_hours

    def clean_actual_hours(self):
        actual_hours = self.cleaned_data["actual_hours"]

        if actual_hours is not None and actual_hours < 0:
            raise forms.ValidationError(
                "Actual hours cannot be negative."
            )

        return actual_hours

    def clean_progress(self):
        progress = self.cleaned_data["progress"]

        if progress is not None and not 0 <= progress <= 100:
            raise forms.ValidationError(
                "Progress must be between 0 and 100."
            )

        return progress

    def clean(self):
        cleaned_data = super().clean()

        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")

        if start_date and end_date and end_date < start_date:
            self.add_error(
                "end_date",
                "The end date cannot be earlier than the start date.",
            )

        return cleaned_data