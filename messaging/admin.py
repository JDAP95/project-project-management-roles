from django.contrib import admin
from django.db.models import Q

from .models import Chat, Message, MessageRead


class MessagingReadOnlyAdmin(admin.ModelAdmin):
    """
    Restricts messaging administration to active superusers
    and prevents direct modifications.
    """

    def has_module_permission(self, request):
        return (
            request.user.is_active
            and request.user.is_superuser
        )

    def has_view_permission(self, request, obj=None):
        return (
            request.user.is_active
            and request.user.is_superuser
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_actions(self, request):
        return {}


@admin.register(Chat)
class ChatAdmin(MessagingReadOnlyAdmin):
    model = Chat

    list_display = (
        "id",
        "project",
        "name",
        "is_private",
        "participants_count",
        "created_at",
    )

    list_filter = (
        "is_private",
        "created_at",
    )

    search_fields = (
        "name",
        "project__name",
    )

    list_select_related = ("project",)

    readonly_fields = (
        "project",
        "name",
        "is_private",
        "participants",
        "created_at",
    )

    ordering = ("-created_at",)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)

        if not self.has_view_permission(request):
            return queryset.none()

        return queryset.filter(
            Q(is_private=False)
            | Q(
                is_private=True,
                participants=request.user,
            )
        ).distinct().prefetch_related("participants")

    def has_view_permission(self, request, obj=None):
        if not super().has_view_permission(request, obj):
            return False

        if obj is not None and obj.is_private:
            return obj.participants.filter(
                pk=request.user.pk
            ).exists()

        return True

    @admin.display(description="Participants")
    def participants_count(self, obj):
        if not obj.is_private:
            return "Project members"

        return len(obj.participants.all())


@admin.register(Message)
class MessageAdmin(MessagingReadOnlyAdmin):
    model = Message

    list_display = (
        "id",
        "chat",
        "sender",
        "content_preview",
        "timestamp",
    )

    list_filter = ("timestamp",)

    search_fields = (
        "content",
        "sender__username",
        "chat__project__name",
    )

    list_select_related = (
        "chat",
        "chat__project",
        "sender",
    )

    readonly_fields = (
        "chat",
        "sender",
        "content",
        "timestamp",
    )

    ordering = ("-timestamp", "-pk")

    def get_queryset(self, request):
        queryset = super().get_queryset(request)

        if not self.has_view_permission(request):
            return queryset.none()

        return queryset.filter(
            Q(chat__is_private=False)
            | Q(
                chat__is_private=True,
                chat__participants=request.user,
            )
        ).distinct()

    def has_view_permission(self, request, obj=None):
        if not super().has_view_permission(request, obj):
            return False

        if obj is not None and obj.chat.is_private:
            return obj.chat.participants.filter(
                pk=request.user.pk
            ).exists()

        return True

    @admin.display(description="Content")
    def content_preview(self, obj):
        if len(obj.content) > 80:
            return f"{obj.content[:80]}..."

        return obj.content


@admin.register(MessageRead)
class MessageReadAdmin(MessagingReadOnlyAdmin):
    model = MessageRead

    list_display = (
        "id",
        "message",
        "user",
        "read_at",
    )

    list_filter = ("read_at",)

    search_fields = (
        "user__username",
        "message__content",
    )

    list_select_related = (
        "message",
        "message__sender",
        "message__chat",
        "message__chat__project",
        "user",
    )

    readonly_fields = (
        "message",
        "user",
        "read_at",
    )

    ordering = ("-read_at",)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)

        if not self.has_view_permission(request):
            return queryset.none()

        return queryset.filter(
            Q(message__chat__is_private=False)
            | Q(
                message__chat__is_private=True,
                message__chat__participants=request.user,
            )
        ).distinct()

    def has_view_permission(self, request, obj=None):
        if not super().has_view_permission(request, obj):
            return False

        if obj is not None and obj.message.chat.is_private:
            return obj.message.chat.participants.filter(
                pk=request.user.pk
            ).exists()

        return True