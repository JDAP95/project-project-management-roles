from .models import Project
from .forms import ProjectForm, ProjectUserCreateForm
from roles.models import Role
from users.models import User
from tasks.models import Task
from django.utils import timezone
from assignments.models import Assignment
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, TemplateView
from django.contrib.auth.mixins import LoginRequiredMixin
from django.urls import reverse_lazy
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
import json
from django.utils.safestring import mark_safe
from django.db.models import Avg
from datetime import timedelta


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
    

class ProjectDashboard(LoginRequiredMixin, DetailView):
    model = Project
    template_name = "projects/project_dashboard.html"
    context_object_name = "project"
    pk_url_kwarg = "project_pk"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        project = self.object

        tasks = project.tasks.all()
        members = project.assignments.select_related("user")

        # ---------- KPIs ----------
        total_tasks = tasks.count()
        completed = tasks.filter(status="done").count()
        in_progress = tasks.filter(status="in_progress").count()
        pending = tasks.filter(status="todo").count()
        blocked = tasks.filter(status="blocked").count()

        context.update({
            "tasks": tasks,
            "members": members,
            "total_tasks": total_tasks,
            "completed_tasks": completed,
            "in_progress_tasks": in_progress,
            "pending_tasks": pending,
            "blocked_tasks": blocked,
        })

        # ---------- Horas ----------
        total_estimated = sum(t.estimated_hours or 0 for t in tasks)
        total_actual = sum(t.actual_hours or 0 for t in tasks)

        hours_progress = round((total_actual / total_estimated) * 100) if total_estimated else 0

        context.update({
            "total_estimated": total_estimated,
            "total_actual": total_actual,
            "hours_progress": min(hours_progress, 100),
        })

        # ---------- Overdue ----------
        today = timezone.now().date()
        overdue = tasks.filter(due_date__lt=today).exclude(status="done").count()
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

        context["health"] = health
        context["health_color"] = health_color

        # ---------- Desviación ----------
        progress_tasks = project.progress or 0
        deviation = hours_progress - progress_tasks

        if abs(deviation) <= 10:
            deviation_status = "balanced"
        elif deviation > 10:
            deviation_status = "over_hours"
        else:
            deviation_status = "behind_hours"

        context["deviation_status"] = deviation_status

        # ---------- Productividad por usuario ----------
        productivity = {}
        for member in members:
            user_tasks = tasks.filter(assigned_to=member.user)
            productivity[member.user] = {
                "total": user_tasks.count(),
                "completed": user_tasks.filter(status="done").count()
            }

        context["productivity"] = productivity

        # Media productividad equipo
        team_productivity = project.assignments.aggregate(
            Avg("user__productivity_score")
        )["user__productivity_score__avg"] or 0

        context["team_productivity"] = round(team_productivity, 1)

        # ---------- Datos gráficas ----------

        # Tasks por estado
        context["tasks_by_status_labels"] = mark_safe(json.dumps(
            ["To Do", "In Progress", "Blocked", "Done"]
        ))

        context["tasks_by_status_data"] = mark_safe(json.dumps([
            pending,
            in_progress,
            blocked,
            completed
        ]))

        # Productividad
        user_labels = [
            user.get_full_name() or user.username
            for user in productivity.keys()
        ]

        context["productivity_labels"] = mark_safe(json.dumps(user_labels))
        context["productivity_completed"] = mark_safe(
            json.dumps([data["completed"] for data in productivity.values()])
        )
        context["productivity_total"] = mark_safe(
            json.dumps([data["total"] for data in productivity.values()])
        )

        # Progreso proyecto
        context["progress_labels"] = mark_safe(
            json.dumps(["Completed", "Remaining"])
        )

        context["progress_data"] = mark_safe(
            json.dumps([progress_tasks, 100 - progress_tasks])
        )

        # ---------- Burn Down ----------
        if project.start_date and project.end_date:
            days = (project.end_date - project.start_date).days + 1

            burn_labels = []
            burn_remaining = []

            total_estimated = context["total_estimated"]

            for i in range(days):
                day = project.start_date + timedelta(days=i)
                burn_labels.append(day.strftime("%d %b"))

                actual_until_day = sum(
                    t.actual_hours or 0
                    for t in tasks
                    if t.updated_at.date() <= day
                )

                remaining = max(total_estimated - actual_until_day, 0)
                burn_remaining.append(remaining)

            context["burndown_labels"] = mark_safe(json.dumps(burn_labels))
            context["burndown_data"] = mark_safe(json.dumps(burn_remaining))

        #Timeline
        context["timeline"] = {
            "start": project.start_date,
            "end": project.end_date,
            "today": timezone.now().date()
        }

        #Rankin Members
        ranking = []

        for user, data in productivity.items():
            completion_rate = (
                (data["completed"] / data["total"]) * 100
                if data["total"] > 0 else 0
            )

            ranking.append({
                "user": user,
                "rate": round(completion_rate, 1),
                "completed": data["completed"]
            })

        ranking.sort(key=lambda x: x["rate"], reverse=True)

        context["ranking"] = ranking

        #Velocity for spring

        last_week = timezone.now() - timedelta(days=7)

        velocity = tasks.filter(
            status="done",
            updated_at__gte=last_week
        ).count()

        context["velocity"] = velocity

        # ---------- Predicted Completion ----------
        today = timezone.now().date()

        if project.start_date and total_tasks > 0 and completed > 0:
            days_passed = (today - project.start_date).days or 1
            daily_velocity = completed / days_passed

            remaining_tasks = total_tasks - completed

            if daily_velocity > 0:
                days_needed = remaining_tasks / daily_velocity
                predicted_date = today + timedelta(days=round(days_needed))
            else:
                predicted_date = None
        else:
            predicted_date = None

        context["predicted_date"] = predicted_date

        badges = {}

        if ranking:
            # Finisher (más tareas completadas)
            top_completed = max(ranking, key=lambda x: x["completed"])
            badges[top_completed["user"]] = "🏆 Finisher"

            # Fast closer (mejor ratio)
            top_ratio = max(ranking, key=lambda x: x["rate"])
            badges[top_ratio["user"]] = "⚡ Fast Closer"

        context["badges"] = {
            user.id: badge
            for user, badge in badges.items()
        }

        return context
    
