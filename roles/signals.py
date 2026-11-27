from django.db.models.signals import post_migrate
from django.dispatch import receiver

from .models import Role


@receiver(
    post_migrate,
    dispatch_uid="roles.create_default_roles",
)
def create_default_roles(sender, using, **kwargs):

    if sender.label != "roles":
        return

    default_roles = [
        {
            "code": Role.MANAGER_CODE,
            "name": "Manager",
            "description": "Project Manager",
            "is_active": True,
        },
    ]

    for role_data in default_roles:

        Role.objects.using(using).get_or_create(
            code=role_data["code"],
            defaults={
                "name": role_data["name"],
                "description": role_data["description"],
                "is_active": role_data["is_active"],
            },
        )