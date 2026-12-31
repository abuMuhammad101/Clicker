from django.apps import AppConfig


class FinanceConfig(AppConfig):
    """Money going out and where money sits: supplier bills, expenses, bank and cash accounts, reconciliation."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'finance'
    verbose_name = 'Money'
