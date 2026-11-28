from django.db import IntegrityError, transaction

from django.db.models.deletion import ProtectedError

from django.urls import reverse_lazy

from django.shortcuts import get_object_or_404

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)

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

from users.models import User

from .models import Role
from .forms import RoleForm


# ==========================================================
# ROLE PERSISTENCE MIXIN
# ==========================================================


class RolePersistenceMixin:

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def validate_superuser(self):

        current_user = User.objects.filter(
            pk=self.request.user.pk,
        ).first()

        if not is_active_superuser(current_user):

            raise PermissionDenied(
                "You are not allowed to manage roles."
            )

    def add_validation_errors(self, form, error):

        if hasattr(error, "error_dict"):

            for field, field_errors in error.error_dict.items():

                target_field = (
                    field
                    if field in form.fields
                    else None
                )

                for field_error in field_errors:

                    form.add_error(
                        target_field,
                        field_error,
                    )

        else:

            form.add_error(None, error)

    def add_integrity_error(self, form):

        form.add_error(
            None,
            "The operation could not be completed "
            "because of a data integrity conflict. "
            "Please review the information and try again.",
        )


# ==========================================================
# ROLE LIST
# ==========================================================


class RoleList(
    ActiveUserRequiredMixin,
    ListView,
):

    model = Role
    template_name = "roles/role_list.html"
    context_object_name = "roles"

    ordering = ["name"]


# ==========================================================
# ROLE CREATE
# ==========================================================


class RoleCreate(
    SuperuserRequiredMixin,
    RolePersistenceMixin,
    CreateView,
):

    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm
    success_url = reverse_lazy("roles:list")

    def form_valid(self, form):

        try:

            with transaction.atomic():

                self.validate_superuser()

                return super().form_valid(form)

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        return self.form_invalid(form)


# ==========================================================
# ROLE UPDATE
# ==========================================================


class RoleUpdate(
    SuperuserRequiredMixin,
    RolePersistenceMixin,
    UpdateView,
):

    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm
    success_url = reverse_lazy("roles:list")

    def get_queryset(self):

        return (
            super()
            .get_queryset()
            .exclude(
                code__iexact=Role.MANAGER_CODE,
            )
        )

    def form_valid(self, form):

        try:

            with transaction.atomic():

                self.validate_superuser()

                current_role = get_object_or_404(
                    self.get_queryset().select_for_update(),
                    pk=self.object.pk,
                )

                # Apply only authorized fields
                current_role.code = (
                    form.cleaned_data["code"]
                )

                current_role.name = (
                    form.cleaned_data["name"]
                )

                current_role.description = (
                    form.cleaned_data["description"]
                )

                current_role.is_active = (
                    form.cleaned_data["is_active"]
                )

                current_role.save(
                    update_fields=[
                        "code",
                        "name",
                        "description",
                        "is_active",
                        "updated_at",
                    ],
                )

                self.object = current_role
                form.instance = current_role

                return HttpResponseRedirect(
                    self.get_success_url()
                )

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        return self.form_invalid(form)


# ==========================================================
# ROLE DELETE
# ==========================================================


class RoleDelete(
    SuperuserRequiredMixin,
    RolePersistenceMixin,
    DeleteView,
):

    model = Role
    template_name = "roles/role_delete.html"
    success_url = reverse_lazy("roles:list")

    def get_queryset(self):

        return (
            super()
            .get_queryset()
            .exclude(
                code__iexact=Role.MANAGER_CODE,
            )
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        assignments_count = (
            self.object.assignments.count()
        )

        context["assignments_count"] = (
            assignments_count
        )

        context["can_delete_role"] = (
            assignments_count == 0
            and not self.object.is_reserved
        )

        return context

    def form_valid(self, form):

        try:

            with transaction.atomic():

                self.validate_superuser()

                self.object = get_object_or_404(
                    self.get_queryset().select_for_update(),
                    pk=self.object.pk,
                )

                # Prevent deletion of assigned roles
                if self.object.assignments.exists():

                    raise ValidationError(
                        "This role cannot be deleted because "
                        "it is assigned to one or more "
                        "project members."
                    )

                return super().form_valid(form)

        except ProtectedError:

            form.add_error(
                None,
                "This role cannot be deleted because "
                "it is referenced by existing records.",
            )

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        return self.form_invalid(form)