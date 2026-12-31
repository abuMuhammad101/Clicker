"""
The shared receivables core: customer bills, payments allocated oldest-first,
and reductions (corrections, credits, write-offs) that a second person
approves. Every pack sits on it.

Money rules, each enforced here and proved by a test:

- A bill's total is recalculated from its lines while it is a Draft, and
  frozen when it is posted. A posted bill is never edited; it is reduced only
  by an approved Adjustment.
- `amount_paid` and `amount_adjusted` are server-owned: only an allocation
  and an approved adjustment change them, in the same transaction as the
  thing that caused it, each with an audit entry that says so.
- A payment is allocated across the customer's open bills oldest-first (due
  date, then number) when it is posted. Rows are locked in that order, so two
  cashiers posting at once cannot over-allocate a bill. What is left over is
  the customer's advance, and is applied to the next bill they are sent.
- A payment's (method, reference) is unique among payments not cancelled:
  the same bank transaction cannot be posted twice.
- Whoever requests an adjustment cannot approve it; above the configured
  threshold a second Manager must.
"""
import datetime
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.db.models import (
    Case,
    CharField,
    DecimalField,
    DurationField,
    ExpressionWrapper,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, ExtractDay, Round
from django.utils import timezone

from core.models import Business, Contact
from foundation import actions, computed
from foundation.computed import over
from foundation.models import ClickerModel, Workspace
from foundation.money import format_money, money_token, quantize
from foundation.rules import USER
from stock import services as stock

from . import fbr, services
from .expressions import BALANCE, MONEY, ZERO, customer_advance, customer_outstanding

RECOVERY_OFFICER = 'Recovery officer'
BILLING_OFFICER = 'Billing officer'
CASHIER = 'Cashier'

# A recovery officer sees only the customers whose case they own, and so only
# those customers' bills, payments and adjustments.
OWN_CUSTOMERS = {'customer__recovery_cases__owner__user_id': USER}


def _open_balance(context):
    return Q(state='posted', amount_total__gt=F('amount_paid') + F('amount_adjusted'))


_backfilling = ContextVar('clicker_backfilling', default=False)


@contextmanager
def backfilling():
    """For a seed that writes a story's history: old dates in it need no exception."""
    token = _backfilling.set(True)
    try:
        yield
    finally:
        _backfilling.reset(token)


def closed_through():
    """The last day of the latest closed month; nothing dated on or before it can be posted or cancelled."""
    latest = ClosedMonth.objects.filter(active=True).order_by('-month').first()
    if latest is None:
        return None
    return (latest.month + datetime.timedelta(days=32)).replace(day=1) - datetime.timedelta(days=1)


def closed_refusal(date):
    end = closed_through()
    if end and date <= end:
        return f'It is dated {date:%d %b %Y} and the books are closed up to {end:%d %b %Y}.'
    return None


def date_refusal(date):
    if date > timezone.localdate() and date > computed.today():
        return f'It is dated {date:%d %b %Y}, which hasn’t come yet.'
    return closed_refusal(date)


def date_problems(date):
    if not _backfilling.get() and date < computed.today() - datetime.timedelta(days=365):
        return [{'text': f'It is dated {date:%d %b %Y}, more than a year ago.'}]
    return []


@over('state', 'amount_total', 'amount_paid', 'amount_adjusted', 'due_date')
def payment_status(context):
    """Paid, overdue, partly paid or not paid, for a posted bill; nothing for a draft or a cancelled one."""
    settled = F('amount_paid') + F('amount_adjusted')
    return Case(
        When(~Q(state='posted'), then=Value(None)),
        When(Q(amount_total__lte=settled), then=Value('paid')),
        When(Q(due_date__lt=context.today), then=Value('overdue')),
        When(Q(amount_paid__gt=0) | Q(amount_adjusted__gt=0), then=Value('partly_paid')),
        default=Value('not_paid'),
        output_field=CharField(),
    )


@over('state', 'amount_total', 'amount_paid', 'amount_adjusted', 'due_date')
def days_overdue(context):
    """Days past the due date (negative before it) while the bill has a balance; empty otherwise."""
    elapsed = ExtractDay(ExpressionWrapper(Value(context.today) - F('due_date'), output_field=DurationField()))
    return Case(When(_open_balance(context), then=elapsed), default=Value(None), output_field=IntegerField())


@over()
def paid_this_month(context):
    """What was collected against this bill by payments dated this month."""
    start = context.today.replace(day=1)
    collected = (
        PaymentAllocation.objects.filter(
            bill=OuterRef('pk'),
            reversed=False,
            payment__state='posted',
            payment__payment_date__gte=start,
            payment__payment_date__lte=context.today,
        )
        .order_by()
        .values('bill')
        .annotate(total=Sum('amount'))
        .values('total')
    )
    return Coalesce(Subquery(collected, output_field=MONEY), ZERO)


class Bill(ClickerModel):
    STATE_CHOICES = [('draft', 'Draft'), ('posted', 'Posted'), ('cancelled', 'Cancelled')]

    number = models.CharField(max_length=32, blank=True, editable=False)
    customer = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='bills')
    branch = models.ForeignKey(
        'core.Branch', on_delete=models.PROTECT, related_name='bills', null=True, blank=True,
        help_text='Where it was sold from. Leave blank if you have one branch.',
    )
    issue_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField(
        null=True, blank=True, help_text='Leave blank to use the customer’s payment terms.'
    )
    amount_total = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    # Sales tax included in the total.
    amount_tax = models.DecimalField('sales tax', max_digits=14, decimal_places=2, default=0, db_default=0, editable=False)
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    amount_adjusted = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    notes = models.TextField(blank=True, help_text='Anything the customer or an approver should know about this invoice.')
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default='draft', editable=False)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name='+', verbose_name='poster',
    )
    # Who it was addressed to on the day it was posted: the printed invoice doesn't change afterwards.
    billed_to = models.JSONField(default=dict, blank=True, editable=False)
    # The sender's details as they stood at posting: tax numbers and where to pay.
    billed_from = models.JSONField(default=dict, blank=True, db_default={}, editable=False)
    # FBR's own number for a goods invoice it has been sent (see billing.fbr).
    fbr_number = models.CharField('FBR invoice number', max_length=40, blank=True, default='', db_default='', editable=False)
    fbr_sent_at = models.DateTimeField('sent to FBR', null=True, blank=True, editable=False)
    fbr_error = models.CharField('FBR problem', max_length=500, blank=True, default='', db_default='', editable=False)

    class Meta:
        ordering = ['-issue_date', '-id']
        verbose_name = 'invoice'
        indexes = [
            models.Index(fields=['state'], name='bill_state'),
            models.Index(fields=['due_date'], name='bill_due_date'),
            models.Index(fields=['issue_date'], name='bill_issue_date'),
            models.Index(fields=['customer', 'state'], name='bill_customer_state'),
            models.Index(fields=['number'], name='bill_number'),
        ]

    class Schema:
        links = {'from': ['job', 'water_link.run'], 'to': ['allocations.payment', 'adjustments']}
        menu = ('sales', 10)
        icon = 'receipt'
        display_field = 'label'
        # What people call a bill when they ask Command for one.
        also_called = ['bill', 'bills']
        archive_field = None
        field_types = {'amount_total': 'currency', 'amount_tax': 'currency', 'amount_paid': 'currency', 'amount_adjusted': 'currency'}
        domains = {'customer': {'is_customer': True}}
        read_only_fields = ['amount_total', 'amount_tax', 'amount_paid', 'amount_adjusted', 'fbr_number', 'fbr_sent_at', 'fbr_error']
        numbering = {'field': 'number', 'prefix': 'BILL', 'digits': 5, 'year': 'financial'}
        on_save = 'on_save'
        search_fields = ['number']
        # `notes` stays off it: gate-out writes what wasn't approved there, for the company's own eyes.
        document = {
            'title': 'Invoice',
            'to': 'customer',
            'from_record': 'branch',
            'from_fields': ['address', 'city', 'phone'],
            'to_frozen': 'billed_to',
            'to_fields': ['street', 'street2', 'city', 'state', 'tax_id'],
            'facts': ['number', 'issue_date', 'due_date'],
            'lines': 'lines',
            'line_columns': ['description', 'quantity', 'unit_price', 'amount'],
            # Only on a bill that charges tax, and only where a line has something to show.
            'tax_columns': ['tax_code', 'tax_percent', 'tax', 'gross'],
            'taxed_when': 'amount_tax',
            'extras': 'document_extras',
            'totals': [
                {'field': 'amount_untaxed', 'label': 'Value excluding sales tax', 'when': 'amount_tax'},
                {'field': 'amount_tax', 'label': 'Sales tax', 'hide_zero': True},
                {'field': 'amount_total', 'label': 'Total'},
                {'field': 'amount_paid', 'label': 'Paid', 'hide_zero': True},
                {'field': 'amount_adjusted', 'label': 'Reductions', 'hide_zero': True},
                {'field': 'balance', 'label': 'Balance due'},
            ],
            'final': ['posted'],
        }
        list_display = ['customer', 'number', 'issue_date', 'due_date', 'amount_total', 'balance', 'payment_status', 'state']
        list_sort = [{'field': 'issue_date', 'direction': 'desc'}]

        groups = [
            {'label': 'Invoice', 'fields': ['number', 'customer', 'branch', 'issue_date', 'due_date', 'notes']},
            {'label': 'FBR', 'fields': ['fbr_number', 'fbr_sent_at', 'fbr_error']},
            {
                'label': 'Amounts',
                'fields': ['amount_tax', 'amount_total', 'amount_paid', 'amount_adjusted', 'balance', 'payment_status', 'days_overdue'],
            },
        ]
        related_lists = [
            {'relation': 'lines', 'label': 'Items', 'lead': True, 'columns': ['product', 'description', 'quantity', 'unit_price', 'tax_rate', 'amount', 'pass_through']},
            {'relation': 'allocations', 'label': 'Payments applied', 'columns': ['payment', 'amount', 'reversed']},
            {'relation': 'adjustments', 'label': 'Credits & write-offs', 'columns': ['number', 'kind', 'amount', 'state']},
        ]
        computed = {
            'amount_untaxed': {
                'label': 'Value excluding sales tax',
                'type': 'currency',
                'description': 'Total − Sales tax',
                'expression': over('amount_total', 'amount_tax')(
                    lambda context: F('amount_total') - F('amount_tax')
                ),
                'form': False,
            },
            'balance': {
                'label': 'Balance',
                'type': 'currency',
                'expression': BALANCE,
                'description': 'Total − Paid − Adjusted',
            },
            'payment_status': {
                'label': 'Payment status',
                'type': 'selection',
                'expression': payment_status,
                'description': 'Paid, overdue, partly paid or not paid, from what has been paid and the due date',
                'choices': [
                    ('not_paid', 'Not paid'),
                    ('partly_paid', 'Partly paid'),
                    ('paid', 'Paid'),
                    ('overdue', 'Overdue'),
                ],
                'tones': {'not_paid': 'neutral', 'partly_paid': 'info', 'paid': 'positive', 'overdue': 'danger'},
            },
            'days_overdue': {
                'label': 'Days overdue',
                'type': 'integer',
                'expression': days_overdue,
                'description': 'Days past the due date while the invoice has a balance, in Karachi time',
                'buckets': [
                    {'label': 'Not yet due', 'max': -1},
                    {'label': '0–30 days', 'min': 0, 'max': 30},
                    {'label': '31–60 days', 'min': 31, 'max': 60},
                    {'label': '61–90 days', 'min': 61, 'max': 90},
                    {'label': '91–180 days', 'min': 91, 'max': 180},
                    {'label': 'Over 180 days', 'min': 181},
                ],
            },
            'paid_this_month': {
                'label': 'Collected this month',
                'type': 'currency',
                'expression': paid_this_month,
                'description': 'Payments allocated to this invoice, dated this month',
                'requires': ['billing.paymentallocation'],
                'form': False,
            },
        }
        summaries = [
            {'label': 'Outstanding', 'icon': 'wallet', 'tone': 'info', 'aggregate': 'sum', 'field': 'balance', 'filter': ['state:in:posted']},
            {'label': 'Overdue', 'icon': 'alarm-clock', 'tone': 'danger', 'aggregate': 'sum', 'field': 'balance', 'filter': ['payment_status:in:overdue']},
            {'label': 'Collected this month', 'icon': 'circle-check', 'tone': 'positive', 'aggregate': 'sum', 'field': 'paid_this_month'},
            {'label': 'Invoices', 'icon': 'receipt', 'tone': 'accent', 'aggregate': 'count', 'filter': ['state:in:posted']},
        ]
        # What a bill is opened to find out: how much, how much has come in, what is left and how late it is.
        record_summaries = [
            {'label': 'Total', 'aggregate': 'sum', 'field': 'amount_total'},
            {'label': 'Paid', 'aggregate': 'sum', 'field': 'amount_paid'},
            {'label': 'Balance', 'aggregate': 'sum', 'field': 'balance'},
            {'label': 'Days overdue', 'aggregate': 'sum', 'field': 'days_overdue'},
        ]
        views = [
            {
                'key': 'aging',
                'label': 'Aging',
                'filters': ['state:in:posted', 'balance:gte:0.01'],
                'group_by': 'days_overdue',
                # Every bucket shows its count and total; the oldest, where the money is, is open.
                'collapsed': ['0', '1', '2', '3', '4'],
                'ordering': '-balance',
            },
            {
                'key': 'overdue_90',
                'label': 'Overdue over 90 days',
                'filters': ['state:in:posted', 'days_overdue:gte:91'],
                'group_by': 'days_overdue',
                'ordering': '-balance',
            },
            {
                'key': 'posted_this_month',
                'label': 'Posted this month',
                'filters': ['state:in:posted', 'issue_date:preset:this_month'],
                'ordering': '-amount_total',
            },
            {'key': 'drafts', 'label': 'Drafts', 'filters': ['state:in:draft'], 'ordering': '-issue_date'},
        ]
        guide = {
            'order': 60,
            'title': 'Send your first invoice',
            'why': 'With your name at the top. Clicker watches who has paid.',
            'tip': 'Choose the customer and save, add what they’re paying for, then Post. Print it from the same screen.',
            'filter': {'state': 'posted'},
        }
        workflow = {
            'field': 'state',
            'path': ['draft', 'posted'],
            'tones': {'posted': 'positive'},
            'locked': ['posted', 'cancelled'],
            'transitions': {
                'post': {
                    'label': 'Post',
                    'from': ['draft'],
                    'to': 'posted',
                    'run': 'freeze',
                    'check': 'check_post',
                    'needs': 'needs_to_post',
                    'records_actor': 'posted_by',
                    'hint': 'Once posted, it can’t be edited, only reduced by an approved credit.',
                },
                'send_to_fbr': {
                    'label': 'Send to FBR',
                    'from': ['posted'],
                    'to': 'posted',
                    'when': 'fbr_due',
                    'run': 'report_to_fbr',
                    'unavailable': 'There is nothing to send to FBR for this invoice.',
                },
                'cancel': {
                    'label': 'Cancel',
                    'from': ['draft', 'posted'],
                    'to': 'cancelled',
                    'check': 'check_cancel',
                    'run': 'return_stock',
                    'confirm': 'It keeps its number and can’t be posted afterwards.',
                    'not_by': 'posted_by',
                    # The business owner may cancel their own, with the reason `reason` asks for.
                    'owner_may': True,
                    'reason': ['posted'],
                    'optional': True,
                    'barred': 'You posted this invoice, so cancelling it takes someone else.',
                },
            },
        }
        record_rules = [{'role': RECOVERY_OFFICER, 'filter': OWN_CUSTOMERS}]
        default_grants = {
            BILLING_OFFICER: ['view_bill', 'add_bill', 'change_bill', 'post_bill', 'send_to_fbr_bill'],
            'Cashier': ['view_bill'],
            'Salesperson': ['view_bill', 'add_bill', 'change_bill', 'post_bill', 'send_to_fbr_bill'],
            RECOVERY_OFFICER: ['view_bill'],
            # A clearing agency: Accounts prepares and posts invoices; the Coordinator reads them.
            'Accounts': ['view_bill', 'add_bill', 'change_bill', 'post_bill', 'send_to_fbr_bill', 'cancel_bill'],
            'Coordinator': ['view_bill'],
        }

    # ---- validation and defaults

    def clean(self):
        if self.customer_id and not self.customer.is_customer:
            raise ValidationError({'customer': 'Choose a customer: this contact isn’t marked as one.'})

    def on_save(self, ctx, created):
        """A bill with no due date falls due when the customer's payment terms say."""
        if self.due_date is None:
            self.due_date = self.issue_date + datetime.timedelta(days=self.customer.payment_terms_days)
            self.save(update_fields=['due_date'])

    @property
    def label(self):
        return f'{self.number} · {self.customer.name}' if self.number else self.customer.name

    def __str__(self):
        return self.label

    @property
    def balance_value(self):
        return self.amount_total - self.amount_paid - self.amount_adjusted

    # ---- totals

    def recalculate(self, ctx, summary=''):
        """The total, from the lines, with each line rounded to the paisa. Only while the bill is open to edit."""
        lines = list(self.lines.all())
        tax = sum((line.tax_value for line in lines), Decimal('0.00'))
        total = sum((line.amount_value for line in lines), Decimal('0.00')) + tax
        if (total, tax) != (self.amount_total, self.amount_tax):
            actions.change(ctx, self, amount_total=total, amount_tax=tax, summary=summary)

    # ---- transitions

    def check_post(self, user):
        if not self.lines.exists():
            return 'Add at least one item before posting.'
        return date_refusal(self.issue_date) or self.tax_refusal() or self.fbr_refusal()

    # ---- the sales tax invoice (Sindh Sales Tax on Services Rules 2011, rule 29)

    def charges_services_tax(self):
        """Taxed, and on services only: the one tax invoice Clicker can issue. Goods go through FBR."""
        kinds = set(self.lines.filter(tax_percent__gt=0).values_list('tax_rate__kind', flat=True))
        return kinds == {'services'}

    def tax_invoice_gaps(self):
        """What rule 29 asks for that isn't there yet, as things to go and fill in."""
        business = Business.objects.first()
        gaps = []
        if not (business and business.sales_tax_number):
            gaps.append('your sales tax registration number (Setup, Business details)')
        if not (business and business.address):
            gaps.append('your business address (Setup, Business details)')
        if not self.customer.tax_id:
            gaps.append('the customer’s NTN, sales tax number or CNIC')
        if not (self.customer.street or self.customer.city):
            gaps.append('the customer’s address')
        if self.lines.filter(tax_percent__gt=0, tax_code='').exists():
            gaps.append('the service code on each taxed item')
        return gaps

    def tax_refusal(self):
        if not self.charges_services_tax():
            return None
        gaps = self.tax_invoice_gaps()
        return f'A sales tax invoice needs {"; ".join(gaps)}.' if gaps else None

    # ---- goods, reported to FBR (Sales Tax Rules 2006, Chapter XIV)

    def taxed_kinds(self):
        return set(self.lines.filter(tax_rate__isnull=False).values_list('tax_rate__kind', flat=True))

    def for_fbr(self):
        return fbr.configured() and self.taxed_kinds() == {'goods'}

    def fbr_due(self):
        return self.state == 'posted' and not self.fbr_number and self.for_fbr()

    def fbr_refusal(self):
        if not fbr.configured() or 'goods' not in self.taxed_kinds():
            return None
        if 'services' in self.taxed_kinds():
            return 'Put goods and services on separate invoices: they are reported to different tax offices.'
        business = Business.objects.first()
        gaps = []
        if not (business and business.tax_number and business.address and business.province):
            gaps.append('your NTN, address and province (Setup, Business details)')
        if not (self.customer.street or self.customer.city):
            gaps.append('the customer’s address')
        if self.customer.state.strip().lower() not in {label.lower() for _, label in Business.PROVINCE_CHOICES}:
            gaps.append('the customer’s province, in their State field')
        if self.lines.filter(tax_rate__isnull=True).exists():
            gaps.append('a sales tax rate on every item (use a 0% rate where none is due)')
        if self.lines.filter(tax_code='').exists():
            gaps.append('the HS code on every item')
        return f'An FBR invoice needs {"; ".join(gaps)}.' if gaps else None

    def report_to_fbr(self, ctx):
        bill = Bill.objects.select_for_update().get(pk=self.pk)
        try:
            fbr.send(ctx, bill)
        except fbr.FbrError as error:
            raise actions.Refused(str(error))
        self.refresh_from_db()

    def sender_details(self):
        """The sender's lines and where to pay, as they stand now."""
        business = Business.objects.first()
        name = Workspace.objects.filter(pk=Workspace.SINGLETON).values_list('name', flat=True).first() or ''
        if business is None:
            return {'name': name, 'lines': [], 'pay_to': []}
        lines = [
            ', '.join(part for part in (business.address, business.city) if part),
            business.phone,
            f'NTN {business.tax_number}' if business.tax_number else '',
            f'Sales tax no. {business.sales_tax_number}' if business.sales_tax_number else '',
        ]
        pay_to = [business.bank_name, business.bank_account_title, business.bank_account_number]
        return {'name': name, 'lines': [line for line in lines if line], 'pay_to': [part for part in pay_to if part]}

    def document_extras(self):
        """The heading, the foot and the sender's details of the printed page (see data.document)."""
        sender = self.billed_from or self.sender_details()
        # A posted bill was checked when it was posted and keeps its sender; a draft is checked as it stands.
        taxed = self.amount_tax > 0 and self.charges_services_tax()
        complete = taxed and (self.state != 'draft' or not self.tax_invoice_gaps())
        note, stamp = '' if complete else 'This is not a sales tax invoice.', None
        if self.fbr_number:
            complete, note = True, ''
            stamp = {'label': 'FBR invoice number', 'code': self.fbr_number}
        elif self.state == 'posted' and self.for_fbr():
            note = 'Offline invoice: to be reported to FBR within 24 hours. It is not yet a sales tax invoice.'
        return {
            'title': 'Sales tax invoice' if complete else 'Invoice',
            'note': note,
            'stamp': stamp,
            'from_lines': sender['lines'],
            'pay_to': sender['pay_to'],
        }

    def needs_to_post(self, user):
        problems = date_problems(self.issue_date)
        for line in self.lines.filter(pass_through=True):
            if line.approved_amount is None:
                problems.append({
                    'text': f'“{line.description}” is billed as paid for the customer, but no approved cost backs it.',
                    'record': line,
                })
            elif line.amount_value != line.approved_amount:
                problems.append({
                    'text': f'“{line.description}” is {format_money(line.amount_value)}, but {format_money(line.approved_amount)} was approved.',
                    'record': line,
                })
        return problems

    def freeze(self, ctx):
        """Posting: the total is final, and any advance the customer holds is applied."""
        self.recalculate(ctx)
        self.refresh_from_db()
        if self.amount_total <= 0:
            raise actions.Refused('This invoice needs a total above zero before it can be posted.')
        if self.branch_id is None:
            self.branch = stock.only_branch()
            self.save(update_fields=['branch'])
        stock.sell(ctx, self)
        self.billed_to = self.addressee()
        self.billed_from = self.sender_details()
        self.save(update_fields=['billed_to', 'billed_from'])
        services.apply_advances(ctx, self)
        if self.for_fbr():
            transaction.on_commit(lambda: fbr.send_after_posting(ctx, self.pk))

    def addressee(self):
        """The customer as the printed document words them, to keep with a posted bill."""
        declared = self.Schema.document
        party = self.customer
        return {
            'name': party.__str__(),
            'fields': {name: str(getattr(party, name) or '') for name in declared['to_fields']},
        }

    def return_stock(self, ctx):
        stock.unsell(ctx, self)

    def check_cancel(self, user):
        if self.state == 'posted' and closed_refusal(self.issue_date):
            return closed_refusal(self.issue_date)
        if self.fbr_number:
            return 'It has been reported to FBR, so reduce it with a credit note instead.'
        if self.amount_paid or self.amount_adjusted:
            return 'Payments or reductions have been applied to this invoice, so it can’t be cancelled.'
        return None


