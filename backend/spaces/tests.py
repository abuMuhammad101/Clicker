import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from catalog.models import Product
from core.models import Contact
from foundation.packs import forget
from foundation.roles import seed_roles
from foundation.test_packs import client_for
from stock.models import StockLevel

from .models import Booking, Space

TODAY = datetime.date(2026, 12, 29)


class SpacesTests(TestCase):
    def setUp(self):
        forget()
        self.addCleanup(forget)
        self.addCleanup(seed_roles)
        patcher = mock.patch('foundation.computed.today', return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.owner, self.client_ = client_for('owner', 'Manager')
        self.ali = Contact.objects.create(name='Ali', is_customer=True)
        self.sana = Contact.objects.create(name='Sana', is_customer=True)

    def set_up(self, **data):
        response = self.client_.post('/api/workspace/', {'name': 'Kernel & Co', **data}, format='json')
        self.assertEqual(response.status_code, 201, response.content)

    def post(self, path, expect=201, client=None, **data):
        response = (client or self.client_).post(f'/api/data/{path}/', data, format='json')
        self.assertEqual(response.status_code, expect, response.content)
        return response.json()

    def space(self, **values):
        return self.post('spaces/space', **{'name': 'Bay 1', 'capacity': '40', 'unit': 'pallets', **values})['id']

    def book(self, space, customer=None, expect=201, **values):
        data = {'space': space, 'customer': (customer or self.ali).pk, 'from_date': '2026-12-01', **values}
        return self.post('spaces/booking', expect=expect, **data)

    def test_a_space_is_never_given_out_beyond_its_size(self):
        self.set_up(pack='spaces')
        bay = self.space()
        self.book(bay, size='30')
        refused = self.book(bay, self.sana, size='11', from_date='2027-03-01', expect=409)
        self.assertEqual(refused['detail'], 'Bay 1 has 10 pallets free for those dates.')
        self.assertEqual(Booking.objects.count(), 1)
        self.book(bay, self.sana, size='10')
        record = self.client_.get(f'/api/data/spaces/space/{bay}/').json()
        self.assertEqual((Decimal(record['values']['occupied']), Decimal(record['values']['free'])), (Decimal('40'), Decimal('0')))

    def test_bookings_that_do_not_meet_share_the_room(self):
        self.set_up(pack='spaces')
        room = self.space(name='Room', capacity='1', unit='')
        self.book(room, to_date='2026-12-31')
        self.book(room, self.sana, from_date='2027-01-01')
        self.book(room, self.sana, from_date='2026-11-01', to_date='2026-11-30')
        self.book(room, self.sana, from_date='2026-12-31', expect=409)

    def test_the_size_cannot_drop_below_what_is_booked(self):
        self.set_up(pack='spaces')
        bay = self.space()
        self.book(bay, size='30')
        response = self.client_.patch(f'/api/data/spaces/space/{bay}/', {'capacity': '20'}, format='json')
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Space.objects.get().capacity, Decimal('40'))

    def test_billing_is_offered_only_where_recurring_runs(self):
        self.set_up(pack='spaces')
        self.assertNotIn('subscription', self.client_.get('/api/schema/spaces/booking/').json()['fields'])
        self.assertIn('subscription', self.book(self.space(), subscription=1, expect=400))
        self.client_.patch('/api/workspace/', {'also': ['recurring']}, format='json')
        self.assertIn('subscription', self.client_.get('/api/schema/spaces/booking/').json()['fields'])

    def test_a_customers_goods_are_counted_apart_and_never_sold(self):
        self.set_up(pack='spaces')
        rice = Product.objects.create(name='Rice', unit='kg')

        def move(kind, quantity, expect=201, **values):
            return self.post('stock/stockmove', expect=expect, product=rice.pk, kind=kind, quantity=quantity, **values)

        move('received', '5')
        move('received', '100', owner=self.ali.pk)
        move('released', '40', owner=self.ali.pk)
        levels = {level.owner_id: level.quantity for level in StockLevel.objects.all()}
        self.assertEqual(levels, {None: Decimal('5'), self.ali.pk: Decimal('60')})
        record = self.client_.get(f'/api/data/catalog/product/{rice.pk}/').json()
        self.assertEqual(Decimal(record['values']['on_hand']), Decimal('5'))
        self.assertIn('60', move('released', '61', expect=409, owner=self.ali.pk)['detail'])
        move('sold', '1', expect=400, owner=self.ali.pk)
        move('released', '1', expect=400)

    def test_a_shop_without_spaces_is_not_asked_whose_goods_they_are(self):
        self.set_up(pack='trading')
        fields = self.client_.get('/api/schema/stock/stockmove/').json()['fields']
        self.assertNotIn('owner', fields)

    def test_accounts_can_look_but_not_book(self):
        self.set_up(pack='spaces')
        bay = self.space()
        _, accounts = client_for('accounts', 'Accounts')
        self.assertEqual(accounts.get('/api/data/spaces/booking/').status_code, 200)
        self.post('spaces/booking', expect=403, client=accounts, space=bay, customer=self.ali.pk)
