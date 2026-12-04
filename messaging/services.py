from django.contrib.auth import get_user_model

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
)

from django.db import (
    IntegrityError,
    transaction,
)

from django.utils import timezone

from core.permissions import (
    is_active_authenticated_user,
    can_create_private_chat,
    get_chat_assignable_users,
    can_send_message,
    can_read_message,
    get_accessible_chats,
    get_accessible_messages,
)

from users.security import (
    validate_current_actor_credentials,
)

from projects.models import Project

from .models import Chat, Message, MessageRead


User = get_user_model()


MAX_MESSAGE_LENGTH = Message.MAX_CONTENT_LENGTH

READ_RECEIPT_BATCH_SIZE = 500


# ==========================================================
# INTERNAL VALIDATION HELPERS
# ==========================================================


def _get_current_user(user):
    """Returns the current active authenticated user."""

    if not isinstance(user, User) or not is_active_authenticated_user(user):

        raise PermissionDenied(
            "An active account is required."
        )

    if user.pk is None or user._state.adding:

        raise PermissionDenied(
            "A saved user account is required."
        )

    current_user = User.objects.filter(
        pk=user.pk,
    ).first()

    if not is_active_authenticated_user(current_user):

        raise PermissionDenied(
            "An active account is required."
        )

    validate_current_actor_credentials(
        actor=user,
        current_actor=current_user,
    )

    return current_user


def _get_current_project(project):
    """Returns the current project and requests a row lock."""

    if not isinstance(project, Project) or project.pk is None or project._state.adding:

        raise ValidationError(
            "A saved project is required."
        )

    current_project = (
        Project.objects.select_for_update()
        .filter(pk=project.pk)
        .first()
    )

    if current_project is None:

        raise ValidationError(
            "The project is no longer available."
        )

    return current_project


def _get_current_chat(user, chat):
    """Returns an authorized chat and requests a row lock."""

    if not isinstance(chat, Chat) or chat.pk is None or chat._state.adding:

        raise ValidationError(
            "A saved conversation is required."
        )

    user = _get_current_user(user)

    # Resolve the project from the authorized persisted chat, not
    # from a potentially stale relation on the supplied instance.
    project_id = (
        get_accessible_chats(user=user, queryset=Chat.objects.all())
        .filter(pk=chat.pk)
        .values_list("project_id", flat=True)
        .first()
    )
    if project_id is None:
        raise PermissionDenied("You cannot access this conversation.")

    current_project = (
        Project.objects.select_for_update()
        .filter(pk=project_id)
        .first()
    )
    if current_project is None:
        raise ValidationError("The project is no longer available.")

    user = _get_current_user(user)

    accessible_chats = get_accessible_chats(
        user=user,
        queryset=Chat.objects.all(),
    )

    current_chat = (
        Chat.objects.select_for_update()
        .filter(
            pk__in=accessible_chats.values("pk"),
            pk=chat.pk,
            project_id=current_project.pk,
        )
        .first()
    )

    if current_chat is None:

        raise PermissionDenied(
            "You cannot access this conversation."
        )

    current_chat.project = current_project
    return current_chat


def _get_current_message(user, message):
    """Returns the current authorized message."""

    if not isinstance(message, Message) or message.pk is None or message._state.adding:

        raise ValidationError(
            "A saved message is required."
        )

    current_message = (
        get_accessible_messages(
            user=user,
            queryset=Message.objects.all(),
        )
        .select_related("chat")
        .filter(pk=message.pk)
        .first()
    )

    if current_message is None:

        raise PermissionDenied(
            "You cannot access this message."
        )

    return current_message


# ==========================================================
# PUBLIC CHAT SERVICES
# ==========================================================


@transaction.atomic
def get_or_create_public_chat(project):
    """Returns the unique public chat of a project."""

    current_project = _get_current_project(
        project,
    )

    # ------------------------------------------------------
    # EXISTING PUBLIC CHAT
    # ------------------------------------------------------

    chat = (
        Chat.objects.select_for_update()
        .filter(
            project=current_project,
            is_private=False,
        )
        .first()
    )

    if chat is not None:

        chat.full_clean()

        if chat.participants.exists():

            raise ValidationError(
                "Public chats cannot contain "
                "explicit participants."
            )

        return chat

    # ------------------------------------------------------
    # NEW PUBLIC CHAT
    # ------------------------------------------------------

    chat = Chat(
        project=current_project,
        name="Public Chat",
        is_private=False,
    )

    try:

        with transaction.atomic():

            chat.full_clean()

            chat.save(
                force_insert=True,
            )

    except IntegrityError:

        # Recover the desired public chat if it now exists.
        # Its existence does not establish the original error cause.
        existing_chat = (
            Chat.objects.select_for_update()
            .filter(
                project=current_project,
                is_private=False,
            )
            .first()
        )

        if existing_chat is None:

            raise

        existing_chat.full_clean()

        if existing_chat.participants.exists():

            raise ValidationError(
                "Public chats cannot contain "
                "explicit participants."
            )

        return existing_chat

    return chat


