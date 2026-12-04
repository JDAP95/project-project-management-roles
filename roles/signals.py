from django.core.exceptions import ImproperlyConfigured

from django.db import router, transaction

from django.db.models.signals import post_migrate

from django.dispatch import receiver

from .models import Role
from django.apps import apps as global_apps


# ==========================================================
# DEFAULT SYSTEM ROLES
# ==========================================================


@receiver(
    post_migrate,
    dispatch_uid="roles.create_default_roles",
)
def create_default_roles(sender, using, apps=None, **kwargs):
    if apps is None:
        apps = global_apps

    # ======================================================
    # APPLICATION VALIDATION
    # ======================================================

    if sender.label != "roles":

        return

    # ======================================================
    # HISTORICAL MODEL
    # ======================================================

    HistoricalRole = apps.get_model(
        "roles",
        "Role",
    )

    # ======================================================
    # DATABASE ROUTING
    # ======================================================

    if not router.allow_migrate_model(
        using,
        HistoricalRole,
    ):

        return

    # ======================================================
    # SYSTEM ROLE CONFIGURATION
    # ======================================================

    default_roles = [
        {
            "code": Role.MANAGER_CODE,
            "name": "Manager",
            "description": "Project Manager",
            "is_active": True,
        },
    ]

    # ======================================================
    # SYSTEM ROLE PERSISTENCE
    # ======================================================

    with transaction.atomic(using=using):

        for role_data in default_roles:

            role, created = (
                HistoricalRole.objects.using(using)
                .get_or_create(
                    code=role_data["code"],
                    defaults={
                        "name": role_data["name"],
                        "description": role_data["description"],
                        "is_active": role_data["is_active"],
                    },
                )
            )

            # ==============================================
            # SYSTEM ROLE INTEGRITY
            # ==============================================

            if (
                role.code != role_data["code"]
                or not role.is_active
            ):

                raise ImproperlyConfigured(
                    f"The {role_data['code']} system role "
                    f"is inconsistent in database '{using}'."
                )