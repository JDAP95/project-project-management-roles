from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from .models import Assignment
from .forms import AssignmentForm


class AssignmentList(ListView):
    model = Assignment
    template_name = "assignments/list.html"
    context_object_name = "assignments"


class AssignmentDetail(DetailView):
    model = Assignment
    template_name = "assignments/detail.html"
    context_object_name = "assignment"


class AssignmentCreate(CreateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/form.html"


class AssignmentUpdate(UpdateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/form.html"


class AssignmentDelete(DeleteView):
    model = Assignment
    template_name = "assignments/delete.html"