import logging

from .models import Project
from .forms import ProjectForm
from roles.models import Role
from tasks.models import Task
from django.utils import timezone
from assignments.models import Assignment
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, TemplateView
from core.mixins import (
    ActiveUserRequiredMixin,
    ManagerRequiredMixin,
    ProjectAccessMixin,
    ProjectManagementMixin,
)
from core.permissions import (
    can_manage_projects,
    get_accessible_projects,
    get_manageable_projects,
    get_manageable_tasks,
    get_updatable_tasks,
)
from django.urls import reverse_lazy
from django.db.models import Avg
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError, RestrictedError
from django.core.exceptions import NON_FIELD_ERRORS, PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from django.http import HttpResponseRedirect
from users.models import User
from datetime import timedelta
from math import ceil

from .services import create_project

from users.security import (
    validate_current_actor_credentials,
)

logger = logging.getLogger(__name__)


class ProjectList(ProjectAccessMixin, ListView):
    model = Project
    template_name = "projects/project_list.html"
    context_object_name = "projects"


class ProjectDetail(ProjectAccessMixin, DetailView):
    model = Project
    template_name = "projects/project_detail.html"
    context_object_name = "project"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        user = self.request.user
        project = self.object

        # Project members
        context["members"] = Assignment.objects.filter(
            project=project
        ).select_related("user", "role")

        # Project tasks
        tasks = Task.objects.filter(
            project=project
        ).select_related(
            "assigned_to",
            "created_by",
        )

        context["tasks"] = tasks

        # Project management permissions
        context["can_manage_project"] = get_manageable_projects(
            user=user,
            queryset=Project.objects.filter(pk=project.pk),
        ).exists()

        # Task management permissions
        context["manageable_task_ids"] = set(
            get_manageable_tasks(
                user=user,
                queryset=tasks,
            ).values_list("pk", flat=True)
        )

        # Task progress permissions
        context["updatable_task_ids"] = set(
            get_updatable_tasks(
                user=user,
                queryset=tasks,
            ).values_list("pk", flat=True)
        )

        return context


class ProjectPersistenceMixin:
    http_method_names = ["get", "post", "head", "options"]

    def get_current_manager(self):

        user = User.objects.filter(
            pk=self.request.user.pk,
        ).first()

        if not can_manage_projects(user):

            raise PermissionDenied(
                "You are not allowed to manage projects."
            )

        validate_current_actor_credentials(
            actor=self.request.user,
            current_actor=user,
        )

        return user

    def get_current_project(self, user, pk, *, lock=True):
        queryset = Project.objects.all()
        if lock:
            queryset = queryset.select_for_update()
        return get_object_or_404(
            queryset.filter(
                pk__in=get_manageable_projects(
                    user=user, queryset=Project.objects.all(),
                ).values("pk")
            ),
            pk=pk,
        )

    def add_validation_errors(self, form, error):
        if hasattr(error, "error_dict"):
            for field, errors in error.error_dict.items():
                for item in errors:
                    target = field if field in form.fields and not form.fields[field].disabled else None
                    form.add_error(target, item)
        else:
            form.add_error(None, error)

    def add_integrity_error(self, form):
        logger.warning("Project persistence integrity conflict in %s.", self.__class__.__name__)
        form.add_error(None, "The operation could not be completed because of a data integrity conflict.")

    def rebuild_invalid_form(self, form, *, user=None):
        previous_errors = form.errors.as_data()
        kwargs = self.get_form_kwargs()
        if user is not None:
            kwargs["user"] = user
        refreshed_form = self.get_form_class()(**kwargs)
        refreshed_form.is_valid()

        for field, errors in previous_errors.items():
            target = field if field in refreshed_form.fields and not refreshed_form.fields[field].disabled else None
            error_key = target if target is not None else NON_FIELD_ERRORS
            for error in errors:
                if error not in refreshed_form.errors.as_data().get(error_key, []):
                    refreshed_form.add_error(target, error)

        return refreshed_form


class ProjectCreate(ManagerRequiredMixin, ProjectPersistenceMixin, CreateView):
    model = Project
    form_class = ProjectForm
    template_name = "projects/project_form.html"
    success_url = reverse_lazy("projects:list")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):

        try:

            with transaction.atomic():

                user = self.get_current_manager()

                project = create_project(
                    project=form.save(commit=False),
                    user=user,
                )

                self.object = project
                form.instance = project

                form.save_m2m()

                success_url = self.get_success_url()

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        else:

            return HttpResponseRedirect(
                success_url,
            )

        user = self.get_current_manager()

        self.object = None

        return self.form_invalid(
            self.rebuild_invalid_form(
                form,
                user=user,
            )
        )


