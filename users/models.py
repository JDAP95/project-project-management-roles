from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):

    job_title = models.CharField(max_length=50, blank=True)
    timezone = models.CharField(max_length=30, default="UTC")
    last_activity = models.DateTimeField(null=True, blank=True)
    productivity_score = models.FloatField(default=0.0)
    roles = models.ManyToManyField("roles.Role", through="assignments.Assignment", related_name="users")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.username