# ==========================================================
# PRIVATE CHAT SERVICES
# ==========================================================


@transaction.atomic
def create_private_chat(
    user,
    project,
    participants,
    name="",
):
    """Creates a private chat with authorized participants."""

    current_user = _get_current_user(user)

    current_project = _get_current_project(
        project,
    )

    current_user = _get_current_user(current_user)

    # ------------------------------------------------------
    # AUTHORIZATION
    # ------------------------------------------------------

    if not can_create_private_chat(
        user=current_user,
        project=current_project,
    ):

        raise PermissionDenied(
            "You cannot create private chats "
            "in this project."
        )

    # ------------------------------------------------------
    # NAME VALIDATION
    # ------------------------------------------------------

    if name is None:

        name = ""

    if not isinstance(name, str):

        raise ValidationError(
            {
                "name": (
                    "Invalid conversation name."
                ),
            },
        )

    name = name.strip()

    # ------------------------------------------------------
    # PARTICIPANT VALIDATION
    # ------------------------------------------------------

    if participants is None:

        raise ValidationError(
            {
                "participants": (
                    "Select at least one participant."
                ),
            },
        )

    try:
        participant_iterator = iter(participants)
    except TypeError as error:
        raise ValidationError({"participants": "Invalid participants."}) from error

    participant_ids = set()

    for participant in participant_iterator:

        if (
            not isinstance(participant, User)
            or participant.pk is None
            or participant._state.adding
        ):

            raise ValidationError(
                {
                    "participants": (
                        "Invalid conversation participant."
                    ),
                },
            )

        participant_ids.add(
            participant.pk,
        )

    participant_ids.discard(
        current_user.pk,
    )

    if not participant_ids:

        raise ValidationError(
            {
                "participants": (
                    "Select at least one participant."
                ),
            },
        )

    allowed_participant_ids = set(
        get_chat_assignable_users(
            user=current_user,
            project=current_project,
        )
        .filter(pk__in=participant_ids)
        .values_list("pk", flat=True)
    )

    if participant_ids != allowed_participant_ids:

        raise ValidationError(
            {
                "participants": (
                    "One or more participants "
                    "are no longer available."
                ),
            },
        )

    # ------------------------------------------------------
    # CHAT CREATION
    # ------------------------------------------------------

    chat = Chat(
        project=current_project,
        name=name,
        is_private=True,
    )

    chat.full_clean()

    chat.save(
        force_insert=True,
    )

    # ------------------------------------------------------
    # PARTICIPANT PERSISTENCE
    # ------------------------------------------------------

    participant_ids.add(
        current_user.pk,
    )

    chat.participants.set(
        participant_ids,
    )

    # ------------------------------------------------------
    # FINAL PARTICIPANT INTEGRITY
    # ------------------------------------------------------

    persisted_participant_ids = set(
        chat.participants.values_list(
            "pk",
            flat=True,
        )
    )

    if (
        len(persisted_participant_ids) < 2
        or persisted_participant_ids != participant_ids
    ):

        raise ValidationError(
            {
                "participants": (
                    "The conversation participants "
                    "could not be saved correctly."
                ),
            },
        )

    # ------------------------------------------------------
    # FINAL AUTHORIZATION
    # ------------------------------------------------------

    current_user = _get_current_user(current_user)

    if not can_create_private_chat(
        user=current_user,
        project=current_project,
    ):

        raise PermissionDenied(
            "You cannot create private chats "
            "in this project."
        )

    recipient_ids = (
        persisted_participant_ids
        - {current_user.pk}
    )

    current_allowed_ids = set(
        get_chat_assignable_users(
            user=current_user,
            project=current_project,
        )
        .filter(pk__in=recipient_ids)
        .values_list("pk", flat=True)
    )

    if recipient_ids != current_allowed_ids:

        raise ValidationError(
            {
                "participants": (
                    "One or more participants "
                    "are no longer available."
                ),
            },
        )

    return chat


# ==========================================================
# MESSAGE SERVICES
# ==========================================================


