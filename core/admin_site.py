
from django.contrib.admin import AdminSite

from .admin_forms import JDProTeamAdminAuthenticationForm
from .permissions import can_access_admin


# ==========================================================
# JDPROTEAM ADMIN SITE
# ==========================================================


class JDProTeamAdminSite(AdminSite):
    """
    Restricts access to Django Admin to active superusers
    with staff access.
    """

    login_form = JDProTeamAdminAuthenticationForm

    def has_permission(self, request):

        return can_access_admin(request.user)
