"""
Money going out and where money sits. Every pack has it, like invoices.

Rules, each enforced here and proved by a test:

- A supplier bill, a supplier payment and an expense are recorded by one
  person and approved by another. The business owner may approve their own,
  having no one above them to ask.
- Once approved or posted, a document is never edited; a mistake is cancelled,
  and both stay visible. Nothing dated in a closed month is posted or cancelled.
- A supplier bill is never paid beyond what it asks: money paid plus tax
  withheld.
- An account's balance is its opening balance and the posted money in and out
  since. A finished reconciliation fixes that month: its statement lines and
  the entries matched to them can't be changed.
"""
import datetime
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Case, CharField, F, Q, Sum, Value, When
from django.db.models.functions import Round
from django.utils import timezone

from billing.expressions import MONEY, ZERO
from billing.models import Payment, closed_refusal, date_refusal
from core.models import Contact
from foundation import actions, computed
from foundation.computed import over
from foundation.models import ClickerModel
from foundation.money import format_money, quantize
from stock import services as stock

from .expressions import moved

ACCOUNTS = 'Accounts'
CASHIER = 'Cashier'

POSITIVE = [MinValueValidator(Decimal('0.01'))]
NOT_NEGATIVE = [MinValueValidator(Decimal('0.00'))]
NOTHING = Decimal('0.00')
METHODS = [('cash', 'Cash'), ('cheque', 'Cheque'), ('bank_transfer', 'Bank transfer'), ('online', 'Online')]


def _grants(model, prepare=True, approve=True, cashier=()):
    """Accounts does the whole of a finance document; who may approve whose is the workflow's rule."""
    names = [f'view_{model}', f'add_{model}', f'change_{model}', f'cancel_{model}']
    if prepare:
        names += [f'submit_{model}', f'send_back_{model}']
    if approve:
        names += [f'approve_{model}', f'reverse_{model}']
    grants = {ACCOUNTS: names}
    if cashier:
        grants[CASHIER] = [f'{verb}_{model}' for verb in cashier]
    return grants


def _money(digits=14, **kwargs):
    return models.DecimalField(max_digits=digits, decimal_places=2, **kwargs)


class MoneyAccount(ClickerModel):
    KIND_CHOICES = [('bank', 'Bank account'), ('cash', 'Cash')]

    name = models.CharField(max_length=120, unique=True, help_text='What you call it: Main bank, Shop till.')
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default='bank')
    bank_name = models.CharField('bank', max_length=120, blank=True)
    account_number = models.CharField(max_length=40, blank=True)
    opening_balance = _money(default=0, help_text='What it held at the start of the opening date.')
    opening_date = models.DateField(default=timezone.localdate, help_text='Entries from this day on move the balance.')
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'bank or cash account'
        ordering = ['name']

    class Schema:
        menu = ('money', 10)
        icon = 'wallet'
        display_field = 'name'
        archive_field = 'active'
        field_types = {'opening_balance': 'currency'}
        # What the business holds is not for everyone who may name an account.
        restricted_fields = ['opening_balance']
        search_fields = ['name', 'account_number']
        list_display = ['name', 'kind', 'bank_name', 'balance', 'active']
        list_filter_defaults = {'active': True}
        groups = [
            {'label': 'Account', 'fields': ['name', 'kind', 'bank_name', 'account_number', 'active']},
            {'label': 'Balance', 'fields': ['opening_balance', 'opening_date', 'balance']},
        ]
        computed = {
            'balance': {
                'label': 'Balance',
                'type': 'currency',
                'description': 'Opening balance, plus money in, less money out',
                'requires': ['billing.payment', 'finance.supplierpayment', 'finance.expense', 'finance.transfer'],
                'expression': over('opening_balance', 'opening_date')(
                    lambda context: F('opening_balance')
                    + moved(Payment, 'received_in', 'payment_date')
                    - moved(SupplierPayment, 'paid_from', 'payment_date')
                    - moved(Expense, 'paid_from', 'expense_date', 'amount_total')
                    + moved(Transfer, 'to_account', 'transfer_date')
                    - moved(Transfer, 'from_account', 'transfer_date')
                ),
            },
        }
        summaries = [{'label': 'Money held', 'icon': 'wallet', 'tone': 'accent', 'aggregate': 'sum', 'field': 'balance'}]
        default_grants = {
            ACCOUNTS: ['view_moneyaccount', 'add_moneyaccount', 'change_moneyaccount', 'view_moneyaccount_opening_balance',
                       'add_moneyaccount_opening_balance'],
            CASHIER: ['view_moneyaccount'],
            'Salesperson': ['view_moneyaccount'],
            'Billing officer': ['view_moneyaccount'],
        }

    def __str__(self):
        return self.name


class ExpenseType(ClickerModel):
    name = models.CharField(max_length=80, unique=True, help_text='Rent, electricity, transport, stock purchases.')
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'spending type'
        ordering = ['name']

    class Schema:
        menu = ('money', 70)
        icon = 'tag'
        display_field = 'name'
        archive_field = 'active'
        search_fields = ['name']
        list_display = ['name', 'active']
        list_filter_defaults = {'active': True}
        default_grants = {
            ACCOUNTS: ['view_expensetype', 'add_expensetype', 'change_expensetype'], CASHIER: ['view_expensetype'],
        }

    def __str__(self):
        return self.name