@transaction.atomic
def send_message(user, chat, content):
    """Creates a message in an authorized conversation."""

    current_user = _get_current_user(user)

    current_chat = _get_current_chat(
        user=current_user,
        chat=chat,
    )

    current_user = _get_current_user(current_user)

    # ------------------------------------------------------
    # AUTHORIZATION
    # ------------------------------------------------------

    if not can_send_message(
        user=current_user,
        chat=current_chat,
    ):

        raise PermissionDenied(
            "You cannot send messages "
            "to this conversation."
        )

    # ------------------------------------------------------
    # CONTENT VALIDATION
    # ------------------------------------------------------

    if not isinstance(content, str):

        raise ValidationError(
            {
                "content": (
                    "Invalid message content."
                ),
            },
        )

    content = content.strip()

    if not content:

        raise ValidationError(
            {
                "content": (
                    "The message cannot be empty."
                ),
            },
        )

    if len(content) > MAX_MESSAGE_LENGTH:

        raise ValidationError(
            {
                "content": (
                    f"The message cannot exceed "
                    f"{MAX_MESSAGE_LENGTH} characters."
                ),
            },
        )

    # ------------------------------------------------------
    # MESSAGE PERSISTENCE
    # ------------------------------------------------------

    message = Message(
        chat=current_chat,
        sender=current_user,
        content=content,
    )

    message.full_clean()

    message.save(
        force_insert=True,
    )

    return message


# ==========================================================
# MESSAGE READ SERVICES
# ==========================================================


def get_unread_messages(user, chat=None):
    """Returns accessible messages not yet read by the user."""

    if not isinstance(user, User) or not is_active_authenticated_user(user):

        return Message.objects.none()

    if user.pk is None or user._state.adding:

        return Message.objects.none()

    # ------------------------------------------------------
    # CURRENT USER CREDENTIAL VALIDATION
    # ------------------------------------------------------

    try:

        current_user = _get_current_user(user)

    except PermissionDenied:

        return Message.objects.none()

    # ------------------------------------------------------
    # AUTHORIZED MESSAGE RETRIEVAL
    # ------------------------------------------------------

    queryset = get_accessible_messages(
        user=current_user,
        queryset=Message.objects.all(),
    )

    if chat is not None:

        if not isinstance(chat, Chat) or chat.pk is None or chat._state.adding:

            return queryset.none()

        queryset = queryset.filter(
            chat_id=chat.pk,
        )

    return queryset.exclude(
        sender_id=current_user.pk,
    ).exclude(
        read_receipts__user_id=current_user.pk,
    )


# ==========================================================
# INDIVIDUAL READ RECEIPT
# ==========================================================


@transaction.atomic
def mark_message_as_read(user, message):
    """Registers an individual message read receipt."""

    current_user = _get_current_user(user)

    current_message = _get_current_message(
        user=current_user,
        message=message,
    )

    current_chat = _get_current_chat(
        user=current_user,
        chat=current_message.chat,
    )

    current_user = _get_current_user(current_user)

    # ------------------------------------------------------
    # AUTHORIZATION
    # ------------------------------------------------------

    current_message = _get_current_message(
        user=current_user,
        message=current_message,
    )

    if (
        current_message.chat_id != current_chat.pk
        or not can_read_message(
            user=current_user,
            message=current_message,
        )
    ):

        raise PermissionDenied(
            "You cannot access this message."
        )

    # ------------------------------------------------------
    # SELF-READ PROTECTION
    # ------------------------------------------------------

    if current_message.sender_id == current_user.pk:

        return None

    # ------------------------------------------------------
    # EXISTING READ RECEIPT
    # ------------------------------------------------------

    existing_receipt = (
        MessageRead.objects.filter(
            message=current_message,
            user=current_user,
        ).first()
    )

    if existing_receipt is not None:

        if existing_receipt.read_at < current_message.timestamp:
            raise ValidationError("The read date cannot precede the message timestamp.")

        return existing_receipt

    # ------------------------------------------------------
    # CHRONOLOGICAL VALIDATION
    # ------------------------------------------------------

    if current_message.timestamp > timezone.now():

        raise ValidationError(
            "A message cannot be read "
            "before it was sent."
        )

    # ------------------------------------------------------
    # NEW READ RECEIPT
    # ------------------------------------------------------

    receipt = MessageRead(
        message=current_message,
        user=current_user,
    )

    try:

        with transaction.atomic():

            receipt.full_clean()

            receipt.save(
                force_insert=True,
            )

            if receipt.read_at < current_message.timestamp:

                raise ValidationError(
                    "The read date cannot precede "
                    "the message timestamp."
                )

    except IntegrityError:

        current_user = _get_current_user(current_user)
        current_message = _get_current_message(
            user=current_user,
            message=current_message,
        )
        if (
            current_message.chat_id != current_chat.pk
            or not can_read_message(user=current_user, message=current_message)
        ):
            raise PermissionDenied("You cannot access this message.")

        if current_message.sender_id == current_user.pk:
            raise

        existing_receipt = (
            MessageRead.objects.filter(
                message=current_message,
                user=current_user,
            ).first()
        )

        if existing_receipt is None:

            raise

        if existing_receipt.read_at < current_message.timestamp:
            raise ValidationError("The read date cannot precede the message timestamp.")

        return existing_receipt

    return receipt


