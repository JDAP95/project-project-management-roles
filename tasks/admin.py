from django.contrib import admin
from tasks.models import Task


@admin.register(Task)
class ProjectAdmin(admin.ModelAdmin):
    model = Task
    list_display = ('title', 'description', 'project', 'status', 'priority', 'estimated_hours', 'actual_hours', 'started_at', 'completed_at')