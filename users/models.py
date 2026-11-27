from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):

    class AccountType(models.TextChoices):
        MANAGER = "manager", "Manager"
        MEMBER = "member", "Member"

    account_type = models.CharField(max_length=10, choices=AccountType.choices, default=AccountType.MEMBER)
    created_by = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="created_users")

    job_title = models.CharField(max_length=50, blank=True)
    timezone = models.CharField(max_length=30, default="UTC")
    last_activity = models.DateTimeField(null=True, blank=True)
    productivity_score = models.FloatField(default=0.0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.username