class BillLine(ClickerModel):
    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name='lines', verbose_name='invoice')
    product = models.ForeignKey(
        'catalog.Product', on_delete=models.PROTECT, related_name='bill_lines', null=True, blank=True,
        help_text='Pick one and its name and price fill in when you save.',
    )
    description = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1, validators=[MinValueValidator(Decimal('0'))])
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, blank=True, validators=[MinValueValidator(Decimal('0'))])
    tax_rate = models.ForeignKey(
        'core.TaxRate', on_delete=models.PROTECT, related_name='+', null=True, blank=True,
        verbose_name='sales tax', help_text='Added on top of the price. A product with one fills it in.',
    )
    # The rate as it was charged, so a printed invoice never changes.
    tax_percent = models.DecimalField('rate %', max_digits=5, decimal_places=2, default=0, db_default=0, editable=False)
    tax_code = models.CharField(
        'code', max_length=32, blank=True, default='', db_default='', help_text='CPC code for a service, HS code for goods.'
    )
    pass_through = models.BooleanField(
        default=False,
        help_text='Money paid to someone else on the customer’s behalf and billed back at cost: the agency’s own charge is not this.',
    )
    # What was approved for this cost, when an approved cost put the line here.
    approved_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, editable=False)

    class Meta:
        ordering = ['id']
        verbose_name = 'item'

    class Schema:
        icon = 'list'
        nav = False
        display_field = 'description'
        groups = [
            {'label': 'Item', 'fields': ['bill', 'product', 'description', 'quantity', 'unit_price', 'amount']},
            {'label': 'Sales tax', 'fields': ['tax_rate', 'tax_code', 'tax_percent', 'tax', 'gross']},
            # Only work done on someone's behalf passes costs on.
            {'label': 'Costs passed on', 'fields': ['pass_through'], 'requires': ['clearance.job']},
        ]
        field_types = {'unit_price': 'currency'}
        read_only_fields = ['tax_percent']
        on_save = 'on_save'
        list_display = ['product', 'description', 'quantity', 'unit_price', 'tax_rate', 'amount', 'pass_through']
        list_sort = [{'field': 'id', 'direction': 'asc'}]
        computed = {
            'amount': {
                'label': 'Amount',
                'type': 'currency',
                'expression': over('quantity', 'unit_price')(
                    lambda context: Round(F('quantity') * F('unit_price'), 2)
                ),
                'description': 'Quantity × Unit price, to the paisa',
            },
            'tax': {
                'label': 'Sales tax',
                'type': 'currency',
                'expression': over('quantity', 'unit_price', 'tax_percent')(
                    lambda context: Round(Round(F('quantity') * F('unit_price'), 2) * F('tax_percent') / Value(Decimal('100')), 2)
                ),
                'description': 'Amount × Rate, to the paisa',
            },
            'gross': {
                'label': 'Including tax',
                'type': 'currency',
                'expression': over('quantity', 'unit_price', 'tax_percent')(
                    lambda context: Round(F('quantity') * F('unit_price'), 2)
                    + Round(Round(F('quantity') * F('unit_price'), 2) * F('tax_percent') / Value(Decimal('100')), 2)
                ),
                'description': 'Amount + Sales tax',
            },
        }
        record_rules = [{'role': RECOVERY_OFFICER, 'filter': {'bill__' + key: value for key, value in OWN_CUSTOMERS.items()}}]
        default_grants = {
            BILLING_OFFICER: ['view_billline', 'add_billline', 'change_billline'],
            'Cashier': ['view_billline'],
            'Salesperson': ['view_billline', 'add_billline', 'change_billline'],
            RECOVERY_OFFICER: ['view_billline'],
            'Accounts': ['view_billline', 'add_billline', 'change_billline'],
            'Coordinator': ['view_billline'],
        }

    def clean(self):
        was = BillLine.objects.filter(pk=self.pk).values_list('bill_id', flat=True).first() if self.pk else None
        if was is not None and was != self.bill_id:
            # Checking only the new bill would let a line walk off a posted one.
            raise ValidationError({'bill': 'A line can’t be moved to another invoice.'})
        if self.bill_id and self.bill.state != 'draft':
            raise ValidationError(
                {'bill': f'This invoice is {self.bill.get_state_display()}, so its lines can’t be changed.'}
            )
        self._from_product()
        errors = {}
        if not self.description:
            errors['description'] = 'Say what this is, or pick a product.'
        if self.unit_price is None:
            errors['unit_price'] = 'Give a price, or pick a product that has one.'
        if errors:
            raise ValidationError(errors)

    def _from_product(self):
        """What the line leaves blank, its product answers."""
        if self.product_id:
            self.description = self.description or self.product.name
            if self.unit_price is None:
                self.unit_price = self.product.sales_price
            # Only as the line is added: clearing the tax on it afterwards stays cleared.
            if self._state.adding:
                self.tax_rate = self.tax_rate or self.product.tax_rate
                self.tax_code = self.tax_code or self.product.tax_code
        self.tax_percent = self.tax_rate.percent if self.tax_rate else Decimal('0')

    def save(self, *args, **kwargs):
        self._from_product()
        super().save(*args, **kwargs)

    @property
    def amount_value(self):
        return quantize(self.quantity * self.unit_price)

    @property
    def tax_value(self):
        return quantize(self.amount_value * self.tax_percent / 100)

    def on_save(self, ctx, created):
        """The bill's total follows its lines, under the bill's row lock."""
        bill = Bill.objects.select_for_update().get(pk=self.bill_id)
        if bill.state != 'draft':
            raise actions.Refused(f'This invoice is {bill.get_state_display()}, so its lines can’t be changed.')
        bill.recalculate(ctx)

    def __str__(self):
        return self.description


