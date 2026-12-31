"""
What a business holds, branch by branch.

A `StockMove` is something that happened (goods came in, some were damaged,
some went to another branch, a bill sold them). A `StockLevel` is what that
leaves on the shelf: written only here, in the same transaction as the move,
under a row lock, so two people counting at once can't lose a box.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from catalog.models import Product
from core.models import Branch, Contact
from foundation import actions
from foundation.models import ClickerModel

from . import valuation

SALESPERSON = 'Salesperson'


class StockLevel(ClickerModel):
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_levels', editable=False)
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name='stock_levels', null=True, blank=True, editable=False
    )
    owner = models.ForeignKey(
        Contact, on_delete=models.PROTECT, related_name='goods_held', null=True, blank=True, editable=False,
        verbose_name='whose goods',
    )
    quantity = models.DecimalField('in stock', max_digits=14, decimal_places=3, default=0, editable=False)

    class Meta:
        ordering = ['product__name', 'branch__name']
        verbose_name = 'stock level'
        verbose_name_plural = 'stock on hand'
        constraints = [
            models.UniqueConstraint(fields=['product', 'branch', 'owner'], nulls_distinct=False, name='stock_level_once')
        ]

    class Schema:
        menu = ('products', 20)
        icon = 'boxes'
        display_field = 'label'
        system_managed = True
        read_only_fields = ['product', 'branch', 'owner', 'quantity']
        # Whose goods they are matters only where customers keep theirs with you.
        field_requires = {'owner': 'spaces.space'}
        list_display = ['product', 'branch', 'owner', 'quantity']
        list_sort = [{'field': 'product', 'direction': 'asc'}]
        views = [
            {'key': 'by_branch', 'label': 'By branch', 'group_by': 'branch'},
            {'key': 'running_out', 'label': 'Out of stock', 'filters': ['quantity:lte:0']},
        ]
        default_grants = {role: ['view_stocklevel'] for role in (SALESPERSON, 'Accounts')}

    @property
    def label(self):
        parts = [self.product.name, self.branch.name if self.branch_id else '', self.owner.name if self.owner_id else '']
        return ' · '.join(part for part in parts if part)

    def __str__(self):
        return self.label


class StockMove(ClickerModel):
    KIND_RECEIVED = 'received'
    KIND_RETURNED = 'returned'
    KIND_TRANSFER = 'transfer'
    KIND_DAMAGED = 'damaged'
    KIND_SOLD = 'sold'
    KIND_RELEASED = 'released'
    KIND_SENT_BACK = 'sent_back'
    KIND_CHOICES = [
        (KIND_RECEIVED, 'Came in'),
        (KIND_RETURNED, 'Returned by a customer'),
        (KIND_TRANSFER, 'Sent to another branch'),
        (KIND_DAMAGED, 'Damaged or thrown away'),
        (KIND_SOLD, 'Sold'),
        (KIND_RELEASED, 'Given back to its owner'),
        (KIND_SENT_BACK, 'Sent back to the supplier'),
    ]
    # Which way each kind moves the branch it is recorded against.
    SIGN = {KIND_RECEIVED: 1, KIND_RETURNED: 1, KIND_TRANSFER: -1, KIND_DAMAGED: -1, KIND_SOLD: -1, KIND_RELEASED: -1,
            KIND_SENT_BACK: -1}

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_moves')
    kind = models.CharField(
        'what happened', max_length=16, choices=KIND_CHOICES, default=KIND_RECEIVED,
        help_text='Use “Came in” for what you already have on the shelves today.',
    )
    quantity = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal('0.001'))],
        help_text='In the product’s own unit.',
    )
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name='stock_moves', null=True, blank=True,
        help_text='Leave blank if you have one branch.',
    )
    to_branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name='stock_arrivals', null=True, blank=True)
    owner = models.ForeignKey(
        Contact, on_delete=models.PROTECT, related_name='goods_moves', null=True, blank=True,
        verbose_name='whose goods', help_text='Leave blank for your own stock.',
    )
    unit_cost = models.DecimalField(
        'cost each', max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0'))],
        help_text='For stock you already had. Goods on a supplier bill come in with the bill. Blank uses the product’s cost.',
    )
    # What this adds to (or takes from) the value of stock: see stock.valuation.
    value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True, editable=False)
    date = models.DateField(default=timezone.localdate)
    note = models.CharField(max_length=255, blank=True)
    # What caused it, when a person didn't type it: how a cancelled bill finds its own goods.
    bill = models.ForeignKey(
        'billing.Bill', on_delete=models.PROTECT, related_name='stock_moves', null=True, blank=True, editable=False,
        verbose_name='invoice',
    )
    supplier_bill = models.ForeignKey(
        'finance.SupplierBill', on_delete=models.PROTECT, related_name='stock_moves', null=True, blank=True,
        editable=False,
    )

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = 'stock entry'
        verbose_name_plural = 'stock in & out'

    class Schema:
        menu = ('products', 30)
        icon = 'arrow-left-right'
        # A record of what happened: corrected by another entry, never changed.
        append_only = True
        read_only_fields = ['bill', 'supplier_bill', 'value']
        field_types = {'unit_cost': 'currency', 'value': 'currency'}
        field_requires = {'owner': 'spaces.space'}
        display_field = 'label'
        on_save = 'on_save'
        list_display = ['date', 'product', 'kind', 'quantity', 'owner', 'branch', 'bill', 'note']
        list_sort = [{'field': 'date', 'direction': 'desc'}]
        groups = [{'label': 'Stock', 'fields': ['product', 'kind', 'quantity', 'unit_cost', 'value', 'owner', 'branch', 'to_branch', 'date', 'note', 'bill', 'supplier_bill']}]
        visible_when = {
            'to_branch': {'field': 'kind', 'equals': 'transfer'}, 'unit_cost': {'field': 'kind', 'equals': 'received'},
        }
        default_grants = {SALESPERSON: ['view_stockmove'], 'Accounts': ['view_stockmove']}
        guide = {
            'order': 30,
            'title': 'Count your shelves',
            'why': 'Clicker starts from what you hold today and takes it off as you sell.',
            'tip': 'Record what came in, went out or was damaged. To correct an entry, add another.',
            'ask': 'How much is on the shelves today?',
            'quick': ['quantity'],
            'each': {'field': 'product', 'hint': 'unit', 'where': {'type': 'goods', 'active': True}},
            'per': 'branch',
            'bill': {'part': 'shelf'},
            'tab': 'Shelves',
        }

    @property
    def label(self):
        return f'{self.get_kind_display()}: {self.product.name}'

    def __str__(self):
        return self.label

    def clean(self):
        if self.kind == self.KIND_TRANSFER:
            if not self.to_branch_id or self.to_branch_id == self.branch_id:
                raise ValidationError({'to_branch': 'Choose the branch it went to.'})
        elif self.to_branch_id:
            raise ValidationError({'to_branch': 'Only a transfer goes to another branch.'})

        # Another person's goods are only ever held: never sold, and only they can be given back.
        if self.owner_id and self.kind == self.KIND_SOLD:
            raise ValidationError({'kind': 'These are a customer’s goods, so they can’t be sold.'})
        if not self.owner_id and self.kind == self.KIND_RELEASED:
            raise ValidationError({'owner': 'Choose whose goods are going back.'})

    def on_save(self, ctx, created):
        if not created:
            return
        from . import services

        if self.branch_id is None:
            self.branch = services.only_branch()
            self.save(update_fields=['branch'])
        services.apply(ctx, self)
        valuation.settle(self)
        valuation.valued.send(sender=type(self), ctx=ctx, move=self)
