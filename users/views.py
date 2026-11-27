from django.contrib.auth.views import LoginView, LogoutView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import CreateView, TemplateView, ListView, UpdateView, View, FormView
from django.views.generic.detail import SingleObjectMixin
from django.http import HttpResponseBadRequest
from django.urls import reverse_lazy
from django.shortcuts import redirect
from .models import User
from .forms import LoginForm, RegisterForm, MemberCreationForm, MemberUpdateForm, MemberPasswordForm
from tasks.models import Task
from projects.models import Project
from django.db.models import Sum
from django.db.models import Q
from core.mixins import ManagerRequiredMixin, MemberManagementMixin
from .forms import MemberCreationForm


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


class UserCreate(ManagerRequiredMixin, CreateView):
    model = User
    template_name = "users/user_form.html"
    form_class = MemberCreationForm
    success_url = reverse_lazy("users:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["manager"] = self.request.user
        return kwargs

class UserUpdate(MemberManagementMixin, UpdateView):
    model = User
    template_name = "users/user_form.html"
    form_class = MemberUpdateForm
    success_url = reverse_lazy("users:list")


class UserList(MemberManagementMixin, ListView):
    model = User
    template_name = "users/user_list.html"
    context_object_name = "members"
    ordering = ["username"]


class UserStatusUpdate(MemberManagementMixin, SingleObjectMixin, View):
    model = User
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        member = self.get_object()

        action = request.POST.get("action")

        if action == "deactivate":
            member.is_active = False
        elif action == "activate":
            member.is_active = True
        else:
            return HttpResponseBadRequest("Invalid action")

        member.save(update_fields=["is_active", "updated_at"])

        return redirect("users:list")


class UserPasswordUpdate(MemberManagementMixin, SingleObjectMixin, FormView):
    model = User
    template_name = "users/user_password_form.html"
    form_class = MemberPasswordForm
    success_url = reverse_lazy("users:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        self.object = self.get_object()
        kwargs["user"] = self.object
        return kwargs

    def form_valid(self, form):
        form.save()
        return super().form_valid(form)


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