class Payment(ClickerModel):
    STATE_CHOICES = [('draft', 'Draft'), ('posted', 'Posted'), ('cancelled', 'Cancelled')]
    METHOD_CHOICES = [
        ('onelink', '1Link'),
        ('bank_transfer', 'Bank transfer'),
        ('cheque', 'Cheque'),
        ('cash', 'Cash'),
    ]

    number = models.CharField(max_length=32, blank=True, editable=False)
    customer = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='payments')
    payment_date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    method = models.CharField(max_length=16, choices=METHOD_CHOICES, default='bank_transfer')
    reference = models.CharField(
        max_length=64,
        blank=True,
        help_text='The bank’s own reference. The same reference can’t be posted twice for one method.',
    )
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default='draft', editable=False)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT,
        related_name='+', verbose_name='poster',
    )
    received_in = models.ForeignKey(
        'finance.MoneyAccount', on_delete=models.PROTECT, related_name='customer_payments', null=True, blank=True,
        help_text='The account the money went into.',
    )
    tax_withheld = models.DecimalField(
        max_digits=14, decimal_places=2, default=0, db_default=0, validators=[MinValueValidator(Decimal('0.00'))],
        help_text='Tax the customer kept back and paid to the government for you. It settles their invoice too.',
    )
    certificate_reference = models.CharField(
        'tax certificate number', max_length=64, blank=True, default='', db_default=''
    )

    class Meta:
        ordering = ['-payment_date', '-id']
        indexes = [
            models.Index(fields=['state'], name='payment_state'),
            models.Index(fields=['payment_date'], name='payment_date'),
            models.Index(fields=['customer', 'state'], name='payment_customer_state'),
        ]
        constraints = [
            # The idempotency key: one bank transaction, one payment. A payment
            # that was cancelled (keyed wrongly, say) frees its reference.
            models.UniqueConstraint(
                fields=['method', 'reference'],
                condition=~Q(reference='') & ~Q(state='cancelled'),
                name='payment_reference_once_per_method',
                violation_error_message='A payment with this reference has already been recorded for this method.',
            )
        ]

    class Schema:
        links = {'from': ['allocations.bill']}
        menu = ('sales', 20)
        icon = 'banknote'
        display_field = 'label'
        field_types = {'amount': 'currency', 'tax_withheld': 'currency'}
        domains = {'customer': {'is_customer': True}, 'received_in': {'active': True}}
        numbering = {'field': 'number', 'prefix': 'PAY', 'digits': 5, 'year': 'financial'}
        on_save = 'on_save'
        search_fields = ['number', 'reference']
        list_display = ['customer', 'number', 'payment_date', 'method', 'reference', 'amount', 'advance', 'state']
        list_sort = [{'field': 'payment_date', 'direction': 'desc'}]
        groups = [
            {'label': 'Payment', 'fields': ['number', 'customer', 'payment_date', 'amount']},
            {'label': 'How it was paid', 'fields': ['method', 'reference', 'received_in']},
            {'label': 'Tax withheld', 'fields': ['tax_withheld', 'certificate_reference']},
            {'label': 'Where it went', 'fields': ['allocated', 'advance']},
        ]
        related_lists = [{'relation': 'allocations', 'label': 'Allocated to', 'columns': ['bill', 'amount', 'reversed']}]
        computed = {
            'allocated': {
                'label': 'Allocated to invoices',
                'type': 'currency',
                'description': 'The part of this payment applied to invoices',
                'requires': ['billing.paymentallocation'],
                'expression': over('amount')(
                    lambda context: Coalesce(
                        Subquery(
                            PaymentAllocation.objects.filter(payment=OuterRef('pk'), reversed=False)
                            .order_by()
                            .values('payment')
                            .annotate(total=Sum('amount'))
                            .values('total'),
                            output_field=MONEY,
                        ),
                        ZERO,
                    )
                ),
            },
            'advance': {
                'label': 'Advance',
                'type': 'currency',
                'description': 'What is left of a posted payment after it was applied to bills: money the customer holds with us',
                'requires': ['billing.paymentallocation'],
                'expression': over('amount', 'tax_withheld', 'state')(
                    lambda context: Case(
                        When(
                            state='posted',
                            then=F('amount') + F('tax_withheld')
                            - Coalesce(
                                Subquery(
                                    PaymentAllocation.objects.filter(payment=OuterRef('pk'), reversed=False)
                                    .order_by()
                                    .values('payment')
                                    .annotate(total=Sum('amount'))
                                    .values('total'),
                                    output_field=MONEY,
                                ),
                                ZERO,
                            ),
                        ),
                        default=ZERO,
                        output_field=MONEY,
                    )
                ),
            },
        }
        summaries = [
            {
                'label': 'Posted this month', 'icon': 'banknote', 'tone': 'positive',
                'aggregate': 'sum',
                'field': 'amount',
                'filter': ['state:in:posted', 'payment_date:preset:this_month'],
            },
            {'label': 'Held as advance', 'icon': 'piggy-bank', 'tone': 'info', 'aggregate': 'sum', 'field': 'advance'},
            {'label': 'Payments', 'icon': 'receipt-text', 'tone': 'accent', 'aggregate': 'count', 'filter': ['state:in:posted']},
        ]
        views = [
            {'key': 'this_month', 'label': 'Posted this month', 'filters': ['state:in:posted', 'payment_date:preset:this_month']},
            {'key': 'advances', 'label': 'Held as advance', 'filters': ['advance:gte:0.01'], 'ordering': '-advance'},
            {'key': 'by_method', 'label': 'By method', 'filters': ['state:in:posted'], 'group_by': 'method'},
        ]
        workflow = {
            'field': 'state',
            'path': ['draft', 'posted'],
            'tones': {'posted': 'positive'},
            'locked': ['posted', 'cancelled'],
            'transitions': {
                'post': {
                    'label': 'Post',
                    'from': ['draft'],
                    'to': 'posted',
                    'run': 'allocate',
                    'check': 'check_post',
                    'needs': 'needs_to_post',
                    'records_actor': 'posted_by',
                    'hint': 'It is applied to the customer’s oldest invoices first. Anything left stays with them as an advance.',
                },
                'cancel': {
                    'label': 'Cancel',
                    'from': ['draft', 'posted'],
                    'to': 'cancelled',
                    'run': 'reverse',
                    'check': 'check_cancel',
                    'not_by': 'posted_by',
                    'reason': ['posted'],
                    'optional': True,
                    'barred': 'You posted this payment, so cancelling it takes someone else.',
                    'confirm': 'Everything it was applied to is owed again, and the reference can be used once more.',
                },
            },
        }
        record_rules = [{'role': RECOVERY_OFFICER, 'filter': OWN_CUSTOMERS}]
        default_grants = {
            CASHIER: ['view_payment', 'add_payment', 'change_payment', 'post_payment'],
            'Salesperson': ['view_payment', 'add_payment', 'change_payment', 'post_payment'],
            BILLING_OFFICER: ['view_payment'],
            RECOVERY_OFFICER: ['view_payment'],
            # Whoever posted a payment can't cancel it, so someone besides the Owner has to be able to.
            'Accounts': ['view_payment', 'add_payment', 'change_payment', 'post_payment', 'cancel_payment'],
        }

    def clean(self):
        if self.customer_id and not self.customer.is_customer:
            raise ValidationError({'customer': 'Choose a customer: this contact isn’t marked as one.'})
        if self.method != 'cash' and not self.reference.strip():
            raise ValidationError({'reference': 'Enter the bank’s reference, so this payment can’t be posted twice.'})
        if self.reference and self.state != 'cancelled':
            clash = Payment.objects.filter(method=self.method, reference=self.reference).exclude(state='cancelled')
            if self.pk:
                clash = clash.exclude(pk=self.pk)
            if clash.exists():
                raise ValidationError(
                    {'reference': 'A payment with this reference has already been recorded for this method.'}
                )

    @property
    def label(self):
        return f'{self.number} · {self.customer.name}' if self.number else self.customer.name

    def __str__(self):
        return self.label

    def on_save(self, ctx, created):
        """With one account of the right kind, the money can only have gone there."""
        if self.received_in_id is None:
            accounts = list(self._accounts()[:2])
            if len(accounts) == 1:
                self.received_in = accounts[0]
                self.save(update_fields=['received_in'])

    def _accounts(self):
        accounts = apps.get_model('finance.MoneyAccount').objects.filter(active=True)
        return accounts.filter(kind='cash' if self.method == 'cash' else 'bank')

    def check_post(self, user):
        if self.received_in_id is None and self._accounts().exists():
            return 'Choose which account the money went into.'
        return date_refusal(self.payment_date)

    def needs_to_post(self, user):
        return date_problems(self.payment_date)

    def check_cancel(self, user):
        if self.state != 'posted':
            return None
        if self.statement_lines.exists():
            return 'It is matched to a bank statement line. Clear the match on that line first.'
        return closed_refusal(self.payment_date)

    def allocate(self, ctx):
        services.allocate_payment(ctx, self)

    def reverse(self, ctx):
        services.reverse_payment(ctx, self)


