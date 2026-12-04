from django import forms

from django.contrib.auth import get_user_model

from django.core.exceptions import (
    PermissionDenied,
    ValidationError,
    NON_FIELD_ERRORS,
)

from core.permissions import (
    can_create_private_chat,
    get_chat_assignable_users,
    can_send_message,
)

from .models import Chat, Message
from .services import READ_RECEIPT_BATCH_SIZE


User = get_user_model()


# ==========================================================
# MESSAGING MODEL VALIDATION MIXIN
# ==========================================================


class MessagingModelValidationMixin:

    # ======================================================
    # MODEL VALIDATION ERRORS
    # ======================================================

    def _update_errors(self, errors):

        if hasattr(errors, "error_dict"):

            mapped_errors = {}

            for field, field_errors in errors.error_dict.items():

                target_field = (
                    field
                    if field in self.fields
                    and not self.fields[field].disabled
                    else NON_FIELD_ERRORS
                )

                mapped_errors.setdefault(
                    target_field,
                    [],
                ).extend(field_errors)

            errors = ValidationError(
                mapped_errors,
            )

        super()._update_errors(errors)


# ==========================================================
# PRIVATE CHAT FORM
# ==========================================================


class PrivateChatForm(
    MessagingModelValidationMixin,
    forms.ModelForm,
):
    """Form for creating private project conversations."""

    # ======================================================
    # PARTICIPANTS FIELD
    # ======================================================

    participants = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=True,
        label="Participants",
        help_text="Select at least one project member.",
    )

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    class Meta:

        model = Chat

        fields = (
            "name",
            "participants",
        )

        widgets = {

            "name": forms.TextInput(
                attrs={
                    "placeholder": (
                        "Optional conversation name"
                    ),
                },
            ),
        }

    # ======================================================
    # INITIALIZATION
    # ======================================================

    def __init__(self, *args, **kwargs):

        self.user = kwargs.pop("user")

        self.project = kwargs.pop("project")

        super().__init__(*args, **kwargs)

        # --------------------------------------------------
        # CREATION-ONLY FORM
        # --------------------------------------------------

        if not self.instance._state.adding:

            raise ValueError(
                "PrivateChatForm can only be used "
                "to create new conversations."
            )

        # --------------------------------------------------
        # PROJECT AUTHORIZATION
        # --------------------------------------------------

        if not can_create_private_chat(
            user=self.user,
            project=self.project,
        ):

            raise PermissionDenied(
                "You are not allowed to create "
                "a private chat in this project."
            )

        # --------------------------------------------------
        # PROTECTED MODEL FIELDS
        # --------------------------------------------------

        self.instance.project = self.project

        self.instance.is_private = True

        # --------------------------------------------------
        # AUTHORIZED PARTICIPANTS
        # --------------------------------------------------

        self.fields["participants"].queryset = (
            get_chat_assignable_users(
                user=self.user,
                project=self.project,
            )
            .exclude(pk=self.user.pk)
            .distinct()
            .order_by("username")
        )

    # ======================================================
    # PARTICIPANTS VALIDATION
    # ======================================================

    def clean_participants(self):

        participants = self.cleaned_data[
            "participants"
        ]

        if not participants.exists():

            raise forms.ValidationError(
                "Select at least one participant."
            )

        if participants.filter(
            pk=self.user.pk,
        ).exists():

            raise forms.ValidationError(
                "You are automatically included "
                "in the conversation."
            )

        allowed_users = get_chat_assignable_users(
            user=self.user,
            project=self.project,
        )

        if participants.exclude(
            pk__in=allowed_users.values("pk"),
        ).exists():

            raise forms.ValidationError(
                "One or more participants "
                "are no longer available."
            )

        return participants

    # ======================================================
    # FORM AUTHORIZATION
    # ======================================================

    def clean(self):

        cleaned_data = super().clean()

        if not can_create_private_chat(
            user=self.user,
            project=self.project,
        ):

            raise forms.ValidationError(
                "You are not allowed to create "
                "a private chat in this project."
            )

        return cleaned_data

    # ======================================================
    # SERVICE-ONLY PERSISTENCE
    # ======================================================

    def save(self, commit=True):

        raise NotImplementedError(
            "Private chats must be created through "
            "the create_private_chat service."
        )


