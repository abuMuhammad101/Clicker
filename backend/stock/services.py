"""Keeping levels true to the moves, and the moves a bill makes."""
from foundation import actions
from schema.engine import is_exposed


def running():
    from .models import StockMove

    return is_exposed(StockMove)


def only_branch():
    """The branch, when there is exactly one: nobody should have to pick from a list of one."""
    from core.models import Branch

    found = list(Branch.objects.filter(active=True)[:2])
    return found[0] if len(found) == 1 else None


def _shift(ctx, product, branch_id, amount):
    from .models import StockLevel

    level = StockLevel.objects.select_for_update().filter(product=product, branch_id=branch_id).first()
    if level is None:
        actions.create(ctx, StockLevel, product=product, branch_id=branch_id, quantity=amount, run_hooks=False)
    else:
        actions.change(ctx, level, quantity=level.quantity + amount)


def apply(ctx, move):
    _shift(ctx, move.product, move.branch_id, move.SIGN[move.kind] * move.quantity)
    if move.kind == move.KIND_TRANSFER:
        _shift(ctx, move.product, move.to_branch_id, move.quantity)


def sell(ctx, bill):
    """What a posted bill's goods take off the shelf."""
    from .models import StockMove

    if not running():
        return
    branch = bill.branch or only_branch()
    for line in bill.lines.select_related('product'):
        if line.product is None or line.product.type != 'goods' or not line.quantity:
            continue
        actions.create(
            ctx, StockMove, product=line.product, kind=StockMove.KIND_SOLD, quantity=line.quantity,
            branch=branch, date=bill.issue_date, note=bill.number,
        )


def unsell(ctx, bill):
    """A cancelled bill's goods go back where they came from."""
    from .models import StockMove

    if not running():
        return
    for move in StockMove.objects.filter(kind=StockMove.KIND_SOLD, note=bill.number):
        actions.create(
            ctx, StockMove, product=move.product, kind=StockMove.KIND_RETURNED, quantity=move.quantity,
            branch=move.branch, note=f'{bill.number} cancelled',
        )
