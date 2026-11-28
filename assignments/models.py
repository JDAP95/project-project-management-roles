from django.conf import settings

from django.core.exceptions import ValidationError

from django.db import models, router

from projects.models import Project
from roles.models import Role


# ==========================================================
# ASSIGNMENT MODEL
# ==========================================================


class Assignment(models.Model):

    # ======================================================
    # RELATIONSHIPS
    # ======================================================

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="assignments",
    )

    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="assignments",
    )

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="assignments",
    )

    # ======================================================
    # AUDIT INFORMATION
    # ======================================================

    created_at = models.DateTimeField(
        auto_now_add=True,
    )

    updated_at = models.DateTimeField(
        auto_now=True,
    )

    # ======================================================
    # DATABASE CONSTRAINTS
    # ======================================================

    class Meta:

        constraints = [

            models.UniqueConstraint(
                fields=["user", "project"],
                name="unique_user_project_assignment",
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
                    "user_id",
                    "project_id",
                    "role_id",
                    "role__code",
                )
                .first()
            )

        is_creation = original is None

        # --------------------------------------------------
        # RELATED OBJECTS
        # --------------------------------------------------

        user = (
            UserModel.objects.using(database)
            .filter(pk=self.user_id)
            .first()
        )

        role = (
            Role.objects.using(database)
            .filter(pk=self.role_id)
            .first()
        )

        project = (
            Project.objects.using(database)
            .filter(pk=self.project_id)
            .first()
        )

        if user is None:

            errors["user"] = (
                "A valid user is required."
            )

        if role is None:

            errors["role"] = (
                "A valid role is required."
            )

        if project is None:

            errors["project"] = (
                "A valid project is required."
            )

        if errors:

            raise ValidationError(errors)

        # --------------------------------------------------
        # ASSIGNMENT IMMUTABILITY
        # --------------------------------------------------

        if original is not None:

            if self.user_id != original["user_id"]:

                errors["user"] = (
                    "The assigned user cannot be modified."
                )

            if self.project_id != original["project_id"]:

                errors["project"] = (
                    "The assigned project cannot be modified."
                )

            if (
                original["role__code"].strip().upper()
                == Role.MANAGER_CODE
                and self.role_id != original["role_id"]
            ):

                errors["role"] = (
                    "The MANAGER assignment cannot be modified."
                )

        # --------------------------------------------------
        # PROJECT OWNERSHIP
        # --------------------------------------------------

        is_project_owner = (
            self.user_id == project.created_by_id
        )

        is_manager_role = role.is_reserved

        if is_project_owner:

            if not is_manager_role:

                errors["role"] = (
                    "The project owner must have "
                    "the MANAGER role."
                )

            if not (
                user.is_superuser
                or user.account_type
                == UserModel.AccountType.MANAGER
            ):

                errors["user"] = (
                    "The project owner must be "
                    "a manager or superuser."
                )

        else:

            if is_manager_role:

                errors["role"] = (
                    "The MANAGER role is reserved "
                    "for the project owner."
                )

            if (
                user.account_type
                != UserModel.AccountType.MEMBER
                or user.is_superuser
                or user.is_staff
            ):

                errors["user"] = (
                    "Only regular member accounts "
                    "can be assigned as project members."
                )

        # --------------------------------------------------
        # ACTIVE USER VALIDATION
        # --------------------------------------------------

        if is_creation and not user.is_active:

            errors["user"] = (
                "Inactive users cannot be assigned "
                "to projects."
            )

        # --------------------------------------------------
        # ACTIVE ROLE VALIDATION
        # --------------------------------------------------

        role_changed = (
            original is not None
            and self.role_id != original["role_id"]
        )

        if (
            is_creation
            or role_changed
            or is_manager_role
        ) and not role.is_active:

            errors["role"] = (
                "An active role is required."
            )

        # --------------------------------------------------
        # VALIDATION RESULT
        # --------------------------------------------------

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # DELETION VALIDATION
    # ======================================================

    def validate_deletion(self, using=None):

        from tasks.models import Task

        database = using or router.db_for_write(
            type(self),
            instance=self,
        )

        original = (
            type(self).objects.using(database)
            .filter(pk=self.pk)
            .values(
                "user_id",
                "project_id",
                "project__created_by_id",
                "role__code",
            )
            .first()
        )

        if original is None:

            return

        # --------------------------------------------------
        # PROTECT PROJECT OWNER
        # --------------------------------------------------

        if (
            original["user_id"]
            == original["project__created_by_id"]
            or original["role__code"].strip().upper()
            == Role.MANAGER_CODE
        ):

            raise ValidationError(
                "The project owner assignment "
                "cannot be deleted."
            )

        # --------------------------------------------------
        # PROTECT ASSIGNED TASKS
        # --------------------------------------------------

        has_assigned_tasks = (
            Task.objects.using(database)
            .filter(
                project_id=original["project_id"],
                assigned_to_id=original["user_id"],
            )
            .exists()
        )

        if has_assigned_tasks:

            raise ValidationError(
                "The assignment cannot be deleted "
                "while the user has assigned tasks "
                "in this project."
            )

    # ======================================================
    # CONTROLLED INSTANCE DELETION
    # ======================================================

    def delete(self, using=None, keep_parents=False):

        database = using or router.db_for_write(
            type(self),
            instance=self,
        )

        self.validate_deletion(using=database)

        return super().delete(
            using=database,
            keep_parents=keep_parents,
        )

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return (
            f"{self.user} → "
            f"{self.role} ({self.project})"
        )