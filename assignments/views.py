from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from .models import Assignment
from .forms import AssignmentForm
from django.contrib.auth.mixins import LoginRequiredMixin


class AssignmentList(LoginRequiredMixin, ListView):
    model = Assignment
    template_name = "assignments/assignment_list.html"
    context_object_name = "assignments"


class AssignmentCreate(LoginRequiredMixin, CreateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"


class AssignmentUpdate(LoginRequiredMixin, UpdateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"


class AssignmentDelete(LoginRequiredMixin, DeleteView):
    model = Assignment
    template_name = "assignments/assignment_delete.html"