"""
The books. Every posted document writes a journal whose debits equal its
credits (see posting.py); a person may add a journal of their own, which a
second person approves. A posted entry is never changed: it is reversed, and
both stay visible. The database refuses anything else (migration 0002).
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Case, F, OuterRef, Subquery, Sum, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from billing.expressions import MONEY, ZERO
from billing.models import date_refusal
from core.models import Contact
from foundation import actions, computed
from foundation.computed import over
from foundation.models import ClickerModel

from . import reports

ACCOUNTS = 'Accounts'
NOTHING = Decimal('0.00')


def _money(**kwargs):
    return models.DecimalField(max_digits=14, decimal_places=2, **kwargs)


def _total(field, **filters):
    rows = (
        JournalLine.objects.filter(entry__state='posted', **filters).order_by().values(*filters)
        .annotate(total=Sum(field)).values('total')
    )
    return Coalesce(Subquery(rows, output_field=MONEY), ZERO)


class Account(ClickerModel):
    KIND_CHOICES = [
        ('asset', 'What you have'), ('liability', 'What you owe'), ('equity', 'Owner’s equity'),
        ('income', 'Income'), ('expense', 'Expense'),
    ]
    DEBIT_KINDS = ('asset', 'expense')

    code = models.CharField(max_length=12, unique=True)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    active = models.BooleanField(default=True)
    # What automatic entries find an account by.
    system_key = models.CharField(max_length=32, unique=True, null=True, blank=True, editable=False)
    money_account = models.OneToOneField(
        'finance.MoneyAccount', on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name='book'
    )
    expense_type = models.OneToOneField(
        'finance.ExpenseType', on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name='book'
    )

    class Meta:
        ordering = ['code']

    class Schema:
        menu = ('accounting', 10)
        icon = 'split'
        display_field = 'label'
        archive_field = 'active'
        search_fields = ['code', 'name']
        list_display = ['name', 'code', 'kind', 'balance']
        list_sort = [{'field': 'code', 'direction': 'asc'}]
        list_filter_defaults = {'active': True}
        groups = [{'label': 'Account', 'fields': ['code', 'name', 'kind', 'active', 'balance']}]
        related_lists = [{'relation': 'lines', 'label': 'Entries', 'columns': ['entry', 'debit', 'credit']}]
        computed = {
            'balance': {
                'label': 'Balance',
                'type': 'currency',
                'description': 'Everything posted to this account, on its natural side',
                'requires': ['ledger.journalline'],
                'expression': over('kind')(
                    lambda context: Case(
                        When(
                            kind__in=Account.DEBIT_KINDS,
                            then=_total('debit', account=OuterRef('pk')) - _total('credit', account=OuterRef('pk')),
                        ),
                        default=_total('credit', account=OuterRef('pk')) - _total('debit', account=OuterRef('pk')),
                        output_field=MONEY,
                    )
                ),
            },
        }
        views = [{'key': 'by_kind', 'label': 'By kind', 'group_by': 'kind'}]
        default_grants = {ACCOUNTS: ['view_account', 'add_account', 'change_account']}

    @property
    def label(self):
        return f'{self.code} · {self.name}'

    def __str__(self):
        return self.label

    def clean(self):
        if not self.pk:
            return
        was = Account.objects.filter(pk=self.pk).values_list('kind', flat=True).first()
        if was and was != self.kind and self.lines.exists():
            raise ValidationError({'kind': 'This account has entries, so its kind can’t change.'})


class JournalEntry(ClickerModel):
    STATE_CHOICES = [('draft', 'Draft'), ('waiting', 'Waiting for approval'), ('posted', 'Posted')]

    number = models.CharField(max_length=32, blank=True, editable=False)
    entry_date = models.DateField('date', default=timezone.localdate)
    memo = models.CharField('what it is for', max_length=200)
    kind = models.CharField(max_length=10, choices=[('manual', 'By hand'), ('automatic', 'Automatic')], default='manual', editable=False)
    source = models.CharField(max_length=60, blank=True, editable=False)
    source_id = models.BigIntegerField(null=True, blank=True, editable=False)
    reverses = models.OneToOneField(
        'self', on_delete=models.PROTECT, null=True, blank=True, editable=False, related_name='reversal'
    )
    amount = _money(default=0, editable=False)
    state = models.CharField(max_length=8, choices=STATE_CHOICES, default='draft', editable=False)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, editable=False, on_delete=models.PROTECT, related_name='+'
    )
    posted_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        verbose_name = 'journal entry'
        verbose_name_plural = 'journal'
        ordering = ['-entry_date', '-id']
        indexes = [models.Index(fields=['source', 'source_id'], name='journal_source')]

    class Schema:
        menu = ('accounting', 20)
        icon = 'receipt-text'
        display_field = 'label'
        archive_field = None
        field_types = {'amount': 'currency'}
        read_only_fields = ['kind', 'amount', 'reverses', 'submitted_by']
        numbering = {'field': 'number', 'prefix': 'JV', 'digits': 6, 'year': 'financial'}
        search_fields = ['number', 'memo']
        list_display = ['memo', 'number', 'entry_date', 'kind', 'amount', 'state']
        list_sort = [{'field': 'entry_date', 'direction': 'desc'}]
        groups = [{'label': 'Entry', 'fields': ['number', 'entry_date', 'memo', 'kind', 'amount', 'reverses', 'submitted_by']}]
        related_lists = [
            {'relation': 'lines', 'label': 'Lines', 'lead': True, 'columns': ['account', 'contact', 'debit', 'credit']},
        ]
        views = [
            {'key': 'by_hand', 'label': 'By hand', 'filters': ['kind:in:manual']},
            {'key': 'waiting', 'label': 'Waiting for approval', 'filters': ['state:in:waiting']},
        ]
        workflow = {
            'field': 'state',
            'path': ['draft', 'waiting', 'posted'],
            'tones': {'waiting': 'warning', 'posted': 'positive'},
            'locked': ['waiting', 'posted'],
            'transitions': {
                'submit': {'label': 'Ask for approval', 'from': ['draft'], 'to': 'waiting', 'check': 'check_submit',
                           'records_actor': 'submitted_by'},
                'approve': {'label': 'Post', 'from': ['waiting'], 'to': 'posted', 'check': 'check_submit',
                            'run': 'stamp', 'not_by': ['submitted_by', 'created_by'], 'owner_may': True,
                            'barred': 'You wrote this entry, so posting it takes someone else.',
                            'hint': 'Once posted, it can’t be edited, only reversed.'},
                'send_back': {'label': 'Send back', 'from': ['waiting'], 'to': 'draft', 'optional': True},
                'reverse': {'label': 'Reverse', 'from': ['posted'], 'to': 'posted', 'run': 'write_reversal',
                            'when': 'reversible', 'optional': True, 'reason': ['posted'],
                            'not_by': ['submitted_by', 'created_by'], 'owner_may': True,
                            'barred': 'You wrote this entry, so reversing it takes someone else.',
                            'unavailable': 'Only an entry made by hand, not already reversed, is reversed here.'},
            },
        }
        default_grants = {
            ACCOUNTS: [f'{verb}_journalentry' for verb in ('view', 'add', 'change', 'submit', 'approve', 'send_back', 'reverse')],
        }

    @property
    def label(self):
        return f'{self.number} · {self.memo}'

    def __str__(self):
        return self.label

    def check_submit(self, user):
        lines = list(self.lines.all())
        debit = sum((line.debit for line in lines), NOTHING)
        credit = sum((line.credit for line in lines), NOTHING)
        if len(lines) < 2:
            return 'Add at least two lines.'
        if debit != credit:
            return f'Debits are {debit} and credits {credit}. They must be equal.'
        return date_refusal(self.entry_date)

    def stamp(self, ctx):
        actions.change(ctx, self, posted_at=timezone.now())

    def reversible(self):
        return self.kind == 'manual' and self.reverses_id is None and not JournalEntry.objects.filter(reverses=self.pk).exists()

    def write_reversal(self, ctx):
        entry = actions.create(
            ctx, JournalEntry, entry_date=computed.today(), memo=f'Reversal of {self.number}'[:200], reverses=self
        )
        for line in self.lines.all():
            actions.create(
                ctx, JournalLine, entry=entry, account=line.account, contact=line.contact,
                debit=line.credit, credit=line.debit,
            )
        entry.refresh_from_db()
        actions.change(ctx, entry, state='posted', posted_at=timezone.now())


class JournalLine(ClickerModel):
    entry = models.ForeignKey(JournalEntry, on_delete=models.PROTECT, related_name='lines')
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name='lines')
    contact = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='+', null=True, blank=True)
    debit = _money(default=0, validators=[MinValueValidator(NOTHING)])
    credit = _money(default=0, validators=[MinValueValidator(NOTHING)])

    class Meta:
        verbose_name = 'journal line'
        ordering = ['entry_id', 'id']
        indexes = [models.Index(fields=['account'], name='journal_line_account')]

    class Schema:
        icon = 'split'
        nav = False
        display_field = 'label'
        archive_field = None
        domains = {'account': {'active': True}}
        field_types = {'debit': 'currency', 'credit': 'currency'}
        on_save = 'on_save'
        list_display = ['entry', 'account', 'debit', 'credit']
        default_grants = {ACCOUNTS: ['view_journalline', 'add_journalline', 'change_journalline']}

    @property
    def label(self):
        return f'{self.account.name} {self.debit or self.credit}'

    def __str__(self):
        return self.label

    def clean(self):
        if self.entry_id and self.entry.state != 'draft':
            raise ValidationError({'entry': 'This entry is no longer a draft, so its lines can’t be changed.'})
        if bool(self.debit) == bool(self.credit):
            raise ValidationError({'debit': 'Give a debit or a credit, one of the two.'})

    def on_save(self, ctx, created):
        entry = JournalEntry.objects.get(pk=self.entry_id)
        total = entry.lines.aggregate(total=Sum('debit'))['total'] or NOTHING
        if total != entry.amount:
            actions.change(ctx, entry, amount=total)


class Report(ClickerModel):
    """A statement read from the books for a period. It holds only the question; the figures are worked out when read."""

    KIND_CHOICES = [
        ('profit_loss', 'Profit and loss'),
        ('balance_sheet', 'Balance sheet'),
        ('trial_balance', 'Trial balance'),
        ('tax_summary', 'Tax summary'),
        ('customer_statement', 'Customer statement'),
        ('supplier_statement', 'Supplier statement'),
    ]

    kind = models.CharField('report', max_length=20, choices=KIND_CHOICES, default='profit_loss')
    date_from = models.DateField('from', null=True, blank=True, help_text='Leave blank for this financial year.')
    date_to = models.DateField('to', default=timezone.localdate)
    contact = models.ForeignKey(
        Contact, on_delete=models.PROTECT, related_name='+', null=True, blank=True, verbose_name='customer or supplier'
    )

    class Meta:
        ordering = ['-id']

    class Schema:
        menu = ('accounting', 30)
        icon = 'check-check'
        display_field = 'label'
        archive_field = None
        list_display = ['kind', 'date_from', 'date_to', 'contact']
        groups = [{'label': 'Report', 'fields': ['kind', 'date_from', 'date_to', 'contact']}]
        document = {'title': 'Report', 'facts': [], 'totals': [], 'extras': 'document_extras'}
        default_grants = {ACCOUNTS: ['view_report', 'add_report', 'change_report']}

    @property
    def label(self):
        who = f' · {self.contact.name}' if self.contact_id else ''
        return f'{self.get_kind_display()}{who} · {self.date_to:%d %b %Y}'

    def __str__(self):
        return self.label

    def clean(self):
        if self.kind.endswith('_statement') and not self.contact_id:
            raise ValidationError({'contact': 'Choose who the statement is for.'})
        if self.date_from and self.date_from > self.date_to:
            raise ValidationError({'date_from': 'This is after the end date.'})

    def document_extras(self):
        return reports.build(self)
