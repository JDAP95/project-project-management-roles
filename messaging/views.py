from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.utils.functional import cached_property

from django.views.generic import (
    ListView,
    DetailView,
    CreateView,
)

from core.mixins import (
    ChatAccessMixin,
    PrivateChatCreateMixin,
)

from core.permissions import (
    get_accessible_projects,
    get_accessible_chats,
    get_accessible_messages,
    can_create_private_chat,
    can_send_message,
)

from projects.models import Project
from users.models import User

from .models import Chat, Message
from .forms import PrivateChatForm, MessageForm

from .services import (
    create_private_chat,
    send_message,
    mark_chat_as_read,
    get_unread_messages,
)


# ==========================================================
# CHAT LIST
# ==========================================================


class ChatList(ChatAccessMixin, ListView):

    model = Chat
    template_name = "messaging/chat_list.html"
    context_object_name = "chats"

    @cached_property
    def project(self):

        return get_object_or_404(
            get_accessible_projects(
                user=self.request.user,
                queryset=Project.objects.all(),
            ),
            pk=self.kwargs["project_id"],
        )

    def get_queryset(self):

        return (
            super()
            .get_queryset()
            .filter(project=self.project)
            .select_related("project")
            .prefetch_related("participants")
            .order_by(
                "is_private",
                "-created_at",
                "-pk",
            )
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user

        chats = list(context["chats"])

        context["project"] = self.project
        context["project_id"] = self.project.pk

        context["public_chats"] = [
            chat for chat in chats
            if not chat.is_private
        ]

        context["private_chats"] = [
            chat for chat in chats
            if chat.is_private
        ]

        context["can_create_private_chat"] = (
            can_create_private_chat(
                user=user,
                project=self.project,
            )
        )

        context["total_unread_messages"] = (
            get_unread_messages(user=user)
            .filter(chat__project=self.project)
            .count()
        )

        return context


# ==========================================================
# CHAT DETAIL
# ==========================================================


class ChatDetail(ChatAccessMixin, DetailView):

    model = Chat
    template_name = "messaging/chat_detail.html"
    context_object_name = "chat"

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    def get_queryset(self):

        return (
            super()
            .get_queryset()
            .filter(
                project_id=self.kwargs["project_id"],
            )
            .select_related("project")
            .prefetch_related("participants")
        )

    def get_authorized_chat(self):

        return get_object_or_404(
            get_accessible_chats(
                user=self.request.user,
                queryset=Chat.objects.all(),
            )
            .select_related("project")
            .prefetch_related("participants"),
            pk=self.kwargs["pk"],
            project_id=self.kwargs["project_id"],
        )

    def get(self, request, *args, **kwargs):

        self.object = self.get_object()

        context = self.get_context_data()

        # Revalidate access before returning chat information
        self.object = self.get_authorized_chat()

        # HEAD requests must not create read receipts
        if request.method == "GET":

            mark_chat_as_read(
                user=request.user,
                chat=self.object,
            )

        return self.render_to_response(context)

    def post(self, request, *args, **kwargs):

        self.object = self.get_object()

        form = MessageForm(
            data=request.POST,
            user=request.user,
            chat=self.object,
        )

        if not form.is_valid():

            return self.render_to_response(
                self.get_context_data(
                    message_form=form,
                )
            )

        # Revalidate access before sending a message
        self.object = self.get_authorized_chat()

        try:

            send_message(
                user=request.user,
                chat=self.object,
                content=form.cleaned_data["content"],
            )

        except ValidationError as error:

            form.add_error(None, error)

            return self.render_to_response(
                self.get_context_data(
                    message_form=form,
                )
            )

        return redirect(
            "messaging:chat_detail",
            project_id=self.object.project_id,
            pk=self.object.pk,
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user
        chat = self.object

        context["project"] = chat.project
        context["project_id"] = chat.project_id

        # Retrieve messages through centralized authorization
        context["chat_messages"] = (
            get_accessible_messages(
                user=user,
                queryset=Message.objects.filter(
                    chat_id=chat.pk,
                ),
            )
            .select_related("sender")
            .order_by("timestamp", "pk")
        )

        # Private chat participants
        if chat.is_private:

            context["chat_participants"] = (
                chat.participants
                .all()
                .order_by("username")
            )

        # Public chat participants
        else:

            context["chat_participants"] = (
                User.objects.filter(
                    assignments__project=chat.project,
                    is_active=True,
                )
                .distinct()
                .order_by("username")
            )

        context["can_send_message"] = (
            can_send_message(
                user=user,
                chat=chat,
            )
        )

        if "message_form" not in context:

            context["message_form"] = MessageForm(
                user=user,
                chat=chat,
            )

        return context


# ==========================================================
# PRIVATE CHAT CREATE
# ==========================================================


class ChatPrivateCreate(
    PrivateChatCreateMixin,
    CreateView,
):

    model = Chat
    form_class = PrivateChatForm
    template_name = "messaging/chat_form.html"

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    @cached_property
    def project(self):

        return get_object_or_404(
            get_accessible_projects(
                user=self.request.user,
                queryset=Project.objects.all(),
            ),
            pk=self.kwargs["project_id"],
        )

    def get_project(self):

        return self.project

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        kwargs["user"] = self.request.user
        kwargs["project"] = self.get_project()

        return kwargs

    def form_valid(self, form):

        # Retrieve the currently accessible project
        project = get_object_or_404(
            get_accessible_projects(
                user=self.request.user,
                queryset=Project.objects.all(),
            ),
            pk=self.kwargs["project_id"],
        )

        try:

            self.object = create_private_chat(
                user=self.request.user,
                project=project,
                participants=form.cleaned_data["participants"],
                name=form.cleaned_data["name"],
            )

        except ValidationError as error:

            form.add_error(None, error)

            return self.form_invalid(form)

        return redirect(
            "messaging:chat_detail",
            project_id=self.object.project_id,
            pk=self.object.pk,
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["project"] = self.get_project()
        context["project_id"] = self.get_project().pk

        return context