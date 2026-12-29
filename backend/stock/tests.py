from decimal import Decimal

from billing.models import Bill, BillLine
from catalog.models import Product
from core.models import Branch, Contact, Staff
from foundation import actions
from foundation.test_packs import client_for

from .models import StockLevel, StockMove

from django.test import TestCase


class ShopTests(TestCase):
    """A dates and nuts shop: two branches, stock by the kilo, sales that take it off the shelf."""

    def setUp(self):
        self.user, self.client_ = client_for('owner', superuser=True)
        self.ctx = actions.Context(self.user)
        self.saddar = Branch.objects.create(name='Saddar')
        self.clifton = Branch.objects.create(name='Clifton')
        self.dates = Product.objects.create(name='Ajwa dates', unit='kg', sales_price=Decimal('2400'))
        self.buyer = Contact.objects.create(name='Walk-in', is_customer=True)

    def post(self, path, **data):
        response = self.client_.post(f'/api/data/{path}/', data, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def held(self, branch):
        level = StockLevel.objects.filter(product=self.dates, branch=branch).first()
        return level.quantity if level else Decimal('0')

    def receive(self, quantity, branch=None):
        return self.post('stock/stockmove', product=self.dates.pk, kind='received', quantity=quantity,
                         branch=(branch or self.saddar).pk)

    def invoice(self, quantity, branch):
        bill = actions.create(self.ctx, Bill, customer=self.buyer, branch=branch)
        line = self.post('billing/billline', bill=bill.pk, product=self.dates.pk, quantity=quantity,
                         description=None, unit_price=None)  # what a form sends for a field left empty
        self.assertEqual(line['values']['description'], 'Ajwa dates')
        self.assertEqual(line['values']['unit_price'], '2400.00')
        return Bill.objects.get(pk=bill.pk)

    def test_an_item_without_a_code_is_given_one(self):
        self.assertEqual(self.dates.sku, f'ITEM-{self.dates.pk:04d}')
        nuts = self.post('catalog/product', name='Pistachio', type='goods', unit='kg')
        self.assertTrue(nuts['values']['sku'].startswith('ITEM-'))

    def test_what_comes_in_and_moves_between_branches_is_counted(self):
        self.receive('50')
        self.post('stock/stockmove', product=self.dates.pk, kind='transfer', quantity='20',
                  branch=self.saddar.pk, to_branch=self.clifton.pk)
        self.post('stock/stockmove', product=self.dates.pk, kind='damaged', quantity='1.5', branch=self.saddar.pk)
        self.assertEqual((self.held(self.saddar), self.held(self.clifton)), (Decimal('28.5'), Decimal('20')))
        shown = self.client_.get(f'/api/data/catalog/product/{self.dates.pk}/').json()
        self.assertEqual(Decimal(shown['values']['on_hand']), Decimal('48.5'))

    def test_posting_a_bill_takes_the_goods_off_and_cancelling_puts_them_back(self):
        self.receive('10', self.clifton)
        bill = self.invoice('2.5', self.clifton)
        self.assertEqual(self.held(self.clifton), Decimal('10'))  # a draft moves nothing
        actions.perform_transition(self.ctx, bill, 'post')
        self.assertEqual(self.held(self.clifton), Decimal('7.5'))
        # Someone's own note that happens to name the bill is not the bill's doing.
        self.post('stock/stockmove', product=self.dates.pk, kind='sold', quantity='1', branch=self.saddar.pk, note=bill.number)
        # Whoever posted a bill can't cancel it, so a second person does.
        partner = actions.Context(client_for('partner', superuser=True)[0])
        actions.perform_transition(partner, Bill.objects.get(pk=bill.pk), 'cancel', reason='The customer changed their mind')
        self.assertEqual(self.held(self.saddar), Decimal('-1'))
        self.assertEqual(self.held(self.clifton), Decimal('10'))

    def test_a_line_with_no_product_still_needs_a_description_and_a_price(self):
        bill = actions.create(self.ctx, Bill, customer=self.buyer)
        response = self.client_.post('/api/data/billing/billline/', {'bill': bill.pk, 'quantity': '1'}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()), {'description', 'unit_price'})
        self.assertFalse(BillLine.objects.exists())

    def test_levels_cannot_be_typed_by_anyone(self):
        response = self.client_.post('/api/data/stock/stocklevel/', {}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_a_role_without_the_grant_cannot_move_stock(self):
        _, seller = client_for('seller', 'Salesperson')
        response = seller.post('/api/data/stock/stockmove/', {'product': self.dates.pk, 'quantity': '5'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(seller.get('/api/data/stock/stocklevel/').status_code, 200)
        _, clerk = client_for('clerk', 'Clerk')
        self.assertEqual(clerk.get('/api/data/stock/stocklevel/').status_code, 404)

    def test_an_entry_is_never_edited(self):
        move = self.receive('5')
        response = self.client_.patch(f'/api/data/stock/stockmove/{move["id"]}/', {'quantity': '9'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.held(self.saddar), Decimal('5'))
