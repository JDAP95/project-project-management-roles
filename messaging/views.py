from django.shortcuts import redirect
from .models import Chat, Message
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import ListView, DetailView, CreateView
from .forms import PrivateChatForm


class ChatList(LoginRequiredMixin, ListView):
    model = Chat
    template_name = "messaging/chat_list.html"
    context_object_name = "chats"

    def get_queryset(self):
        project_id = self.kwargs["project_id"]

        return Chat.objects.filter(
            project_id=project_id,
            participants=self.request.user
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['project_id'] = self.kwargs['project_id']
        return context

class ChatDetail(LoginRequiredMixin, DetailView):
    model = Chat
    template_name = "messaging/chat_detail.html"
    context_object_name = "chat"

    def get_queryset(self):
        return Chat.objects.filter(participants=self.request.user)

    def post(self, request, *args, **kwargs):
        chat = self.get_object()
        content = request.POST.get("content")

        if content:
            Message.objects.create(
                chat=chat,
                sender=request.user,
                content=content
            )

        return redirect("messaging:chat_detail", project_id=chat.project.id, pk=chat.id)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['project_id'] = self.kwargs['project_id']
        return context
    

from projects.models import Project
from django.shortcuts import redirect

class ChatPrivateCreate(LoginRequiredMixin, CreateView):
    model = Chat
    form_class = PrivateChatForm
    template_name = "messaging/chat_form.html"

    def get_project(self):
        return Project.objects.get(pk=self.kwargs["project_id"])

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["project"] = self.get_project()
        return kwargs

    def form_valid(self, form):
        chat = form.save(commit=False)
        chat.project = self.get_project()
        chat.is_private = True
        chat.save()

        # Añadir participantes + el creador
        participants = form.cleaned_data["participants"]
        chat.participants.add(self.request.user, *participants)

        return redirect(
            "messaging:chat_detail",
            project_id=self.kwargs["project_id"],
            pk=chat.id
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['project_id'] = self.kwargs['project_id']
        return context