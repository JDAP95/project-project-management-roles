from django.contrib import admin
from projects.models import Project


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    model = Project
    list_display = ('name', 'status', 'start_date', 'end_date', 'estimated_hours', 'actual_hours', 'progress', 'created_by')