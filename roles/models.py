from django.core.exceptions import ValidationError

from django.db import models, router

from django.db.models import Q, F

from django.db.models.functions import (
    Upper,
    Trim,
)


# ==========================================================
# ROLE MODEL
# ==========================================================


class Role(models.Model):

    MANAGER_CODE = "MANAGER"

    # ======================================================
    # ROLE INFORMATION
    # ======================================================

    code = models.CharField(
        max_length=30,
        unique=True,
    )

    name = models.CharField(
        max_length=50,
    )

    description = models.TextField(
        blank=True,
    )

    is_active = models.BooleanField(
        default=True,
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

            models.CheckConstraint(
                condition=(
                    ~Q(code__iexact="MANAGER")
                    | Q(
                        code="MANAGER",
                        is_active=True,
                    )
                ),
                name="role_manager_must_be_active",
            ),

            models.CheckConstraint(
                condition=~Q(code=""),
                name="role_code_not_empty",
            ),

            models.CheckConstraint(
                condition=~Q(name=""),
                name="role_name_not_empty",
            ),

            models.CheckConstraint(
                condition=Q(
                    code=Upper(Trim(F("code"))),
                ),
                name="role_code_normalized",
            ),

            models.CheckConstraint(
                condition=Q(
                    name=Trim(F("name")),
                ),
                name="role_name_normalized",
            ),

            models.UniqueConstraint(
                Upper("code"),
                name="role_code_case_insensitive_unique",
            ),
        ]

    # ======================================================
    # SYSTEM ROLE
    # ======================================================

    @property
    def is_reserved(self):

        return (
            isinstance(self.code, str)
            and self.code.strip().upper()
            == self.MANAGER_CODE
        )

    # ======================================================
    # NORMALIZATION
    # ======================================================

    def normalize_fields(self):

        if isinstance(self.code, str):

            self.code = self.code.strip().upper()

        if isinstance(self.name, str):

            self.name = self.name.strip()

        if isinstance(self.description, str):

            self.description = self.description.strip()

    # ======================================================
    # MODEL VALIDATION
    # ======================================================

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

    def clean(self):

        super().clean()

        self.normalize_fields()

        errors = {}

        if not self.code:

            errors["code"] = (
                "The role code cannot be empty."
            )

        if not self.name:

            errors["name"] = (
                "The role name cannot be empty."
            )

        if self.is_reserved and not self.is_active:

            errors["is_active"] = (
                "The MANAGER system role must remain active."
            )

        if self.pk is not None:

            database = router.db_for_write(
                type(self),
                instance=self,
            )

            original = (
                type(self).objects.using(database)
                .filter(pk=self.pk)
                .first()
            )

            if original is not None:

                if original.is_reserved:

                    if (
                        self.code != original.code
                        or self.name != original.name
                        or self.description
                        != original.description
                        or self.is_active != original.is_active
                    ):

                        errors["__all__"] = (
                            "The MANAGER system role "
                            "cannot be modified."
                        )

                elif self.is_reserved:

                    errors["code"] = (
                        "MANAGER is a reserved system role."
                    )

        if errors:

            raise ValidationError(errors)

    # ======================================================
    # PERSISTENCE
    # ======================================================

    def save(self, *args, **kwargs):

        self.full_clean()

        return super().save(*args, **kwargs)

    # ======================================================
    # DELETION
    # ======================================================

    def delete(self, *args, **kwargs):

        database = (
            kwargs.get("using")
            or router.db_for_write(
                type(self),
                instance=self,
            )
        )

        original = (
            type(self).objects.using(database)
            .filter(pk=self.pk)
            .first()
        )

        if self.is_reserved or (
            original is not None
            and original.is_reserved
        ):

            raise ValidationError(
                "The MANAGER system role cannot be deleted."
            )

        return super().delete(*args, **kwargs)

    # ======================================================
    # STRING REPRESENTATION
    # ======================================================

    def __str__(self):

        return self.name