from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from core.permissions import (
    can_create_private_chat,
    get_chat_assignable_users,
    can_send_message,
    can_read_message,
    get_accessible_messages,
)

from .models import Chat, Message, MessageRead


MAX_MESSAGE_LENGTH = 5000


# ==========================================================
# PUBLIC CHAT SERVICES
# ==========================================================


@transaction.atomic
def get_or_create_public_chat(project):
    """Returns the unique public chat of a project."""

    if project is None or project.pk is None:
        raise ValidationError(
            "A saved project is required."
        )

    chat, created = Chat.objects.get_or_create(
        project=project,
        is_private=False,
        defaults={
            "name": "Public Chat",
        },
    )

    return chat


# ==========================================================
# PRIVATE CHAT SERVICES
# ==========================================================


@transaction.atomic
def create_private_chat(user, project, participants, name=""):
    """Creates a private chat with authorized project participants."""

    if not can_create_private_chat(
        user=user,
        project=project,
    ):
        raise PermissionDenied(
            "You cannot create private chats in this project."
        )

    participants = list(participants)

    participant_ids = {
        participant.pk
        for participant in participants
    }

    participant_ids.discard(user.pk)

    if not participant_ids:
        raise ValidationError(
            "Select at least one participant."
        )

    allowed_participant_ids = set(
        get_chat_assignable_users(
            user=user,
            project=project,
        ).values_list("pk", flat=True)
    )

    if not participant_ids.issubset(
        allowed_participant_ids
    ):
        raise ValidationError(
            "One or more participants are not available."
        )

    name = (name or "").strip()

    if len(name) > 255:
        raise ValidationError(
            "The conversation name cannot exceed 255 characters."
        )

    chat = Chat.objects.create(
        project=project,
        name=name,
        is_private=True,
    )

    participant_ids.add(user.pk)

    chat.participants.set(participant_ids)

    return chat


# ==========================================================
# MESSAGE SERVICES
# ==========================================================


@transaction.atomic
def send_message(user, chat, content):
    """Creates a message in an authorized conversation."""

    if not can_send_message(
        user=user,
        chat=chat,
    ):
        raise PermissionDenied(
            "You cannot send messages to this conversation."
        )

    if not isinstance(content, str):
        raise ValidationError(
            "Invalid message content."
        )

    content = content.strip()

    if not content:
        raise ValidationError(
            "The message cannot be empty."
        )

    if len(content) > MAX_MESSAGE_LENGTH:
        raise ValidationError(
            f"The message cannot exceed "
            f"{MAX_MESSAGE_LENGTH} characters."
        )

    message = Message.objects.create(
        chat=chat,
        sender=user,
        content=content,
    )

    return message


# ==========================================================
# MESSAGE READ SERVICES
# ==========================================================


def get_unread_messages(user, chat=None):
    """Returns accessible messages not yet read by the user."""

    queryset = get_accessible_messages(
        user=user,
        queryset=Message.objects.all(),
    )

    if not user.is_authenticated or not user.is_active:
        return queryset.none()

    if chat is not None:
        queryset = queryset.filter(chat=chat)

    return queryset.exclude(
        sender=user,
    ).exclude(
        read_receipts__user=user,
    )


@transaction.atomic
def mark_message_as_read(user, message):
    """Registers an individual message read receipt."""

    if not can_read_message(
        user=user,
        message=message,
    ):
        raise PermissionDenied(
            "You cannot access this message."
        )

    if message.sender_id == user.pk:
        return None

    receipt, created = MessageRead.objects.get_or_create(
        message=message,
        user=user,
    )

    return receipt


@transaction.atomic
def mark_chat_as_read(user, chat):
    """Registers read receipts for all currently unread chat messages."""

    if not can_send_message(
        user=user,
        chat=chat,
    ):
        raise PermissionDenied(
            "You cannot access this conversation."
        )

    unread_message_ids = list(
        get_unread_messages(
            user=user,
            chat=chat,
        ).values_list("pk", flat=True)
    )

    receipts = [
        MessageRead(
            message_id=message_id,
            user=user,
        )
        for message_id in unread_message_ids
    ]

    if receipts:
        MessageRead.objects.bulk_create(
            receipts,
            ignore_conflicts=True,
            batch_size=500,
        )