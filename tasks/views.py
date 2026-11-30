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
from .services import persist_task, delete_task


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

    def get_current_project(self, user, project_id, *, task_pk=None, progress=False, lock=True):
        if progress:
            allowed_tasks = get_updatable_tasks(
                user=user, queryset=Task.objects.all(),
            ).filter(pk=task_pk, project_id=project_id)
            allowed_projects = Project.objects.filter(
                pk__in=allowed_tasks.values("project_id"),
            )
        else:
            allowed_projects = get_manageable_projects(
                user=user, queryset=Project.objects.all(),
            )

        queryset = Project.objects.filter(pk__in=allowed_projects.values("pk"))
        if lock:
            queryset = queryset.select_for_update()
        return get_object_or_404(queryset, pk=project_id)

    def get_current_task(self, user, task_pk, project_id, *, progress=False, lock=True):
        project = self.get_current_project(
            user, project_id, task_pk=task_pk, progress=progress, lock=lock,
        )
        scope = get_updatable_tasks if progress else get_manageable_tasks
        allowed = scope(user=user, queryset=Task.objects.all())
        queryset = Task.objects.filter(pk__in=allowed.values("pk"))
        if lock:
            queryset = queryset.select_for_update()
        task = get_object_or_404(
            queryset,
            pk=task_pk,
            project_id=project.pk,
        )
        task.project = project
        return task

    def validate_assignee(self, user, task, previous_id=None):
        if task.assigned_to_id is None or task.assigned_to_id == previous_id:
            return
        if not get_task_assignable_users(user=user, project=task.project).filter(
            pk=task.assigned_to_id,
        ).exists():
            raise ValidationError({"assigned_to": "This user is no longer available for task assignment."})

    def add_validation_errors(self, form, error):
        if hasattr(error, "error_dict"):
            for field, errors in error.error_dict.items():
                target = field if field in form.fields and not form.fields[field].disabled else None
                form.add_error(target, ValidationError(errors))
        else:
            form.add_error(None, error)

    def restore_task(self, form, task_pk, project_id, *, progress=False):
        user = self.get_current_actor()
        self.object = self.get_current_task(
            user, task_pk, project_id, progress=progress, lock=False,
        )
        if hasattr(form, "instance"):
            form.instance = self.object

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
        project_id = self.project.pk
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                project = self.get_current_project(user, project_id)
                task = Task(project=project, created_by=user)
                for field in self.management_fields:
                    setattr(task, field, form.cleaned_data[field])
                self.validate_assignee(user, task)
                task = persist_task(task)
                success_url = self.get_success_url()
        except (ValidationError, IntegrityError) as error:
            user = self.get_current_actor()
            self.project = self.get_current_project(user, project_id, lock=False)
            self.object = None
            form.instance = Task(project=self.project, created_by=user)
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
        task_pk = self.object.pk
        project_id = self.kwargs["project_pk"]
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                task = self.get_current_task(user, task_pk, project_id)
                previous_id = task.assigned_to_id
                for field in self.management_fields:
                    setattr(task, field, form.cleaned_data[field])
                self.validate_assignee(user, task, previous_id)
                task = persist_task(task, update_fields=self.management_fields)
                success_url = reverse("projects:detail", args=[task.project_id])
        except (ValidationError, IntegrityError) as error:
            self.restore_task(form, task_pk, project_id)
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
        task_pk = self.object.pk
        project_id = self.kwargs["project_pk"]
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                task = self.get_current_task(user, task_pk, project_id, progress=True)
                for field in self.progress_fields:
                    setattr(task, field, form.cleaned_data[field])
                task = persist_task(task, update_fields=self.progress_fields)
                success_url = reverse("projects:detail", args=[task.project_id])
        except (ValidationError, IntegrityError) as error:
            self.restore_task(form, task_pk, project_id, progress=True)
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
        task_pk = self.object.pk
        project_id = self.kwargs["project_pk"]
        try:
            with transaction.atomic():
                user = self.get_current_actor()
                task = self.get_current_task(user, task_pk, project_id)
                success_url = reverse("projects:detail", args=[task.project_id])
                delete_task(task)
        except (ProtectedError, ValidationError, IntegrityError) as error:
            self.restore_task(form, task_pk, project_id)
            return self.persistence_error(form, error)

        self.object = task
        return HttpResponseRedirect(success_url)

    def get_success_url(self):

        return reverse(
            "projects:detail",
            args=[self.object.project_id],
        )