class PaymentAllocation(ClickerModel):
    """How much of a payment went to one bill. Written only by posting and cancelling a payment."""

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name='allocations')
    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name='allocations', verbose_name='invoice')
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    reversed = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ['payment_id', 'bill_id']
        verbose_name = 'payment allocation'
        indexes = [models.Index(fields=['payment', 'reversed'], name='alloc_payment')]

    class Schema:
        icon = 'split'
        nav = False
        display_field = 'label'
        system_managed = True
        field_types = {'amount': 'currency'}
        read_only_fields = ['reversed']
        list_display = ['payment', 'bill', 'amount', 'reversed']
        record_rules = [{'role': RECOVERY_OFFICER, 'filter': {'bill__' + key: value for key, value in OWN_CUSTOMERS.items()}}]
        default_grants = {
            CASHIER: ['view_paymentallocation'],
            BILLING_OFFICER: ['view_paymentallocation'],
            RECOVERY_OFFICER: ['view_paymentallocation'],
            'Salesperson': ['view_paymentallocation'],
            'Accounts': ['view_paymentallocation'],
        }

    @property
    def label(self):
        return f'{self.payment.number} → {self.bill.number}'

    def __str__(self):
        return self.label


class Adjustment(ClickerModel):
    """
    A reduction of a posted bill: a correction, a credit or a write-off. A
    Billing officer requests it; a Manager who is not the requester approves
    it (two Managers above the threshold), and only then does the bill's
    balance fall.
    """

    KIND_CHOICES = [('correction', 'Correction'), ('credit', 'Credit'), ('write_off', 'Write-off')]
    STATE_CHOICES = [
        ('draft', 'Draft'),
        ('requested', 'Requested'),
        ('approved_once', 'Needs a second approver'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    number = models.CharField(max_length=32, blank=True, editable=False)
    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, related_name='adjustments', verbose_name='invoice')
    customer = models.ForeignKey(
        Contact, on_delete=models.PROTECT, related_name='adjustments', null=True, blank=True, editable=False
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default='correction')
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    reason = models.TextField(help_text='What an approver needs to know to say yes.')
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default='draft', editable=False)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name='+',
        verbose_name='requester',
    )
    first_approver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name='+',
        verbose_name='first approver',
    )
    # The note as approved: its date, the sales tax it takes back and the invoice's figures before and after.
    noted = models.JSONField(default=dict, blank=True, db_default={}, editable=False)

    class Meta:
        verbose_name = 'credit or write-off'
        verbose_name_plural = 'credits & write-offs'
        ordering = ['-id']
        indexes = [
            models.Index(fields=['state'], name='adjustment_state'),
            models.Index(fields=['customer'], name='adjustment_customer'),
        ]

    class Schema:
        links = {'from': ['bill']}
        document = {
            'title': 'Credit note',
            'to': 'customer',
            'facts': ['number'],
            'totals': [{'field': 'amount', 'label': 'Amount credited'}],
            'extras': 'document_extras',
            'final': ['approved'],
        }
        also_called = ['adjustment', 'adjustments', 'credit note', 'write-off']
        menu = ('sales', 30)
        icon = 'receipt-text'
        display_field = 'label'
        field_types = {'amount': 'currency'}
        read_only_fields = ['customer', 'requested_by', 'first_approver']
        numbering = {'field': 'number', 'prefix': 'ADJ', 'digits': 5, 'year': 'financial'}
        on_save = 'on_save'
        search_fields = ['number']
        list_display = ['number', 'bill', 'customer', 'kind', 'amount', 'state']
        # What an approver reads, top to bottom: the bill and who owes it, what
        # they owe, what is asked and why, who asked, and what it does to the balance.
        groups = [
            {
                'label': 'What is being reduced',
                'fields': ['number', 'bill', 'customer', 'bill_days_overdue', 'customer_outstanding'],
            },
            {'label': 'The request', 'fields': ['kind', 'amount', 'reason', 'requested_by', 'first_approver']},
            {'label': 'What it does', 'fields': ['balance_before', 'balance_after']},
        ]
        computed = {
            'bill_days_overdue': {
                'label': 'Invoice days overdue',
                'type': 'integer',
                'description': 'Days since this invoice fell due',
                'expression': over()(
                    lambda context: ExtractDay(
                        ExpressionWrapper(Value(context.today) - F('bill__due_date'), output_field=DurationField())
                    )
                ),
                'requires': ['billing.bill'],
            },
            'customer_outstanding': {
                'label': 'Customer owes in all',
                'type': 'currency',
                'description': 'Everything this customer owes on posted invoices',
                'expression': customer_outstanding('customer_id'),
                'requires': ['billing.bill'],
            },
            'balance_before': {
                'label': 'Invoice balance before',
                'type': 'currency',
                'description': 'This invoice’s balance without this reduction',
                'expression': over('amount', 'state')(
                    lambda context: Case(
                        When(state='approved', then=_bill_balance() + F('amount')),
                        default=_bill_balance(),
                        output_field=MONEY,
                    )
                ),
                'requires': ['billing.bill'],
            },
            'balance_after': {
                'label': 'Invoice balance after',
                'type': 'currency',
                'description': 'This invoice’s balance with this reduction applied',
                'expression': over('amount', 'state')(
                    lambda context: Case(
                        When(state='approved', then=_bill_balance()),
                        default=_bill_balance() - F('amount'),
                        output_field=MONEY,
                    )
                ),
                'requires': ['billing.bill'],
            },
        }
        summaries = [
            {
                'label': 'Waiting for approval', 'icon': 'hourglass', 'tone': 'warning',
                'aggregate': 'sum',
                'field': 'amount',
                'filter': ['state:in:requested,approved_once'],
            },
            {'label': 'Approved', 'icon': 'check-check', 'tone': 'positive', 'aggregate': 'sum', 'field': 'amount', 'filter': ['state:in:approved']},
            {'label': 'Credits & write-offs', 'icon': 'sliders-horizontal', 'tone': 'accent', 'aggregate': 'count'},
        ]
        views = [
            {
                'key': 'waiting',
                'label': 'Waiting for approval',
                'filters': ['state:in:requested,approved_once'],
                'ordering': '-amount',
            },
            {'key': 'by_state', 'label': 'By state', 'group_by': 'state'},
            {'key': 'write_offs', 'label': 'Write-offs', 'filters': ['kind:in:write_off'], 'ordering': '-amount'},
        ]
        workflow = {
            'field': 'state',
            'path': ['draft', 'requested', 'approved'],
            'tones': {'requested': 'warning', 'approved_once': 'warning', 'approved': 'positive', 'rejected': 'danger'},
            'locked': ['requested', 'approved_once', 'approved', 'rejected'],
            'transitions': {
                'request': {
                    'label': 'Request approval', 'waiting_verb': 'request approval for {this}',
                    'from': ['draft'],
                    'to': 'requested',
                    'records_actor': 'requested_by',
                },
                'approve': {
                    'label': 'Approve',
                    'from': ['requested'],
                    'to': 'approved',
                    'not_by': 'requested_by',
                    'when': 'needs_one_approver',
                    'check': 'check_apply',
                    'run': 'apply',
                    'unavailable': 'This reduction is above the limit for one approver. It needs two.',
                },
                'approve_first': {
                    'label': 'Approve',
                    'from': ['requested'],
                    'to': 'approved_once',
                    'not_by': 'requested_by',
                    'records_actor': 'first_approver',
                    'when': 'needs_two_approvers',
                    'hint': 'It is above the limit for one approver, so a second Manager has to approve it too.',
                    'unavailable': 'This reduction needs only one approver.',
                },
                'approve_second': {
                    'label': 'Approve',
                    'from': ['approved_once'],
                    'to': 'approved',
                    'not_by': ['requested_by', 'first_approver'],
                    'check': 'check_apply',
                    'run': 'apply',
                },
                'reject': {
                    'label': 'Reject',
                    'from': ['requested', 'approved_once'],
                    'to': 'rejected',
                    'not_by': 'requested_by',
                    'confirm': 'The requester will see it was rejected. It can’t be requested again.',
                },
            },
        }
        record_rules = [{'role': RECOVERY_OFFICER, 'filter': OWN_CUSTOMERS}]
        default_grants = {
            BILLING_OFFICER: ['view_adjustment', 'add_adjustment', 'change_adjustment', 'request_adjustment'],
            RECOVERY_OFFICER: ['view_adjustment'],
            'Accounts': ['view_adjustment', 'add_adjustment', 'change_adjustment', 'request_adjustment'],
        }

    # ---- validation

    def clean(self):
        if not self.bill_id:
            return
        if self.state in ('draft',) and self.bill.state != 'posted':
            raise ValidationError({'bill': f'Only a posted invoice can be reduced. This one is {self.bill.get_state_display()}.'})
        if self.state == 'draft' and self.amount is not None and self.amount > self.bill.balance_value:
            raise ValidationError(
                {'amount': f'Can’t be more than this invoice’s balance, {format_money(self.bill.balance_value)}.'}
            )

    def on_save(self, ctx, created):
        """The customer is whoever owes the bill: never typed, so it can't disagree with it."""
        if self.customer_id != self.bill.customer_id:
            self.customer_id = self.bill.customer_id
            self.save(update_fields=['customer'])

    @property
    def label(self):
        return f'{self.number} · {self.get_kind_display()}' if self.number else self.get_kind_display()

    def __str__(self):
        return self.label

    # ---- approval

    def _threshold(self):
        return getattr(settings, 'CLICKER_REDUCTION_SECOND_APPROVER_THRESHOLD', None)

    def needs_two_approvers(self):
        threshold = self._threshold()
        return threshold is not None and self.amount > Decimal(threshold)

    def needs_one_approver(self):
        return not self.needs_two_approvers()

    def check_apply(self, user):
        bill = Bill.objects.get(pk=self.bill_id)
        if bill.state != 'posted':
            return f'This invoice is {bill.get_state_display()}, so it can no longer be reduced.'
        if self.amount > bill.balance_value:
            return (
                f'This invoice’s balance is now {format_money(bill.balance_value)}, less than this reduction. '
                'Reject it and request a new one.'
            )
        return None

    def work_out_note(self, bill):
        """
        The tax side of an approved reduction (Sindh Sales Tax on Services Rules
        2011, rule 23): a correction or credit takes back its share of the tax,
        if noted within 180 days of the invoice. A write-off is money not
        collected, so the tax stays.
        """
        today = computed.today()
        earlier = [a.noted for a in bill.adjustments.filter(state='approved').exclude(pk=self.pk) if a.noted]
        value_left = bill.amount_total - bill.amount_tax - sum((Decimal(n['value']) for n in earlier), Decimal('0.00'))
        tax_left = bill.amount_tax - sum((Decimal(n['tax']) for n in earlier), Decimal('0.00'))
        tax, why_none = Decimal('0.00'), ''
        if bill.amount_tax and self.kind != 'write_off':
            if (today - bill.issue_date).days > 180:
                why_none = 'Noted more than 180 days after the invoice, so the sales tax stands.'
            else:
                full = self.amount >= value_left + tax_left
                tax = tax_left if full else min(tax_left, quantize(self.amount * bill.amount_tax / bill.amount_total))
        value = self.amount - tax
        return {
            'date': today.isoformat(),
            'value': str(value),
            'tax': str(tax),
            'original_value': str(value_left),
            'original_tax': str(tax_left),
            'revised_value': str(max(value_left - value, Decimal('0.00'))),
            'revised_tax': str(tax_left - tax),
            'why_no_tax': why_none,
        }

    def document_extras(self):
        """The particulars rule 23 asks a note to carry, from the invoice as it was posted."""
        bill = self.bill
        sender = bill.billed_from or bill.sender_details()
        noted = self.noted or {}

        def fact(label, kind, value):
            return {'label': label, 'type': kind, 'value': value}

        totals = []
        if noted and bill.amount_tax:
            totals = [
                fact('Original value excluding sales tax', 'currency', noted['original_value']),
                fact('Original sales tax', 'currency', noted['original_tax']),
                fact('Difference in value', 'currency', noted['value']),
                fact('Difference in sales tax', 'currency', noted['tax']),
                fact('Revised value', 'currency', noted['revised_value']),
                fact('Revised sales tax', 'currency', noted['revised_tax']),
            ]
        fields = bill.billed_to.get('fields', {})
        return {
            'title': 'Write-off note' if self.kind == 'write_off' else 'Credit note',
            'note': ' '.join(part for part in (f'Reason: {self.reason}', noted.get('why_no_tax', '')) if part),
            'facts': [
                fact('Date', 'date', noted.get('date')),
                fact('Original invoice', 'text', bill.number),
                fact('Invoice date', 'date', bill.issue_date.isoformat()),
            ],
            'totals': totals,
            'to': {
                'name': bill.billed_to.get('name', ''),
                # In the declared order: the database doesn't keep the order of the stored keys.
                'lines': [
                    {'label': key, 'value': fields[key]} for key in bill.Schema.document['to_fields'] if fields.get(key)
                ],
            },
            'from_lines': sender['lines'],
            'signature': 'Authorised person: name, signature and seal',
        }

    def apply(self, ctx):
        """Approving: the bill's balance falls by the amount, in the same transaction."""
        bill = Bill.objects.select_for_update().get(pk=self.bill_id)
        reason = self.check_apply(ctx.user)
        if reason:
            raise actions.Refused(reason)
        actions.change(ctx, self, noted=self.work_out_note(bill))
        actions.change(
            ctx,
            bill,
            summary=f'{self.get_kind_display()} {self.number} reduced the balance by {money_token(self.amount)}',
            amount_adjusted=bill.amount_adjusted + self.amount,
        )


