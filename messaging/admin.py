from django.contrib import admin
from .models import Chat, Message, MessageRead


@admin.register(Chat)
class ChatAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "project",
        "name",
        "is_private",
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

    filter_horizontal = ("participants",)

    readonly_fields = ("created_at",)

    ordering = ("-created_at",)


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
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

    readonly_fields = ("timestamp",)

    ordering = ("-timestamp", "-pk")

    @admin.display(description="Content")
    def content_preview(self, obj):
        if len(obj.content) > 80:
            return f"{obj.content[:80]}..."

        return obj.content


@admin.register(MessageRead)
class MessageReadAdmin(admin.ModelAdmin):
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
        "user",
    )

    readonly_fields = ("read_at",)

    ordering = ("-read_at",)