class ProjectUpdate(
    ProjectManagementMixin,
    ProjectPersistenceMixin,
    UpdateView,
):

    model = Project
    form_class = ProjectForm
    template_name = "projects/project_form.html"
    success_url = reverse_lazy("projects:list")

    def form_valid(self, form):

        project_pk = self.object.pk
        fields = (
            "name",
            "description",
            "status",
            "start_date",
            "end_date",
            "estimated_hours",
            "actual_hours",
        )

        try:

            with transaction.atomic():

                user = self.get_current_manager()

                project = self.get_current_project(user, project_pk)

                for field in fields:

                    setattr(
                        project,
                        field,
                        form.cleaned_data[field],
                    )

                project.full_clean()

                project.save(
                    update_fields=[
                        *fields,
                        "updated_at",
                    ],
                )

                success_url = self.get_success_url()

        except ValidationError as error:

            self.add_validation_errors(form, error)

        except IntegrityError:

            self.add_integrity_error(form)

        else:
            self.object = project
            form.instance = project
            return HttpResponseRedirect(success_url)

        user = self.get_current_manager()
        self.object = self.get_current_project(user, project_pk, lock=False)
        refreshed_form = self.rebuild_invalid_form(form, user=user)
        # ModelForm validation mutates its instance; restore the view object.
        self.object = self.get_current_project(user, project_pk, lock=False)
        return self.form_invalid(refreshed_form)


class ProjectDelete(ProjectManagementMixin, ProjectPersistenceMixin, DeleteView):
    model = Project
    template_name = "projects/project_delete.html"
    success_url = reverse_lazy("projects:list")

    def form_valid(self, form):
        project_pk = self.object.pk
        try:
            with transaction.atomic():
                user = self.get_current_manager()
                project = self.get_current_project(user, project_pk)
                success_url = self.get_success_url()
                project.delete()
        except (ProtectedError, RestrictedError):
            form.add_error(None, "This project is referenced by protected or restricted records.")
        except ValidationError as error:
            self.add_validation_errors(form, error)
        except IntegrityError:
            self.add_integrity_error(form)
        else:
            self.object = project
            return HttpResponseRedirect(success_url)

        self.object = self.get_current_project(
            self.get_current_manager(), project_pk, lock=False,
        )
        return self.form_invalid(self.rebuild_invalid_form(form))


