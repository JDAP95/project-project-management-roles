from django.utils import timezone
from django.utils.safestring import mark_safe
import json

def get_context_data(self, **kwargs):
    context = super().get_context_data(**kwargs)
    project = self.object

    tasks = Task.objects.filter(project=project)
    context["tasks"] = tasks

    # ---------- KPIs ----------
    total_tasks = tasks.count()
    completed = tasks.filter(status="COMPLETED").count()
    pending = tasks.filter(status="PENDING").count()
    in_progress = tasks.filter(status="IN_PROGRESS").count()

    context["total_tasks"] = total_tasks
    context["completed_tasks"] = completed
    context["pending_tasks"] = pending
    context["in_progress_tasks"] = in_progress

    # ---------- Horas ----------
    total_estimated = sum(t.estimated_hours or 0 for t in tasks)
    total_actual = sum(t.actual_hours or 0 for t in tasks)

    context["total_estimated"] = total_estimated
    context["total_actual"] = total_actual

    # ---------- Overdue ----------
    today = timezone.now().date()
    overdue = tasks.filter(due_date__lt=today).exclude(status="COMPLETED").count()
    context["overdue_tasks"] = overdue

    # ---------- Health Score ----------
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

    # ---------- Progress ----------
    progress = project.progress or 0
    context["progress_data"] = mark_safe(json.dumps([progress, 100 - progress]))

    return context