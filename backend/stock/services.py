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


def _shift(ctx, product, branch_id, amount, owner=None):
    from .models import StockLevel

    level = StockLevel.objects.select_for_update(of=('self',)).filter(product=product, branch_id=branch_id, owner=owner).first()
    held = level.quantity if level else 0
    if owner is not None and held + amount < 0:
        raise actions.Refused(f'Only {held.normalize() if level else 0:f} of {owner.name}’s {product.name} is here.')
    if level is None:
        actions.create(ctx, StockLevel, product=product, branch_id=branch_id, owner=owner, quantity=amount, run_hooks=False)
    else:
        actions.change(ctx, level, quantity=level.quantity + amount)


def apply(ctx, move):
    _shift(ctx, move.product, move.branch_id, move.SIGN[move.kind] * move.quantity, move.owner)
    if move.kind == move.KIND_TRANSFER:
        _shift(ctx, move.product, move.to_branch_id, move.quantity, move.owner)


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
            branch=branch, date=bill.issue_date, bill=bill,
        )


def unsell(ctx, bill):
    """A cancelled bill's goods go back where they came from."""
    from .models import StockMove

    if not running():
        return
    for move in StockMove.objects.filter(kind=StockMove.KIND_SOLD, bill=bill):
        actions.create(
            ctx, StockMove, product=move.product, kind=StockMove.KIND_RETURNED, quantity=move.quantity,
            branch=move.branch, bill=bill, note='Invoice cancelled', value=-(move.value or 0),
        )


def is_stocked(product):
    return running() and product is not None and product.type == 'goods'


def receive(ctx, supplier_bill):
    """What an approved supplier bill's goods put on the shelf, at what was paid."""
    from .models import StockMove

    lines = [line for line in supplier_bill.lines.select_related('product') if is_stocked(line.product)]
    if not lines:
        return
    branch = supplier_bill.branch or only_branch()
    if branch is None and _several_branches():
        raise actions.Refused('Choose the branch the goods came to.')
    for line in lines:
        actions.create(
            ctx, StockMove, product=line.product, kind=StockMove.KIND_RECEIVED, quantity=line.quantity,
            branch=branch, date=supplier_bill.bill_date, supplier_bill=supplier_bill,
            unit_cost=line.unit_cost, value=line.amount_value,
        )


def unreceive(ctx, supplier_bill):
    from .models import StockMove

    for move in StockMove.objects.filter(kind=StockMove.KIND_RECEIVED, supplier_bill=supplier_bill):
        actions.create(
            ctx, StockMove, product=move.product, kind=StockMove.KIND_SENT_BACK, quantity=move.quantity,
            branch=move.branch, supplier_bill=supplier_bill, note='Supplier bill cancelled', value=-move.value,
        )


def _several_branches():
    from core.models import Branch

    return Branch.objects.filter(active=True).count() > 1
