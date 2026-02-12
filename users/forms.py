from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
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