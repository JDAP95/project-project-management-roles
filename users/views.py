from django.contrib.auth.views import LoginView, LogoutView
from django.views.generic import CreateView
from django.urls import reverse_lazy
from .models import User
from .forms import LoginForm, RegisterForm


class UserLogin(LoginView):
    model = User
    template_name = "users/login.html"
    authentication_form = LoginForm
    success_url = reverse_lazy("projects:list")


class UserRegister(CreateView):
    model = User
    template_name = "users/register.html"
    form_class = RegisterForm
    success_url = reverse_lazy("users:login")


class UserLogout(LogoutView):
    next_page = reverse_lazy("users:login")