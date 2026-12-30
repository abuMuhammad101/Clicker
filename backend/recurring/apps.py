from django.apps import AppConfig


class RecurringConfig(AppConfig):
    """Charges that repeat, for any business: rent, fees, memberships, metered use."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'recurring'
    verbose_name = 'Recurring charges'
