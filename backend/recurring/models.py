"""
Charges that repeat, with no industry in them.

A **plan** says what is charged, how often, and how the amount is worked out:
a flat fee, price times quantity, or price times what was used between two
readings. A **subscription** puts one customer on one plan. A **billing run**
drafts an invoice for everything due, through the shared `billing` app, so
money rules (frozen once posted, reduced only by approval) are the same as
everywhere else. Rent, school fees, memberships and metered supply are all
this, with the company's own words on top.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import DecimalField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from billing.expressions import MONEY, ZERO
from core.models import Branch, Contact
from foundation import actions, words
from foundation.computed import over
from foundation.models import ClickerModel
from foundation.money import quantize

from .dates import period_start

BILLING_OFFICER = 'Billing officer'
CASHIER = 'Cashier'

NOT_NEGATIVE = [MinValueValidator(Decimal('0'))]


class Plan(ClickerModel):
    FREQUENCY_CHOICES = [
        ('weekly', 'Every week'),
        ('monthly', 'Every month'),
        ('quarterly', 'Every three months'),
        ('yearly', 'Every year'),
    ]
    BASIS_CHOICES = [('flat', 'A flat fee'), ('quantity', 'Price × quantity'), ('reading', 'Price × use, from readings')]

    name = models.CharField(max_length=120)
    frequency = models.CharField(max_length=12, choices=FREQUENCY_CHOICES, default='monthly', verbose_name='how often')
    basis = models.CharField(max_length=12, choices=BASIS_CHOICES, default='flat', verbose_name='how the amount is worked out')
    price = models.DecimalField(max_digits=14, decimal_places=2, validators=NOT_NEGATIVE)
    unit = models.CharField(max_length=24, blank=True, help_text='What one unit is: seat, pallet, hour, kWh.')
    tax_rate = models.ForeignKey(
        'core.TaxRate', on_delete=models.PROTECT, related_name='+', null=True, blank=True,
        verbose_name='sales tax', help_text='Added to every invoice made from this.',
    )
    tax_code = models.CharField(
        'code', max_length=32, blank=True, default='', db_default='', help_text='CPC code for a service, HS code for goods.'
    )
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    class Schema:
        menu = ('recurring', 5)
        icon = 'tag'
        display_field = 'name'
        field_types = {'price': 'currency'}
        search_fields = ['name']
        list_display = ['name', 'frequency', 'basis', 'price', 'unit']
        guide = {
            'order': 25,
            'title': 'Add what you charge',
            'why': 'Each {one} once, with its price. Everyone on it is billed from here.',
            'tip': 'One {one} for each price you charge. You can add more later.',
            'ask': 'What does {company} charge?',
            'quick': ['name', 'price'],
            'bill': {'part': 'line', 'price': 'price'},
        }
        default_grants = {BILLING_OFFICER: ['view_plan', 'add_plan', 'change_plan'], CASHIER: ['view_plan']}

    def clean(self):
        if not self.pk:
            return
        was = Plan.objects.filter(pk=self.pk).values('frequency', 'basis').first()
        if was and (was['frequency'], was['basis']) != (self.frequency, self.basis):
            if RunItem.objects.filter(subscription__plan=self.pk).exists():
                raise ValidationError(
                    'This plan has been billed, so how often and how it is worked out can’t change. Make a new plan.'
                )

    def __str__(self):
        return self.name


class Subscription(ClickerModel):
    STATE_CHOICES = [('active', 'Active'), ('paused', 'Paused'), ('ended', 'Ended')]

    number = models.CharField(max_length=32, blank=True, editable=False)
    customer = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='subscriptions')
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name='subscriptions')
    quantity = models.DecimalField(
        max_digits=12, decimal_places=3, default=1, validators=NOT_NEGATIVE,
        help_text='Used when the plan charges price × quantity.',
    )
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name='subscriptions')
    first_bill_on = models.DateField(
        default=timezone.localdate, verbose_name='invoice from',
        help_text='The first period Clicker bills. Every period from this date gets an invoice.',
    )
    opening_reading = models.DecimalField(
        max_digits=14, decimal_places=3, default=0, validators=NOT_NEGATIVE,
        help_text='Used when the plan charges from readings: the reading on the day this starts.',
    )
    periods_billed = models.PositiveIntegerField(default=0, editable=False)
    next_bill_on = models.DateField(null=True, blank=True, editable=False, verbose_name='next invoice')
    state = models.CharField(max_length=8, choices=STATE_CHOICES, default='active', editable=False)

    class Meta:
        ordering = ['-id']

    class Schema:
        menu = ('recurring', 15)
        icon = 'repeat'
        display_field = 'label'
        numbering = {'field': 'number', 'prefix': 'SUB', 'digits': 5}
        read_only_fields = ['next_bill_on']
        on_save = 'on_save'
        domains = {'customer': {'is_customer': True}, 'plan': {'active': True}}
        search_fields = ['number']
        list_display = ['number', 'customer', 'plan', 'quantity', 'next_bill_on', 'state']
        guide = {
            'order': 55,
            'title': 'Open your first {one}',
            'why': 'It ties a customer to what they pay each time.',
            'tip': 'Choose the customer and what they are on. Each bulk invoice does the rest.',
        }
        related_lists = [
            {'relation': 'items', 'label': 'Invoices', 'columns': ['period', 'bill', 'quantity', 'amount']},
            {'relation': 'readings', 'label': 'Readings', 'columns': ['read_on', 'value']},
        ]
        workflow = {
            'field': 'state',
            'path': ['active'],
            'tones': {'active': 'positive', 'paused': 'warning', 'ended': 'neutral'},
            'locked': ['ended'],
            'transitions': {
                'pause': {'label': 'Pause', 'from': ['active'], 'to': 'paused'},
                'resume': {
                    'label': 'Resume', 'from': ['paused'], 'to': 'active', 'run': 'skip_paused',
                    'hint': 'Periods missed while paused are not billed.',
                },
                'end': {
                    'label': 'End', 'from': ['active', 'paused'], 'to': 'ended',
                    'confirm': 'No more invoices will be drafted. This can’t be undone.',
                },
            },
        }
        default_grants = {
            BILLING_OFFICER: [
                'view_subscription', 'add_subscription', 'change_subscription',
                'pause_subscription', 'resume_subscription', 'end_subscription',
            ],
            CASHIER: ['view_subscription'],
        }
        summaries = [{'label': 'Active', 'aggregate': 'count', 'filter': ['state:in:active']}]
        views = [{'key': 'active', 'label': 'Active', 'filters': ['state:in:active'], 'ordering': 'next_bill_on'}]

    def clean(self):
        if self.customer_id and not self.customer.is_customer:
            raise ValidationError({'customer': 'Choose a customer: this contact isn’t marked as one.'})
        if self.pk and self.periods_billed:
            was = Subscription.objects.filter(pk=self.pk).values('plan_id', 'first_bill_on', 'customer_id').first()
            now = {'plan_id': self.plan_id, 'first_bill_on': self.first_bill_on, 'customer_id': self.customer_id}
            if was and was != now:
                raise ValidationError(
                    f'This has been billed, so the customer, plan and start date can’t change. '
                    f'End it and add a new {words.singular(Subscription)}.'
                )

    def on_save(self, ctx, created):
        self._set_next()

    def _set_next(self):
        self.next_bill_on = period_start(self.first_bill_on, self.plan.frequency, self.periods_billed)
        self.save(update_fields=['next_bill_on'])

    def skip_paused(self, ctx):
        today = timezone.localdate()
        while period_start(self.first_bill_on, self.plan.frequency, self.periods_billed) < today:
            self.periods_billed += 1
        self.save(update_fields=['periods_billed'])
        self._set_next()

    def unbilled_reading(self, as_of):
        """(the newest reading not yet billed, the reading it is measured from)."""
        last = self.items.exclude(reading=None).order_by('-reading__read_on', '-reading_id').first()
        since = last.reading if last else None
        readings = self.readings.filter(read_on__lte=as_of)
        if since:
            readings = readings.filter(read_on__gt=since.read_on)
        return readings.order_by('-read_on', '-id').first(), since.value if since else self.opening_reading

    @property
    def label(self):
        return f'{self.number} · {self.customer.name}' if self.number else self.customer.name

    def __str__(self):
        return self.label


class Reading(ClickerModel):
    subscription = models.ForeignKey(Subscription, on_delete=models.PROTECT, related_name='readings')
    read_on = models.DateField(default=timezone.localdate, verbose_name='read on')
    value = models.DecimalField(
        max_digits=14, decimal_places=3, validators=NOT_NEGATIVE, verbose_name='reading',
        help_text='What the meter or counter shows, not the amount used.',
    )

    class Meta:
        ordering = ['-read_on', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['subscription', 'read_on'],
                name='one_reading_a_day',
                violation_error_message='There is already a reading for that day.',
            )
        ]

    class Schema:
        icon = 'gauge'
        nav = False
        display_field = 'label'
        list_display = ['subscription', 'read_on', 'value']
        default_grants = {BILLING_OFFICER: ['view_reading', 'add_reading', 'change_reading'], CASHIER: ['view_reading']}

    def clean(self):
        if self.pk and RunItem.objects.filter(reading=self.pk).exists():
            raise ValidationError('This reading has been billed, so it can’t change.')
        if not self.subscription_id or self.value is None or not self.read_on:
            return
        others = Reading.objects.filter(subscription=self.subscription_id).exclude(pk=self.pk)
        before = others.filter(read_on__lt=self.read_on).order_by('-read_on').first()
        lowest = before.value if before else self.subscription.opening_reading
        if self.value < lowest:
            raise ValidationError({'value': f'Lower than the reading before it ({lowest:f}).'})
        after = others.filter(read_on__gt=self.read_on).order_by('read_on').first()
        if after and self.value > after.value:
            raise ValidationError({'value': f'Higher than the reading after it ({after.value:f}).'})

    @property
    def label(self):
        return f'{self.subscription.number}, {self.read_on:%d %b %Y}'

    def __str__(self):
        return self.label


def _from_items(total, output_field, empty):
    return over()(
        lambda context: Coalesce(
            Subquery(
                RunItem.objects.filter(run=OuterRef('pk')).order_by().values('run').annotate(total=total).values('total'),
                output_field=output_field,
            ),
            empty,
        )
    )


class Run(ClickerModel):
    STATE_CHOICES = [('draft', 'Draft'), ('generated', 'Generated'), ('posted', 'Posted')]

    number = models.CharField(max_length=32, blank=True, editable=False)
    issue_date = models.DateField(
        default=timezone.localdate, verbose_name='invoice up to',
        help_text='Everything due on or before this date. Invoices are dated this day.',
    )
    waiting = models.PositiveIntegerField(
        default=0, editable=False, verbose_name='waiting for a reading',
        help_text='Due, but left out because there was no new use to charge for.',
    )
    state = models.CharField(max_length=16, choices=STATE_CHOICES, default='draft', editable=False)

    class Meta:
        ordering = ['-issue_date', '-id']
        verbose_name = 'bulk invoice'

    class Schema:
        menu = ('recurring', 25)
        icon = 'calendar-clock'
        display_field = 'label'
        numbering = {'field': 'number', 'prefix': 'RUN', 'digits': 4}
        read_only_fields = ['waiting']
        list_display = ['number', 'issue_date', 'bills', 'total_billed', 'waiting', 'state']
        list_sort = [{'field': 'issue_date', 'direction': 'desc'}]
        related_lists = [{'relation': 'items', 'label': 'Invoices', 'columns': ['subscription', 'period', 'bill', 'amount']}]
        computed = {
            'bills': {
                'label': 'Invoices made', 'type': 'integer', 'description': 'How many invoices this run drafted',
                'requires': ['recurring.runitem'],
                'expression': _from_items(models.Count('pk'), models.IntegerField(), Value(0)),
            },
            'total_billed': {
                'label': 'Total billed', 'type': 'currency', 'description': 'The sum of the invoices this run drafted',
                'requires': ['recurring.runitem', 'billing.bill'],
                'expression': _from_items(Sum('bill__amount_total'), MONEY, ZERO),
            },
        }
        workflow = {
            'field': 'state',
            'path': ['draft', 'generated', 'posted'],
            'tones': {'generated': 'warning', 'posted': 'positive'},
            'locked': ['generated', 'posted'],
            'transitions': {
                'generate': {
                    'label': 'Draft invoices', 'waiting_verb': 'draft the invoices for {this}',
                    'from': ['draft'], 'to': 'generated', 'run': 'generate',
                    'hint': 'One draft invoice for each period due. Nothing is billed twice.',
                },
                'post_all': {
                    'label': 'Post all', 'waiting_verb': 'post all the invoices in {this}',
                    'from': ['generated'], 'to': 'posted', 'run': 'post_bills',
                    'confirm': 'Every invoice in this run is posted. Posted invoices can’t be edited, only reduced.',
                },
            },
        }
        default_grants = {
            BILLING_OFFICER: ['view_run', 'add_run', 'change_run', 'generate_run', 'post_all_run'],
        }

    @property
    def label(self):
        base = f'{self.issue_date:%d %b %Y}'
        return f'{self.number} · {base}' if self.number else base

    def __str__(self):
        return self.label

    def generate(self, ctx):
        from billing.models import Bill, BillLine

        due = (
            Subscription.objects.select_for_update(of=('self',))
            .select_related('plan', 'customer')
            .filter(state='active', next_bill_on__lte=self.issue_date)
            .order_by('number')
        )
        made = waiting = 0
        for subscription in due:
            plan = subscription.plan
            while subscription.next_bill_on <= self.issue_date:
                period = subscription.next_bill_on
                reading = None
                if plan.basis == 'reading':
                    reading, since = subscription.unbilled_reading(self.issue_date)
                    quantity = reading.value - since if reading else Decimal('0')
                else:
                    quantity = subscription.quantity if plan.basis == 'quantity' else Decimal('1')
                if quantize(quantity * plan.price) <= 0:
                    waiting += 1
                    break
                bill = actions.create(
                    ctx, Bill, customer=subscription.customer, issue_date=self.issue_date, branch=subscription.branch
                )
                detail = f' ({quantity.normalize():f} {plan.unit})' if plan.basis != 'flat' and plan.unit else ''
                actions.create(
                    ctx, BillLine, bill=bill, description=f'{plan.name}, from {period:%d %b %Y}{detail}',
                    quantity=quantity, unit_price=plan.price,
                    tax_rate=plan.tax_rate, tax_code=plan.tax_code,
                )
                actions.create(
                    ctx, RunItem, run=self, subscription=subscription, period=period, quantity=quantity,
                    reading=reading, bill=bill,
                )
                made += 1
                # Use since the last reading is one invoice, however many periods it spans.
                subscription.periods_billed += 1
                if plan.basis == 'reading':
                    while period_start(subscription.first_bill_on, plan.frequency, subscription.periods_billed) <= self.issue_date:
                        subscription.periods_billed += 1
                subscription.save(update_fields=['periods_billed'])
                subscription._set_next()
        if not made:
            raise actions.Refused(
                f'{waiting} due, but none has a new reading to charge for.' if waiting else 'Nothing is due on this date.'
            )
        self.waiting = waiting
        self.save(update_fields=['waiting'])

    def post_bills(self, ctx):
        """Post every draft invoice, as the person who ran it: they must be allowed to post invoices."""
        from billing.models import Bill

        actions.require_grant(ctx, Bill, 'post')
        for item in self.items.select_related('bill').order_by('pk'):
            if item.bill.state == 'draft':
                actions.perform_transition(ctx, item.bill, 'post')


class RunItem(ClickerModel):
    """Which invoice covers which period: the record that a period is billed once."""

    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name='items')
    subscription = models.ForeignKey(Subscription, on_delete=models.PROTECT, related_name='items')
    period = models.DateField(verbose_name='period from')
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    reading = models.OneToOneField(Reading, null=True, blank=True, on_delete=models.PROTECT, related_name='billed_as')
    bill = models.OneToOneField('billing.Bill', on_delete=models.PROTECT, related_name='recurring_link')

    class Meta:
        ordering = ['run_id', 'pk']
        verbose_name = 'billed period'
        constraints = [
            models.UniqueConstraint(
                fields=['subscription', 'period'], name='one_invoice_per_period',
                violation_error_message='This period already has an invoice.',
            )
        ]

    class Schema:
        icon = 'link'
        nav = False
        display_field = 'label'
        system_managed = True
        list_display = ['subscription', 'period', 'quantity', 'bill', 'amount']
        computed = {
            'amount': {
                'label': 'Amount', 'type': 'currency', 'description': 'The total of the invoice',
                'requires': ['billing.bill'],
                'expression': over()(lambda context: models.F('bill__amount_total')),
            }
        }
        default_grants = {BILLING_OFFICER: ['view_runitem'], CASHIER: ['view_runitem']}

    @property
    def label(self):
        return f'{self.subscription.number}, {self.period:%d %b %Y}'

    def __str__(self):
        return self.label
