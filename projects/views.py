from django.shortcuts import render
from .models import Project
from .forms import ProjectForm
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView


class ProjectList(ListView):
    model = Project
    template_name = "projects/project_list.html"
    context_object_name = "projects"


class ProjectDetail(DetailView):
    model = Project
    template_name = "projects/project_detail.html"
    context_object_name = "project"


class ProjectCreate(CreateView):
    model = Project
    form_class = ProjectForm
    template_name = "projects/project_form.html"


class ProjectUpdate(UpdateView):
    model = Project
    form_class = ProjectForm
    template_name = "projects/project_form.html"


class ProjectDelete(DeleteView):
    model = Project
    template_name = "projects/project_delete.html"