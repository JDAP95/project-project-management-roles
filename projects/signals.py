from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Project
from messaging.models import Chat

@receiver(post_save, sender=Project)
def create_project_chat(sender, instance, created, **kwargs):
    if created:
        Chat.objects.get_or_create(
            project=instance,
            is_private=False,
            defaults={"name": "General"}
        )