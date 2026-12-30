"""
Room that customers take up, with no industry in it.

A **space** has a size: a warehouse bay of 40 pallets, a room of 4 beds, one
locker. A **booking** gives part of it to a customer from a date, until a date
or until further notice. A space is never given out beyond its size, on any
day. What it costs is a subscription in `recurring`, linked from the booking;
what the customer keeps there is stock that names them as owner.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.models import Branch, Contact
from foundation import actions, words
from foundation.computed import over
from foundation.models import ClickerModel

MORE_THAN_NOTHING = [MinValueValidator(Decimal('0.001'))]
SIZE = dict(max_digits=12, decimal_places=3)
SIZE_FIELD = models.DecimalField(**SIZE)


def _occupied(context, space='pk'):
    """How much of the space is taken today."""
    now = Booking.objects.filter(
        Q(to_date=None) | Q(to_date__gte=context.today), space=OuterRef(space), from_date__lte=context.today
    )
    total = now.order_by().values('space').annotate(total=Sum('size')).values('total')
    return Coalesce(Subquery(total, output_field=SIZE_FIELD), Value(Decimal('0')), output_field=SIZE_FIELD)


class Space(ClickerModel):
    name = models.CharField(max_length=120)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.PROTECT, related_name='spaces')
    capacity = models.DecimalField(
        **SIZE, default=1, validators=MORE_THAN_NOTHING, verbose_name='size',
        help_text='How much fits. Use 1 for something one customer takes whole.',
    )
    unit = models.CharField(max_length=24, blank=True, help_text='What the size is counted in: pallets, beds, square feet.')
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(
                # As expressions, so the API doesn't demand a branch from a business with none.
                Coalesce('branch', Value(0)), 'name', name='space_name_once',
                violation_error_message='There is already one with this name here.',
            )
        ]

    class Schema:
        menu = ('spaces', 10)
        icon = 'warehouse'
        display_field = 'name'
        search_fields = ['name']
        list_display = ['name', 'branch', 'capacity', 'unit', 'occupied', 'free']
        related_lists = [{'relation': 'bookings', 'label': 'Bookings', 'columns': ['customer', 'size', 'from_date', 'to_date']}]
        computed = {
            'occupied': {
                'label': 'Taken', 'type': 'decimal', 'decimal_places': 3, 'description': 'Booked today',
                'requires': ['spaces.booking'],
                'expression': over()(lambda context: _occupied(context)),
            },
            'free': {
                'label': 'Free', 'type': 'decimal', 'decimal_places': 3, 'description': 'Size − Taken today',
                'requires': ['spaces.booking'],
                'expression': over('capacity')(lambda context: F('capacity') - _occupied(context)),
            },
        }
        summaries = [
            {'label': 'Free today', 'aggregate': 'sum', 'field': 'free'},
            {'label': 'Taken today', 'aggregate': 'sum', 'field': 'occupied'},
        ]
        views = [{'key': 'free', 'label': 'With room', 'filters': ['free:gte:0.001'], 'ordering': '-free'}]
        default_grants = {'Clerk': ['view_space', 'add_space', 'change_space'], 'Accounts': ['view_space']}
        guide = {
            'order': 30,
            'title': 'Add your {many}',
            'why': 'Each {one} once, with how much fits.',
            'tip': 'A name and a size are enough.',
            'ask': 'What does {company} let customers use?',
            'quick': ['name', 'capacity', 'unit'],
            'bill': {'part': 'line', 'detail': 'unit'},
        }

    def clean(self):
        if self.pk and self.capacity is not None:
            most = peak(self.bookings.all(), timezone.localdate(), None)
            if most > self.capacity:
                raise ValidationError({'capacity': f'{most.normalize():f} is already booked.'})

    def __str__(self):
        return self.name


def peak(bookings, start, end):
    """The most booked on any one day from `start` to `end` (None: for good)."""
    overlapping = [
        b for b in bookings
        if (b.to_date is None or b.to_date >= start) and (end is None or b.from_date <= end)
    ]
    # The total only rises on a day something starts.
    days = {start, *(b.from_date for b in overlapping if b.from_date > start)}
    return max(
        sum((b.size for b in overlapping if b.from_date <= day and (b.to_date is None or b.to_date >= day)), Decimal('0'))
        for day in days
    )


class Booking(ClickerModel):
    space = models.ForeignKey(Space, on_delete=models.PROTECT, related_name='bookings')
    customer = models.ForeignKey(Contact, on_delete=models.PROTECT, related_name='bookings')
    size = models.DecimalField(**SIZE, default=1, validators=MORE_THAN_NOTHING, verbose_name='how much')
    from_date = models.DateField(default=timezone.localdate, verbose_name='from')
    to_date = models.DateField(null=True, blank=True, verbose_name='until', help_text='Leave blank until they give it up.')
    subscription = models.ForeignKey(
        'recurring.Subscription', null=True, blank=True, on_delete=models.PROTECT, related_name='bookings',
        verbose_name='billed by',
    )

    class Meta:
        ordering = ['-from_date', '-id']

    class Schema:
        menu = ('spaces', 20)
        icon = 'calendar-range'
        display_field = 'label'
        on_save = 'on_save'
        # Offered only where recurring billing runs.
        field_requires = {'subscription': 'recurring.subscription'}
        domains = {'customer': {'is_customer': True}, 'space': {'active': True}}
        list_display = ['space', 'customer', 'size', 'from_date', 'to_date', 'subscription']
        default_grants = {'Clerk': ['view_booking', 'add_booking', 'change_booking'], 'Accounts': ['view_booking']}
        guide = {
            'order': 55,
            'title': 'Book your first customer in',
            'why': 'It shows what is taken and what is free.',
            'tip': 'Choose the customer, how much and from when.',
        }

    def clean(self):
        if self.customer_id and not self.customer.is_customer:
            raise ValidationError({'customer': 'Choose a customer: this contact isn’t marked as one.'})
        if self.to_date and self.from_date and self.to_date < self.from_date:
            raise ValidationError({'to_date': 'This is before it starts.'})
        if self.subscription_id and self.subscription.customer_id != self.customer_id:
            raise ValidationError({'subscription': 'That is billed to a different customer.'})

    def on_save(self, ctx, created):
        """Checked under the space's lock, so two people can't both take the last of it."""
        space = Space.objects.select_for_update(of=('self',)).get(pk=self.space_id)
        most = peak(space.bookings.all(), self.from_date, self.to_date)
        if most > space.capacity:
            left = space.capacity - (most - self.size)
            unit = f' {space.unit}' if space.unit else ''
            raise actions.Refused(
                f'{space.name} has {max(left, Decimal("0")).normalize():f}{unit} free for those dates.'
            )

    @property
    def label(self):
        return f'{self.space.name} · {self.customer.name}'

    def __str__(self):
        return self.label
