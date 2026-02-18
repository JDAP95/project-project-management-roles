from django.views.generic import ListView, CreateView, UpdateView, DeleteView
from .models import Assignment
from .forms import AssignmentForm


class AssignmentList(ListView):
    model = Assignment
    template_name = "assignments/assignment_list.html"
    context_object_name = "assignments"


class AssignmentCreate(CreateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"


class AssignmentUpdate(UpdateView):
    model = Assignment
    form_class = AssignmentForm
    template_name = "assignments/assignment_form.html"


class AssignmentDelete(DeleteView):
    model = Assignment
    template_name = "assignments/assignment_delete.html"