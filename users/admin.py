from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from users.models import User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    model = User
    list_display = ('username', 'email', 'job_title', 'productivity_score', 'is_staff', 'is_active')
    filter_horizontal = ('roles',)

    fieldsets = UserAdmin.fieldsets + (
        ('JDProTeam Information', {
            'fields': ('job_title', 'timezone','last_activity','productivity_score')
        }),
    )

    add_fieldsets = UserAdmin.add_fieldsets + (
        ('JDProTeam Information', {
            'fields': ('job_title', 'timezone','last_activity','productivity_score')
        }),
    )