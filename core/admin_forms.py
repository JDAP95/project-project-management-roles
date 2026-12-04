
from django.contrib.admin.forms import AdminAuthenticationForm

from .permissions import can_access_admin


# ==========================================================
# JDPROTEAM ADMIN AUTHENTICATION FORM
# ==========================================================


class JDProTeamAdminAuthenticationForm(AdminAuthenticationForm):
    """
    Restricts administrative login to active superusers
    with staff access.
    """

    def confirm_login_allowed(self, user):

        super().confirm_login_allowed(user)

        if not can_access_admin(user):

            raise self.get_invalid_login_error()
