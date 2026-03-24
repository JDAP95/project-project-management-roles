from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import CreateView, TemplateView
from django.urls import reverse_lazy
from .models import User
from .forms import LoginForm, RegisterForm
from tasks.models import Task
from projects.models import Project
from django.db.models import Sum
from django.db.models import Q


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


class UserDashboard(LoginRequiredMixin, TemplateView):
    template_name = "users/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        tasks = Task.objects.filter(assigned_to=user).distinct()
        projects = Project.objects.filter(
            Q(assignments__user=user) | Q(created_by=user)
        ).distinct()

        # KPIs
        context["total_tasks"] = tasks.count()
        context["completed_tasks"] = tasks.filter(status="done").count()
        context["in_progress_tasks"] = tasks.filter(status="in_progress").count()

        context["total_projects"] = projects.count()

        context["total_hours"] = tasks.aggregate(
            total=Sum("actual_hours")
        )["total"] or 0

        # listas
        context["tasks"] = tasks.select_related("project")[:5]
        context["projects"] = projects[:5]

        return context