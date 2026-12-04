
from django.contrib.admin.apps import AdminConfig


# ==========================================================
# JDPROTEAM ADMIN CONFIG
# ==========================================================


class JDProTeamAdminConfig(AdminConfig):
    """
    Configures the custom administrative site for JDProTeam.
    """

    default_site = "core.admin_site.JDProTeamAdminSite"
