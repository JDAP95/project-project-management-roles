import logging

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)

from django.db import IntegrityError

from django.shortcuts import (
    get_object_or_404,
    redirect,
)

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
    is_active_authenticated_user,
    get_accessible_projects,
    get_accessible_chats,
    get_accessible_messages,
    can_create_private_chat,
    can_send_message,
)

from projects.models import Project
from users.models import User

from .models import Chat, Message

from .forms import (
    PrivateChatForm,
    MessageForm,
)

from .services import (
    create_private_chat,
    send_message,
    mark_chat_as_read,
    get_unread_messages,
)


logger = logging.getLogger(__name__)


# ==========================================================
# MESSAGING PERSISTENCE MIXIN
# ==========================================================


class MessagingPersistenceMixin:

    http_method_names = [
        "get",
        "post",
        "head",
        "options",
    ]

    # ======================================================
    # CURRENT ACTOR
    # ======================================================

    def get_current_actor(self):

        if not is_active_authenticated_user(
            self.request.user,
        ):

            raise PermissionDenied(
                "An active account is required."
            )

        user = User.objects.filter(
            pk=self.request.user.pk,
        ).first()

        if not is_active_authenticated_user(user):

            raise PermissionDenied(
                "An active account is required."
            )

        return user

    # ======================================================
    # VALIDATION ERROR HANDLING
    # ======================================================

    def add_validation_errors(self, form, error):

        if hasattr(error, "error_dict"):

            for field, field_errors in (
                error.error_dict.items()
            ):

                target_field = (
                    field
                    if field in form.fields
                    and not form.fields[field].disabled
                    else None
                )

                for field_error in field_errors:

                    form.add_error(
                        target_field,
                        field_error,
                    )

        else:

            form.add_error(
                None,
                error,
            )

    # ======================================================
    # DATABASE ERROR HANDLING
    # ======================================================

    def rebuild_invalid_form(self, form, **kwargs):
        """Refresh form choices and preserve persistence errors."""
        previous_errors = form.errors.as_data()
        refreshed = type(form)(
            data=form.data,
            files=form.files,
            prefix=form.prefix,
            **kwargs,
        )
        refreshed.is_valid()

        for field, errors in previous_errors.items():
            target = field if field in refreshed.fields else None
            for error in errors:
                existing = refreshed.errors.as_data().get(
                    target or "__all__", []
                )
                if error not in existing:
                    refreshed.add_error(target, error)

        return refreshed

    def add_integrity_error(self, form):

        form.add_error(
            None,
            "The operation could not be completed "
            "because of a data integrity conflict. "
            "Please try again.",
        )


# ==========================================================
# CHAT LIST
# ==========================================================


