from django.db.models.signals import post_migrate
from django.dispatch import receiver
from .models import Role


@receiver(post_migrate)
def create_default_roles(sender, **kwargs):

    default_roles = [
        {
            "code": "MANAGER",
            "name": "Manager",
            "description": "Project Manager"
        }
    ]

    for role_data in default_roles:
        Role.objects.get_or_create(
            code=role_data["code"],
            defaults={
                "name": role_data["name"],
                "description": role_data["description"],
                "is_active": True
            }
        )