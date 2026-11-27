from django import forms

from .models import Role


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
            "description": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()

        if not code:
            raise forms.ValidationError(
                "The role code cannot be empty."
            )

        if len(code) > Role._meta.get_field("code").max_length:
            raise forms.ValidationError(
                "The role code cannot exceed 30 characters."
            )

        if code == Role.MANAGER_CODE:
            raise forms.ValidationError(
                f"{Role.MANAGER_CODE} is a reserved system role."
            )

        queryset = Role.objects.filter(code__iexact=code)

        if self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)

        if queryset.exists():
            raise forms.ValidationError(
                "A role with this code already exists."
            )

        return code

    def clean_name(self):
        name = self.cleaned_data["name"].strip()

        if not name:
            raise forms.ValidationError(
                "The role name cannot be empty."
            )

        return name

    def clean_description(self):
        return self.cleaned_data["description"].strip()

    def clean(self):
        cleaned_data = super().clean()

        if self.instance.pk and self.instance.is_reserved:
            raise forms.ValidationError(
                f"The {Role.MANAGER_CODE} system role "
                "cannot be modified."
            )

        return cleaned_data