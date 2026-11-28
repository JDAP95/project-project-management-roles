from django.conf import settings

from django.core.exceptions import ValidationError

from django.db import models, router

from django.db.models import Q, F

from django.db.models.functions import Trim, Length

from django.db.models.lookups import LessThanOrEqual

from projects.models import Project


# ==========================================================
# CHAT MODEL
# ==========================================================


class Chat(models.Model):

    # ======================================================
    # CHAT INFORMATION
    # ======================================================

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

    # ======================================================
    # DATABASE CONFIGURATION
    # ======================================================

    class Meta:

        ordering = [
            "-created_at",
        ]

        constraints = [

            models.UniqueConstraint(
                fields=["project"],
                condition=Q(is_private=False),
                name="unique_public_chat_per_project",
            ),

            models.CheckConstraint(
                condition=Q(
                    name=Trim(F("name")),
                ),
                name="chat_name_normalized",
            ),
        ]

    # ======================================================
    # FIELD NORMALIZATION
    # ======================================================

    def normalize_fields(self):

        if isinstance(self.name, str):

            self.name = self.name.strip()

    def full_clean(
        self,
        exclude=None,
        validate_unique=True,
        validate_constraints=True,
    ):

        self.normalize_fields()

        return super().full_clean(
            exclude=exclude,
            validate_unique=validate_unique,
            validate_constraints=validate_constraints,
        )

    # ======================================================
    # BUSINESS RULE VALIDATION
    # ======================================================

    def clean(self):

        super().clean()

        self.normalize_fields()

        errors = {}

        database = router.db_for_write(
            type(self),
            instance=self,
        )

        # --------------------------------------------------
        # PROJECT VALIDATION
        # --------------------------------------------------

        if not Project.objects.using(database).filter(
            pk=self.project_id,
        ).exists():

            errors["project"] = (
                "A valid project is required."
            )

        # --------------------------------------------------
        # IMMUTABLE FIELDS
        # --------------------------------------------------

        if self.pk is not None:

            original = (
                type(self).objects.using(database)
                .filter(pk=self.pk)
                .values(
                    "project_id",
                    "is_private",
                )
                .first()
            )

            if original is not None:

                if (
                    self.project_id
                    != original["project_id"]
                ):

                    errors["project"] = (
                        "The chat project cannot be modified."
                    )

                if (
                    self.is_private
                    != original["is_private"]
                ):

                    errors["is_private"] = (
                        "The chat type cannot be modified."
                    )

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # PUBLIC CHAT DELETION PROTECTION
    # ======================================================

    def validate_deletion(self, using=None):

        database = using or router.db_for_write(
            type(self),
            instance=self,
        )

        is_public = (
            type(self).objects.using(database)
            .filter(
                pk=self.pk,
                is_private=False,
            )
            .exists()
        )

        if is_public:

            raise ValidationError(
                "The public project chat "
                "cannot be deleted individually."
            )

    def delete(self, using=None, keep_parents=False):

        database = using or router.db_for_write(
            type(self),
            instance=self,
        )

        self.validate_deletion(
            using=database,
        )

        return super().delete(
            using=database,
            keep_parents=keep_parents,
        )

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        if self.is_private:

            return (
                f"{self.name or 'Private Chat'} "
                f"({self.pk}) - {self.project.name}"
            )

        return f"Public - {self.project.name}"


# ==========================================================
# MESSAGE MODEL
# ==========================================================


