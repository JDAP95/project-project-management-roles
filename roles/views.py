from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from .models import Role
from .forms import RoleForm
from django.contrib.auth.mixins import LoginRequiredMixin


class RoleList(LoginRequiredMixin, ListView):
    model = Role
    template_name = "roles/role_list.html"
    context_object_name = "roles"


class RoleDetail(LoginRequiredMixin, DetailView):
    model = Role
    template_name = "roles/role_detail.html"
    context_object_name = "role"


class RoleCreate(LoginRequiredMixin, CreateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm


class RoleUpdate(LoginRequiredMixin, UpdateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm


class RoleDelete(LoginRequiredMixin, DeleteView):
    model = Role
    template_name = "roles/role_delete.html"