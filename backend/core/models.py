from decimal import Decimal

from django.apps import apps
from django.core.exceptions import ValidationError
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.core.validators import MaxValueValidator, MinValueValidator
from django.contrib.auth.models import Group
from django.db import models
from django.db.models import CharField, Exists, F, OuterRef, Subquery
from django.db.models.functions import Upper

from django.conf import settings

from billing.expressions import customer_advance, customer_oldest_overdue_days, customer_outstanding
from foundation import actions
from foundation.computed import over
from foundation.models import ClickerModel
from foundation.rules import USER
from water.expressions import consumer_open_cases


class Country(ClickerModel):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=2, unique=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'countries'

    class Schema:
        nav = False  # a fixed reference list: picked on a contact, never worked on
        icon = 'globe'
        display_field = 'name'
        # Countries are seeded reference data: a Clerk reads them (a contact's
        # country) and changes nothing.
        default_grants = {
            'Clerk': ['view_country'],
            'Billing officer': ['view_country'],
            'Cashier': ['view_country'],
            'Salesperson': ['view_country'],
            'Recovery officer': ['view_country'],
        }
        list_display = ['name', 'code']
        list_sort = [{'field': 'name', 'direction': 'asc'}]
        search_fields = ['name', 'code']

    def save(self, *args, **kwargs):
        self.code = self.code.upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Branch(ClickerModel):
    """A place the business works from: a shop, a warehouse, an office."""

    name = models.CharField(max_length=120, unique=True)
    city = models.CharField(max_length=100, blank=True)
    address = models.CharField(max_length=255, blank=True, help_text='Printed on this branch’s invoices.')
    phone = models.CharField(max_length=50, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'branches'

    class Schema:
        menu = ('setup', 20)
        icon = 'store'
        display_field = 'name'
        archive_field = 'active'
        list_display = ['name', 'city', 'phone', 'address']
        list_sort = [{'field': 'name', 'direction': 'asc'}]
        search_fields = ['name', 'city']
        groups = [{'label': 'Branch', 'fields': ['name', 'city', 'address', 'phone', 'active']}]
        related_lists = [
            {'relation': 'staff', 'label': 'People here', 'columns': ['display_name', 'role']},
            {'relation': 'stock_levels', 'label': 'Stock here', 'columns': ['product', 'quantity']},
        ]
        default_grants = {
            role: ['view_branch']
            for role in (
                'Clerk', 'Salesperson', 'Accounts', 'Billing officer', 'Cashier', 'Recovery officer',
                'Coordinator', 'Documentation', 'Field agent',
            )
        }
        guide = {
            'order': 10,
            'title': 'Add your branches',
            'why': 'Every shop, warehouse or office you have.',
            'tip': 'A name is enough. The address and phone print on that branch’s invoices.',
            'ask': 'Where does {company} work from?',
            'quick': ['name', 'city'],
            'bill': {'part': 'from', 'detail': 'city'},
        }

    def __str__(self):
        return self.name


class Business(ClickerModel):
    """
    What the company is to the outside world: what a tax invoice has to say about
    its sender, and where a customer pays. One record. Its name is the workspace's.
    """

    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    tax_number = models.CharField('tax number (NTN)', max_length=32, blank=True)
    sales_tax_number = models.CharField(
        'sales tax registration number', max_length=32, blank=True,
        help_text='Needed before you can charge sales tax on an invoice.',
    )
    bank_name = models.CharField('bank', max_length=120, blank=True)
    bank_account_title = models.CharField('account name', max_length=120, blank=True)
    bank_account_number = models.CharField('account number or IBAN', max_length=34, blank=True)
    PROVINCE_CHOICES = [
        ('sindh', 'Sindh'), ('punjab', 'Punjab'), ('kpk', 'Khyber Pakhtunkhwa'), ('balochistan', 'Balochistan'),
        ('islamabad', 'Capital Territory'), ('gb', 'Gilgit Baltistan'), ('ajk', 'Azad Jammu and Kashmir'),
    ]
    province = models.CharField(max_length=16, choices=PROVINCE_CHOICES, blank=True, default='', db_default='')
    service_tax_rate = models.ForeignKey(
        'core.TaxRate', on_delete=models.PROTECT, related_name='+', null=True, blank=True,
        verbose_name='sales tax on your work', help_text='Put on invoices Clicker drafts from a job.',
    )
    service_tax_code = models.CharField(
        'service code for your work', max_length=32, blank=True, default='', db_default='', help_text='The CPC code.'
    )
    only = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)

    class Meta:
        ordering = ['id']
        verbose_name = 'business details'
        verbose_name_plural = 'business details'

    class Schema:
        menu = ('setup', 22)
        icon = 'building-2'
        display_field = 'label'
        list_display = ['address', 'city', 'tax_number', 'sales_tax_number', 'bank_account_number']
        groups = [
            {'label': 'Address', 'fields': ['address', 'city', 'province', 'phone']},
            {'label': 'Tax', 'fields': ['tax_number', 'sales_tax_number', 'service_tax_rate', 'service_tax_code']},
            {'label': 'Where customers pay', 'fields': ['bank_name', 'bank_account_title', 'bank_account_number']},
        ]
        default_grants = {
            role: ['view_business']
            for role in ('Salesperson', 'Accounts', 'Billing officer', 'Cashier', 'Coordinator')
        }
        guide = {
            'order': 15,
            'title': 'Put your business on your invoices',
            'why': 'Your address, tax numbers and bank account, as customers will read them.',
            'tip': 'Leave the tax numbers empty if you aren’t registered.',
            'ask': 'What goes on {company}’s invoices?',
            'quick': ['address', 'city', 'tax_number', 'sales_tax_number'],
            'bill': {'part': 'from', 'detail': 'city'},
        }

    def clean(self):
        if Business.objects.exclude(pk=self.pk).exists():
            raise ValidationError('Your business details are already filled in. Change those instead.')

    @property
    def label(self):
        return 'Business details'

    def __str__(self):
        return self.label