class MoneyDocument(ClickerModel):
    """What supplier bills, supplier payments, expenses and transfers share."""

    STATE_CHOICES = [('draft', 'Draft'), ('waiting', 'Waiting for approval'), ('posted', 'Approved'), ('cancelled', 'Cancelled')]
    DATE = None

    number = models.CharField(max_length=32, blank=True, editable=False)
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default='draft', editable=False)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name='+', verbose_name='submitted by',
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name='+', verbose_name='approved by',
    )
    notes = models.TextField(blank=True)

    class Meta:
        abstract = True

    def __str__(self):
        return self.label

    def check_submit(self, user):
        return date_refusal(getattr(self, self.DATE))

    def check_approve(self, user):
        return date_refusal(getattr(self, self.DATE))

    def check_cancel(self, user):
        return closed_refusal(getattr(self, self.DATE)) if self.state == 'posted' else None


def _approval(cancel_hint, approve_run=None, cancel_run=None):
    """Draft, then a second person's approval. One declaration, three documents."""
    approve = {
        'label': 'Approve', 'from': ['waiting'], 'to': 'posted', 'check': 'check_approve',
        'not_by': ['submitted_by', 'created_by'], 'owner_may': True,
        'barred': 'You recorded this, so approving it takes someone else.', 'records_actor': 'approved_by',
        'hint': 'Once approved, it can’t be edited, only cancelled.',
    }
    cancel = {'label': 'Cancel', 'from': ['draft', 'waiting'], 'to': 'cancelled', 'optional': True,
              'confirm': 'It keeps its number and stays visible.'}
    # Undoing an approval takes a second person too, so nobody unwinds their own entry alone.
    reverse = {
        'label': 'Cancel', 'from': ['posted'], 'to': 'cancelled', 'check': 'check_cancel', 'optional': True,
        'reason': ['posted'], 'confirm': cancel_hint, 'not_by': ['submitted_by', 'created_by'], 'owner_may': True,
        'barred': 'You recorded this, so cancelling it takes someone else.',
    }
    if approve_run:
        approve['run'] = approve_run
    if cancel_run:
        reverse['run'] = cancel_run
    return {
        'field': 'state',
        'path': ['draft', 'waiting', 'posted'],
        'tones': {'waiting': 'warning', 'posted': 'positive'},
        'locked': ['waiting', 'posted', 'cancelled'],
        'transitions': {
            'submit': {'label': 'Ask for approval', 'from': ['draft'], 'to': 'waiting', 'check': 'check_submit',
                       'records_actor': 'submitted_by'},
            'approve': approve,
            'send_back': {'label': 'Send back', 'from': ['waiting'], 'to': 'draft', 'optional': True},
            'cancel': cancel,
            'reverse': reverse,
        },
    }


@over('state', 'amount_total', 'amount_paid', 'amount_withheld', 'due_date')
def bill_payment_status(context):
    settled = F('amount_paid') + F('amount_withheld')
    return Case(
        When(~Q(state='posted'), then=Value(None)),
        When(Q(amount_total__lte=settled), then=Value('paid')),
        When(Q(due_date__lt=context.today), then=Value('overdue')),
        When(Q(amount_paid__gt=0), then=Value('partly_paid')),
        default=Value('not_paid'),
        output_field=CharField(),
    )