# ==========================================================
# BULK CHAT READ RECEIPTS
# ==========================================================


@transaction.atomic
def mark_chat_as_read(user, chat, *, message_ids):
    """Registers receipts for explicitly selected unread chat messages."""

    current_user = _get_current_user(user)

    current_chat = _get_current_chat(
        user=current_user,
        chat=chat,
    )

    current_user = _get_current_user(current_user)

    # ------------------------------------------------------
    # AUTHORIZATION
    # ------------------------------------------------------

    if not can_send_message(
        user=current_user,
        chat=current_chat,
    ):

        raise PermissionDenied(
            "You cannot access this conversation."
        )

    # ------------------------------------------------------
    # MESSAGE IDENTIFIERS VALIDATION
    # ------------------------------------------------------

    if not isinstance(message_ids, (list, tuple)):

        raise ValidationError(
            "Message identifiers must be provided "
            "as a list or tuple."
        )

    if len(message_ids) > READ_RECEIPT_BATCH_SIZE:

        raise ValidationError(
            "Too many message identifiers."
        )

    if any(
        type(message_id) is not int
        or message_id <= 0
        or message_id > 9223372036854775807
        for message_id in message_ids
    ):

        raise ValidationError(
            "Invalid message identifiers."
        )

    message_ids = tuple(dict.fromkeys(message_ids))

    if not message_ids:

        return

    # ------------------------------------------------------
    # AUTHORIZED UNREAD MESSAGES
    # ------------------------------------------------------

    unread_messages = list(
        get_unread_messages(
            user=current_user,
            chat=current_chat,
        )
        .filter(
            pk__in=message_ids,
        )
        .values_list(
            "pk",
            "timestamp",
        )
    )

    if not unread_messages:

        return

    # ------------------------------------------------------
    # CHRONOLOGICAL VALIDATION
    # ------------------------------------------------------

    now = timezone.now()

    if any(
        timestamp > now
        for _, timestamp in unread_messages
    ):

        raise ValidationError(
            "A message cannot be read "
            "before it was sent."
        )

    # ------------------------------------------------------
    # BULK READ RECEIPT PREPARATION
    # ------------------------------------------------------

    receipts = [
        MessageRead(
            message_id=message_id,
            user=current_user,
        )
        for message_id, _ in unread_messages
    ]

    # ------------------------------------------------------
    # FINAL AUTHORIZATION
    # ------------------------------------------------------

    current_user = _get_current_user(current_user)

    if not can_send_message(
        user=current_user,
        chat=current_chat,
    ):

        raise PermissionDenied(
            "You cannot access this conversation."
        )

    # ------------------------------------------------------
    # BULK PERSISTENCE
    # ------------------------------------------------------

    # The project/chat locks serialize cooperating writers. Do not
    # silently ignore unrelated integrity errors during bulk insertion.
    for offset in range(0, len(receipts), READ_RECEIPT_BATCH_SIZE):
        batch = receipts[offset:offset + READ_RECEIPT_BATCH_SIZE]
        MessageRead.objects.bulk_create(batch, batch_size=READ_RECEIPT_BATCH_SIZE)

        expected = {
            message_id: timestamp
            for message_id, timestamp in unread_messages[
                offset:offset + READ_RECEIPT_BATCH_SIZE
            ]
        }
        persisted = dict(
            MessageRead.objects.filter(
                user=current_user,
                message_id__in=expected,
            ).values_list("message_id", "read_at")
        )
        if persisted.keys() != expected.keys():
            raise ValidationError("One or more read receipts could not be saved correctly.")
        if any(persisted[pk] < timestamp for pk, timestamp in expected.items()):
            raise ValidationError("The read date cannot precede the message timestamp.")