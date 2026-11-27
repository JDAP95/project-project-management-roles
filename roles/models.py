from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Role(models.Model):

    MANAGER_CODE = "MANAGER"

    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=50)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    ~Q(code__iexact="MANAGER")
                    | Q(code="MANAGER", is_active=True)
                ),
                name="role_manager_must_be_active",
            ),
        ]

    @property
    def is_reserved(self):
        return self.code.strip().upper() == self.MANAGER_CODE

    def clean(self):
        super().clean()

        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        self.description = self.description.strip()

        if not self.code:
            raise ValidationError({
                "code": "The role code cannot be empty."
            })

        if not self.name:
            raise ValidationError({
                "name": "The role name cannot be empty."
            })

        if self.is_reserved and not self.is_active:
            raise ValidationError({
                "is_active": "The MANAGER system role must remain active."
            })

        if self.pk:
            original = Role.objects.filter(pk=self.pk).first()

            if original is not None:

                if original.is_reserved:
                    if (
                        self.code != original.code
                        or self.name != original.name
                        or self.description != original.description
                        or self.is_active != original.is_active
                    ):
                        raise ValidationError(
                            "The MANAGER system role cannot be modified."
                        )

                elif self.is_reserved:
                    raise ValidationError({
                        "code": "MANAGER is a reserved system role."
                    })

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.is_reserved:
            raise ValidationError(
                "The MANAGER system role cannot be deleted."
            )

        return super().delete(*args, **kwargs)

    def __str__(self):
        return self.name