class SupplierBill(MoneyDocument):
    DATE = 'bill_date'

    supplier = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='supplier_bills')
    supplier_reference = models.CharField('their invoice number', max_length=64)
    expense_type = models.ForeignKey(
        ExpenseType, on_delete=models.PROTECT, related_name='supplier_bills', verbose_name='spending type',
        null=True, blank=True, help_text='For anything that doesn’t go on your shelves.',
    )
    branch = models.ForeignKey('core.Branch', on_delete=models.PROTECT, related_name='+', null=True, blank=True)
    bill_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True, help_text='Leave blank if it is due on receipt.')
    amount = _money(
        default=0, blank=True, validators=NOT_NEGATIVE, verbose_name='value before sales tax',
        help_text='Added up from the items, when the bill has any.',
    )
    sales_tax = _money(default=0, blank=True, validators=NOT_NEGATIVE, help_text='As shown on their invoice.')
    amount_total = _money(default=0, editable=False, verbose_name='total')
    amount_paid = _money(default=0, editable=False)
    amount_withheld = _money(default=0, editable=False, verbose_name='tax withheld')

    class Meta:
        verbose_name = 'supplier bill'
        ordering = ['-bill_date', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['supplier', 'supplier_reference'], condition=~Q(state='cancelled'),
                name='supplier_bill_once',
                violation_error_message='This supplier’s invoice number has already been recorded.',
            )
        ]

    class Schema:
        menu = ('money', 20)
        icon = 'receipt-text'
        display_field = 'label'
        archive_field = None
        domains = {'supplier': {'is_vendor': True}}
        field_types = {
            'amount': 'currency', 'sales_tax': 'currency', 'amount_total': 'currency', 'amount_paid': 'currency',
            'amount_withheld': 'currency',
        }
        read_only_fields = ['amount_total', 'amount_paid', 'amount_withheld', 'submitted_by', 'approved_by']
        numbering = {'field': 'number', 'prefix': 'SB', 'digits': 5, 'year': 'financial'}
        search_fields = ['number', 'supplier_reference']
        list_display = ['supplier', 'number', 'bill_date', 'due_date', 'amount_total', 'balance', 'payment_status', 'state']
        list_sort = [{'field': 'bill_date', 'direction': 'desc'}]
        groups = [
            {'label': 'Bill', 'fields': ['number', 'supplier', 'supplier_reference', 'expense_type', 'branch', 'bill_date', 'due_date', 'notes']},
            {'label': 'Amounts', 'fields': ['amount', 'sales_tax', 'amount_total', 'amount_paid', 'amount_withheld', 'balance', 'payment_status', 'submitted_by', 'approved_by']},
        ]
        related_lists = [
            {'relation': 'lines', 'label': 'Items', 'lead': True, 'columns': ['product', 'description', 'quantity', 'unit_cost', 'amount']},
            {'relation': 'payments', 'label': 'Payments', 'columns': ['number', 'payment_date', 'tax_withheld', 'state', 'amount']},
        ]
        computed = {
            'balance': {
                'label': 'Balance',
                'type': 'currency',
                'description': 'Total − Paid − Tax withheld, once approved',
                'expression': over('state', 'amount_total', 'amount_paid', 'amount_withheld')(
                    lambda context: Case(
                        When(state='posted', then=F('amount_total') - F('amount_paid') - F('amount_withheld')),
                        default=ZERO, output_field=MONEY,
                    )
                ),
            },
            'payment_status': {
                'label': 'Payment status',
                'type': 'selection',
                'expression': bill_payment_status,
                'description': 'Paid, overdue, partly paid or not paid',
                'choices': [('not_paid', 'Not paid'), ('partly_paid', 'Partly paid'), ('paid', 'Paid'), ('overdue', 'Overdue')],
                'tones': {'not_paid': 'neutral', 'partly_paid': 'info', 'paid': 'positive', 'overdue': 'danger'},
            },
        }
        summaries = [
            {'label': 'To pay', 'icon': 'wallet', 'tone': 'info', 'aggregate': 'sum', 'field': 'balance'},
            {'label': 'Overdue', 'icon': 'alarm-clock', 'tone': 'danger', 'aggregate': 'sum', 'field': 'balance', 'filter': ['payment_status:in:overdue']},
            {'label': 'Waiting for approval', 'icon': 'hourglass', 'tone': 'warning', 'aggregate': 'count', 'filter': ['state:in:waiting']},
        ]
        views = [
            {'key': 'to_pay', 'label': 'To pay', 'filters': ['state:in:posted', 'balance:gte:0.01'], 'ordering': 'due_date'},
            {'key': 'waiting', 'label': 'Waiting for approval', 'filters': ['state:in:waiting']},
        ]
        workflow = _approval('Anything it put on the shelves comes off again.', approve_run='receive', cancel_run='send_goods_back')
        default_grants = _grants('supplierbill', cashier=('view',))

    def save(self, *args, **kwargs):
        if self.state in ('draft', 'waiting'):
            # With items on it, the value is theirs, whatever was typed.
            lines = list(self.lines.all()) if self.pk else []
            if lines:
                self.amount = sum((line.amount_value for line in lines), NOTHING)
            self.amount_total = (self.amount or NOTHING) + (self.sales_tax or NOTHING)
        super().save(*args, **kwargs)

    @property
    def label(self):
        return f'{self.number} · {self.supplier.name}' if self.number else self.supplier.name

    @property
    def balance_value(self):
        return self.amount_total - self.amount_paid - self.amount_withheld

    def recalculate(self, ctx):
        """The value, from the items. Only while the bill is open to edit."""
        total = sum((line.amount_value for line in self.lines.all()), NOTHING)
        actions.change(ctx, self, amount=total, amount_total=total + self.sales_tax)

    def _incomplete(self):
        if self.amount <= 0:
            return 'Add the items, or give the value before sales tax.'
        stocked = sum((l.amount_value for l in self.lines.select_related('product') if stock.is_stocked(l.product)), NOTHING)
        if self.amount > stocked and self.expense_type_id is None:
            if stock.running():
                return 'Choose a spending type for what doesn’t go on your shelves.'
            return 'Choose a spending type.'
        return None

    def check_submit(self, user):
        return super().check_submit(user) or self._incomplete()

    def check_approve(self, user):
        return super().check_approve(user) or self._incomplete()

    def receive(self, ctx):
        stock.receive(ctx, self)

    def send_goods_back(self, ctx):
        stock.unreceive(ctx, self)

    def check_cancel(self, user):
        if self.state == 'posted' and self.payments.exclude(state='cancelled').exists():
            return 'Cancel its payments first.'
        return super().check_cancel(user)


