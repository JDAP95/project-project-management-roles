from django.contrib import admin
from roles.models import Role


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    model = Role
    list_display = ('code', 'name', 'description', 'is_active')