"""The financial statements, worked out from posted journal lines when they are read."""
import datetime
from decimal import Decimal

from django.apps import apps
from django.conf import settings
from django.db.models import Sum

NOTHING = Decimal('0.00')


def year_start(date):
    month = settings.CLICKER_FINANCIAL_YEAR_START_MONTH
    return datetime.date(date.year if date.month >= month else date.year - 1, month, 1)


def _lines(**filters):
    return apps.get_model('ledger.journalline').objects.filter(entry__state='posted', **filters)


def _by_account(**filters):
    """[(account, debit − credit)] for accounts with anything in the range, in code order."""
    Account = apps.get_model('ledger.account')
    rows = _lines(**filters).values('account').annotate(debit=Sum('debit'), credit=Sum('credit'))
    nets = {row['account']: row['debit'] - row['credit'] for row in rows}
    return [(account, nets[account.pk]) for account in Account.objects.filter(pk__in=nets).order_by('code') if nets[account.pk]]


def _column(name, label, kind='text'):
    return {'name': name, 'label': label, 'type': kind}


def _figure(label, value):
    return {'label': label, 'type': 'currency', 'value': str(value)}


def _amount(value):
    return str(value) if value else ''


def _trial_balance(report, start):
    rows, debit, credit = [], NOTHING, NOTHING
    for account, net in _by_account(entry__entry_date__lte=report.date_to):
        debit += max(net, NOTHING)
        credit += max(-net, NOTHING)
        rows.append({'account': account.label, 'debit': _amount(max(net, NOTHING)), 'credit': _amount(max(-net, NOTHING))})
    columns = [_column('account', 'Account'), _column('debit', 'Debit', 'currency'), _column('credit', 'Credit', 'currency')]
    return columns, rows, [_figure('Total debits', debit), _figure('Total credits', credit)]


def _section(rows, heading, found, sign):
    total = NOTHING
    for account, net in found:
        total += sign * net
        rows.append({'section': heading, 'account': account.label, 'amount': str(sign * net)})
    return total


def _statement_columns():
    return [_column('section', 'Section'), _column('account', 'Account'), _column('amount', 'Amount', 'currency')]


def _profit_loss(report, start):
    found = _by_account(entry__entry_date__gte=start, entry__entry_date__lte=report.date_to)
    rows = []
    income = _section(rows, 'Income', [r for r in found if r[0].kind == 'income'], -1)
    expense = _section(rows, 'Expenses', [r for r in found if r[0].kind == 'expense'], 1)
    totals = [_figure('Income', income), _figure('Expenses', expense), _figure('Profit', income - expense)]
    return _statement_columns(), rows, totals


def _profit(**filters):
    rows = _lines(account__kind__in=['income', 'expense'], **filters).aggregate(debit=Sum('debit'), credit=Sum('credit'))
    return (rows['credit'] or NOTHING) - (rows['debit'] or NOTHING)


def _balance_sheet(report, start):
    found = _by_account(entry__entry_date__lte=report.date_to)
    rows = []
    assets = _section(rows, 'What you have', [r for r in found if r[0].kind == 'asset'], 1)
    liabilities = _section(rows, 'What you owe', [r for r in found if r[0].kind == 'liability'], -1)
    equity = _section(rows, 'Equity', [r for r in found if r[0].kind == 'equity'], -1)
    opened = year_start(report.date_to)
    for name, value in [
        ('Profit of earlier years', _profit(entry__entry_date__lt=opened)),
        ('Profit this financial year', _profit(entry__entry_date__gte=opened, entry__entry_date__lte=report.date_to)),
    ]:
        if value:
            rows.append({'section': 'Equity', 'account': name, 'amount': str(value)})
            equity += value
    totals = [
        _figure('Total you have', assets), _figure('Total you owe', liabilities), _figure('Total equity', equity),
        _figure('Owed plus equity', liabilities + equity),
    ]
    return _statement_columns(), rows, totals


def _tax_summary(report, start):
    def net(key):
        found = _lines(
            account__system_key=key, entry__entry_date__gte=start, entry__entry_date__lte=report.date_to
        ).aggregate(debit=Sum('debit'), credit=Sum('credit'))
        return (found['debit'] or NOTHING) - (found['credit'] or NOTHING)

    charged, paid = -net('sales_tax'), net('input_tax')
    rows = [
        {'tax': 'Sales tax charged to customers', 'amount': str(charged)},
        {'tax': 'Sales tax paid on purchases', 'amount': str(paid)},
        {'tax': 'Tax customers withheld from you', 'amount': str(net('tax_withheld_by_customers'))},
        {'tax': 'Tax you withheld from suppliers', 'amount': str(-net('tax_withheld'))},
    ]
    columns = [_column('tax', 'Tax'), _column('amount', 'Amount', 'currency')]
    return columns, rows, [_figure('Sales tax charged less paid', charged - paid)]


def _statement(report, start, events):
    """`events`: (date, document, charge, settled) in any order, over all time."""
    opening = sum((c - s for d, _, c, s in events if d < start), NOTHING)
    balance, rows = opening, []
    for date, document, charge, settled in sorted(events, key=lambda e: (e[0], e[1])):
        if not start <= date <= report.date_to:
            continue
        balance += charge - settled
        rows.append({
            'date': date.isoformat(), 'document': document, 'charge': _amount(charge), 'settled': _amount(settled),
            'balance': str(balance),
        })
    columns = [
        _column('date', 'Date', 'date'), _column('document', 'Document'), _column('charge', 'Billed', 'currency'),
        _column('settled', 'Paid or credited', 'currency'), _column('balance', 'Balance', 'currency'),
    ]
    return columns, rows, [_figure('Balance at the start', opening), _figure('Balance owed', balance)]


def _customer_statement(report, start):
    get, who = apps.get_model, report.contact_id
    events = [(b.issue_date, b.number, b.amount_total, NOTHING)
              for b in get('billing.bill').objects.filter(customer=who, state='posted')]
    events += [(p.payment_date, p.number, NOTHING, p.amount + p.tax_withheld)
               for p in get('billing.payment').objects.filter(customer=who, state='posted')]
    events += [(datetime.date.fromisoformat(a.noted['date']) if a.noted else a.created_at.date(), a.number, NOTHING, a.amount)
               for a in get('billing.adjustment').objects.filter(bill__customer=who, state='approved')]
    return _statement(report, start, events)


def _supplier_statement(report, start):
    get, who = apps.get_model, report.contact_id
    events = [(b.bill_date, f'{b.number} ({b.supplier_reference})', b.amount_total, NOTHING)
              for b in get('finance.supplierbill').objects.filter(supplier=who, state='posted')]
    events += [(p.payment_date, p.number, NOTHING, p.amount + p.tax_withheld)
               for p in get('finance.supplierpayment').objects.filter(supplier=who, state='posted')]
    return _statement(report, start, events)


BUILDERS = {
    'trial_balance': _trial_balance,
    'profit_loss': _profit_loss,
    'balance_sheet': _balance_sheet,
    'tax_summary': _tax_summary,
    'customer_statement': _customer_statement,
    'supplier_statement': _supplier_statement,
}


def build(report):
    """What the printed page shows (see data.document)."""
    start = report.date_from or year_start(report.date_to)
    columns, rows, totals = BUILDERS[report.kind](report, start)
    cumulative = report.kind in ('trial_balance', 'balance_sheet')
    facts = [] if cumulative else [{'label': 'From', 'type': 'date', 'value': start.isoformat()}]
    facts.append({'label': 'As at' if cumulative else 'To', 'type': 'date', 'value': report.date_to.isoformat()})
    to = {'name': report.contact.name, 'lines': []} if report.contact_id and report.kind.endswith('_statement') else None
    return {
        'title': report.get_kind_display(), 'columns': columns, 'rows': rows, 'totals': totals, 'facts': facts,
        **({'to': to} if to else {}),
        'note': '' if rows else 'Nothing is posted in this range.',
    }
