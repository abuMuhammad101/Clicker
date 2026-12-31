"""
What stock is worth: a moving weighted average cost per product.

Every move of the business's own goods carries the money it adds to or takes
from stock (`StockMove.value`), so the value held is the sum of the moves and
the ledger's stock account can't drift from it. Goods coming in are valued at
what was paid; goods going out at the average at that moment. Customers' own
goods and transfers between branches are worth nothing to the books.
"""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.dispatch import Signal

from catalog.models import Product
from foundation.money import quantize

NOTHING = Decimal('0.00')
# Sent once a move has its value, inside its transaction: the ledger writes what it means.
valued = Signal()


def _held(move):
    """(quantity, value) of the product before this move."""
    from .models import StockMove

    quantity, value = Decimal('0'), NOTHING
    earlier = StockMove.objects.filter(product=move.product_id, owner=None).exclude(pk=move.pk).exclude(value=None)
    for row in earlier.exclude(kind=StockMove.KIND_TRANSFER).values('kind').annotate(q=Sum('quantity'), v=Sum('value')):
        quantity += StockMove.SIGN[row['kind']] * row['q']
        value += row['v']
    return quantity, value


def _last_cost(move):
    from .models import StockMove

    last = StockMove.objects.filter(
        product=move.product_id, kind=StockMove.KIND_RECEIVED, owner=None, unit_cost__isnull=False
    ).exclude(pk=move.pk).order_by('-pk').values_list('unit_cost', flat=True).first()
    return last if last is not None else (move.product.cost or NOTHING)


def cost_of(move):
    """What `move.quantity` units cost now. Taking the last of the stock takes all of its value."""
    quantity, value = _held(move)
    average = value / quantity if quantity > 0 and value > 0 else _last_cost(move)
    if quantity > 0 and value > 0 and move.quantity >= quantity:
        return quantize(value + (move.quantity - quantity) * average)
    return quantize(move.quantity * average)


def value_of(move):
    from .models import StockMove

    if move.owner_id or move.kind == StockMove.KIND_TRANSFER:
        return NOTHING
    # Two sales of one product at once must not both cost the same units.
    Product.objects.select_for_update().filter(pk=move.product_id).first()
    if move.SIGN[move.kind] < 0:
        return -cost_of(move)
    if move.kind == StockMove.KIND_RECEIVED:
        each = move.unit_cost if move.unit_cost is not None else (move.product.cost or NOTHING)
        return quantize(move.quantity * each)
    return cost_of(move)


def settle(move):
    """Give a move its value (kept when the caller already knows it) and say so."""
    from .models import StockMove

    if move.value is None:
        with transaction.atomic():
            move.value = value_of(move)
            StockMove.objects.filter(pk=move.pk).update(value=move.value)


def value_history():
    """Moves made before stock had a value, oldest first. Returns the ones it valued."""
    from .models import StockMove

    done = []
    for move in StockMove.objects.filter(value=None).select_related('product').order_by('pk'):
        settle(move)
        done.append(move)
    return done
