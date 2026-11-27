from django import forms

from django.contrib.auth.forms import (
    AuthenticationForm,
    UserCreationForm,
    SetPasswordForm,
)

from django.core.exceptions import PermissionDenied

from .models import User

from core.permissions import can_manage_projects


# ==========================================================
# AUTHENTICATION
# ==========================================================


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="User",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "autofocus": True,
                "autocomplete": "username",
            }
        ),
    )

    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
            }
        ),
    )


# ==========================================================
# PUBLIC REGISTRATION
# ==========================================================


class RegisterForm(UserCreationForm):
    email = forms.EmailField(
        required=True,
        max_length=254,
    )

    job_title = forms.CharField(
        required=False,
        max_length=50,
    )

    class Meta:
        model = User

        fields = (
            "username",
            "email",
            "job_title",
            "password1",
            "password2",
        )

    def save(self, commit=True):
        user = super().save(commit=False)

        user.account_type = User.AccountType.MANAGER
        user.created_by = None

        user.is_superuser = False
        user.is_staff = False
        user.is_active = True

        if commit:
            user.save()

        return user


# ==========================================================
# MEMBER CREATION
# ==========================================================


class MemberCreationForm(UserCreationForm):
    email = forms.EmailField(
        required=True,
        max_length=254,
    )

    job_title = forms.CharField(
        required=False,
        max_length=50,
    )

    class Meta:
        model = User

        fields = (
            "username",
            "email",
            "job_title",
            "password1",
            "password2",
        )

    def __init__(self, *args, **kwargs):
        self.manager = kwargs.pop("manager")

        if not can_manage_projects(self.manager):
            raise PermissionDenied(
                "You are not allowed to create members."
            )

        super().__init__(*args, **kwargs)

    def save(self, commit=True):
        if not can_manage_projects(self.manager):
            raise PermissionDenied(
                "You are not allowed to create members."
            )

        user = super().save(commit=False)

        user.account_type = User.AccountType.MEMBER
        user.created_by = self.manager

        user.is_superuser = False
        user.is_staff = False
        user.is_active = True

        if commit:
            user.save()

        return user


# ==========================================================
# MEMBER UPDATE
# ==========================================================


class MemberUpdateForm(forms.ModelForm):
    email = forms.EmailField(
        required=True,
        max_length=254,
    )

    class Meta:
        model = User

        fields = (
            "username",
            "email",
            "job_title",
        )


# ==========================================================
# MEMBER PASSWORD MANAGEMENT
# ==========================================================


class MemberPasswordForm(SetPasswordForm):
    """Allows resetting a member's password."""

    pass