class SupplierBillLine(ClickerModel):
    """One thing bought. A product that is goods goes on the shelf when the bill is approved."""

    bill = models.ForeignKey(SupplierBill, on_delete=models.PROTECT, related_name='lines', verbose_name='supplier bill')
    product = models.ForeignKey('catalog.Product', on_delete=models.PROTECT, related_name='+', null=True, blank=True)
    description = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1, validators=[MinValueValidator(Decimal('0.001'))])
    unit_cost = models.DecimalField(
        'cost each', max_digits=12, decimal_places=2, validators=NOT_NEGATIVE, help_text='Before sales tax.'
    )

    class Meta:
        ordering = ['bill_id', 'id']
        verbose_name = 'supplier bill item'

    class Schema:
        icon = 'package'
        nav = False
        display_field = 'label'
        archive_field = None
        domains = {'product': {'active': True}}
        field_types = {'unit_cost': 'currency'}
        on_save = 'on_save'
        list_display = ['product', 'description', 'quantity', 'unit_cost', 'amount']
        computed = {
            'amount': {
                'label': 'Amount',
                'type': 'currency',
                'description': 'Quantity × cost each',
                'expression': over('quantity', 'unit_cost')(
                    lambda context: Round(F('quantity') * F('unit_cost'), 2, output_field=MONEY)
                ),
            },
        }
        default_grants = {
            ACCOUNTS: ['view_supplierbillline', 'add_supplierbillline', 'change_supplierbillline'],
            CASHIER: ['view_supplierbillline'],
        }

    @property
    def amount_value(self):
        return quantize(self.quantity * self.unit_cost)

    @property
    def label(self):
        return self.description or (self.product.name if self.product_id else 'Item')

    def __str__(self):
        return self.label

    def clean(self):
        if self.bill_id and self.bill.state != 'draft':
            raise ValidationError({'bill': 'This bill is no longer a draft, so its items can’t be changed.'})
        if self.product_id:
            self.description = self.description or self.product.name
        if not self.description:
            raise ValidationError({'description': 'Say what it is, or pick a product.'})

    def on_save(self, ctx, created):
        SupplierBill.objects.select_for_update().get(pk=self.bill_id).recalculate(ctx)


class SupplierPayment(MoneyDocument):
    DATE = 'payment_date'

    supplier_bill = models.ForeignKey(SupplierBill, on_delete=models.PROTECT, related_name='payments')
    supplier = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='+', null=True, blank=True, editable=False)
    paid_from = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name='supplier_payments')
    payment_date = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=16, choices=METHODS, default='bank_transfer')
    reference = models.CharField(max_length=64, blank=True)
    amount = _money(validators=POSITIVE, verbose_name='money paid')
    tax_withheld = _money(
        default=0, validators=NOT_NEGATIVE, help_text='Income or sales tax you kept back to deposit with the government.'
    )
    deposit_reference = models.CharField(
        max_length=64, blank=True, help_text='The challan number, once the tax withheld is deposited.'
    )

    class Meta:
        verbose_name = 'supplier payment'
        ordering = ['-payment_date', '-id']

    class Schema:
        links = {'from': ['supplier_bill']}
        menu = ('money', 30)
        icon = 'banknote'
        display_field = 'label'
        archive_field = None
        domains = {'supplier_bill': {'state': 'posted'}, 'paid_from': {'active': True}}
        field_types = {'amount': 'currency', 'tax_withheld': 'currency'}
        read_only_fields = ['supplier', 'submitted_by', 'approved_by']
        numbering = {'field': 'number', 'prefix': 'SP', 'digits': 5, 'year': 'financial'}
        on_save = 'on_save'
        search_fields = ['number', 'reference']
        list_display = ['supplier', 'number', 'payment_date', 'paid_from', 'amount', 'tax_withheld', 'state']
        list_sort = [{'field': 'payment_date', 'direction': 'desc'}]
        groups = [
            {'label': 'Payment', 'fields': ['number', 'supplier_bill', 'supplier', 'payment_date', 'amount', 'tax_withheld']},
            {'label': 'How it was paid', 'fields': ['paid_from', 'method', 'reference', 'deposit_reference', 'notes', 'submitted_by', 'approved_by']},
        ]
        summaries = [
            {'label': 'Paid this month', 'icon': 'banknote', 'tone': 'info', 'aggregate': 'sum', 'field': 'amount',
             'filter': ['state:in:posted', 'payment_date:preset:this_month']},
            {'label': 'Tax withheld', 'icon': 'landmark', 'tone': 'warning', 'aggregate': 'sum', 'field': 'tax_withheld',
             'filter': ['state:in:posted']},
        ]
        views = [
            {'key': 'withheld', 'label': 'Tax withheld', 'filters': ['state:in:posted', 'tax_withheld:gte:0.01']},
            {'key': 'waiting', 'label': 'Waiting for approval', 'filters': ['state:in:waiting']},
        ]
        workflow = _approval('The bill is owed again.', approve_run='settle', cancel_run='unsettle')
        default_grants = _grants('supplierpayment', cashier=('view', 'add', 'change', 'submit'))

    def clean(self):
        if self.supplier_bill_id and self.supplier_bill.state != 'posted':
            raise ValidationError({'supplier_bill': 'Approve the supplier bill before paying it.'})

    def on_save(self, ctx, created):
        if self.supplier_id != self.supplier_bill.supplier_id:
            self.supplier = self.supplier_bill.supplier
            self.save(update_fields=['supplier'])

    @property
    def label(self):
        name = self.supplier_bill.supplier.name
        return f'{self.number} · {name}' if self.number else name

    def _over(self):
        due = self.supplier_bill.balance_value
        if self.amount + self.tax_withheld > due:
            return f'The bill has {format_money(due)} left to pay, and this settles more than that.'
        return None

    def check_submit(self, user):
        return super().check_submit(user) or self._over()

    def check_approve(self, user):
        return super().check_approve(user) or self._over()

    def check_cancel(self, user):
        return super().check_cancel(user) or matched_refusal(self, 'supplier_payment')

    def settle(self, ctx):
        bill = SupplierBill.objects.select_for_update().get(pk=self.supplier_bill_id)
        self.supplier_bill = bill
        if bill.state != 'posted' or self._over():
            raise actions.Refused(self._over() or 'That bill is no longer approved.')
        actions.change(
            ctx, bill, summary=f'Paid by {self.number}',
            amount_paid=bill.amount_paid + self.amount, amount_withheld=bill.amount_withheld + self.tax_withheld,
        )

    def unsettle(self, ctx):
        bill = SupplierBill.objects.select_for_update().get(pk=self.supplier_bill_id)
        actions.change(
            ctx, bill, summary=f'{self.number} was cancelled',
            amount_paid=bill.amount_paid - self.amount, amount_withheld=bill.amount_withheld - self.tax_withheld,
        )


