from django import forms

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
    NON_FIELD_ERRORS,
)

from core.permissions import can_manage_projects

from .models import Project


# ==========================================================
# PROJECT FORM
# ==========================================================


class ProjectForm(forms.ModelForm):

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    class Meta:

        model = Project

        fields = (
            "name",
            "description",
            "status",
            "start_date",
            "end_date",
            "estimated_hours",
            "actual_hours",
            "progress",
        )

        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 4},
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
                attrs={"min": 0},
            ),
            "actual_hours": forms.NumberInput(
                attrs={"min": 0},
            ),
            "progress": forms.NumberInput(
                attrs={
                    "min": 0,
                    "max": 100,
                },
            ),
        }

    # ======================================================
    # INITIALIZATION
    # ======================================================

    def __init__(self, *args, **kwargs):

        self.user = kwargs.pop("user", None)

        super().__init__(*args, **kwargs)

        if self.instance._state.adding:

            if not can_manage_projects(self.user):

                raise PermissionDenied(
                    "You are not allowed to create projects."
                )

            if self.user.pk is None:

                raise PermissionDenied(
                    "The project owner must be a saved user."
                )

            self.instance.created_by = self.user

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
                    else NON_FIELD_ERRORS
                )

                mapped_errors.setdefault(
                    target_field,
                    [],
                ).extend(field_errors)

            errors = ValidationError(mapped_errors)

        super()._update_errors(errors)