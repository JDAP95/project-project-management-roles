from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from django.core.exceptions import PermissionDenied
from django.urls import reverse_lazy, reverse
from .models import Task
from .forms import TaskForm
from assignments.models import Assignment
from projects.models import Project
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404


class TaskList(LoginRequiredMixin, ListView):
    model = Task
    template_name = "tasks/task_list.html"
    context_object_name = "tasks"

    def get_queryset(self):
        # IDs de proyectos donde el usuario tiene asignación
        my_projects = Assignment.objects.filter(
            user=self.request.user
        ).values_list("project", flat=True)

        queryset = Task.objects.filter(
            project__in=my_projects
        ).select_related("project", "assigned_to", "created_by")

        project_id = self.request.GET.get("project")
        if project_id:
            try:
                project_id = int(project_id)
                # Solo filtrar si pertenece al usuario
                if project_id in my_projects:
                    queryset = queryset.filter(project_id=project_id)
                else:
                    queryset = queryset.none()  # evitar filtrar proyectos de otros
            except ValueError:
                pass  # ignorar valores no válidos

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Proyectos para el select
        context["projects"] = Assignment.objects.filter(
            user=self.request.user
        ).select_related("project").distinct()
        return context
    

class TaskDetail(LoginRequiredMixin, DetailView):
    model = Task
    template_name = "tasks/task_detail.html"
    context_object_name = "task"


class TaskCreate(LoginRequiredMixin, CreateView):
    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm

    def dispatch(self, request, *args, **kwargs):
        self.project = get_object_or_404(Project, pk=self.kwargs["pk"])

        project_manager = Assignment.objects.filter(user=request.user, project=self.project, role__code="MANAGER").exists()

        if not project_manager:
            raise PermissionDenied("Solo el manager puede crear tasks")
        
        return super().dispatch(request, *args, **kwargs)
    
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["project"] = self.project
        return kwargs
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["project"] = self.project
        return context
    
    def form_valid(self, form):
        form.instance.project = self.project
        form.instance.created_by = self.request.user
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('projects:detail', args=[self.project.pk])



class TaskUpdate(LoginRequiredMixin, UpdateView):
    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.project = self.object.project

        self.is_manager = Assignment.objects.filter(user=request.user, project=self.project, role__code="MANAGER").exists()

        self.is_assigned = self.object.assigned_to == request.user

        if not self.is_manager and not self.is_assigned:
            raise PermissionDenied()

        return super().dispatch(request, *args, **kwargs)
    
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['project'] = self.project
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)

        if not self.is_manager:
            allowed = ["status"]

            for field in list(form.fields):
                if field not in allowed:
                    form.fields[field].disabled = True

        return form
    
    def form_valid(self, form):
        if not self.is_manager:
            original = self.get_object()

            form.instance.title = original.title
            form.instance.description = original.description
            form.instance.assigned_to = original.assigned_to
            form.instance.project = original.project

        return super().form_valid(form)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['project'] = self.project  # esto es clave
        return context


class TaskDelete(LoginRequiredMixin, DeleteView):
    model = Task
    template_name = "tasks/task_delete.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        self.project = self.object.project
        project_manager = Assignment.objects.filter(user=request.user, project=self.project, role__code="MANAGER").exists()

        if not project_manager:
            raise PermissionDenied("Solo manager puede borrar tasks")

        return super().dispatch(request, *args, **kwargs)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['project'] = self.project  # así estará disponible en el template
        return context
    
    def get_success_url(self):
        return reverse('projects:detail', args=[self.project.pk])