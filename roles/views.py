from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from .models import Role
from .forms import RoleForm


class RoleList(ListView):
    model = Role
    template_name = "roles/role_list.html"
    context_object_name = "roles"


class RoleDetail(DetailView):
    model = Role
    template_name = "roles/role_detail.html"
    context_object_name = "role"


class RoleCreate(CreateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm


class RoleUpdate(UpdateView):
    model = Role
    template_name = "roles/role_form.html"
    form_class = RoleForm


class RoleDelete(DeleteView):
    model = Role
    template_name = "roles/role_delete.html"