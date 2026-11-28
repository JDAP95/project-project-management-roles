from django import forms

from .models import Role


# ==========================================================
# ROLE FORM
# ==========================================================


class RoleForm(forms.ModelForm):

    class Meta:

        model = Role

        fields = (
            "code",
            "name",
            "description",
            "is_active",
        )

        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 4},
            ),
        }

    # ======================================================
    # CODE VALIDATION
    # ======================================================

    def clean_code(self):

        code = self.cleaned_data["code"].strip().upper()

        max_length = Role._meta.get_field(
            "code",
        ).max_length

        if not code:

            raise forms.ValidationError(
                "The role code cannot be empty.",
                code="empty_role_code",
            )

        if len(code) > max_length:

            raise forms.ValidationError(
                f"The role code cannot exceed "
                f"{max_length} characters.",
                code="invalid_role_code_length",
            )

        if code == Role.MANAGER_CODE:

            raise forms.ValidationError(
                f"{Role.MANAGER_CODE} is a reserved "
                "system role.",
                code="reserved_role_code",
            )

        return code

    # ======================================================
    # NAME VALIDATION
    # ======================================================

    def clean_name(self):

        name = self.cleaned_data["name"].strip()

        if not name:

            raise forms.ValidationError(
                "The role name cannot be empty.",
                code="empty_role_name",
            )

        return name

    # ======================================================
    # DESCRIPTION NORMALIZATION
    # ======================================================

    def clean_description(self):

        return self.cleaned_data["description"].strip()

    # ======================================================
    # FORM VALIDATION
    # ======================================================

    def clean(self):

        cleaned_data = super().clean()

        if (
            not self.instance._state.adding
            and self.instance.is_reserved
        ):

            raise forms.ValidationError(
                f"The {Role.MANAGER_CODE} system role "
                "cannot be modified.",
                code="reserved_role_modification",
            )

        return cleaned_data