from .models import Project
from .forms import ProjectForm, ProjectUserCreateForm
from roles.models import Role
from users.models import User
from tasks.models import Task
from assignments.models import Assignment
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404


class ProjectList(LoginRequiredMixin, ListView):
    model = Project
    template_name = "projects/project_list.html"
    context_object_name = "projects"

    def get_queryset(self):
        user = self.request.user
        return Project.objects.filter(assignments__user=user).distinct()


class ProjectDetail(LoginRequiredMixin, DetailView):
    model = Project
    template_name = "projects/project_detail.html"
    context_object_name = "project"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()

        # validar que el usuario tiene alguna asignación en este proyecto
        if not Assignment.objects.filter(
            user=request.user,
            project=self.object
        ).exists():
            raise PermissionDenied("No tienes acceso a este proyecto.")

        return super().dispatch(request, *args, **kwargs)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context["members"] =  Assignment.objects.filter(
            project=self.object
        ).select_related("user", "role")

        context["tasks"] = Task.objects.filter(
            project=self.object
        ).select_related("assigned_to", "created_by")

        return context


class ProjectCreate(LoginRequiredMixin, CreateView):
    model = Project
    form_class = ProjectForm
    template_name = "projects/project_form.html"
    success_url = reverse_lazy("projects:list")

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)

        manager_role = Role.objects.get(code="MANAGER")

        Assignment.objects.create(
            user=self.request.user,
            project=self.object,
            role=manager_role
        )

        return response


class ProjectUpdate(LoginRequiredMixin, UpdateView):
    model = Project
    form_class = ProjectForm
    template_name = "projects/project_form.html"
    success_url = reverse_lazy("projects:list")

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        manager_role = Role.objects.get(code="MANAGER")

        if not Assignment.objects.filter(
            user=request.user,
            project=self.object,
            role=manager_role
        ).exists():
            raise PermissionDenied("Solo el manager puede editarlo")
        
        return super().dispatch(request, *args, **kwargs)


class ProjectDelete(LoginRequiredMixin, DeleteView):
    model = Project
    template_name = "projects/project_delete.html"
    success_url = reverse_lazy("projects:list")

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()  # el proyecto a borrar
        manager_role = Role.objects.get(code="MANAGER")

        # verificar si el usuario es manager de este proyecto
        if not Assignment.objects.filter(
            user=request.user,
            project=self.object,
            role=manager_role
        ).exists():
            raise PermissionDenied("Solo el manager del proyecto puede borrarlo.")

        return super().dispatch(request, *args, **kwargs)

class ProjectUserCreate(LoginRequiredMixin, CreateView):
    model = User
    template_name = "projects/project_user_create.html"
    form_class = ProjectUserCreateForm

    def dispatch(self, request, *args, **kwargs):

        self.project = get_object_or_404(Project, pk=self.kwargs["pk"])
        
        is_manager = Assignment.objects.filter(
            user=request.user,
            project=self.project,
            role__code="MANAGER"
        ).exists()

        if not is_manager:
            raise PermissionDenied("No eres manager de este proyecto")
        
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)

        Assignment.objects.create(
            user=self.object,
            project=self.project,
            role=form.cleaned_data["role"]
        )

        return response
    
    def get_success_url(self):
        return reverse_lazy(
            "projects:detail",
            kwargs={"pk": self.project.pk}
        )