from django.db import models
from django.contrib.auth import get_user_model
from projects.models import Project

User = get_user_model()

class Chat(models.Model):
    project = models.ForeignKey(Project, related_name="chats", on_delete=models.CASCADE)
    name = models.CharField(max_length=255, blank=True)
    is_private = models.BooleanField(default=False)
    participants = models.ManyToManyField(User, related_name="project_chats")
    created_at = models.DateTimeField(auto_now_add=True)

    # class Meta:
    #     constraints = [
    #         models.UniqueConstraint(
    #             fields=["project", "is_private"],
    #             condition=models.Q(is_private=False),
    #             name="unique_public_chat_per_project"
    #         )
    #     ]

    def __str__(self):
        if self.is_private:
            return f"Private ({self.id}) - {self.project.name}"
        return f"Public - {self.project.name}"
    

class Message(models.Model):
    chat = models.ForeignKey(Chat, related_name="messages", on_delete=models.CASCADE)
    sender = models.ForeignKey(User, on_delete=models.CASCADE)
    content = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    read = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.sender.username}: {self.content[:20]}"