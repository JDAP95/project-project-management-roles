
from django import forms

from django.contrib.auth.forms import (
    AuthenticationForm,
    UserCreationForm,
    SetPasswordForm,
)

from django.core.exceptions import (
    NON_FIELD_ERRORS,
    PermissionDenied,
    ValidationError,
)

from django.views.decorators.debug import sensitive_variables

from django.db import transaction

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
# USER MODEL VALIDATION MIXIN
# ==========================================================


class UserModelValidationMixin:

    def _update_errors(self, errors):

        if hasattr(errors, "error_dict"):

            mapped_errors = {}

            for field, field_errors in errors.error_dict.items():

                target_field = (
                    field
                    if (
                        field in self.fields
                        and not self.fields[field].disabled
                    )
                    else NON_FIELD_ERRORS
                )

                mapped_errors.setdefault(
                    target_field,
                    [],
                ).extend(field_errors)

            errors = ValidationError(mapped_errors)

        super()._update_errors(errors)


# ==========================================================
# BASE ACCOUNT CREATION FORM
# ==========================================================


class BaseAccountCreationForm(
    UserModelValidationMixin,
    UserCreationForm,
):

    email = forms.EmailField(
        required=True,
        max_length=254,
    )

    job_title = forms.CharField(
        required=False,
        max_length=50,
    )

    class Meta(UserCreationForm.Meta):

        model = User

        fields = (
            "username",
            "email",
            "job_title",
            "password1",
            "password2",
        )

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        self.validate_creation_instance()

        self.configure_account(self.instance)

    def validate_creation_instance(self):

        if (
            not self.instance._state.adding
            or self.instance.pk is not None
        ):

            raise ValueError(
                "Account creation forms require "
                "a new unsaved user."
            )

    def configure_account(self, user):

        raise NotImplementedError(
            "Subclasses must configure the account."
        )
    
    @sensitive_variables()
    def save(self, commit=True):

        self.validate_creation_instance()

        if not commit:

            user = super().save(commit=False)

            self.configure_account(user)

            user.full_clean()

            return user

        with transaction.atomic():

            user = super().save(commit=False)

            self.configure_account(user)

            user.full_clean()

            user.save(force_insert=True)

            self.save_m2m()

        return user


# ==========================================================
# PUBLIC REGISTRATION
# ==========================================================


class RegisterForm(BaseAccountCreationForm):

    def configure_account(self, user):

        user.account_type = User.AccountType.MANAGER
        user.created_by = None

        user.is_superuser = False
        user.is_staff = False
        user.is_active = True


# ==========================================================
# MEMBER CREATION
# ==========================================================


class MemberCreationForm(BaseAccountCreationForm):

    def __init__(self, *args, **kwargs):

        self.manager = kwargs.pop("manager")

        self.validate_manager()

        super().__init__(*args, **kwargs)

    def validate_manager(self):

        if not can_manage_projects(self.manager):

            raise PermissionDenied(
                "You are not allowed to create members."
            )

        if (
            self.manager.pk is None
            or self.manager._state.adding
        ):

            raise PermissionDenied(
                "The account creator must be a saved user."
            )

        manager = User.objects.filter(
            pk=self.manager.pk,
        ).first()

        if not can_manage_projects(manager):

            raise PermissionDenied(
                "You are not allowed to create members."
            )

        self.manager = manager

    def configure_account(self, user):

        user.account_type = User.AccountType.MEMBER
        user.created_by = self.manager

        user.is_superuser = False
        user.is_staff = False
        user.is_active = True

    @sensitive_variables()
    def save(self, commit=True):

        if not commit:

            self.validate_manager()

            return super().save(commit=False)

        with transaction.atomic():

            self.validate_manager()

            user = super().save(commit=True)

        return user


# ==========================================================
# MEMBER UPDATE
# ==========================================================


class MemberUpdateForm(
    UserModelValidationMixin,
    forms.ModelForm,
):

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

    def __init__(self, *args, **kwargs):

        super().__init__(*args, **kwargs)

        self.validate_member_instance()

    def validate_member_instance(self):

        if (
            self.instance.pk is None
            or self.instance._state.adding
            or self.instance.account_type
            != User.AccountType.MEMBER
            or self.instance.is_superuser
            or self.instance.is_staff
        ):

            raise PermissionDenied(
                "Only existing member accounts "
                "can be updated."
            )

    def save(self, commit=True):

        self.validate_member_instance()

        if not commit:

            user = super().save(commit=False)

            user.full_clean()

            return user

        with transaction.atomic():

            user = super().save(commit=False)

            user.full_clean()

            user.save(
                update_fields=[
                    "username",
                    "email",
                    "job_title",
                    "updated_at",
                ]
            )

            self.save_m2m()

        return user


# ==========================================================
# MEMBER PASSWORD MANAGEMENT
# ==========================================================


class MemberPasswordForm(SetPasswordForm):

    """Allows resetting a member's password."""

    @sensitive_variables()
    def save(self, commit=True):

        return super().save(commit=commit)