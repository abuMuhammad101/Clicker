"""Goods bought are stock until they are sold; then their average cost is an expense."""
from decimal import Decimal

from django.db import DatabaseError, transaction
from django.test import TestCase

from catalog.models import Product
from core.models import Branch
from finance.models import SupplierBill, SupplierBillLine
from finance.tests import API as FINANCE, MoneyWorld
from stock.models import StockLevel, StockMove

from . import posting
from .models import JournalEntry
from .tests import balance


class StockValueTests(MoneyWorld, TestCase):
    def setUp(self):
        self.build_money()
        Branch.objects.create(name='Main')
        self.dates = Product.objects.create(name='Dates', unit='kg', sales_price=Decimal('300'))

    def buy(self, quantity, each, ref):
        pk = self.new('supplierbill', {'supplier': self.supplier.pk, 'supplier_reference': ref, 'bill_date': '2026-10-02'})
        self.new('supplierbillline', {'bill': pk, 'product': self.dates.pk, 'quantity': quantity, 'unit_cost': each})
        self.step('supplierbill', pk, 'submit')
        self.step('supplierbill', pk, 'approve', client=self.clerk2_client)
        return pk

    def sell(self, quantity):
        bill = self.make_bill(self.customer(name=f'Buyer {quantity}'), '300.00', issue='2026-10-05', post=False)
        line = bill.lines.get()
        line.product, line.quantity = self.dates, Decimal(quantity)
        line.save()
        bill.recalculate(self.ctx())
        self.assertEqual(self.officer_client.post(f'/api/data/billing/bill/{bill.pk}/transitions/post/').status_code, 200)
        bill.refresh_from_db()
        return bill

    def ctx(self):
        from foundation import actions

        return actions.Context(self.manager)

    def value(self):
        row = self.manager_client.get(f'/api/data/catalog/product/{self.dates.pk}/').json()
        return Decimal(row['values']['stock_value'])

    def test_a_purchase_is_stock_and_each_sale_costs_the_average(self):
        self.buy('10', '100.00', 'A')
        self.buy('10', '200.00', 'B')
        self.assertEqual((balance('inventory'), self.value()), (Decimal('3000.00'), Decimal('3000.00')))
        self.assertEqual(balance('cogs'), Decimal('0'))
        sale = self.sell('4')  # average 150
        self.assertEqual((balance('cogs'), balance('inventory'), self.value()),
                         (Decimal('600.00'), Decimal('2400.00'), Decimal('2400.00')))
        response = self.manager_client.post(f'/api/data/billing/bill/{sale.pk}/transitions/cancel/', {'reason': 'Sold to the wrong buyer'}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((balance('cogs'), balance('inventory')), (Decimal('0.00'), Decimal('3000.00')))
        self.assertEqual(StockLevel.objects.get(product=self.dates).quantity, Decimal('20'))

    def test_the_last_of_the_stock_takes_the_last_of_the_value(self):
        self.buy('3', '33.33', 'A')
        self.buy('3', '33.34', 'B')
        for quantity in ('1', '2', '3'):
            self.sell(quantity)
        self.assertEqual((balance('inventory'), self.value()), (Decimal('0.00'), Decimal('0.00')))
        self.assertEqual(balance('cogs'), Decimal('200.01'))

    def test_damage_is_a_loss_and_a_cancelled_purchase_leaves_nothing(self):
        bill = self.buy('10', '100.00', 'A')
        response = self.manager_client.post('/api/data/stock/stockmove/', {
            'product': self.dates.pk, 'kind': 'damaged', 'quantity': '2', 'date': '2026-10-06'
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual((balance('stock_loss'), balance('inventory')), (Decimal('200.00'), Decimal('800.00')))
        with self.assertRaises(DatabaseError), transaction.atomic():
            SupplierBillLine.objects.filter(bill=bill).update(unit_cost=Decimal('1'))
        self.step('supplierbill', bill, 'reverse', client=self.clerk2_client, reason='Wrong supplier')
        self.assertEqual(balance('payable'), Decimal('0.00'))
        self.assertEqual(StockLevel.objects.get(product=self.dates).quantity, Decimal('-2'))

    def test_what_is_not_goods_stays_an_expense_and_needs_a_spending_type(self):
        service = Product.objects.create(name='Delivery', type='service')
        pk = self.new('supplierbill', {'supplier': self.supplier.pk, 'supplier_reference': 'C', 'bill_date': '2026-10-02'})
        self.new('supplierbillline', {'bill': pk, 'product': service.pk, 'quantity': '1', 'unit_cost': '50.00'})
        self.step('supplierbill', pk, 'submit', expect=409)
        self.assertEqual(SupplierBill.objects.get(pk=pk).amount, Decimal('50.00'))
        self.assertEqual(self.officer_client.get(f'{FINANCE}supplierbillline/').status_code, 404)

    def test_stock_from_before_it_had_a_value_is_valued_once(self):
        self.dates.cost = Decimal('80')
        self.dates.save()
        move = self.manager_client.post('/api/data/stock/stockmove/', {
            'product': self.dates.pk, 'kind': 'received', 'quantity': '5', 'date': '2026-10-01'
        }, format='json').json()['id']
        self.assertEqual(balance('inventory'), Decimal('400.00'))
        self.assertEqual(StockMove.objects.get(pk=move).value, Decimal('400.00'))
        written = JournalEntry.objects.count()
        self.assertEqual(posting.backfill(), 0)
        self.assertEqual(JournalEntry.objects.count(), written)
