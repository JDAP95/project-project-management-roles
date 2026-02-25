from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import Task
from projects.utils import update_project_progress


@receiver(post_save, sender=Task)
def update_progress_on_save(sender, instance, **kwargs):
    update_project_progress(instance.project)


@receiver(post_delete, sender=Task)
def update_progress_on_delete(sender, instance, **kwargs):
    update_project_progress(instance.project)