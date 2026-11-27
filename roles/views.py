from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.urls import reverse_lazy
from django.views.generic import (
    ListView,
    CreateView,
    UpdateView,
    DeleteView,
)

from core.mixins import SuperuserRequiredMixin

from .models import Role
from .forms import RoleForm


# ==========================================================
# ROLE LIST
# ==========================================================


class RoleList(LoginRequiredMixin, ListView):
    model = Role
    template_name = "roles/role_list.html"
    context_object_name = "roles"
    ordering = ["name"]


# ==========================================================
# ROLE CREATE
# ==========================================================


class RoleCreate(SuperuserRequiredMixin, CreateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm
    success_url = reverse_lazy("roles:list")


# ==========================================================
# ROLE UPDATE
# ==========================================================


class RoleUpdate(SuperuserRequiredMixin, UpdateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm
    success_url = reverse_lazy("roles:list")

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .exclude(code__iexact=Role.MANAGER_CODE)
        )


# ==========================================================
# ROLE DELETE
# ==========================================================


class RoleDelete(SuperuserRequiredMixin, DeleteView):
    model = Role
    template_name = "roles/role_delete.html"
    success_url = reverse_lazy("roles:list")

    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .exclude(code__iexact=Role.MANAGER_CODE)
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        assignments_count = self.object.assignments.count()

        context["assignments_count"] = assignments_count

        context["can_delete_role"] = (
            assignments_count == 0
            and not self.object.is_reserved
        )

        return context

    def form_valid(self, form):
        if self.object.assignments.exists():
            form.add_error(
                None,
                "This role cannot be deleted because it "
                "is assigned to one or more project members."
            )

            return self.form_invalid(form)

        try:
            with transaction.atomic():
                return super().form_valid(form)

        except ProtectedError:
            form.add_error(
                None,
                "This role cannot be deleted because "
                "it is referenced by existing records."
            )

            return self.form_invalid(form)