class Expense(MoneyDocument):
    """Money spent there and then, with no bill to settle later."""

    DATE = 'expense_date'

    expense_date = models.DateField('date', default=timezone.localdate)
    expense_type = models.ForeignKey(ExpenseType, on_delete=models.PROTECT, related_name='expenses', verbose_name='spending type')
    paid_to = models.CharField(max_length=120, blank=True)
    paid_from = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name='expenses')
    branch = models.ForeignKey('core.Branch', on_delete=models.PROTECT, related_name='+', null=True, blank=True)
    amount = _money(validators=POSITIVE, verbose_name='value before sales tax')
    sales_tax = _money(default=0, validators=NOT_NEGATIVE)
    amount_total = _money(default=0, editable=False, verbose_name='total')
    reference = models.CharField('receipt number', max_length=64, blank=True)

    class Meta:
        ordering = ['-expense_date', '-id']

    class Schema:
        menu = ('money', 40)
        icon = 'receipt'
        display_field = 'label'
        archive_field = None
        domains = {'paid_from': {'active': True}}
        field_types = {'amount': 'currency', 'sales_tax': 'currency', 'amount_total': 'currency'}
        read_only_fields = ['amount_total', 'submitted_by', 'approved_by']
        numbering = {'field': 'number', 'prefix': 'EXP', 'digits': 5, 'year': 'financial'}
        search_fields = ['number', 'paid_to', 'reference']
        list_display = ['expense_type', 'number', 'expense_date', 'paid_to', 'paid_from', 'amount_total', 'state']
        list_sort = [{'field': 'expense_date', 'direction': 'desc'}]
        groups = [
            {'label': 'Expense', 'fields': ['number', 'expense_date', 'expense_type', 'paid_to', 'branch', 'notes']},
            {'label': 'Amounts', 'fields': ['amount', 'sales_tax', 'amount_total', 'paid_from', 'reference', 'submitted_by', 'approved_by']},
        ]
        summaries = [
            {'label': 'Spent this month', 'icon': 'receipt', 'tone': 'info', 'aggregate': 'sum', 'field': 'amount_total',
             'filter': ['state:in:posted', 'expense_date:preset:this_month']},
            {'label': 'Waiting for approval', 'icon': 'hourglass', 'tone': 'warning', 'aggregate': 'count', 'filter': ['state:in:waiting']},
        ]
        views = [
            {'key': 'by_type', 'label': 'By spending type', 'filters': ['state:in:posted'], 'group_by': 'expense_type'},
            {'key': 'waiting', 'label': 'Waiting for approval', 'filters': ['state:in:waiting']},
        ]
        workflow = _approval('The money goes back into the account’s balance.')
        default_grants = _grants('expense', cashier=('view', 'add', 'change', 'submit'))

    def save(self, *args, **kwargs):
        if self.state in ('draft', 'waiting'):
            self.amount_total = (self.amount or NOTHING) + (self.sales_tax or NOTHING)
        super().save(*args, **kwargs)

    @property
    def label(self):
        return f'{self.number} · {self.expense_type.name}' if self.number else self.expense_type.name

    def check_cancel(self, user):
        return super().check_cancel(user) or matched_refusal(self, 'expense')