class ChatList(ChatAccessMixin, ListView):

    model = Chat

    template_name = "messaging/chat_list.html"

    context_object_name = "chats"

    # ======================================================
    # PROJECT
    # ======================================================

    @cached_property
    def project(self):

        return get_object_or_404(
            get_accessible_projects(
                user=self.request.user,
                queryset=Project.objects.all(),
            ),
            pk=self.kwargs["project_id"],
        )

    # ======================================================
    # QUERYSET
    # ======================================================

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

    # ======================================================
    # CONTEXT
    # ======================================================

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.request.user

        chats = list(context["chats"])

        context["project"] = self.project

        context["project_id"] = self.project.pk

        context["public_chats"] = [
            chat
            for chat in chats
            if not chat.is_private
        ]

        context["private_chats"] = [
            chat
            for chat in chats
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


class ChatDetail(
    ChatAccessMixin,
    MessagingPersistenceMixin,
    DetailView,
):

    model = Chat

    template_name = "messaging/chat_detail.html"

    context_object_name = "chat"

    # ======================================================
    # QUERYSET
    # ======================================================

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

    # ======================================================
    # CURRENT AUTHORIZED CHAT
    # ======================================================

    def get_authorized_chat(self, user):

        return get_object_or_404(
            get_accessible_chats(
                user=user,
                queryset=Chat.objects.all(),
            )
            .select_related("project")
            .prefetch_related("participants"),
            pk=self.kwargs["pk"],
            project_id=self.kwargs["project_id"],
        )

    # ======================================================
    # GET REQUEST
    # ======================================================

    def get(self, request, *args, **kwargs):

        user = self.get_current_actor()

        self.object = self.get_authorized_chat(
            user=user,
        )

        read_receipt_error = None

        # --------------------------------------------------
        # HEAD REQUESTS MUST NOT CREATE READ RECEIPTS
        # --------------------------------------------------

        if request.method == "GET":

            try:

                mark_chat_as_read(
                    user=user,
                    chat=self.object,
                )

            except (ValidationError, IntegrityError):

                logger.warning(
                    "Unable to register chat read receipts.",
                    exc_info=True,
                )

                read_receipt_error = (
                    "Some messages could not be "
                    "marked as read."
                )

        # --------------------------------------------------
        # FINAL ACCESS VALIDATION
        # --------------------------------------------------

        user = self.get_current_actor()

        self.object = self.get_authorized_chat(
            user=user,
        )

        context = self.get_context_data(
            current_user=user,
            read_receipt_error=read_receipt_error,
        )

        return self.render_to_response(context)

    # ======================================================
    # POST REQUEST
    # ======================================================

    def post(self, request, *args, **kwargs):

        user = self.get_current_actor()

        self.object = self.get_authorized_chat(
            user=user,
        )

        form = MessageForm(
            data=request.POST,
            user=user,
            chat=self.object,
        )

        if not form.is_valid():

            return self.render_invalid_message_form(
                form,
            )

        # --------------------------------------------------
        # MESSAGE PERSISTENCE
        # --------------------------------------------------

        try:

            message = send_message(
                user=user,
                chat=self.object,
                content=form.cleaned_data["content"],
            )

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

            return self.render_invalid_message_form(
                form,
            )

        except IntegrityError:

            logger.warning(
                "Message persistence integrity conflict.",
                exc_info=True,
            )

            self.add_integrity_error(form)

            return self.render_invalid_message_form(
                form,
            )

        return redirect(
            "messaging:chat_detail",
            project_id=message.chat.project_id,
            pk=message.chat_id,
        )

    # ======================================================
    # INVALID MESSAGE FORM
    # ======================================================

    def render_invalid_message_form(self, form):

        user = self.get_current_actor()

        self.object = self.get_authorized_chat(
            user=user,
        )

        form = self.rebuild_invalid_form(
            form,
            user=user,
            chat=self.object,
        )

        return self.render_to_response(
            self.get_context_data(
                current_user=user,
                message_form=form,
            )
        )

    # ======================================================
    # CONTEXT
    # ======================================================

    def get_context_data(self, **kwargs):

        user = kwargs.pop(
            "current_user",
            None,
        )

        if user is None:

            user = self.get_current_actor()

        context = super().get_context_data(**kwargs)

        chat = self.object

        context["project"] = chat.project

        context["project_id"] = chat.project_id

        # --------------------------------------------------
        # AUTHORIZED MESSAGES
        # --------------------------------------------------

        context["chat_messages"] = (
            get_accessible_messages(
                user=user,
                queryset=Message.objects.filter(
                    chat_id=chat.pk,
                ),
            )
            .select_related("sender")
            .order_by(
                "timestamp",
                "pk",
            )
        )

        # --------------------------------------------------
        # PRIVATE CHAT PARTICIPANTS
        # --------------------------------------------------

        if chat.is_private:

            context["chat_participants"] = sorted(
                chat.participants.all(),
                key=lambda participant: participant.username,
            )

        # --------------------------------------------------
        # PUBLIC CHAT PARTICIPANTS
        # --------------------------------------------------

        else:

            context["chat_participants"] = (
                User.objects.filter(
                    assignments__project_id=chat.project_id,
                    is_active=True,
                )
                .distinct()
                .order_by("username")
            )

        # --------------------------------------------------
        # MESSAGE AUTHORIZATION
        # --------------------------------------------------

        context["can_send_message"] = (
            can_send_message(
                user=user,
                chat=chat,
            )
        )

        # --------------------------------------------------
        # MESSAGE FORM
        # --------------------------------------------------

        if "message_form" not in context:

            context["message_form"] = (
                MessageForm(
                    user=user,
                    chat=chat,
                )
                if context["can_send_message"]
                else None
            )

        return context


# ==========================================================
# PRIVATE CHAT CREATE
# ==========================================================


class ChatPrivateCreate(
    PrivateChatCreateMixin,
    MessagingPersistenceMixin,
    CreateView,
):

    model = Chat

    form_class = PrivateChatForm

    template_name = "messaging/chat_form.html"

    # ======================================================
    # PROJECT
    # ======================================================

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

    # ======================================================
    # CURRENT AUTHORIZED PROJECT
    # ======================================================

    def get_authorized_project(self, user):

        project = get_object_or_404(
            get_accessible_projects(
                user=user,
                queryset=Project.objects.all(),
            ),
            pk=self.kwargs["project_id"],
        )

        if not can_create_private_chat(
            user=user,
            project=project,
        ):

            raise PermissionDenied(
                "You cannot create private chats "
                "in this project."
            )

        return project

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    def get_form_kwargs(self):

        kwargs = super().get_form_kwargs()

        user = self.get_current_actor()

        project = self.get_authorized_project(
            user=user,
        )

        kwargs["user"] = user

        kwargs["project"] = project

        return kwargs

    # ======================================================
    # PRIVATE CHAT PERSISTENCE
    # ======================================================

    def form_valid(self, form):

        user = self.get_current_actor()

        project = self.get_authorized_project(
            user=user,
        )

        try:

            chat = create_private_chat(
                user=user,
                project=project,
                participants=form.cleaned_data[
                    "participants"
                ],
                name=form.cleaned_data["name"],
            )

        except ValidationError as error:

            self.add_validation_errors(
                form,
                error,
            )

            return self.form_invalid(form)

        except IntegrityError:

            logger.warning(
                "Private chat persistence integrity conflict.",
                exc_info=True,
            )

            self.add_integrity_error(form)

            return self.form_invalid(form)

        self.object = chat

        return redirect(
            "messaging:chat_detail",
            project_id=chat.project_id,
            pk=chat.pk,
        )

    # ======================================================
    # INVALID FORM
    # ======================================================

    def form_invalid(self, form):

        user = self.get_current_actor()

        project = self.get_authorized_project(
            user=user,
        )
        self.project = project
        self.object = None

        form = self.rebuild_invalid_form(
            form,
            user=user,
            project=project,
        )

        return super().form_invalid(form)

    # ======================================================
    # CONTEXT
    # ======================================================

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        user = self.get_current_actor()

        project = self.get_authorized_project(
            user=user,
        )

        context["project"] = project

        context["project_id"] = project.pk

        return context