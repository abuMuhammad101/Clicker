from django.apps import AppConfig
from django.db.models.signals import post_migrate, post_save


def _post_history(sender, using, **kwargs):
    """Documents posted before the ledger existed (or that it missed) get their entries. Safe to repeat."""
    if using == 'default':
        from . import posting

        posting.backfill()


class LedgerConfig(AppConfig):
    """The books: a chart of accounts, a journal every posted document writes to, and the statements read from it."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'ledger'
    verbose_name = 'Accounting'

    def ready(self):
        from foundation.workflow import transitioned
        from stock import valuation

        from . import posting

        valuation.valued.connect(posting.on_stock_move, dispatch_uid='ledger_stock')
        transitioned.connect(posting.on_transition, dispatch_uid='ledger_post')
        post_save.connect(posting.on_money_account, sender='finance.MoneyAccount', dispatch_uid='ledger_opening')
        post_migrate.connect(_post_history, sender=self, dispatch_uid='ledger_history')
