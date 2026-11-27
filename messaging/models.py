from django.db import models
from django.conf import settings
from projects.models import Project


class Chat(models.Model):
    project = models.ForeignKey(
        Project,
        related_name="chats",
        on_delete=models.CASCADE,
    )

    name = models.CharField(
        max_length=255,
        blank=True,
    )

    is_private = models.BooleanField(
        default=False,
    )

    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="project_chats",
        blank=True,
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["-created_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["project"],
                condition=models.Q(is_private=False),
                name="unique_public_chat_per_project",
            ),
        ]

    def __str__(self):
        if self.is_private:
            return f"{self.name or 'Private Chat'} ({self.pk}) - {self.project.name}"

        return f"Public - {self.project.name}"


class Message(models.Model):
    chat = models.ForeignKey(
        Chat,
        related_name="messages",
        on_delete=models.CASCADE,
    )

    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="sent_messages",
        on_delete=models.CASCADE,
    )

    content = models.TextField()

    timestamp = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["timestamp", "pk"]

        indexes = [
            models.Index(
                fields=["chat", "timestamp"],
                name="msg_chat_timestamp_idx",
            ),
        ]

    def __str__(self):
        return f"{self.sender.username}: {self.content[:20]}"


class MessageRead(models.Model):
    message = models.ForeignKey(
        Message,
        related_name="read_receipts",
        on_delete=models.CASCADE,
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="message_reads",
        on_delete=models.CASCADE,
    )

    read_at = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["-read_at"]

        constraints = [
            models.UniqueConstraint(
                fields=["message", "user"],
                name="unique_message_read_per_user",
            ),
        ]

    def __str__(self):
        return f"Message {self.message_id} read by {self.user.username}"