# ==========================================================
# MESSAGE FORM
# ==========================================================


class MessageForm(
    MessagingModelValidationMixin,
    forms.ModelForm,
):
    """Form for sending messages to authorized conversations."""

    MAX_CONTENT_LENGTH = Message.MAX_CONTENT_LENGTH

    # ======================================================
    # CONTENT FIELD
    # ======================================================

    content = forms.CharField(
        label="Message",
        required=True,
        max_length=MAX_CONTENT_LENGTH,
        strip=True,
        widget=forms.Textarea(
            attrs={
                "rows": 3,
                "placeholder": "Write a message...",
                "maxlength": MAX_CONTENT_LENGTH,
            },
        ),
    )

    # ======================================================
    # FORM CONFIGURATION
    # ======================================================

    class Meta:

        model = Message

        fields = (
            "content",
        )

    # ======================================================
    # INITIALIZATION
    # ======================================================

    def __init__(self, *args, **kwargs):

        self.user = kwargs.pop("user")

        self.chat = kwargs.pop("chat")

        super().__init__(*args, **kwargs)

        # --------------------------------------------------
        # CREATION-ONLY FORM
        # --------------------------------------------------

        if not self.instance._state.adding:

            raise ValueError(
                "MessageForm can only be used "
                "to create new messages."
            )

        # --------------------------------------------------
        # CHAT AUTHORIZATION
        # --------------------------------------------------

        if not can_send_message(
            user=self.user,
            chat=self.chat,
        ):

            raise PermissionDenied(
                "You are not allowed to send messages "
                "to this conversation."
            )

        # --------------------------------------------------
        # PROTECTED MODEL FIELDS
        # --------------------------------------------------

        self.instance.chat = self.chat

        self.instance.sender = self.user

    # ======================================================
    # FORM AUTHORIZATION
    # ======================================================

    def clean(self):

        cleaned_data = super().clean()

        if not can_send_message(
            user=self.user,
            chat=self.chat,
        ):

            raise forms.ValidationError(
                "You are not allowed to send messages "
                "to this conversation."
            )

        return cleaned_data

    # ======================================================
    # SERVICE-ONLY PERSISTENCE
    # ======================================================

    def save(self, commit=True):

        raise NotImplementedError(
            "Messages must be created through "
            "the send_message service."
        )



# ==========================================================
# CHAT READ RECEIPT FORM
# ==========================================================


class ChatReadReceiptForm(forms.Form):
    """Validates message identifiers for bulk read receipts."""

    message_ids = forms.JSONField(
        required=True,
    )

    # ======================================================
    # MESSAGE IDENTIFIERS VALIDATION
    # ======================================================

    def clean_message_ids(self):

        message_ids = self.cleaned_data["message_ids"]

        if not isinstance(message_ids, list):

            raise forms.ValidationError(
                "Message identifiers must be provided "
                "as a list."
            )

        if len(message_ids) > READ_RECEIPT_BATCH_SIZE:

            raise forms.ValidationError(
                "Too many message identifiers."
            )

        normalized_ids = []

        for message_id in message_ids:

            if (
                not isinstance(message_id, str)
                or not message_id.isascii()
                or not message_id.isdecimal()
                or len(message_id) > 19
            ):

                raise forms.ValidationError(
                    "Invalid message identifiers."
                )

            normalized_id = int(message_id)

            if (
                normalized_id <= 0
                or normalized_id > 9223372036854775807
            ):

                raise forms.ValidationError(
                    "Invalid message identifiers."
                )

            normalized_ids.append(normalized_id)

        return list(dict.fromkeys(normalized_ids))
