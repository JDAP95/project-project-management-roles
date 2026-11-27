from django.views.generic import (
    ListView,
    DetailView,
    CreateView,
    UpdateView,
    DeleteView,
)

from django.urls import reverse
from django.shortcuts import get_object_or_404
from django.utils.functional import cached_property
from django.db import transaction

from core.mixins import (
    TaskAccessMixin,
    TaskManagementMixin,
    TaskProgressMixin,
    ProjectManagerRequiredMixin,
)

from core.permissions import (
    get_accessible_projects,
    get_manageable_projects,
    get_manageable_tasks,
    get_updatable_tasks,
)

from projects.models import Project

from .models import Task
from .forms import TaskForm, TaskProgressForm
from .services import update_task_lifecycle


# ==========================================================
# TASK LIST
# ==========================================================


class TaskList(TaskAccessMixin, ListView):

    model = Task
    template_name = "tasks/task_list.html"
    context_object_name = "tasks"

    def get_project_filter(self):

        project_id = self.request.GET.get("project")

        if not project_id:
            return None

        try:
            project_id = int(project_id)

            if 0 < project_id <= 9223372036854775807:
                return project_id

        except (ValueError, TypeError):
            pass

        return None

    def get_queryset(self):

        queryset = super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        )

        project_id = self.get_project_filter()

        if project_id is not None:
            queryset = queryset.filter(project_id=project_id)

        return queryset.order_by(
            "project__name",
            "-created_at",
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user

        context["projects"] = get_accessible_projects(
            user=user,
            queryset=Project.objects.all(),
        ).order_by("name")

        context["manageable_projects"] = get_manageable_projects(
            user=user,
            queryset=Project.objects.all(),
        ).order_by("name")

        context["project_filter"] = self.get_project_filter()

        context["manageable_task_ids"] = set(
            get_manageable_tasks(
                user=user,
                queryset=self.object_list,
            ).values_list("pk", flat=True)
        )

        context["updatable_task_ids"] = set(
            get_updatable_tasks(
                user=user,
                queryset=self.object_list,
            ).values_list("pk", flat=True)
        )

        return context


# ==========================================================
# TASK DETAIL
# ==========================================================


class TaskDetail(TaskAccessMixin, DetailView):

    model = Task
    template_name = "tasks/task_detail.html"
    context_object_name = "task"

    def get_queryset(self):

        return super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user

        queryset = Task.objects.filter(pk=self.object.pk)

        context["project"] = self.object.project

        context["can_manage_task"] = get_manageable_tasks(
            user=user,
            queryset=queryset,
        ).exists()

        context["can_update_progress"] = get_updatable_tasks(
            user=user,
            queryset=queryset,
        ).exists()

        return context


# ==========================================================
# TASK CREATE
# ==========================================================


class TaskCreate(ProjectManagerRequiredMixin, CreateView):

    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm

    @cached_property
    def project(self):

        return get_object_or_404(
            get_manageable_projects(
                user=self.request.user,
                queryset=Project.objects.all(),
            ),
            pk=self.kwargs["pk"],
        )

    def get_project(self):

        return self.project

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user
        kwargs["project"] = self.project

        return kwargs

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.project

        return context

    @transaction.atomic
    def form_valid(self, form):

        form.instance.project = self.project
        form.instance.created_by = self.request.user

        update_task_lifecycle(form.instance)

        return super().form_valid(form)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.project.pk],
        )


# ==========================================================
# TASK UPDATE
# ==========================================================


class TaskUpdate(TaskManagementMixin, UpdateView):

    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm

    def get_queryset(self):

        queryset = super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        )

        project_pk = self.kwargs.get("project_pk")

        if project_pk is not None:
            queryset = queryset.filter(project_id=project_pk)

        return queryset

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user
        kwargs["project"] = self.object.project

        return kwargs

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.object.project

        return context

    @transaction.atomic
    def form_valid(self, form):

        update_task_lifecycle(form.instance)

        return super().form_valid(form)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )


# ==========================================================
# TASK PROGRESS UPDATE
# ==========================================================


class TaskProgressUpdate(TaskProgressMixin, UpdateView):

    model = Task
    template_name = "tasks/task_progress_form.html"
    form_class = TaskProgressForm

    def get_queryset(self):

        queryset = super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        )

        project_pk = self.kwargs.get("project_pk")

        if project_pk is not None:
            queryset = queryset.filter(project_id=project_pk)

        return queryset

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user

        return kwargs

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.object.project

        return context

    @transaction.atomic
    def form_valid(self, form):

        self.object = form.save(commit=False)

        update_task_lifecycle(self.object)

        self.object.save(
            update_fields=[
                "status",
                "actual_hours",
                "started_at",
                "completed_at",
                "updated_at",
            ]
        )

        from django.http import HttpResponseRedirect

        return HttpResponseRedirect(self.get_success_url())

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )


# ==========================================================
# TASK DELETE
# ==========================================================


class TaskDelete(TaskManagementMixin, DeleteView):

    model = Task
    template_name = "tasks/task_delete.html"

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_queryset(self):

        queryset = super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        )

        project_pk = self.kwargs.get("project_pk")

        if project_pk is not None:
            queryset = queryset.filter(project_id=project_pk)

        return queryset

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.object.project

        return context

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )