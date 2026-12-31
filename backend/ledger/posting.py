"""
What each document does to the books, and keeping the journal equal to it.

`sync` works out the lines a document should have in the journal as it stands
now (none for a draft or a cancelled one), compares them with what is already
posted for it, and posts only the difference. So posting twice adds nothing,
cancelling writes the reversal, and running it over every old document writes
exactly what is missing.
"""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.apps import apps
from django.db import transaction
from django.utils import timezone

from foundation import actions
from foundation.money import quantize

from .chart import SYSTEM

NOTHING = Decimal('0.00')


def _model(label):
    return apps.get_model(label)


def account(ctx, key):
    Account = _model('ledger.account')
    found = Account.objects.filter(system_key=key).first()
    if found:
        return found
    code, name, kind = SYSTEM[key]
    return actions.create(ctx, Account, code=_free_code(code), name=name, kind=kind, system_key=key)


def _free_code(wanted):
    Account = _model('ledger.account')
    number = int(wanted)
    while Account.objects.filter(code=str(number)).exists():
        number += 1
    return str(number)


def _linked(ctx, link, record, start, kind):
    """The account kept for one bank account or spending type."""
    Account = _model('ledger.account')
    found = Account.objects.filter(**{link: record}).first()
    return found or actions.create(
        ctx, Account, code=_free_code(start), name=record.name, kind=kind, **{link: record}
    )


def money(ctx, money_account, date):
    """
    Where money moved. Before an account's opening date it is already inside the
    opening balance, so the other side goes to equity rather than the account.
    """
    if money_account is None:
        return account(ctx, 'unassigned_money')
    if date < money_account.opening_date:
        return account(ctx, 'opening')
    return _linked(ctx, 'money_account', money_account, '1000' if money_account.kind == 'cash' else '1010', 'asset')


def spending(ctx, expense_type):
    return _linked(ctx, 'expense_type', expense_type, '6000', 'expense')


# ---- what each document means: (date, memo, [(account, debit − credit, contact)])


def _bill(ctx, bill):
    if bill.state != 'posted':
        return bill.issue_date, []
    tax = bill.amount_tax
    passed = sum((line.amount_value for line in bill.lines.filter(pass_through=True)), NOTHING)
    lines = [
        (account(ctx, 'receivable'), bill.amount_total, bill.customer),
        (account(ctx, 'sales'), -(bill.amount_total - tax - passed), None),
    ]
    if tax:
        lines.append((account(ctx, 'sales_tax'), -tax, None))
    if passed:
        lines.append((account(ctx, 'customer_costs'), -passed, None))
    # What the goods on it cost, taken out of stock at the average (see stock.valuation).
    cost = -sum((move.value or NOTHING for move in bill.stock_moves.all()), NOTHING)
    if cost:
        lines += [(account(ctx, 'cogs'), cost, None), (account(ctx, 'inventory'), -cost, None)]
    return bill.issue_date, lines


def _payment(ctx, payment):
    if payment.state != 'posted':
        return payment.payment_date, []
    lines = [
        (money(ctx, payment.received_in, payment.payment_date), payment.amount, None),
        (account(ctx, 'receivable'), -(payment.amount + payment.tax_withheld), payment.customer),
    ]
    if payment.tax_withheld:
        lines.append((account(ctx, 'tax_withheld_by_customers'), payment.tax_withheld, None))
    return payment.payment_date, lines


def _adjustment(ctx, adjustment):
    noted = adjustment.noted or {}
    date = datetime.date.fromisoformat(noted['date']) if noted.get('date') else adjustment.created_at.date()
    if adjustment.state != 'approved':
        return date, []
    tax = Decimal(noted.get('tax', '0'))
    reason = 'bad_debts' if adjustment.kind == 'write_off' else 'sales_returns'
    lines = [
        (account(ctx, reason), adjustment.amount - tax, None),
        (account(ctx, 'receivable'), -adjustment.amount, adjustment.bill.customer),
    ]
    if tax:
        lines.append((account(ctx, 'sales_tax'), tax, None))
    return date, lines


def _supplier_bill(ctx, bill):
    if bill.state != 'posted':
        return bill.bill_date, []
    goods = sum((move.value for move in bill.stock_moves.all()), NOTHING)
    lines = [(account(ctx, 'payable'), -bill.amount_total, bill.supplier)]
    if goods:
        lines.append((account(ctx, 'inventory'), goods, None))
    if bill.amount - goods:
        lines.append((spending(ctx, bill.expense_type), bill.amount - goods, None))
    if bill.sales_tax:
        lines.append((account(ctx, 'input_tax'), bill.sales_tax, None))
    return bill.bill_date, lines


def _supplier_payment(ctx, payment):
    if payment.state != 'posted':
        return payment.payment_date, []
    lines = [
        (account(ctx, 'payable'), payment.amount + payment.tax_withheld, payment.supplier_bill.supplier),
        (money(ctx, payment.paid_from, payment.payment_date), -payment.amount, None),
    ]
    if payment.tax_withheld:
        lines.append((account(ctx, 'tax_withheld'), -payment.tax_withheld, None))
    return payment.payment_date, lines


def _expense(ctx, expense):
    if expense.state != 'posted':
        return expense.expense_date, []
    lines = [
        (spending(ctx, expense.expense_type), expense.amount, None),
        (money(ctx, expense.paid_from, expense.expense_date), -expense.amount_total, None),
    ]
    if expense.sales_tax:
        lines.append((account(ctx, 'input_tax'), expense.sales_tax, None))
    return expense.expense_date, lines


def _transfer(ctx, transfer):
    if transfer.state != 'posted':
        return transfer.transfer_date, []
    return transfer.transfer_date, [
        (money(ctx, transfer.to_account, transfer.transfer_date), transfer.amount, None),
        (money(ctx, transfer.from_account, transfer.transfer_date), -transfer.amount, None),
    ]


def _disbursement(ctx, cost):
    """A cost paid for a customer on a job: theirs to repay, so it isn't the company's expense."""
    if cost.state not in ('approved', 'billed') or not cost.billable or not cost.amount:
        return cost.paid_on, []
    return cost.paid_on, [
        (account(ctx, 'customer_costs'), cost.amount, None),
        (account(ctx, 'unassigned_costs'), -cost.amount, None),
    ]


def _stock_move(ctx, move):
    """A move typed by hand. One made by an invoice or a supplier bill is in that document's entry."""
    if move.bill_id or move.supplier_bill_id or not move.value:
        return move.date, []
    other = {'damaged': 'stock_loss', 'sold': 'cogs', 'returned': 'cogs', 'received': 'opening'}.get(move.kind, 'stock_loss')
    return move.date, [(account(ctx, 'inventory'), move.value, None), (account(ctx, other), -move.value, None)]


def _money_account(ctx, held):
    if not held.opening_balance:
        return held.opening_date, []
    return held.opening_date, [
        (money(ctx, held, held.opening_date), held.opening_balance, None),
        (account(ctx, 'opening'), -held.opening_balance, None),
    ]


SOURCES = {
    'billing.bill': _bill,
    'billing.payment': _payment,
    'billing.adjustment': _adjustment,
    'finance.supplierbill': _supplier_bill,
    'finance.supplierpayment': _supplier_payment,
    'finance.expense': _expense,
    'finance.transfer': _transfer,
    'clearance.disbursement': _disbursement,
    'finance.moneyaccount': _money_account,
    'stock.stockmove': _stock_move,
}


def sync(ctx, record):
    """Make the journal say what `record` says now."""
    label = record._meta.label_lower
    Entry, Line = _model('ledger.journalentry'), _model('ledger.journalline')
    with transaction.atomic():
        date, wanted = SOURCES[label](ctx, record)
        left = defaultdict(lambda: NOTHING)
        for book, amount, contact in wanted:
            left[(book.pk, contact.pk if contact else None)] += quantize(amount)
        posted = Line.objects.filter(entry__source=label, entry__source_id=record.pk, entry__state='posted')
        for row in posted:
            left[(row.account_id, row.contact_id)] -= row.debit - row.credit
        difference = {key: amount for key, amount in left.items() if amount}
        if not difference:
            return None
        name = f'Opening balance · {record}' if label == 'finance.moneyaccount' else str(record)
        memo = name if wanted else f'Reversal of {name}'
        entry = actions.create(
            ctx, Entry, entry_date=date, memo=memo[:200], kind='automatic', source=label, source_id=record.pk
        )
        Account, Contact = _model('ledger.account'), _model('core.contact')
        for (book, contact), amount in difference.items():
            actions.create(
                ctx, Line, entry=entry, account=Account.objects.get(pk=book),
                contact=Contact.objects.get(pk=contact) if contact else None,
                debit=max(amount, NOTHING), credit=max(-amount, NOTHING),
            )
        actions.change(ctx, entry, state='posted', posted_at=timezone.now())
    return entry


def on_transition(sender, ctx, obj, **kwargs):
    if obj._meta.label_lower in SOURCES:
        sync(ctx, obj)


def on_money_account(sender, instance, raw=False, **kwargs):
    if raw or (instance.updated_by is None and not instance.opening_balance):
        return
    sync(actions.Context(instance.updated_by or actions.system_user()), instance)


def on_stock_move(sender, ctx, move, **kwargs):
    if not (move.bill_id or move.supplier_bill_id) and move.value:
        sync(ctx, move)


def _value_stock():
    """Stock moved before it had a value: value it, and put its cost on the invoices that sold it."""
    from stock import valuation

    moves = valuation.value_history()
    if not moves:
        return 0
    ctx = actions.system_context()
    bills = {move.bill_id for move in moves if move.bill_id}
    written = sum(bool(sync(ctx, bill)) for bill in _model('billing.bill').objects.filter(pk__in=bills))
    return written + sum(bool(sync(ctx, move)) for move in moves if not move.bill_id)


def backfill():
    """Entries for everything already posted. Returns how many were written."""
    ctx, written = None, _value_stock()
    for label in SOURCES:
        if label == 'stock.stockmove':
            continue
        model = _model(label)
        states = {'billing.adjustment': ['approved'], 'clearance.disbursement': ['approved', 'billed']}.get(label, ['posted'])
        rows = model.objects.all() if label == 'finance.moneyaccount' else model.objects.filter(state__in=states)
        have = set(_model('ledger.journalentry').objects.filter(source=label).values_list('source_id', flat=True))
        for record in rows.order_by('pk'):
            if record.pk in have:
                continue
            ctx = ctx or actions.system_context()
            written += bool(sync(ctx, record))
    return written
