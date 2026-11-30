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

        return current_user

    def get_current_role(self, pk):

        return get_object_or_404(
            self.get_queryset().select_for_update(),
            pk=pk,
        )

    def add_validation_errors(self, form, error):

        if hasattr(error, "error_dict"):

            for field, field_errors in error.error_dict.items():

                target_field = (
                    field
                    if field in form.fields
                    and not form.fields[field].disabled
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

                role = form.save(commit=False)

                role.save(force_insert=True)

                form.save_m2m()

                success_url = self.get_success_url()

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        else:

            self.object = role
            form.instance = role

            return HttpResponseRedirect(
                success_url,
            )

        self.object = None
        form.instance = Role()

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

    editable_fields = (
        "code",
        "name",
        "description",
        "is_active",
    )

    def get_queryset(self):

        return (
            super()
            .get_queryset()
            .exclude(
                code__iexact=Role.MANAGER_CODE,
            )
        )

    def form_valid(self, form):

        role_pk = self.object.pk

        try:

            with transaction.atomic():

                self.validate_superuser()

                current_role = self.get_current_role(
                    role_pk,
                )

                for field in self.editable_fields:

                    setattr(
                        current_role,
                        field,
                        form.cleaned_data[field],
                    )

                current_role.save(
                    update_fields=[
                        *self.editable_fields,
                        "updated_at",
                    ],
                )

                success_url = self.get_success_url()

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

        except IntegrityError:

            self.add_integrity_error(form)

        else:

            self.object = current_role
            form.instance = current_role

            return HttpResponseRedirect(
                success_url,
            )

        self.validate_superuser()

        self.object = get_object_or_404(
            self.get_queryset(),
            pk=role_pk,
        )

        form.instance = self.object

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

        role_pk = self.object.pk

        try:

            with transaction.atomic():

                self.validate_superuser()

                current_role = self.get_current_role(
                    role_pk,
                )

                if current_role.assignments.exists():

                    raise ValidationError(
                        "This role cannot be deleted because "
                        "it is assigned to one or more "
                        "project members."
                    )

                success_url = self.get_success_url()

                current_role.delete()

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

        else:

            self.object = current_role

            return HttpResponseRedirect(
                success_url,
            )

        self.validate_superuser()

        self.object = get_object_or_404(
            self.get_queryset(),
            pk=role_pk,
        )

        return self.form_invalid(form)