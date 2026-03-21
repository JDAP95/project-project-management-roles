from django.db.models.signals import post_save
from django.dispatch import receiver
from .models import Chat
from projects.models import Project
from assignments.models import Assignment

@receiver(post_save, sender=Project)
def create_project_chat(sender, instance, created, **kwargs):
    if created:
        Chat.objects.get_or_create(
            project=instance,
            is_private=False,
            defaults={"name": "General"}
        )


@receiver(post_save, sender=Assignment)
def add_user_to_project_chat(sender, instance, created, **kwargs):
    if created:
        chat, _ = Chat.objects.get_or_create(
            project=instance.project,
            is_private=False,
            defaults={"name": "General"}
        )

        chat.participants.add(instance.user)