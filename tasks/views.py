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
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.http import HttpResponseRedirect
from django.core.exceptions import PermissionDenied, ValidationError

from core.mixins import (
    TaskAccessMixin,
    TaskManagementMixin,
    TaskProgressMixin,
    ProjectManagerRequiredMixin,
)

from core.permissions import (
    is_active_authenticated_user,
    get_accessible_projects,
    get_manageable_projects,
    get_manageable_tasks,
    get_updatable_tasks,
    get_task_assignable_users,
)

from projects.models import Project
from users.models import User

from .models import Task
from .forms import TaskForm, TaskProgressForm
from .services import update_task_lifecycle


class TaskPersistenceMixin:
    """Shared helpers for authorized task persistence."""

    management_fields = (
        "title", "description", "status", "priority",
        "estimated_hours", "actual_hours", "due_date", "assigned_to",
    )
    progress_fields = ("status", "actual_hours")

    def get_current_actor(self):
        user = User.objects.filter(pk=self.request.user.pk).first()
        if not is_active_authenticated_user(user):
            raise PermissionDenied("An active account is required.")
        return user

    def get_current_task(self, user, *, progress=False):
        scope = get_updatable_tasks if progress else get_manageable_tasks
        allowed = scope(user=user, queryset=Task.objects.all())
        return get_object_or_404(
            Task.objects.select_for_update().filter(pk__in=allowed.values("pk")),
            pk=self.object.pk,
            project_id=self.kwargs["project_pk"],
        )

    def validate_assignee(self, user, task, previous_id=None):
        if task.assigned_to_id is None or task.assigned_to_id == previous_id:
            return
        if not get_task_assignable_users(user=user, project=task.project).filter(
            pk=task.assigned_to_id,
        ).exists():
            raise ValidationError({"assigned_to": "This user is no longer available for task assignment."})

    def persist_task(self, task, fields=None):
        update_task_lifecycle(task)
        task.full_clean()
        if fields is None:
            task.save()
        else:
            task.save(update_fields=[*fields, "started_at", "completed_at", "updated_at"])

    def add_validation_errors(self, form, error):
        if hasattr(error, "error_dict"):
            for field, errors in error.error_dict.items():
                target = field if field in form.fields and not form.fields[field].disabled else None
                form.add_error(target, ValidationError(errors))
        else:
            form.add_error(None, error)

    def persistence_error(self, form, error):
        if isinstance(error, ProtectedError):
            form.add_error(None, "This task has protected related records.")
        elif isinstance(error, ValidationError):
            self.add_validation_errors(form, error)
        else:
            form.add_error(None, "The operation could not be completed because of a database integrity conflict.")
        return self.form_invalid(form)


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
            queryset = queryset.filter(
                project_id=project_id,
            )

        return queryset.order_by(
            "project__name",
            "-created_at",
            "-pk",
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

        queryset = Task.objects.filter(
            pk=self.object.pk,
        )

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


class TaskCreate(ProjectManagerRequiredMixin, TaskPersistenceMixin, CreateView):

    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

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

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                allowed = get_manageable_projects(user=user, queryset=Project.objects.all())
                project = get_object_or_404(
                    Project.objects.select_for_update().filter(pk__in=allowed.values("pk")),
                    pk=self.project.pk,
                )
                task = Task(project=project, created_by=user)
                for field in self.management_fields:
                    setattr(task, field, form.cleaned_data[field])
                self.validate_assignee(user, task)
                self.persist_task(task)
                success_url = self.get_success_url()
        except (ValidationError, IntegrityError) as error:
            return self.persistence_error(form, error)

        self.object = task
        form.instance = task
        return HttpResponseRedirect(success_url)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.project.pk],
        )


# ==========================================================
# TASK UPDATE
# ==========================================================


class TaskUpdate(TaskManagementMixin, TaskPersistenceMixin, UpdateView):

    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_queryset(self):

        return super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        ).filter(
            project_id=self.kwargs["project_pk"],
        )

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user
        kwargs["project"] = self.object.project

        return kwargs

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.object.project

        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                task = self.get_current_task(user)
                previous_id = task.assigned_to_id
                for field in self.management_fields:
                    setattr(task, field, form.cleaned_data[field])
                self.validate_assignee(user, task, previous_id)
                self.persist_task(task, self.management_fields)
                success_url = reverse("projects:detail", args=[task.project_id])
        except (ValidationError, IntegrityError) as error:
            return self.persistence_error(form, error)

        self.object = task
        form.instance = task
        return HttpResponseRedirect(success_url)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )


# ==========================================================
# TASK PROGRESS UPDATE
# ==========================================================


class TaskProgressUpdate(TaskProgressMixin, TaskPersistenceMixin, UpdateView):

    model = Task
    template_name = "tasks/task_progress_form.html"
    form_class = TaskProgressForm

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_queryset(self):

        return super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        ).filter(
            project_id=self.kwargs["project_pk"],
        )

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user

        return kwargs

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.object.project

        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                task = self.get_current_task(user, progress=True)
                for field in self.progress_fields:
                    setattr(task, field, form.cleaned_data[field])
                self.persist_task(task, self.progress_fields)
                success_url = reverse("projects:detail", args=[task.project_id])
        except (ValidationError, IntegrityError) as error:
            return self.persistence_error(form, error)

        self.object = task
        form.instance = task
        return HttpResponseRedirect(success_url)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )


# ==========================================================
# TASK DELETE
# ==========================================================


class TaskDelete(TaskManagementMixin, TaskPersistenceMixin, DeleteView):

    model = Task
    template_name = "tasks/task_delete.html"

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_queryset(self):

        return super().get_queryset().select_related(
            "project",
            "assigned_to",
            "created_by",
        ).filter(
            project_id=self.kwargs["project_pk"],
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.object.project

        return context

    def form_valid(self, form):
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                task = self.get_current_task(user)
                success_url = reverse("projects:detail", args=[task.project_id])
                task.delete()
        except (ProtectedError, ValidationError, IntegrityError) as error:
            self.object = get_object_or_404(self.get_queryset(), pk=self.kwargs[self.pk_url_kwarg])
            return self.persistence_error(form, error)

        self.object = task
        return HttpResponseRedirect(success_url)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )