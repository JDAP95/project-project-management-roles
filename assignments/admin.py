from django.contrib import admin
from assignments.models import Assignment


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    model = 'Assignment'
    list_display = ('user', 'role', 'project')