from django.contrib import admin

from core.admin_mixins import ReadOnlyModelAdmin

from core.permissions import (
    get_accessible_chats,
    get_accessible_messages,
)

from .models import Chat, Message, MessageRead


# ==========================================================
# CHAT ADMIN
# ==========================================================


@admin.register(Chat)
class ChatAdmin(ReadOnlyModelAdmin):

    model = Chat

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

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

    ordering = (
        "-created_at",
    )

    # ======================================================
    # QUERY OPTIMIZATION
    # ======================================================

    list_select_related = (
        "project",
    )

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "project",
        "name",
        "is_private",
        "participants",
        "created_at",
    )

    # ======================================================
    # QUERYSET
    # ======================================================

    def get_queryset(self, request):

        queryset = super().get_queryset(request)

        if not self.has_admin_access(request):

            return queryset.none()

        return get_accessible_chats(
            user=request.user,
            queryset=queryset,
        ).prefetch_related("participants")

    # ======================================================
    # ADMIN PERMISSIONS
    # ======================================================

    def has_view_permission(self, request, obj=None):

        if not super().has_view_permission(request, obj):

            return False

        if obj is None:

            return True

        return get_accessible_chats(
            user=request.user,
            queryset=Chat.objects.filter(pk=obj.pk),
        ).exists()

    # ======================================================
    # DISPLAY METHODS
    # ======================================================

    @admin.display(description="Participants")
    def participants_count(self, obj):

        if not obj.is_private:

            return "Project members"

        return len(obj.participants.all())


# ==========================================================
# MESSAGE ADMIN
# ==========================================================


@admin.register(Message)
class MessageAdmin(ReadOnlyModelAdmin):

    model = Message

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

    list_display = (
        "id",
        "chat",
        "sender",
        "content_preview",
        "timestamp",
    )

    list_filter = (
        "timestamp",
    )

    search_fields = (
        "content",
        "sender__username",
        "chat__project__name",
    )

    ordering = (
        "-timestamp",
        "-pk",
    )

    # ======================================================
    # QUERY OPTIMIZATION
    # ======================================================

    list_select_related = (
        "chat",
        "chat__project",
        "sender",
    )

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "chat",
        "sender",
        "content",
        "timestamp",
    )

    # ======================================================
    # QUERYSET
    # ======================================================

    def get_queryset(self, request):

        queryset = super().get_queryset(request)

        if not self.has_admin_access(request):

            return queryset.none()

        return get_accessible_messages(
            user=request.user,
            queryset=queryset,
        )

    # ======================================================
    # ADMIN PERMISSIONS
    # ======================================================

    def has_view_permission(self, request, obj=None):

        if not super().has_view_permission(request, obj):

            return False

        if obj is None:

            return True

        return get_accessible_messages(
            user=request.user,
            queryset=Message.objects.filter(pk=obj.pk),
        ).exists()

    # ======================================================
    # DISPLAY METHODS
    # ======================================================

    @admin.display(description="Content")
    def content_preview(self, obj):

        if len(obj.content) > 80:

            return f"{obj.content[:80]}..."

        return obj.content


# ==========================================================
# MESSAGE READ ADMIN
# ==========================================================


@admin.register(MessageRead)
class MessageReadAdmin(ReadOnlyModelAdmin):

    model = MessageRead

    # ======================================================
    # LIST CONFIGURATION
    # ======================================================

    list_display = (
        "id",
        "message",
        "user",
        "read_at",
    )

    list_filter = (
        "read_at",
    )

    search_fields = (
        "user__username",
        "message__content",
    )

    ordering = (
        "-read_at",
    )

    # ======================================================
    # QUERY OPTIMIZATION
    # ======================================================

    list_select_related = (
        "message",
        "message__sender",
        "message__chat",
        "message__chat__project",
        "user",
    )

    # ======================================================
    # READ-ONLY FIELDS
    # ======================================================

    readonly_fields = (
        "message",
        "user",
        "read_at",
    )

    # ======================================================
    # ACCESSIBLE MESSAGES
    # ======================================================

    def get_authorized_messages(self, request):

        return get_accessible_messages(
            user=request.user,
            queryset=Message.objects.all(),
        )

    # ======================================================
    # QUERYSET
    # ======================================================

    def get_queryset(self, request):

        queryset = super().get_queryset(request)

        if not self.has_admin_access(request):

            return queryset.none()

        return queryset.filter(
            message__in=self.get_authorized_messages(
                request,
            ),
        )

    # ======================================================
    # ADMIN PERMISSIONS
    # ======================================================

    def has_view_permission(self, request, obj=None):

        if not super().has_view_permission(request, obj):

            return False

        if obj is None:

            return True

        return self.get_authorized_messages(
            request,
        ).filter(
            pk=obj.message_id,
        ).exists()