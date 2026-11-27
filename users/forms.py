from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm, SetPasswordForm
from .models import User


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label="User",
        widget=forms.TextInput(attrs={"autofocus": True})
    )

    password = forms.CharField(
        label="password",
        widget=forms.PasswordInput
    )


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=True)
    job_title = forms.CharField(required=False)

    class Meta:
        model = User
        fields = ("username", "email", "job_title", "password1", "password2")

    def save(self, commit=True):
        user = super().save(commit=False)

        user.account_type = User.AccountType.MANAGER
        user.created_by = None

        if commit:
            user.save()

        return user


class MemberCreationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    job_title = forms.CharField(required=False)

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
        super().__init__(*args, **kwargs)

    def save(self, commit=True):
        user = super().save(commit=False)


class MemberUpdateForm(forms.ModelForm):
    email = forms.EmailField(required=True)

    class Meta:
        model = User
        fields = (
            "username",
            "email",
            "job_title",
        )


class MemberPasswordForm(SetPasswordForm):
    """Allows resetting a member's password."""

    pass