class TaxRate(ClickerModel):
    """A sales tax the business charges. A new rate is a new record: invoices keep what they charged."""

    KIND_CHOICES = [('services', 'Services'), ('goods', 'Goods')]

    name = models.CharField(max_length=80, unique=True)
    percent = models.DecimalField(
        'rate %', max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal('0')), MaxValueValidator(Decimal('100'))],
    )
    kind = models.CharField('charged on', max_length=10, choices=KIND_CHOICES, default='services')
    # FBR's words for what is being sold, sent with each goods line (DI API, "sale type").
    SALE_TYPES = [
        (name, name) for name in (
            'Goods at standard rate (default)', 'Goods at Reduced Rate', 'Goods at zero-rate', 'Exempt goods',
            '3rd Schedule Goods', 'Services',
        )
    ]
    sale_type = models.CharField(
        'FBR sale type', max_length=40, choices=SALE_TYPES, default='Goods at standard rate (default)',
        db_default='Goods at standard rate (default)', help_text='Only used for goods reported to FBR.',
    )
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']

    class Schema:
        menu = ('setup', 25)
        icon = 'percent'
        display_field = 'name'
        archive_field = 'active'
        list_display = ['name', 'percent', 'kind', 'active']
        groups = [{'label': 'Sales tax', 'fields': ['name', 'percent', 'kind', 'sale_type', 'active']}]
        default_grants = {
            role: ['view_taxrate']
            for role in ('Salesperson', 'Accounts', 'Billing officer', 'Cashier', 'Coordinator')
        }

    def clean(self):
        was = TaxRate.objects.filter(pk=self.pk).values('percent', 'kind').first() if self.pk else None
        used = was and apps.get_model('billing.billline').objects.filter(tax_rate_id=self.pk).exists()
        if used and (was['percent'] != self.percent or was['kind'] != self.kind):
            raise ValidationError(
                {'percent': 'Invoices already charge this rate. Archive it and add the new rate instead.'}
            )

    def __str__(self):
        return self.name


