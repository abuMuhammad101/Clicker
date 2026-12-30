"""What a record was made from and led to, and what a reader may not learn from it."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIClient

from billing.models import Adjustment, Bill, Payment, PaymentAllocation
from core.models import Contact


def client_for(user):
    client = APIClient()
    client.force_login(user)
    return client


class ChainTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.boss = client_for(users.create_superuser('boss', 'boss@example.com', 'x-test-only-1'))
        customer = Contact.objects.create(name='Acme', type='company', is_customer=True)
        self.bill = Bill.objects.create(customer=customer, number='BILL-1')
        self.payment = Payment.objects.create(customer=customer, number='PAY-1', amount=Decimal('100'))
        self.allocation = PaymentAllocation.objects.create(payment=self.payment, bill=self.bill, amount=Decimal('100'))

    def steps(self, client, model, pk):
        response = client.get(f'/api/data/billing/{model}/{pk}/chain/')
        self.assertEqual(response.status_code, 200, response.content)
        return [([r['label'] for r in s['records']], s.get('current', False)) for s in response.json()['steps']]

    def test_it_reads_the_same_from_either_end(self):
        self.assertEqual(self.steps(self.boss, 'bill', self.bill.pk), [(['BILL-1'], True), (['PAY-1'], False)])
        self.assertEqual(self.steps(self.boss, 'payment', self.payment.pk), [(['BILL-1'], False), (['PAY-1'], True)])

    def test_a_reversed_allocation_no_longer_links(self):
        PaymentAllocation.objects.filter(pk=self.allocation.pk).update(reversed=True)
        self.assertEqual(self.steps(self.boss, 'bill', self.bill.pk), [])

    def reader(self, *codenames):
        user = get_user_model().objects.create_user('reader', password='x-test-only-1')
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
        return client_for(user)

    def test_records_the_reader_cannot_see_are_not_named(self):
        self.assertEqual(self.steps(self.reader('view_bill'), 'bill', self.bill.pk), [])

    def test_a_record_the_reader_cannot_see_is_not_found(self):
        response = self.reader('view_payment').get(f'/api/data/billing/bill/{self.bill.pk}/chain/')
        self.assertEqual(response.status_code, 404)

    def test_signing_in_is_required(self):
        response = APIClient().get(f'/api/data/billing/bill/{self.bill.pk}/chain/')
        self.assertIn(response.status_code, (401, 403))
