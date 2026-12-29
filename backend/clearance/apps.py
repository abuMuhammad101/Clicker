from django.apps import AppConfig


class ClearanceConfig(AppConfig):
    """The Jobs and projects pack: jobs, containers and costs, invoiced through the billing core."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'clearance'
    verbose_name = 'Clearing agency'
