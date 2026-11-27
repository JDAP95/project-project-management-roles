from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from .models import Role
from .forms import RoleForm
from django.contrib.auth.mixins import LoginRequiredMixin
from core.mixins import SuperuserRequiredMixin


class RoleList(LoginRequiredMixin, ListView):
    model = Role
    template_name = "roles/role_list.html"
    context_object_name = "roles"


class RoleCreate(SuperuserRequiredMixin, CreateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm


class RoleUpdate(SuperuserRequiredMixin, UpdateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm


class RoleDelete(SuperuserRequiredMixin, DeleteView):
    model = Role
    template_name = "roles/role_delete.html"