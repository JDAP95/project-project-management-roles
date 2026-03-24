from django.core.exceptions import PermissionDenied
from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from .models import Assignment
from projects.models import Project
from roles.models import Role
from .forms import AssignmentForm
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy


class AssignmentList(LoginRequiredMixin, ListView):
    model = Assignment
    template_name = "assignments/assignment_list.html"
    context_object_name = "assignments"

    def get_queryset(self):
        user = self.request.user

        my_projects = Assignment.objects.filter(
            user=user
        ).values_list("project", flat=True)

        queryset = Assignment.objects.filter(
            project__in=my_projects
        ).select_related("user", "role", "project")

        # 🔎 FILTROS
        user_filter = self.request.GET.get("user")
        project_filter = self.request.GET.get("project")
        role_filter = self.request.GET.get("role")

        if user_filter:
            queryset = queryset.filter(user_id=user_filter)

        if project_filter:
            queryset = queryset.filter(project_id=project_filter)

        if role_filter:
            queryset = queryset.filter(role_id=role_filter)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user

        my_projects = Assignment.objects.filter(
            user=user
        ).values_list("project", flat=True)

        base_qs = Assignment.objects.filter(
            project__in=my_projects
        ).select_related("user", "role", "project")

        # 👇 DATOS PARA FILTROS (sin duplicados)
        context["users"] = (
            base_qs.values("user__id", "user__username")
            .distinct()
            .order_by("user__username")
        )

        context["projects"] = (
            base_qs.values("project__id", "project__name")
            .distinct()
            .order_by("project__name")
        )

        context["roles"] = (
            base_qs.values("role__id", "role__name")
            .distinct()
            .order_by("role__name")
        )

        return context


class AssignmentCreate(LoginRequiredMixin, CreateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user  # para filtrar proyectos en el form
        return kwargs

    def form_valid(self, form):
        # Seguridad extra: validar que el proyecto elegido está en los proyectos del manager
        manager_role = Role.objects.get(code="MANAGER")
        project = form.cleaned_data["project"]
        if not Assignment.objects.filter(
            user=self.request.user,
            project=project,
            role=manager_role
        ).exists():
            raise PermissionDenied("No eres manager de este proyecto")

        return super().form_valid(form)


class AssignmentUpdate(LoginRequiredMixin, UpdateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"
    success_url = reverse_lazy("assignments:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user  # Para filtrar proyectos y usuarios
        return kwargs

    def dispatch(self, request, *args, **kwargs):
        # Obtenemos el assignment que se quiere editar
        assignment = self.get_object()

        # Obtenemos rol manager
        manager_role = Role.objects.get(code="MANAGER")

        # Verificamos si el usuario que intenta editar es manager del proyecto
        if not Assignment.objects.filter(
            user=request.user,
            project=assignment.project,
            role=manager_role
        ).exists():
            raise PermissionDenied("Solo el manager del proyecto puede editar este assignment.")

        return super().dispatch(request, *args, **kwargs)
    
    def form_valid(self, form):
        # Aseguramos que el assignment siga asociado al mismo proyecto
        form.instance.project = self.object.project
        return super().form_valid(form)


class AssignmentDelete(LoginRequiredMixin, DeleteView):
    model = Assignment
    template_name = "assignments/assignment_delete.html"
    success_url = reverse_lazy("assignments:list")

    def dispatch(self, request, *args, **kwargs):
        # Obtenemos el assignment que se quiere eliminar
        assignment = self.get_object()

        # Obtenemos el rol manager
        manager_role = Role.objects.get(code="MANAGER")

        # Comprobamos si el usuario que intenta eliminar es manager del proyecto
        if not Assignment.objects.filter(
            project=assignment.project,
            user=request.user,
            role=manager_role
        ).exists():
            raise PermissionDenied("Solo el manager del proyecto puede eliminar este assignment.")

        return super().dispatch(request, *args, **kwargs)