class GlobalDashboard(LoginRequiredMixin, TemplateView):
    template_name = "projects/global_dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user

        # Filtros desde GET
        status_filter = self.request.GET.get("status")  # planned, active, completed
        role_filter = self.request.GET.get("role")      # MANAGER, DEVELOPER, QA, DEVOPS

        projects = Project.objects.filter(assignments__user=user).distinct()

        if status_filter:
            projects = projects.filter(status=status_filter.lower())

        if role_filter:
            projects = projects.filter(assignments__role__code=role_filter.upper())

        portfolio_data = []
        total_tasks_global = completed_global = pending_global = in_progress_global = overdue_global = 0
        total_estimated_hours = total_actual_hours = 0

        for project in projects:
            tasks = project.tasks.all()
            total_tasks = tasks.count()
            completed_tasks = tasks.filter(status="done").count()
            in_progress_tasks = tasks.filter(status="in_progress").count()
            pending_tasks = tasks.filter(status="todo").count()
            overdue_tasks = tasks.filter(due_date__lt=timezone.now().date()).exclude(status="done").count()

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
            key=lambda x: (x["overdue_tasks"], x["progress"]),
            reverse=True
        )

        # Datos para gráficas
        context["portfolio"] = portfolio_data_sorted
        context["portfolio_labels"] = mark_safe(json.dumps([p["project"].name for p in portfolio_data_sorted]))
        context["portfolio_progress"] = mark_safe(json.dumps([p["progress"] for p in portfolio_data_sorted]))
        context["portfolio_overdue"] = mark_safe(json.dumps([p["overdue_tasks"] for p in portfolio_data_sorted]))
        context["portfolio_productivity"] = mark_safe(json.dumps([p["team_productivity"] for p in portfolio_data_sorted]))
        context["portfolio_alerts"] = [p["alert_color"] for p in portfolio_data_sorted]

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
        user_roles = user.assignments.values_list("role__code", flat=True)
        context["is_manager"] = "MANAGER" in user_roles

        # Filtros actuales
        context["status_filter"] = status_filter or ""
        context["role_filter"] = role_filter or ""

        return context