from django import forms
from django.contrib.auth import get_user_model

from core.permissions import (
    can_create_private_chat,
    get_chat_assignable_users,
    can_send_message,
)

from .models import Chat, Message


User = get_user_model()


# ==========================================================
# PRIVATE CHAT FORM
# ==========================================================


class PrivateChatForm(forms.ModelForm):
    """Form for creating private project conversations."""

    participants = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        required=True,
        label="Participants",
        help_text="Select at least one project member.",
    )

    class Meta:
        model = Chat

        fields = (
            "name",
            "participants",
        )

        widgets = {
            "name": forms.TextInput(
                attrs={
                    "placeholder": "Optional conversation name",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user")
        self.project = kwargs.pop("project")

        super().__init__(*args, **kwargs)

        self.fields["participants"].queryset = (
            get_chat_assignable_users(
                user=self.user,
                project=self.project,
            )
        )

    def clean_name(self):
        return self.cleaned_data["name"].strip()

    def clean_participants(self):
        participants = self.cleaned_data["participants"]

        if not participants.exists():
            raise forms.ValidationError(
                "Select at least one participant."
            )

        allowed_users = get_chat_assignable_users(
            user=self.user,
            project=self.project,
        )

        if participants.exclude(
            pk__in=allowed_users.values("pk")
        ).exists():
            raise forms.ValidationError(
                "One or more participants are not available."
            )

        return participants

    def clean(self):
        cleaned_data = super().clean()

        if not can_create_private_chat(
            user=self.user,
            project=self.project,
        ):
            raise forms.ValidationError(
                "You are not allowed to create a private chat "
                "in this project."
            )

        return cleaned_data


# ==========================================================
# MESSAGE FORM
# ==========================================================


class MessageForm(forms.ModelForm):
    """Form for sending messages to authorized conversations."""

    MAX_CONTENT_LENGTH = 5000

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
            }
        ),
    )

    class Meta:
        model = Message

        fields = (
            "content",
        )

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user")
        self.chat = kwargs.pop("chat")

        super().__init__(*args, **kwargs)

    def clean_content(self):
        content = self.cleaned_data["content"].strip()

        if not content:
            raise forms.ValidationError(
                "The message cannot be empty."
            )

        return content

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