class Contact(ClickerModel):
    TYPE_PERSON = 'person'
    TYPE_COMPANY = 'company'
    TYPE_CHOICES = [
        (TYPE_PERSON, 'Person'),
        (TYPE_COMPANY, 'Company'),
    ]

    name = models.CharField(max_length=255)
    type = models.CharField(max_length=10, choices=TYPE_CHOICES, default=TYPE_PERSON)

    # PROTECT: a company with people under it, or a person with dependent
    # records, can't be deleted out from under them. Archive via `active`
    # instead — this is the "restricted when referenced" rule from the spec.
    parent = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='children',
        help_text='Must be a company. Leave blank for a standalone contact.',
    )

    job_title = models.CharField(max_length=255, blank=True)
    tax_id = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='tax ID',
        help_text='NTN, sales tax number or CNIC. A sales tax invoice has to show it.',
    )

    active = models.BooleanField(default=True)

    email = models.EmailField(blank=True)
    # Format hints live in help_text, not in placeholders: a placeholder that
    # looks like a phone number reads as a stored value at a glance.
    phone = models.CharField(
        max_length=50,
        blank=True,
        help_text='International format: + and the country code, then the number.',
    )
    mobile = models.CharField(
        max_length=50,
        blank=True,
        help_text='International format: + and the country code, then the number.',
    )
    website = models.URLField(blank=True, help_text='Full address, starting with https://')

    street = models.CharField(max_length=255, blank=True)
    street2 = models.CharField(max_length=255, blank=True, verbose_name='street 2')
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    zip = models.CharField(max_length=20, blank=True)
    country = models.ForeignKey(
        Country,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='contacts',
    )

    is_customer = models.BooleanField(default=False)
    is_vendor = models.BooleanField(default=False)

    # Commercial terms, ahead of invoicing (S-5). db_default on the integer so a
    # machine still on older code can insert contacts while the other has
    # migrated.
    payment_terms_days = models.PositiveIntegerField(
        default=30,
        db_default=30,
        validators=[MaxValueValidator(365)],
        verbose_name='payment terms (days)',
        help_text='Days a customer has to pay an invoice.',
    )
    credit_limit = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal('0'))],
        help_text='Leave blank for no limit.',
    )
    customer_since = models.DateField(null=True, blank=True)

    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['name']
        # What the Schema below sorts, filters, groups and searches by
        # (foreign keys carry their own index).
        indexes = [
            models.Index(fields=['name'], name='contact_name'),
            models.Index(fields=['type'], name='contact_type'),
            models.Index(fields=['active'], name='contact_active'),
            models.Index(fields=['is_customer'], name='contact_is_customer'),
            models.Index(fields=['customer_since'], name='contact_customer_since'),
            GinIndex(OpClass(Upper('name'), name='gin_trgm_ops'), name='contact_name_trgm'),
            GinIndex(OpClass(Upper('email'), name='gin_trgm_ops'), name='contact_email_trgm'),
            GinIndex(OpClass(Upper('phone'), name='gin_trgm_ops'), name='contact_phone_trgm'),
            GinIndex(OpClass(Upper('tax_id'), name='gin_trgm_ops'), name='contact_tax_id_trgm'),
        ]

    class Schema:
        menu = ('contacts', 10)
        icon = 'users'
        display_field = 'display_name'

        # Readable and writable only with their own grant, on top of the
        # model's: view_ (read), add_ (set on create only, write-once) and
        # change_ (write any time), e.g. core.add_contact_tax_id. The three
        # permissions are created automatically after migrate.
        # `active` is restricted because changing it is archiving.
        restricted_fields = ['tax_id', 'active', 'credit_limit']
        # Archived contacts leave lists and pickers; history keeps pointing at them.
        archive_field = 'active'

        # What each role may do here (Managers may do everything). A Clerk
        # creates contacts and keeps them current, but can't archive one or
        # change its credit limit; they read all three. A Clerk adding a
        # company enters its tax ID, and only a Manager can change it after.
        guide = {
            'order': 50,
            'title': 'Add a customer',
            'why': 'Their balance and history build up by themselves from here.',
            'tip': 'A name is enough to start. Turn on “Is customer” so you can invoice them.',
            'ask': 'Who does {company} serve?',
            'quick': ['name', 'phone'],
            'preset': {'is_customer': True},
            'filter': {'is_customer': True},
            'bill': {'part': 'for'},
            'tab': 'Customers',
        }
        default_grants = {
            'Salesperson': [
                'view_contact', 'add_contact', 'change_contact', 'view_contact_active',
                'view_contact_tax_id', 'add_contact_tax_id',
            ],
            'Clerk': [
                'view_contact',
                'add_contact',
                'change_contact',
                'view_contact_tax_id',
                'add_contact_tax_id',
                'view_contact_active',
                'view_contact_credit_limit',
            ],
            # A Billing officer keeps consumers current and sets a tax ID on a new one.
            'Billing officer': [
                'view_contact',
                'add_contact',
                'change_contact',
                'view_contact_tax_id',
                'add_contact_tax_id',
                'view_contact_active',
                'view_contact_credit_limit',
            ],
            'Cashier': ['view_contact', 'view_contact_tax_id'],
            'Recovery officer': ['view_contact'],
            # A clearing agency's people: the Coordinator keeps clients current, the rest read them.
            'Coordinator': [
                'view_contact', 'add_contact', 'change_contact',
                'view_contact_tax_id', 'add_contact_tax_id', 'view_contact_active', 'view_contact_credit_limit',
            ],
            'Documentation': ['view_contact', 'view_contact_tax_id'],
            'Field agent': ['view_contact'],
            'Accounts': ['view_contact', 'view_contact_tax_id', 'view_contact_credit_limit'],
        }

        # A Recovery officer sees only the consumers whose case they own; a Field agent only the
        # clients whose jobs are assigned to them.
        record_rules = [
            {'role': 'Recovery officer', 'filter': {'recovery_cases__owner__user_id': USER}},
            {'role': 'Field agent', 'filter': {'jobs__assigned_to__user_id': USER}},
        ]

        # What a customer owes, from their bills, in the database: it sorts,
        # filters and sums like a column, and only someone who may view the
        # bills sees it.
        computed = {
            'outstanding': {
                'label': 'Outstanding',
                'type': 'currency',
                'description': 'Everything this customer owes on posted invoices',
                'expression': customer_outstanding('pk'),
                'requires': ['billing.bill'],
            },
            'oldest_overdue_days': {
                'label': 'Oldest overdue (days)',
                'type': 'integer',
                'description': 'Days since the oldest unpaid invoice fell due',
                'expression': customer_oldest_overdue_days('pk'),
                'requires': ['billing.bill'],
            },
            'advance': {
                'label': 'Advance held',
                'type': 'currency',
                'description': 'Payments received that are not yet applied to any invoice',
                'expression': customer_advance('pk'),
                'requires': ['billing.paymentallocation'],
            },
            'open_recovery_cases': {
                'label': 'Open overdue follow-ups',
                'type': 'integer',
                'description': 'Overdue follow-ups for this consumer that are not yet settled or written off',
                'expression': consumer_open_cases('pk'),
                'requires': ['water.recoverycase'],
            },
        }

        # A statement's figures, under the title; each is a computed field, so it obeys
        # the same read rules (nobody sees a figure they could not read as a field).
        record_summaries = [
            {'label': 'Outstanding', 'aggregate': 'sum', 'field': 'outstanding'},
            {'label': 'Oldest overdue (days)', 'aggregate': 'sum', 'field': 'oldest_overdue_days'},
            {'label': 'Advance held', 'aggregate': 'sum', 'field': 'advance'},
            {'label': 'Open overdue follow-ups', 'aggregate': 'sum', 'field': 'open_recovery_cases'},
        ]

        # Order here is form layout, not Django's declaration order — group
        # order and field order within a group are both explicit, on purpose.
        groups = [
            {'label': 'Identity', 'fields': ['name', 'type', 'parent', 'job_title', 'tax_id']},
            {
                'label': 'Commercial',
                'fields': ['is_customer', 'is_vendor', 'customer_since', 'payment_terms_days', 'credit_limit'],
            },
            {'label': 'Communication', 'fields': ['email', 'phone', 'mobile', 'website']},
            {'label': 'Address', 'fields': ['street', 'street2', 'city', 'state', 'zip', 'country']},
            {'label': 'Classification', 'fields': ['active', 'notes']},
        ]

        # Shown under the form, in this order: the reverse relations a person
        # reading this record wants next to it. Opt-in; `relation` is the
        # related_name, `columns` the target's own fields.
        # For a customer this form is their statement: the lists follow the identity
        # group, ahead of commercial terms and phone numbers.
        related_lists_after = 'Identity'
        related_lists = [
            # The statement: what was billed, what was paid, what was reduced, what is being chased.
            {
                'relation': 'bills',
                'label': 'Invoices',
                'columns': ['number', 'due_date', 'amount_total', 'balance', 'payment_status'],
            },
            {
                'relation': 'payments',
                'label': 'Payments',
                'columns': ['number', 'payment_date', 'reference', 'amount', 'advance'],
            },
            {'relation': 'adjustments', 'label': 'Credits & write-offs', 'columns': ['number', 'kind', 'amount', 'state']},
            {
                'relation': 'recovery_cases',
                'label': 'Overdue follow-ups',
                'columns': ['number', 'state', 'owner', 'next_action_date'],
            },
            {
                'relation': 'connections',
                'label': 'Connections',
                'columns': ['number', 'district', 'billing_basis', 'status'],
            },
            {'relation': 'children', 'label': 'People', 'columns': ['name', 'job_title', 'email', 'phone']},
            {
                'relation': 'supplier_bills',
                'label': 'Bills from them',
                'columns': ['number', 'due_date', 'amount_total', 'balance', 'payment_status'],
            },
            {
                'relation': 'supplied_products',
                'label': 'Products supplied',
                'columns': ['name', 'sku', 'sales_price', 'active'],
            },
        ]

        list_display = ['name', 'type', 'email', 'phone', 'city', 'country']
        list_sort = [{'field': 'name', 'direction': 'asc'}]
        list_filter_defaults = {'active': True}
        search_fields = ['name', 'email', 'phone', 'tax_id']
        summaries = [
            {'label': 'Contacts', 'icon': 'users', 'tone': 'accent', 'aggregate': 'count'},
            {'label': 'Customers', 'icon': 'user-check', 'tone': 'positive', 'aggregate': 'count', 'filter': ['is_customer:is:true']},
            {'label': 'Credit extended', 'icon': 'credit-card', 'tone': 'info', 'aggregate': 'sum', 'field': 'credit_limit', 'filter': ['is_customer:is:true']},
        ]
        views = [
            {'key': 'customers', 'label': 'Customers', 'filters': ['is_customer:is:true']},
            {'key': 'companies', 'label': 'Companies', 'filters': ['type:in:company']},
            {'key': 'by_country', 'label': 'By country', 'group_by': 'country'},
            {
                'key': 'owing',
                'label': 'Owing money',
                'filters': ['is_customer:is:true', 'outstanding:gte:0.01'],
                'ordering': '-outstanding',
                'columns': ['name', 'type', 'outstanding', 'oldest_overdue_days', 'country'],
            },
        ]

        # Django has no distinct field class for these — CharField is all it
        # sees. The registry type has to be stated explicitly.
        field_types = {
            'phone': 'phone',
            'mobile': 'phone',
            'credit_limit': 'currency',
        }

        # Single equality condition is all the spec needs today. If a future
        # module needs AND/OR, extend this shape — don't bolt a second one on.
        # Nested class bodies can't see Contact's class attributes (Python
        # class scoping doesn't nest), so these repeat the literal values of
        # TYPE_PERSON / TYPE_COMPANY rather than referencing them.
        visible_when = {
            'job_title': {'field': 'type', 'equals': 'person'},
            'website': {'field': 'type', 'equals': 'company'},
        }

        # Restricts the `parent` picker to companies — mirrors the same rule
        # Contact.clean() enforces server-side; this just lets the UI filter
        # candidates before the user picks one that would fail validation.
        domains = {
            'parent': {'type': 'company'},
        }

    def clean(self):
        if self.parent_id is not None:
            if self.pk is not None and self.parent_id == self.pk:
                raise ValidationError({'parent': 'A contact cannot be its own parent.'})

            if self.parent.type != self.TYPE_COMPANY:
                raise ValidationError({'parent': 'Parent must be a company.'})

            # Walk up the chain looking for a cycle back to this record.
            ancestor = self.parent
            seen = {self.pk} if self.pk is not None else set()
            while ancestor is not None:
                if ancestor.pk in seen:
                    raise ValidationError({'parent': 'This would create a circular hierarchy.'})
                seen.add(ancestor.pk)
                ancestor = ancestor.parent

    @property
    def display_name(self):
        if self.type == self.TYPE_COMPANY:
            return self.name
        if self.parent_id:
            return f'{self.name} ({self.parent.name})'
        return self.name

    def __str__(self):
        return self.display_name