class Transfer(MoneyDocument):
    """Your own money moving between your accounts, a cash deposit included."""

    DATE = 'transfer_date'

    transfer_date = models.DateField('date', default=timezone.localdate)
    from_account = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name='transfers_out', verbose_name='from')
    to_account = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name='transfers_in', verbose_name='to')
    amount = _money(validators=POSITIVE)
    reference = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ['-transfer_date', '-id']

    class Schema:
        menu = ('money', 50)
        icon = 'split'
        display_field = 'label'
        archive_field = None
        domains = {'from_account': {'active': True}, 'to_account': {'active': True}}
        field_types = {'amount': 'currency'}
        read_only_fields = ['submitted_by', 'approved_by']
        numbering = {'field': 'number', 'prefix': 'TRF', 'digits': 5, 'year': 'financial'}
        search_fields = ['number', 'reference']
        list_display = ['number', 'transfer_date', 'from_account', 'to_account', 'amount', 'state']
        list_sort = [{'field': 'transfer_date', 'direction': 'desc'}]
        workflow = {
            'field': 'state',
            'path': ['draft', 'posted'],
            'tones': {'posted': 'positive'},
            'locked': ['posted', 'cancelled'],
            'transitions': {
                'post': {'label': 'Post', 'from': ['draft'], 'to': 'posted', 'check': 'check_post'},
                'cancel': {'label': 'Cancel', 'from': ['draft', 'posted'], 'to': 'cancelled', 'check': 'check_cancel',
                           'optional': True, 'reason': ['posted'], 'confirm': 'Both balances go back.'},
            },
        }
        default_grants = {
            ACCOUNTS: ['view_transfer', 'add_transfer', 'change_transfer', 'post_transfer', 'cancel_transfer'],
            CASHIER: ['view_transfer'],
        }

    def clean(self):
        if self.from_account_id and self.from_account_id == self.to_account_id:
            raise ValidationError({'to_account': 'Choose a different account.'})

    @property
    def label(self):
        return self.number or f'{self.from_account} to {self.to_account}'

    def check_post(self, user):
        return date_refusal(self.transfer_date)

    def check_cancel(self, user):
        return super().check_cancel(user) or matched_refusal(self, 'transfer')


# ---- reconciliation

# Which entry a statement line can be matched to: the line's field, the model,
# that model's date and amount fields, and the account fields with the sign each moves.
SOURCES = [
    ('payment', Payment, 'payment_date', 'amount', [('received_in', 1)]),
    ('supplier_payment', SupplierPayment, 'payment_date', 'amount', [('paid_from', -1)]),
    ('expense', Expense, 'expense_date', 'amount_total', [('paid_from', -1)]),
    ('transfer', Transfer, 'transfer_date', 'amount', [('from_account', -1), ('to_account', 1)]),
]
MATCH_DAYS = 5


def movements(account, until):
    """Every posted movement on `account` from its opening date to `until`: (field, record, date, signed amount)."""
    for name, model, date_field, amount_field, sides in SOURCES:
        for account_field, sign in sides:
            rows = model.objects.filter(**{
                account_field: account, 'state': 'posted',
                f'{date_field}__gte': account.opening_date, f'{date_field}__lte': until,
            })
            for record in rows:
                yield name, record, getattr(record, date_field), sign * getattr(record, amount_field)


def done_through(account_id):
    """The date of the latest finished reconciliation of an account, or None."""
    latest = Reconciliation.objects.filter(account_id=account_id, state='done').order_by('-statement_date').first()
    return latest.statement_date if latest else None


def matched_refusal(record, field):
    """Why an entry that a bank line is matched to can't be cancelled."""
    if StatementLine.objects.filter(**{field: record.pk}).exists():
        return 'It is matched to a bank statement line. Clear the match on that line first.'
    return None


