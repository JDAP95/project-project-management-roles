from django.contrib import admin
from messaging.models import Chat, Message

@admin.register(Chat)
class ChatAdmin(admin.ModelAdmin):
    model = Chat
    list_display = ('project', 'name', 'is_private')


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    model = Message
    list_display = ('chat', 'sender', 'content', 'timestamp', 'read')