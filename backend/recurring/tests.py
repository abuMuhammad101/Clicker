import datetime
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from billing.models import Bill
from core.models import Contact
from foundation.roles import MANAGER
from foundation.test_roles import member_of

from .dates import period_start
from .models import Plan, Reading, Run, RunItem, Subscription

D = datetime.date
API = '/api/data/recurring/'


class PeriodTests(TestCase):
    def test_a_month_end_start_does_not_drift(self):
        starts = [period_start(D(2026, 1, 31), 'monthly', i) for i in range(3)]
        self.assertEqual(starts, [D(2026, 1, 31), D(2026, 2, 28), D(2026, 3, 31)])

    def test_the_other_frequencies(self):
        self.assertEqual(period_start(D(2026, 1, 1), 'weekly', 2), D(2026, 1, 15))
        self.assertEqual(period_start(D(2026, 11, 15), 'quarterly', 1), D(2027, 2, 15))
        self.assertEqual(period_start(D(2024, 2, 29), 'yearly', 1), D(2025, 2, 28))


class RecurringTests(TestCase):
    def setUp(self):
        patcher = mock.patch('django.utils.timezone.localdate', return_value=D(2026, 3, 1))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.manager, self.manager_client = member_of(MANAGER, 'manager')
        self.officer, self.officer_client = member_of('Billing officer', 'officer')
        self.cashier, self.cashier_client = member_of('Cashier', 'cashier')
        self.customer = Contact.objects.create(name='Acme (test)', type='company', is_customer=True)

    def post(self, path, data=None, client=None, expect=201):
        response = (client or self.officer_client).post(API + path, data or {}, format='json')
        self.assertEqual(response.status_code, expect, response.content)
        return response.json()

    def plan(self, **values):
        return self.post('plan/', {'name': 'Storage', 'price': '100.00', **values})['id']

    def subscribe(self, plan, **values):
        data = {'customer': self.customer.pk, 'plan': plan, 'first_bill_on': '2026-01-01', **values}
        return Subscription.objects.get(pk=self.post('subscription/', data)['id'])

    def run_up_to(self, date, expect=200):
        run = self.post('run/', {'issue_date': date})['id']
        body = self.post(f'run/{run}/transitions/generate/', expect=expect)
        return Run.objects.get(pk=run), body

    def amounts(self):
        return [bill.amount_total for bill in Bill.objects.order_by('pk')]

    def test_every_period_due_is_billed_once(self):
        subscription = self.subscribe(self.plan())
        self.assertEqual(subscription.next_bill_on, D(2026, 1, 1))
        self.run_up_to('2026-02-15')
        self.assertEqual(self.amounts(), [Decimal('100.00')] * 2)
        subscription.refresh_from_db()
        self.assertEqual(subscription.next_bill_on, D(2026, 3, 1))
        run, body = self.run_up_to('2026-02-28', expect=409)
        self.assertIn('Nothing is due', body['detail'])
        self.assertEqual(Bill.objects.count(), 2)

    def test_quantity_is_charged_only_when_the_plan_says_so(self):
        self.subscribe(self.plan(basis='flat'), quantity='40')
        self.subscribe(self.plan(basis='quantity', unit='pallet'), quantity='40')
        self.run_up_to('2026-01-01')
        self.assertEqual(self.amounts(), [Decimal('100.00'), Decimal('4000.00')])

    def test_use_is_charged_between_readings_and_waits_without_one(self):
        subscription = self.subscribe(self.plan(basis='reading', price='2.00', unit='kWh'), opening_reading='500')
        run, body = self.run_up_to('2026-01-31', expect=409)
        self.assertIn('new reading', body['detail'])
        self.post('reading/', {'subscription': subscription.pk, 'read_on': '2026-01-30', 'value': '650'})
        self.run_up_to('2026-02-15')
        self.post('reading/', {'subscription': subscription.pk, 'read_on': '2026-02-27', 'value': '660'})
        self.run_up_to('2026-03-02')
        self.assertEqual(self.amounts(), [Decimal('300.00'), Decimal('20.00')])

    def test_a_reading_cannot_go_backwards_or_change_once_billed(self):
        subscription = self.subscribe(self.plan(basis='reading'), opening_reading='500')
        data = {'subscription': subscription.pk, 'read_on': '2026-01-01', 'value': '400'}
        self.assertIn('value', self.post('reading/', data, expect=400))
        reading = self.post('reading/', {**data, 'value': '600'})['id']
        self.run_up_to('2026-01-02')
        response = self.officer_client.patch(f'{API}reading/{reading}/', {'value': '900'}, format='json')
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Reading.objects.get(pk=reading).value, Decimal('600'))

    def test_billed_terms_cannot_change(self):
        plan = self.plan()
        subscription = self.subscribe(plan)
        self.run_up_to('2026-01-01')
        for path, data in [(f'subscription/{subscription.pk}/', {'first_bill_on': '2025-01-01'}), (f'plan/{plan}/', {'frequency': 'weekly'})]:
            response = self.officer_client.patch(API + path, data, format='json')
            self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(Plan.objects.get(pk=plan).frequency, 'monthly')

    def test_a_pause_is_not_billed_afterwards(self):
        subscription = self.subscribe(self.plan())
        self.post(f'subscription/{subscription.pk}/transitions/pause/', expect=200)
        self.run_up_to('2026-02-15', expect=409)
        self.post(f'subscription/{subscription.pk}/transitions/resume/', expect=200)
        subscription.refresh_from_db()
        self.assertEqual(subscription.next_bill_on, D(2026, 3, 1))

    def test_posting_the_run_posts_its_invoices(self):
        self.subscribe(self.plan())
        run, _ = self.run_up_to('2026-01-01')
        self.post(f'run/{run.pk}/transitions/post_all/', expect=200)
        self.assertEqual(Bill.objects.get().state, 'posted')

    def test_a_cashier_reads_but_cannot_change_or_bill(self):
        plan = self.plan()
        self.subscribe(plan)
        self.post('plan/', {'name': 'Mine', 'price': '1.00'}, client=self.cashier_client, expect=403)
        self.assertEqual(self.cashier_client.get(f'{API}run/').status_code, 404)
        self.assertEqual(self.cashier_client.get(f'{API}subscription/').status_code, 200)
        self.assertEqual(RunItem.objects.count(), 0)

    def test_the_next_invoice_date_is_shown(self):
        schema = self.officer_client.get('/api/schema/recurring/subscription/').json()
        self.assertTrue(schema['fields']['next_bill_on']['read_only'])

    def test_server_owned_fields_are_refused(self):
        data = {'customer': self.customer.pk, 'plan': self.plan(), 'next_bill_on': '2030-01-01'}
        self.assertIn('next_bill_on', self.post('subscription/', data, expect=400))
