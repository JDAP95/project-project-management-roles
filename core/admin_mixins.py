from django.contrib import admin

from .permissions import is_active_superuser


# ==========================================================
# SUPERUSER ADMIN MIXIN
# ==========================================================


class SuperuserAdminMixin:
    """
    Restricts administrative operations to active superusers
    with staff access.
    """

    def has_admin_access(self, request):

        return (
            is_active_superuser(request.user)
            and request.user.is_staff
        )

    def has_module_permission(self, request):

        return self.has_admin_access(request)

    def has_view_permission(self, request, obj=None):

        return self.has_admin_access(request)

    def has_add_permission(self, request):

        return self.has_admin_access(request)

    def has_change_permission(self, request, obj=None):

        return self.has_admin_access(request)

    def has_delete_permission(self, request, obj=None):

        return self.has_admin_access(request)


# ==========================================================
# NO BULK ACTIONS ADMIN MIXIN
# ==========================================================


class NoBulkActionsAdminMixin:
    """
    Disables all administrative bulk actions.
    """

    def get_actions(self, request):

        return {}


# ==========================================================
# READ ONLY ADMIN MIXIN
# ==========================================================


class ReadOnlyAdminMixin:
    """
    Prevents administrative creation, modification
    and deletion of records.
    """

    def has_add_permission(self, request):

        return False

    def has_change_permission(self, request, obj=None):

        return False

    def has_delete_permission(self, request, obj=None):

        return False


# ==========================================================
# SUPERUSER MODEL ADMIN
# ==========================================================


class SuperuserModelAdmin(
    NoBulkActionsAdminMixin,
    SuperuserAdminMixin,
    admin.ModelAdmin,
):
    """
    Base administrative class for models that can be
    managed exclusively by active superusers.

    Bulk actions are disabled by default.
    """

    pass


# ==========================================================
# READ ONLY MODEL ADMIN
# ==========================================================


class ReadOnlyModelAdmin(
    ReadOnlyAdminMixin,
    SuperuserModelAdmin,
):
    """
    Base administrative class for models that can only
    be viewed by active superusers.
    """

    pass