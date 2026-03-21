from django.apps import AppConfig


class AssignmentsConfig(AppConfig):
    efault_auto_field = 'django.db.models.BigAutoField'
    name = 'assignments'

    def ready(self):
        import assignments.signals
