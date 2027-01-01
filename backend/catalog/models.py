from decimal import Decimal

from django.apps import apps
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db import models, transaction
from django.db.models import F, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce, Upper

from core.models import Contact
from foundation.computed import over
from foundation.models import ClickerModel


class Product(ClickerModel):
    TYPE_GOODS = 'goods'
    TYPE_SERVICE = 'service'
    TYPE_CHOICES = [
        (TYPE_GOODS, 'Goods'),
        (TYPE_SERVICE, 'Service'),
    ]

    name = models.CharField(max_length=255)
    sku = models.CharField(
        max_length=64, unique=True, blank=True, verbose_name='SKU',
        help_text='Your own code for it. Leave blank and Clicker gives it one.',
    )
    UNITS = [
        ('piece', 'Piece'), ('kg', 'Kilogram'), ('g', 'Gram'), ('packet', 'Packet'), ('box', 'Box'),
        ('carton', 'Carton'), ('dozen', 'Dozen'), ('litre', 'Litre'), ('metre', 'Metre'), ('hour', 'Hour'),
    ]
    unit = models.CharField('sold by', max_length=10, choices=UNITS, default='piece', db_default='piece')
    type = models.CharField(max_length=10, choices=TYPE_CHOICES, default=TYPE_GOODS)
    description = models.TextField(blank=True)
    sales_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    cost = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    active = models.BooleanField(default=True)
    tax_rate = models.ForeignKey(
        'core.TaxRate', on_delete=models.PROTECT, related_name='+', null=True, blank=True,
        verbose_name='sales tax', help_text='Filled in on each invoice line for this product.',
    )
    tax_code = models.CharField(
        'service or goods code', max_length=32, blank=True,
        help_text='CPC code for a service, HS code for goods. A sales tax invoice has to show it.',
    )

    # Cross-app FK, deliberately: Contact and Country live in `core`,
    # Product lives in `catalog`. The schema engine doesn't care — a
    # many_to_one's target is just {app_label, model}, derived the same way
    # regardless of which app it points at.
    supplier = models.ForeignKey(
        Contact,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='supplied_products',
    )

    barcode = models.CharField(max_length=64, blank=True)
    weight = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ['name']
        # What the Schema below sorts, filters, groups and searches by.
        indexes = [
            models.Index(fields=['name'], name='product_name'),
            models.Index(fields=['type'], name='product_type'),
            models.Index(fields=['active'], name='product_active'),
            models.Index(fields=['sales_price'], name='product_sales_price'),
            GinIndex(OpClass(Upper('name'), name='gin_trgm_ops'), name='product_name_trgm'),
            GinIndex(OpClass(Upper('sku'), name='gin_trgm_ops'), name='product_sku_trgm'),
            GinIndex(OpClass(Upper('barcode'), name='gin_trgm_ops'), name='product_barcode_trgm'),
        ]

    class Schema:
        menu = ('products', 10)
        icon = 'package'
        # Left out of the list until a product has one (a business may buy from nobody it tracks).
        columns_when_used = ['supplier']
        display_field = 'name'
        archive_field = 'active'

        groups = [
            {'label': 'Identity', 'fields': ['name', 'sku', 'type', 'unit', 'description']},
            {'label': 'Pricing', 'fields': ['sales_price', 'cost', 'margin', 'stock_value']},
            {'label': 'Tax', 'fields': ['tax_rate', 'tax_code']},
            {'label': 'Logistics', 'fields': ['barcode', 'weight']},
            {'label': 'Classification', 'fields': ['active', 'supplier']},
        ]

        list_display = ['name', 'sku', 'unit', 'sales_price', 'on_hand', 'margin', 'supplier', 'active']

        # Money, in the organisation's currency (settings.CLICKER_CURRENCY).
        field_types = {'sales_price': 'currency', 'cost': 'currency'}

        # Calculated in the database, never stored: sortable, filterable and
        # summable like a column. Read-only for everyone; hidden from anyone
        # who can't read every field it's made from.
        related_lists = [{'relation': 'stock_levels', 'label': 'Stock by branch', 'columns': ['branch', 'quantity']}]
        default_grants = {role: ['view_product'] for role in ('Salesperson', 'Accounts')}
        guide = {
            'order': 20,
            'title': 'Add what you sell',
            'why': 'Each thing once, the way you sell it: by the kilo, the box or the piece.',
            'tip': 'Have a spreadsheet? Import is in this list’s menu.',
            'ask': 'What does {company} sell?',
            'quick': ['name', 'unit', 'sales_price'],
            'bill': {'part': 'line', 'price': 'sales_price', 'unit': 'unit'},
        }
        computed = {
            'on_hand': {
                'label': 'In stock',
                'type': 'decimal',
                'decimal_places': 3,
                'description': 'Across all branches',
                'expression': over()(
                    lambda context: Coalesce(
                        Subquery(
                            apps.get_model('stock.stocklevel').objects.filter(product=OuterRef('pk'), owner=None)
                            .order_by().values('product').annotate(total=Sum('quantity')).values('total')
                        ),
                        Value(Decimal('0')),
                        output_field=models.DecimalField(max_digits=14, decimal_places=3),
                    )
                ),
                'requires': ['stock.stocklevel'],
            },
            'margin': {'label': 'Margin', 'type': 'currency', 'expression': F('sales_price') - F('cost')},
            'stock_value': {
                'label': 'Stock value',
                'type': 'currency',
                'description': 'What the stock on hand cost, at its average',
                'expression': over()(
                    lambda context: Coalesce(
                        Subquery(
                            apps.get_model('stock.stockmove').objects.filter(product=OuterRef('pk'), owner=None)
                            .order_by().values('product').annotate(total=Sum('value')).values('total')
                        ),
                        Value(Decimal('0')),
                        output_field=models.DecimalField(max_digits=14, decimal_places=2),
                    )
                ),
                'requires': ['stock.stockmove'],
            },
        }
        list_sort = [{'field': 'name', 'direction': 'asc'}]
        search_fields = ['name', 'sku', 'barcode']
        summaries = [
            {'label': 'Products', 'icon': 'box', 'tone': 'accent', 'aggregate': 'count'},
            {'label': 'Average margin', 'icon': 'trending-up', 'tone': 'positive', 'aggregate': 'avg', 'field': 'margin'},
        ]
        views = [
            {'key': 'by_type', 'label': 'By type', 'group_by': 'type'},
            {'key': 'by_supplier', 'label': 'By supplier', 'group_by': 'supplier'},
        ]

        # Restricts the supplier picker to vendors only — same pattern as
        # Contact.Schema's parent-must-be-company domain, just on a boolean
        # field instead of a selection, which is what surfaced the
        # string-vs-bool coercion bug fixed in data/views.py.
        domains = {
            'supplier': {'is_vendor': True},
        }

    def save(self, *args, **kwargs):
        if not self.sku:
            with transaction.atomic():
                super().save(*args, **kwargs)
                self.sku = f'ITEM-{self.pk:04d}'
                super().save(update_fields=['sku'])
            return
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name