ROLE_CHOICES = [
    {'value': name, 'label': name}
    for name in (
        'Manager', 'Owner', 'Salesperson', 'Billing officer', 'Cashier', 'Recovery officer', 'Auditor', 'Clerk',
        'Coordinator', 'Documentation', 'Field agent', 'Accounts',
    )
]


SIGN_IN_CHOICES = [('invited', 'Invited'), ('active', 'Can sign in'), ('off', 'Deactivated'), ('none', 'No account')]
SIGN_IN_TONES = {'invited': 'warning', 'active': 'positive', 'off': 'neutral', 'none': 'neutral'}


@over()
def _sign_in(context):
    # Invited: the account exists but its password was never set (Django marks an unusable one with "!").
    from django.contrib.auth import get_user_model
    from django.db.models import Case, Value, When

    users = get_user_model().objects.filter(pk=OuterRef('user_id'))
    return Case(
        When(user__isnull=True, then=Value('none')),
        When(Exists(users.filter(is_active=False)), then=Value('off')),
        When(Exists(users.filter(password__startswith='!')), then=Value('invited')),
        default=Value('active'),
        output_field=CharField(),
    )


@over()
def _last_sign_in(context):
    # A subquery, not a join: a joined nullable column can't be row-locked in a write.
    from django.contrib.auth import get_user_model

    return Subquery(get_user_model().objects.filter(pk=OuterRef('user_id')).values('last_login')[:1])


