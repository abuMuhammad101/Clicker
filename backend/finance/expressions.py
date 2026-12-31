"""Sums over posted money movements, as database expressions."""
from django.db.models import OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce

from billing.expressions import MONEY, ZERO


def moved(model, account_field, date_field, value='amount', **extra):
    """What posted `model` rows moved on the outer account since its opening date."""
    filters = {
        account_field: OuterRef('pk'), f'{date_field}__gte': OuterRef('opening_date'), 'state': 'posted', **extra,
    }
    total = model.objects.filter(**filters).order_by().values(account_field).annotate(total=Sum(value)).values('total')
    return Coalesce(Subquery(total, output_field=MONEY), ZERO)