class Message(models.Model):

    MAX_CONTENT_LENGTH = 5000

    # ======================================================
    # MESSAGE INFORMATION
    # ======================================================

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

    content = models.TextField(
        max_length=MAX_CONTENT_LENGTH,
    )

    timestamp = models.DateTimeField(
        auto_now_add=True,
    )

    # ======================================================
    # DATABASE CONFIGURATION
    # ======================================================

    class Meta:

        ordering = [
            "timestamp",
            "pk",
        ]

        indexes = [

            models.Index(
                fields=[
                    "chat",
                    "timestamp",
                ],
                name="msg_chat_timestamp_idx",
            ),
        ]

        constraints = [

            models.CheckConstraint(
                condition=~Q(content=""),
                name="message_content_not_empty",
            ),

            models.CheckConstraint(
                condition=Q(
                    content=Trim(F("content")),
                ),
                name="message_content_normalized",
            ),

            models.CheckConstraint(
                condition=LessThanOrEqual(
                    Length("content"),
                    5000,
                ),
                name="message_content_max_length",
            ),
        ]

    # ======================================================
    # FIELD NORMALIZATION
    # ======================================================

    def normalize_fields(self):

        if isinstance(self.content, str):

            self.content = self.content.strip()

    def full_clean(
        self,
        exclude=None,
        validate_unique=True,
        validate_constraints=True,
    ):

        self.normalize_fields()

        return super().full_clean(
            exclude=exclude,
            validate_unique=validate_unique,
            validate_constraints=validate_constraints,
        )

    # ======================================================
    # BUSINESS RULE VALIDATION
    # ======================================================

    def clean(self):

        super().clean()

        self.normalize_fields()

        errors = {}

        database = router.db_for_write(
            type(self),
            instance=self,
        )

        UserModel = (
            self._meta
            .get_field("sender")
            .remote_field.model
        )

        # --------------------------------------------------
        # CONTENT VALIDATION
        # --------------------------------------------------

        if not isinstance(self.content, str):

            errors["content"] = (
                "The message content must be text."
            )

        elif not self.content:

            errors["content"] = (
                "The message cannot be empty."
            )

        elif len(self.content) > self.MAX_CONTENT_LENGTH:

            errors["content"] = (
                f"The message cannot exceed "
                f"{self.MAX_CONTENT_LENGTH} characters."
            )

        # --------------------------------------------------
        # CURRENT DATABASE STATE
        # --------------------------------------------------

        original = None

        if self.pk is not None:

            original = (
                type(self).objects.using(database)
                .filter(pk=self.pk)
                .values(
                    "chat_id",
                    "sender_id",
                    "content",
                    "timestamp",
                )
                .first()
            )

        is_creation = original is None

        # --------------------------------------------------
        # IMMUTABLE MESSAGE VALIDATION
        # --------------------------------------------------

        if original is not None:

            immutable_fields = (
                "chat_id",
                "sender_id",
                "content",
                "timestamp",
            )

            for field in immutable_fields:

                if getattr(self, field) != original[field]:

                    target_field = (
                        field.removesuffix("_id")
                    )

                    errors[target_field] = (
                        "Sent messages cannot be modified."
                    )

        # --------------------------------------------------
        # NEW MESSAGE AUTHORIZATION
        # --------------------------------------------------

        if is_creation:

            from core.permissions import can_send_message

            chat = (
                Chat.objects.using(database)
                .filter(pk=self.chat_id)
                .first()
            )

            sender = (
                UserModel.objects.using(database)
                .filter(pk=self.sender_id)
                .first()
            )

            if chat is None:

                errors["chat"] = (
                    "A valid chat is required."
                )

            if sender is None:

                errors["sender"] = (
                    "A valid message sender is required."
                )

            elif not sender.is_active:

                errors["sender"] = (
                    "The message sender must be active."
                )

            elif chat is not None:

                if not can_send_message(
                    user=sender,
                    chat=chat,
                ):

                    errors["sender"] = (
                        "The sender is not allowed "
                        "to send messages to this chat."
                    )

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return (
            f"{self.sender.username}: "
            f"{self.content[:20]}"
        )


# ==========================================================
# MESSAGE READ MODEL
# ==========================================================


class MessageRead(models.Model):

    # ======================================================
    # READ RECEIPT INFORMATION
    # ======================================================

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

    # ======================================================
    # DATABASE CONFIGURATION
    # ======================================================

    class Meta:

        ordering = [
            "-read_at",
        ]

        constraints = [

            models.UniqueConstraint(
                fields=[
                    "message",
                    "user",
                ],
                name="unique_message_read_per_user",
            ),
        ]

    # ======================================================
    # BUSINESS RULE VALIDATION
    # ======================================================

    def clean(self):

        super().clean()

        errors = {}

        database = router.db_for_write(
            type(self),
            instance=self,
        )

        UserModel = (
            self._meta
            .get_field("user")
            .remote_field.model
        )

        # --------------------------------------------------
        # CURRENT DATABASE STATE
        # --------------------------------------------------

        original = None

        if self.pk is not None:

            original = (
                type(self).objects.using(database)
                .filter(pk=self.pk)
                .values(
                    "message_id",
                    "user_id",
                    "read_at",
                )
                .first()
            )

        is_creation = original is None

        # --------------------------------------------------
        # IMMUTABLE READ RECEIPT
        # --------------------------------------------------

        if original is not None:

            immutable_fields = (
                "message_id",
                "user_id",
                "read_at",
            )

            for field in immutable_fields:

                if getattr(self, field) != original[field]:

                    target_field = (
                        field.removesuffix("_id")
                    )

                    errors[target_field] = (
                        "Read receipts cannot be modified."
                    )

        # --------------------------------------------------
        # NEW READ RECEIPT VALIDATION
        # --------------------------------------------------

        if is_creation:

            from core.permissions import can_read_message

            message = (
                Message.objects.using(database)
                .select_related("chat")
                .filter(pk=self.message_id)
                .first()
            )

            user = (
                UserModel.objects.using(database)
                .filter(pk=self.user_id)
                .first()
            )

            if message is None:

                errors["message"] = (
                    "A valid message is required."
                )

            if user is None:

                errors["user"] = (
                    "A valid user is required."
                )

            elif not user.is_active:

                errors["user"] = (
                    "The reader must be active."
                )

            elif message is not None:

                if user.pk == message.sender_id:

                    errors["user"] = (
                        "Users cannot create read receipts "
                        "for their own messages."
                    )

                elif not can_read_message(
                    user=user,
                    message=message,
                ):

                    errors["user"] = (
                        "The user is not allowed "
                        "to read this message."
                    )

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return (
            f"Message {self.message_id} "
            f"read by {self.user.username}"
        )