class StatementLine(ClickerModel):
    """One line of a bank statement or cash count, imported or typed, and the entry it stands for."""

    account = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name='statement_lines')
    line_date = models.DateField('date')
    description = models.CharField(max_length=255)
    reference = models.CharField(max_length=64, blank=True)
    money_in = _money(null=True, blank=True, validators=POSITIVE)
    money_out = _money(null=True, blank=True, validators=POSITIVE)
    payment = models.ForeignKey(
        Payment, on_delete=models.PROTECT, related_name='statement_lines', null=True, blank=True,
        verbose_name='customer payment',
    )
    supplier_payment = models.ForeignKey(
        SupplierPayment, on_delete=models.PROTECT, related_name='statement_lines', null=True, blank=True
    )
    expense = models.ForeignKey(Expense, on_delete=models.PROTECT, related_name='statement_lines', null=True, blank=True)
    transfer = models.ForeignKey(Transfer, on_delete=models.PROTECT, related_name='statement_lines', null=True, blank=True)

    class Meta:
        verbose_name = 'statement line'
        ordering = ['-line_date', '-id']
        constraints = [
            models.UniqueConstraint(fields=['payment'], name='line_payment_once'),
            models.UniqueConstraint(fields=['supplier_payment'], name='line_supplier_payment_once'),
            models.UniqueConstraint(fields=['expense'], name='line_expense_once'),
            # A transfer shows once on each of its two accounts.
            # As expressions, so the API doesn't read it as "a transfer is required".
            models.UniqueConstraint(F('transfer'), F('account'), name='line_transfer_once'),
        ]

    class Schema:
        menu = ('money', 60)
        icon = 'receipt'
        display_field = 'label'
        domains = {
            'payment': {'state': 'posted'}, 'supplier_payment': {'state': 'posted'},
            'expense': {'state': 'posted'}, 'transfer': {'state': 'posted'},
        }
        field_types = {'money_in': 'currency', 'money_out': 'currency'}
        search_fields = ['description', 'reference']
        list_display = ['description', 'line_date', 'account', 'money_in', 'money_out', 'match']
        list_sort = [{'field': 'line_date', 'direction': 'desc'}]
        groups = [
            {'label': 'On the statement', 'fields': ['account', 'line_date', 'description', 'reference', 'money_in', 'money_out']},
            {'label': 'Matched to', 'fields': ['payment', 'supplier_payment', 'expense', 'transfer', 'match']},
        ]
        computed = {
            'match': {
                'label': 'Match',
                'type': 'selection',
                'description': 'Whether an entry in Clicker is matched to this line',
                'choices': [('matched', 'Matched'), ('unmatched', 'Not matched')],
                'tones': {'matched': 'positive', 'unmatched': 'warning'},
                'expression': over('payment', 'supplier_payment', 'expense', 'transfer')(
                    lambda context: Case(
                        When(
                            payment__isnull=True, supplier_payment__isnull=True, expense__isnull=True,
                            transfer__isnull=True, then=Value('unmatched'),
                        ),
                        default=Value('matched'), output_field=CharField(),
                    )
                ),
            },
        }
        views = [{'key': 'unmatched', 'label': 'Not matched', 'filters': ['match:in:unmatched']}]
        default_grants = {ACCOUNTS: ['view_statementline', 'add_statementline', 'change_statementline']}

    @property
    def label(self):
        return f'{self.line_date:%d %b %Y} · {self.description}'

    def __str__(self):
        return self.label

    @property
    def signed(self):
        return (self.money_in or NOTHING) - (self.money_out or NOTHING)

    def clean(self):
        if (self.money_in is None) == (self.money_out is None):
            raise ValidationError({'money_in': 'Give money in or money out, one of the two.'})
        if not self.account_id or not self.line_date:
            return
        if self.line_date < self.account.opening_date:
            raise ValidationError({'line_date': 'This is before the account’s opening date.'})
        dates = [self.line_date]
        if self.pk:
            dates += StatementLine.objects.filter(pk=self.pk).values_list('line_date', flat=True)
        through = done_through(self.account_id)
        if through and min(dates) <= through:
            raise ValidationError(f'This account is reconciled up to {through:%d %b %Y}, so lines up to then are final.')
        chosen = [source for source in SOURCES if getattr(self, f'{source[0]}_id')]
        if len(chosen) > 1:
            raise ValidationError({chosen[1][0]: 'A line is matched to one entry.'})
        for name, _, _, amount_field, sides in chosen:
            record = getattr(self, name)
            signs = [sign for field, sign in sides if getattr(record, f'{field}_id') == self.account_id]
            if record.state != 'posted' or not signs:
                raise ValidationError({name: 'Choose an approved entry on this account.'})
            if signs[0] * getattr(record, amount_field) != self.signed:
                raise ValidationError({name: f'That entry is for {format_money(getattr(record, amount_field))}.'})


