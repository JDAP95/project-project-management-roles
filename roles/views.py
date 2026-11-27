from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.urls import reverse_lazy
from django.shortcuts import get_object_or_404
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseRedirect

from django.views.generic import (
    ListView,
    CreateView,
    UpdateView,
    DeleteView,
)

from core.mixins import (
    ActiveUserRequiredMixin,
    SuperuserRequiredMixin,
)

from core.permissions import is_active_superuser

from .models import Role
from .forms import RoleForm


# ==========================================================
# ROLE LIST
# ==========================================================


class RoleList(ActiveUserRequiredMixin, ListView):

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

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    @transaction.atomic
    def form_valid(self, form):

        if not is_active_superuser(self.request.user):
            raise PermissionDenied(
                "You are not allowed to create roles."
            )

        return super().form_valid(form)


# ==========================================================
# ROLE UPDATE
# ==========================================================


class RoleUpdate(SuperuserRequiredMixin, UpdateView):

    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm
    success_url = reverse_lazy("roles:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_queryset(self):

        return (
            super()
            .get_queryset()
            .exclude(code__iexact=Role.MANAGER_CODE)
        )

    @transaction.atomic
    def form_valid(self, form):

        if not is_active_superuser(self.request.user):
            raise PermissionDenied(
                "You are not allowed to modify roles."
            )

        # Retrieve the current non-reserved role
        self.object = get_object_or_404(
            self.get_queryset(),
            pk=self.object.pk,
        )

        # Apply only authorized fields
        self.object.code = form.cleaned_data["code"]
        self.object.name = form.cleaned_data["name"]
        self.object.description = form.cleaned_data["description"]
        self.object.is_active = form.cleaned_data["is_active"]

        self.object.save(
            update_fields=[
                "code",
                "name",
                "description",
                "is_active",
                "updated_at",
            ],
        )

        return HttpResponseRedirect(
            self.get_success_url()
        )


# ==========================================================
# ROLE DELETE
# ==========================================================


class RoleDelete(SuperuserRequiredMixin, DeleteView):

    model = Role
    template_name = "roles/role_delete.html"
    success_url = reverse_lazy("roles:list")

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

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

        if not is_active_superuser(self.request.user):
            raise PermissionDenied(
                "You are not allowed to delete roles."
            )

        try:

            with transaction.atomic():

                # Retrieve the current non-reserved role
                self.object = get_object_or_404(
                    self.get_queryset(),
                    pk=self.object.pk,
                )

                # Prevent deletion of assigned roles
                if self.object.assignments.exists():

                    form.add_error(
                        None,
                        "This role cannot be deleted because it "
                        "is assigned to one or more project members.",
                    )

                    return self.form_invalid(form)

                return super().form_valid(form)

        except ProtectedError:

            form.add_error(
                None,
                "This role cannot be deleted because "
                "it is referenced by existing records.",
            )

            return self.form_invalid(form)