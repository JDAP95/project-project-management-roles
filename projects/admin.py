from django.contrib import admin

from core.admin_mixins import SuperuserModelAdmin

from .models import Project
from .forms import ProjectForm


# ==========================================================
# PROJECT ADMINISTRATION
# ==========================================================


@admin.register(Project)
class ProjectAdmin(SuperuserModelAdmin):

    model = Project
    form = ProjectForm

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

    list_display = (
        "name",
        "status",
        "start_date",
        "end_date",
        "estimated_hours",
        "actual_hours",
        "progress",
        "created_by",
        "created_at",
        "updated_at",
    )

    list_filter = (
        "status",
        "start_date",
        "end_date",
        "created_at",
    )

    search_fields = (
        "name",
        "description",
        "created_by__username",
        "created_by__email",
    )

    ordering = ("-created_at",)

    # ======================================================
    # QUERY OPTIMIZATION
    # ======================================================

    list_select_related = (
        "created_by",
    )

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "progress",
        "created_by",
        "created_at",
        "updated_at",
    )

    # ======================================================
    # FIELDSETS
    # ======================================================

    fieldsets = (
        (
            "Project Information",
            {
                "fields": (
                    "name",
                    "description",
                    "status",
                    "created_by",
                ),
            },
        ),
        (
            "Planning",
            {
                "fields": (
                    "start_date",
                    "end_date",
                ),
            },
        ),
        (
            "Progress and Resources",
            {
                "fields": (
                    "estimated_hours",
                    "actual_hours",
                    "progress",
                ),
            },
        ),
        (
            "Audit Information",
            {
                "fields": (
                    "created_at",
                    "updated_at",
                ),
            },
        ),
    )

    # ======================================================
    # ADMIN PERSISTENCE
    # ======================================================

    def save_model(self, request, obj, form, change):

        editable_fields = (
            "name",
            "description",
            "status",
            "start_date",
            "end_date",
            "estimated_hours",
            "actual_hours",
        )

        update_fields = [
            field
            for field in editable_fields
            if field in form.changed_data
        ]

        if update_fields:

            obj.full_clean()

            obj.save(
                update_fields=[
                    *update_fields,
                    "updated_at",
                ],
            )

    # ======================================================
    # ADMIN PERMISSIONS
    # ======================================================

    def has_add_permission(self, request):

        return False

    def has_delete_permission(self, request, obj=None):

        return False