class Reconciliation(ClickerModel):
    """A statement's closing balance, proved against what Clicker holds."""

    STATE_CHOICES = [('open', 'Open'), ('done', 'Reconciled')]

    account = models.ForeignKey(MoneyAccount, on_delete=models.PROTECT, related_name='reconciliations')
    statement_date = models.DateField(help_text='The last day the statement covers.')
    statement_balance = _money(help_text='The closing balance printed on the statement.')
    state = models.CharField(max_length=8, choices=STATE_CHOICES, default='open', editable=False)
    book_balance = _money(default=0, editable=False, verbose_name='balance in Clicker')
    not_on_statement = _money(default=0, editable=False, help_text='Entries in Clicker the bank has not shown yet.')
    difference = _money(default=0, editable=False)
    unmatched_lines = models.PositiveIntegerField('statement lines not matched', default=0, editable=False)

    class Meta:
        ordering = ['-statement_date', '-id']
        constraints = [
            models.UniqueConstraint(fields=['account', 'statement_date'], name='reconciliation_once'),
        ]

    class Schema:
        menu = ('money', 55)
        icon = 'check-check'
        display_field = 'label'
        archive_field = None
        domains = {'account': {'active': True}}
        field_types = {
            'statement_balance': 'currency', 'book_balance': 'currency', 'not_on_statement': 'currency',
            'difference': 'currency',
        }
        read_only_fields = ['book_balance', 'not_on_statement', 'difference', 'unmatched_lines']
        on_save = 'on_save'
        list_display = ['account', 'statement_date', 'statement_balance', 'difference', 'unmatched_lines', 'state']
        list_sort = [{'field': 'statement_date', 'direction': 'desc'}]
        groups = [
            {'label': 'Statement', 'fields': ['account', 'statement_date', 'statement_balance']},
            {'label': 'Check', 'fields': ['book_balance', 'not_on_statement', 'difference', 'unmatched_lines']},
        ]
        workflow = {
            'field': 'state',
            'path': ['open', 'done'],
            'tones': {'done': 'positive'},
            'locked': ['done'],
            'transitions': {
                'match': {'label': 'Match and check', 'from': ['open'], 'to': 'open', 'run': 'match',
                          'hint': 'Matches each statement line to the one entry with the same amount within five days.'},
                'finish': {'label': 'Finish', 'from': ['open'], 'to': 'done', 'run': 'finish',
                           'hint': 'The lines and entries up to this date become final.'},
            },
        }
        default_grants = {
            ACCOUNTS: ['view_reconciliation', 'add_reconciliation', 'change_reconciliation', 'match_reconciliation',
                       'finish_reconciliation'],
        }

    @property
    def label(self):
        return f'{self.account.name} · {self.statement_date:%d %b %Y}'

    def __str__(self):
        return self.label

    def clean(self):
        if not (self.account_id and self.statement_date):
            return
        if self.statement_date < self.account.opening_date:
            raise ValidationError({'statement_date': 'This is before the account’s opening date.'})
        if self.statement_date > computed.today() and self.statement_date > timezone.localdate():
            raise ValidationError({'statement_date': 'This date hasn’t come yet.'})
        through = done_through(self.account_id)
        if self.state == 'open' and through and self.statement_date <= through:
            raise ValidationError({'statement_date': f'Already reconciled up to {through:%d %b %Y}.'})

    def on_save(self, ctx, created):
        self.work_out(ctx)

    def lines_in_reach(self):
        return StatementLine.objects.filter(account=self.account_id, line_date__lte=self.statement_date)

    def figures(self):
        """
        The statement should show what Clicker holds, less whatever the bank
        hasn't shown yet. What is left over is the difference to explain.
        """
        account = self.account
        lines = list(self.lines_in_reach())
        seen = {
            (name, getattr(line, f'{name}_id'))
            for line in lines for name, *_ in SOURCES if getattr(line, f'{name}_id')
        }
        book, waiting = account.opening_balance, NOTHING
        for name, record, _, amount in movements(account, self.statement_date):
            book += amount
            if (name, record.pk) not in seen:
                waiting += amount
        unmatched = sum(1 for line in lines if not any(getattr(line, f'{name}_id') for name, *_ in SOURCES))
        return {
            'book_balance': book,
            'not_on_statement': waiting,
            'difference': self.statement_balance - (book - waiting),
            'unmatched_lines': unmatched,
        }

    def settle_figures(self):
        """Inside a step, whose own audit entry records what changed."""
        for name, value in self.figures().items():
            setattr(self, name, value)
        self.save()

    def work_out(self, ctx):
        figures = self.figures()
        if any(getattr(self, name) != value for name, value in figures.items()):
            actions.change(ctx, self, **figures)

    def match(self, ctx):
        through = self.statement_date + datetime.timedelta(days=MATCH_DAYS)
        taken = {
            name: set(StatementLine.objects.exclude(**{name: None}).values_list(name, flat=True))
            for name, *_ in SOURCES if name != 'transfer'
        }
        taken['transfer'] = set(
            StatementLine.objects.filter(account=self.account_id).exclude(transfer=None).values_list('transfer', flat=True)
        )
        free = [m for m in movements(self.account, through) if m[1].pk not in taken[m[0]]]
        unmatched = self.lines_in_reach().filter(**{f'{name}__isnull': True for name, *_ in SOURCES})
        for line in unmatched.order_by('line_date', 'pk'):
            near = [
                m for m in free
                if m[3] == line.signed and abs((m[2] - line.line_date).days) <= MATCH_DAYS
            ]
            if line.reference:
                same = [m for m in near if getattr(m[1], 'reference', '') == line.reference]
                near = same or near
            # Only when there is no doubt: two candidates are a person's call.
            if len(near) == 1:
                name, record = near[0][:2]
                actions.change(ctx, line, **{name: record}, summary='Matched automatically')
                free.remove(near[0])
        self.settle_figures()

    def finish(self, ctx):
        figures = self.figures()
        if figures['unmatched_lines']:
            raise actions.Refused(f'{figures["unmatched_lines"]} statement lines aren’t matched yet.')
        if figures['difference']:
            raise actions.Refused(
                f'The statement and Clicker differ by {format_money(figures["difference"])}, so this can’t be finished.'
            )
        self.settle_figures()