def _bill_balance():
    return F('bill__amount_total') - F('bill__amount_paid') - F('bill__amount_adjusted')


class ClosedMonth(ClickerModel):
    """
    The books, closed up to the end of a month: nothing dated in it or before it
    is posted or cancelled. A later correction is a reduction dated today.
    Reopening is archiving the entry, and is on its activity trail.
    """

    month = models.DateField(unique=True, help_text='The first day of the last month you have finished.')
    note = models.CharField(max_length=255, blank=True)
    active = models.BooleanField(default=True, verbose_name='closed')

    class Meta:
        ordering = ['-month']
        verbose_name = 'closed month'

    class Schema:
        menu = ('setup', 30)
        icon = 'lock'
        display_field = 'label'
        archive_field = 'active'
        archive_verbs = {
            'archive': 'Reopen', 'restore': 'Close again', 'archived': 'Reopened', 'restored': 'Closed again',
            'consequence': 'Documents dated in it can be posted and cancelled again.',
            'notice': 'This month has been reopened.',
        }
        list_display = ['month', 'note', 'active']
        list_sort = [{'field': 'month', 'direction': 'desc'}]
        default_grants = {BILLING_OFFICER: ['view_closedmonth'], 'Accounts': ['view_closedmonth']}

    def clean(self):
        if self.month and self.month.day != 1:
            raise ValidationError({'month': 'Use the first day of the month.'})
        if self.month and self.month >= computed.today().replace(day=1):
            raise ValidationError({'month': 'Only a month that has ended can be closed.'})

    @property
    def label(self):
        return self.month.strftime('%B %Y')

    def __str__(self):
        return self.label
