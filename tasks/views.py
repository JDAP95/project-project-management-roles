from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView
from .models import Task
from .forms import TaskForm


class TaskList(ListView):
    model = Task
    template_name = "tasks/task_list.html"
    context_object_name = "tasks"


class TaskDetail(DetailView):
    model = Task
    template_name = "tasks/task_detail.html"
    context_object_name = "task"


class TaskCreate(CreateView):
    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm



class TaskUpdate(UpdateView):
    model = Task
    template_name = "tasks/task_form.html"
    form_class = TaskForm



class TaskDelete(DeleteView):
    model = Task
    template_name = "tasks/task_delete.html"
