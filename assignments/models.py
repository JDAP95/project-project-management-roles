from django.db import models
from django.conf import settings
from projects.models import Project
from roles.models import Role


User = settings.AUTH_USER_MODEL


class Assignment(models.Model):

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="assignments")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="assignments")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="assignments")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "project"],
                name="unique_user_project_assignment",
            ),
        ]

    def __str__(self):
        return f"{self.user} → {self.role} ({self.project})"