class Staff(ClickerModel):
    """
    A person who works here, as records see them: the account officer on a
    connection, the owner of a recovery case. Linked to the one user they sign
    in as (the link is server-owned: the team page, not a form, makes it), so
    a record names a person and never a username. Shared by every journey.
    """

    display_name = models.CharField(max_length=150, verbose_name='name')
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        editable=False,
        on_delete=models.PROTECT,
        related_name='staff',
    )
    role = models.CharField(
        max_length=24, blank=True, choices=[(c['value'], c['label']) for c in ROLE_CHOICES],
        help_text='What this person may see and do. Changing it changes what they see the next time they open a screen.',
    )
    branch = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name='staff',
        help_text='Where they work.',
    )
    active = models.BooleanField(default=True, help_text='A deactivated person is signed out and can’t sign in.')
    email = models.EmailField(
        blank=True,
        help_text='Where their invitation goes. They sign in with it, and set their own password from the link.',
    )

    class Meta:
        ordering = ['display_name']
        verbose_name = 'team member'
        verbose_name_plural = 'team'
        permissions = [('view_as_role', 'Can see the app as another role sees it')]

    class Schema:
        menu = ('setup', 10)
        icon = 'id-card'
        # Each record is a person: lists and links show their initials beside their name.
        people = True
        display_field = 'display_name'
        archive_field = 'active'
        # On the team page "archive" is deactivating a person's account, and says so.
        archive_verbs = {
            'archive': 'Deactivate',
            'restore': 'Reactivate',
            'archived': 'Deactivated',
            'restored': 'Reactivated',
            'consequence': 'They are signed out now and cannot sign in until you reactivate them.',
            'notice': 'Deactivated. They are signed out and cannot sign in, and this record is read-only until you reactivate them.',
        }
        on_save = 'on_save'
        read_only_fields = []
        field_choices = {'role': 'journey_roles'}
        list_display = ['display_name', 'role', 'branch', 'sign_in', 'last_sign_in']
        groups = [{'label': 'Team member', 'fields': ['display_name', 'email', 'role', 'branch', 'sign_in', 'active', 'last_sign_in']}]
        list_sort = [{'field': 'display_name', 'direction': 'asc'}]
        search_fields = ['display_name']
        # The team page is this model's own list and form: what a person's role is, and
        # when they last signed in, are calculated from their account, never typed.
        computed = {
            'sign_in': {
                'label': 'Sign-in',
                'type': 'selection',
                'description': 'Whether they have accepted their invitation and can sign in',
                'expression': _sign_in,
                'choices': SIGN_IN_CHOICES,
                'tones': SIGN_IN_TONES,
            },
            'last_sign_in': {
                'label': 'Last sign-in',
                'type': 'datetime',
                'description': 'When this person last signed in',
                'expression': _last_sign_in,
            },
        }
        # The team page is for Owner, Manager (every permission) and Coordinator. Everyone else
        # still sees a person's *name* on the records that point at them (a job's field agent)
        # but has no Team list, no Team item, and no way to open a team record.
        names_where_referenced = True
        default_grants = {'Coordinator': ['view_staff']}
        guide = {
            'order': 40,
            'title': 'Add your team',
            'why': 'Who works where, and what each of them may see and do.',
            'tip': 'Add an email only for people who should sign in. Clicker sends them an invitation.',
            'ask': 'Who works with you at {company}?',
            'quick': ['display_name', 'role', 'branch'],
            'others': 'user',
            'bill': {'part': 'by'},
            'tab': 'Team',
        }

    def __str__(self):
        return self.display_name

    def save(self, *args, **kwargs):
        # One spelling of an address: it is also their sign-in name.
        self.email = (self.email or '').strip().lower()
        super().save(*args, **kwargs)

    @staticmethod
    def journey_roles():
        """The roles that exist in this deployment (the running journey's), as choices."""
        from foundation.roles import active_roles

        from foundation.words import role_name

        allowed = active_roles()
        return [
            {**c, 'label': role_name(c['value'])} for c in ROLE_CHOICES if allowed is None or c['value'] in allowed
        ]

    def clean(self):
        if self.role and self.role not in {c['value'] for c in self.journey_roles()}:
            raise ValidationError({'role': f'“{self.role}” isn’t a role here.'})
        if self.email:
            from django.contrib.auth import get_user_model

            self.email = self.email.strip().lower()
            if self.user_id is None and not self.role:
                raise ValidationError({'role': 'Choose what they may do before inviting them.'})
            taken = get_user_model().objects.filter(email__iexact=self.email)
            if self.user_id:
                taken = taken.exclude(pk=self.user_id)
            if taken.exists() or Staff.objects.filter(email__iexact=self.email).exclude(pk=self.pk).exists():
                raise ValidationError({'email': 'Someone on the team already uses this email.'})

    def on_save(self, ctx, created):
        """
        Role and active are what the team page edits; the account follows. A person can't change
        their own role or deactivate themselves, the last top-role member can't be demoted or
        deactivated, and a deactivated person is signed out everywhere.
        """
        from django.contrib.auth import get_user_model

        from foundation.roles import top_roles
        from foundation.sessions import end_sessions

        user = self.user
        if user is None:
            if created and self.email:
                self._invite(ctx)
            return
        if self.email and user.email != self.email:
            # Someone who signs in with their email keeps doing so with the new one.
            if user.username == user.email:
                user.username = self.email
            user.email = self.email
            user.save(update_fields=['email', 'username'])
        current = set(user.groups.values_list('name', flat=True))
        changing_role = bool(self.role) and current != {self.role}
        deactivating = (not self.active) and user.is_active
        acting_on_self = ctx.user is not None and ctx.user.pk == user.pk
        if changing_role and acting_on_self:
            raise actions.Refused('You can’t change your own role. Ask another ' + ' or '.join(top_roles()) + '.')
        if deactivating and acting_on_self:
            raise actions.Refused('You can’t deactivate yourself.')
        tops = set(top_roles())
        loses_top = current & tops and ((changing_role and self.role not in tops) or deactivating)
        if loses_top:
            others = (
                get_user_model().objects.filter(is_active=True, groups__name__in=tops).exclude(pk=user.pk).distinct().count()
            )
            if others == 0:
                raise actions.Refused(
                    f'{self.display_name} is the last {" or ".join(sorted(current & tops))}. '
                    'Make someone else one first.'
                )
        if changing_role:
            user.groups.set(Group.objects.filter(name=self.role))
        if deactivating:
            user.is_active = False
            user.save(update_fields=['is_active'])
            end_sessions(user)
        elif self.active and not user.is_active:
            user.is_active = True
            user.save(update_fields=['is_active'])

    def _invite(self, ctx):
        """
        An account for a new team member, signed in with their email, with no
        password until they set one from the link sent to them. Their role is
        their group from the start.
        """
        from django.contrib.auth import get_user_model
        from django.db import transaction

        from accounts.passwords import send_link

        user = get_user_model().objects.create_user(
            username=self.email, email=self.email, first_name=self.display_name[:150]
        )
        user.set_unusable_password()
        user.save(update_fields=['password'])
        user.groups.set(Group.objects.filter(name=self.role))
        Staff.objects.filter(pk=self.pk).update(user=user)
        self.user = user
        transaction.on_commit(lambda: send_link(user, invited_by=ctx.user))