class ProjectDashboard(ProjectAccessMixin, DetailView):
    model = Project
    template_name = "projects/project_dashboard.html"
    context_object_name = "project"
    pk_url_kwarg = "project_pk"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        project = self.object

        tasks = project.tasks.all()
        members = project.assignments.select_related("user")

        today = timezone.localdate()

        # ---------- KPIs ----------

        total_tasks = tasks.count()
        completed = tasks.filter(status=Task.Status.DONE).count()
        in_progress = tasks.filter(status=Task.Status.IN_PROGRESS).count()
        pending = tasks.filter(status=Task.Status.TODO).count()
        blocked = tasks.filter(status=Task.Status.BLOCKED).count()

        context.update({
            "tasks": tasks,
            "members": members,
            "total_tasks": total_tasks,
            "completed_tasks": completed,
            "in_progress_tasks": in_progress,
            "pending_tasks": pending,
            "blocked_tasks": blocked,
        })

        # ---------- Hours ----------

        total_estimated = sum(
            task.estimated_hours or 0
            for task in tasks
        )

        total_actual = sum(
            task.actual_hours or 0
            for task in tasks
        )

        hours_progress = (
            round((total_actual / total_estimated) * 100)
            if total_estimated else 0
        )

        context.update({
            "total_estimated": total_estimated,
            "total_actual": total_actual,
            "hours_progress": hours_progress,
            "hours_progress_width": max(
                0, min(100, hours_progress)
            ),
        })

        # ---------- Overdue ----------

        overdue = tasks.filter(
            due_date__lt=today
        ).exclude(
            status=Task.Status.DONE
        ).count()

        context["overdue_tasks"] = overdue

        # ---------- Health ----------

        if overdue > 0:
            health = "CRITICAL"
            health_color = "red"

        elif total_actual > total_estimated and total_estimated > 0:
            health = "AT RISK"
            health_color = "yellow"

        else:
            health = "HEALTHY"
            health_color = "green"

        context.update({
            "health": health,
            "health_color": health_color,
        })

        # ---------- Deviation ----------

        progress_tasks = project.progress or 0

        project_progress_width = max(
            0, min(100, progress_tasks)
        )

        deviation = hours_progress - progress_tasks

        if abs(deviation) <= 10:
            deviation_status = "balanced"

        elif deviation > 10:
            deviation_status = "over_hours"

        else:
            deviation_status = "behind_hours"

        context.update({
            "deviation_status": deviation_status,
            "project_progress_width": project_progress_width,
        })

        # ---------- User Productivity ----------

        productivity = {}

        for member in members:
            user_tasks = tasks.filter(
                assigned_to=member.user
            )

            productivity[member.user] = {
                "total": user_tasks.count(),
                "completed": user_tasks.filter(
                    status=Task.Status.DONE
                ).count(),
            }

        context["productivity"] = productivity

        # ---------- Team Productivity ----------

        team_productivity = project.assignments.aggregate(
            Avg("user__productivity_score")
        )["user__productivity_score__avg"] or 0

        team_productivity = round(team_productivity, 1)

        context.update({
            "team_productivity": team_productivity,
            "team_productivity_width": max(
                0, min(100, team_productivity)
            ),
        })

        # ---------- Chart Data ----------

        # Tasks by status

        context["tasks_by_status_labels"] = [
            "To Do",
            "In Progress",
            "Blocked",
            "Done",
        ]

        context["tasks_by_status_data"] = [
            pending,
            in_progress,
            blocked,
            completed,
        ]

        # Project progress

        context["progress_labels"] = [
            "Completed",
            "Remaining",
        ]

        context["progress_data"] = [
            project_progress_width,
            100 - project_progress_width,
        ]

        # ---------- Burndown ----------

        burn_labels = []
        burn_remaining = []

        if project.start_date and project.end_date:

            days = (
                project.end_date - project.start_date
            ).days + 1

            # Sample at most 366 points, including both endpoints.
            point_count = min(max(days, 0), 366)
            offsets = (
                [0] if point_count == 1 else
                [i * (days - 1) // (point_count - 1) for i in range(point_count)]
            )

            for i in offsets:

                day = project.start_date + timedelta(days=i)

                burn_labels.append(
                    day.strftime("%d %b")
                )

                actual_until_day = sum(
                    task.actual_hours or 0
                    for task in tasks
                    if timezone.localdate(task.updated_at) <= day
                )

                remaining = max(
                    total_estimated - actual_until_day,
                    0,
                )

                burn_remaining.append(float(remaining))

        context.update({
            "burndown_labels": burn_labels,
            "burndown_data": burn_remaining,
        })

        # ---------- Timeline ----------

        context["timeline"] = {
            "start": project.start_date,
            "end": project.end_date,
            "today": today,
        }

        # ---------- Member Ranking ----------

        ranking = []

        for user, data in productivity.items():

            completion_rate = (
                (data["completed"] / data["total"]) * 100
                if data["total"] > 0 else 0
            )

            ranking.append({
                "user": user,
                "rate": round(completion_rate, 1),
                "completed_tasks": data["completed"],
                "total_tasks": data["total"],
            })

        ranking.sort(
            key=lambda item: item["rate"],
            reverse=True,
        )

        context["ranking"] = ranking

        # ---------- Weekly Velocity ----------

        last_week = timezone.now() - timedelta(days=7)

        velocity = tasks.filter(
            status=Task.Status.DONE,
            completed_at__gte=last_week,
            completed_at__lte=timezone.now(),
        ).count()

        context["velocity"] = velocity

        # ---------- Predicted Completion ----------

        predicted_date = None

        if total_tasks > 0 and completed == total_tasks:

            predicted_date = today

        elif (
            project.start_date
            and project.start_date <= today
            and total_tasks > 0
            and completed > 0
        ):

            days_passed = max(
                (today - project.start_date).days,
                1,
            )

            daily_velocity = completed / days_passed

            remaining_tasks = total_tasks - completed

            days_needed = remaining_tasks / daily_velocity

            predicted_date = today + timedelta(
                days=ceil(days_needed)
            )

        context["predicted_date"] = predicted_date

        # ---------- Member Badges ----------

        badges = {}

        eligible_members = [
            member
            for member in ranking
            if member["completed_tasks"] > 0
        ]

        if eligible_members:

            top_completed = max(
                eligible_members,
                key=lambda item: item["completed_tasks"],
            )

            badges.setdefault(
                top_completed["user"].id,
                [],
            ).append("🏆 Finisher")

            top_ratio = max(
                eligible_members,
                key=lambda item: item["rate"],
            )

            badges.setdefault(
                top_ratio["user"].id,
                [],
            ).append("⚡ Fast Closer")

        context["badges"] = badges

        return context

class GlobalDashboard(ActiveUserRequiredMixin, TemplateView):
    template_name = "projects/global_dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        # Filtros desde GET
        status_filter = self.request.GET.get("status", "").strip().lower()
        role_filter = self.request.GET.get("role", "").strip().upper()
        today = timezone.localdate()

        projects = get_accessible_projects(user=user, queryset=Project.objects.all())
        context["available_roles"] = Role.objects.filter(
            assignments__user=user,
            assignments__project__in=projects,
        ).distinct().order_by("name")

        if status_filter:
            valid_statuses = Project.Status.values
            projects = (
                projects.filter(status=status_filter)
                if status_filter in valid_statuses else projects.none()
            )

        if role_filter:
            if len(role_filter) > Role._meta.get_field("code").max_length:
                projects = projects.none()
            else:
                projects = projects.filter(
                    assignments__user=user,
                    assignments__role__code=role_filter,
                ).distinct()

        portfolio_data = []
        total_tasks_global = completed_global = pending_global = in_progress_global = overdue_global = 0
        total_estimated_hours = total_actual_hours = 0

        for project in projects:
            tasks = project.tasks.all()
            total_tasks = tasks.count()
            completed_tasks = tasks.filter(status=Task.Status.DONE).count()
            in_progress_tasks = tasks.filter(status=Task.Status.IN_PROGRESS).count()
            pending_tasks = tasks.filter(status=Task.Status.TODO).count()
            overdue_tasks = tasks.filter(due_date__lt=today).exclude(status=Task.Status.DONE).count()

            total_est_hours = sum(t.estimated_hours or 0 for t in tasks)
            total_act_hours = sum(t.actual_hours or 0 for t in tasks)
            progress = project.progress or 0

            # Semáforo de riesgo
            if overdue_tasks > 0:
                alert_color = "red"
            elif progress < 50:
                alert_color = "yellow"
            else:
                alert_color = "green"

            team_productivity = project.assignments.aggregate(
                Avg("user__productivity_score")
            )["user__productivity_score__avg"] or 0

            portfolio_data.append({
                "project": project,
                "total_tasks": total_tasks,
                "completed_tasks": completed_tasks,
                "in_progress_tasks": in_progress_tasks,
                "pending_tasks": pending_tasks,
                "overdue_tasks": overdue_tasks,
                "progress": progress,
                "team_productivity": round(team_productivity, 1),
                "alert_color": alert_color
            })

            # KPIs agregados
            total_tasks_global += total_tasks
            completed_global += completed_tasks
            pending_global += pending_tasks
            in_progress_global += in_progress_tasks
            overdue_global += overdue_tasks
            total_estimated_hours += total_est_hours
            total_actual_hours += total_act_hours

        # Ordenar por riesgo (overdue y progreso)
        portfolio_data_sorted = sorted(
            portfolio_data,
            key=lambda x: (x["overdue_tasks"], -x["progress"]),
            reverse=True
        )

        # Datos para gráficas
        # Chart data
        context["portfolio"] = portfolio_data_sorted

        context["portfolio_labels"] = [
            p["project"].name for p in portfolio_data_sorted
        ]

        context["portfolio_progress"] = [
            p["progress"] for p in portfolio_data_sorted
        ]

        context["portfolio_overdue"] = [
            p["overdue_tasks"] for p in portfolio_data_sorted
        ]

        context["portfolio_productivity"] = [
            p["team_productivity"] for p in portfolio_data_sorted
        ]

        context["portfolio_alerts"] = [
            p["alert_color"] for p in portfolio_data_sorted
]

        # KPIs agregados
        context.update({
            "total_tasks_global": total_tasks_global,
            "completed_global": completed_global,
            "pending_global": pending_global,
            "in_progress_global": in_progress_global,
            "overdue_global": overdue_global,
            "total_estimated_hours": total_estimated_hours,
            "total_actual_hours": total_actual_hours,
        })

        # Rol del usuario
        context["is_manager"] = can_manage_projects(user)

        # Filtros actuales
        context["status_filter"] = status_filter or ""
        context["role_filter"] = role_filter or ""

        return context
