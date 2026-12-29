"""The printable invoice: complete or not offered, and nothing internal on it."""
from django.test import TestCase

from foundation.test_roles import member_of

from .testing import BILLS, BillingWorld


class DocumentTests(BillingWorld, TestCase):
    def setUp(self):
        self.build_world()
        self.buyer = self.customer(city='Karachi', tax_id='1234567-8')
        self.bill = self.make_bill(self.buyer, '1000.00')
        self.url = f'{BILLS}{self.bill.pk}/document/'

    def test_a_posted_bill_prints_with_its_lines_and_totals(self):
        body = self.officer_client.get(self.url).json()
        self.assertEqual((body['title'], body['not_final']), ('Invoice', None))
        self.assertEqual(body['to']['name'], self.buyer.name)
        self.assertEqual([line['value'] for line in body['to']['lines']], ['Karachi', '1234567-8'])
        self.assertEqual([c['name'] for c in body['columns']], ['description', 'quantity', 'unit_price', 'amount'])
        self.assertEqual(body['rows'][0]['amount'], '1000.00')
        self.assertEqual(body['note'], 'This is not a sales tax invoice.')
        self.assertEqual([(t['label'], t['value']) for t in body['totals']], [('Total', '1000.00'), ('Balance due', '1000.00')])

    def test_a_part_payment_shows_and_the_balance_falls(self):
        self.make_payment(self.buyer, '250.00', 'REF-1')
        totals = {t['label']: t['value'] for t in self.officer_client.get(self.url).json()['totals']}
        self.assertEqual(totals, {'Total': '1000.00', 'Paid': '250.00', 'Balance due': '750.00'})

    def test_a_draft_says_so(self):
        draft = self.make_bill(self.buyer, '10.00', post=False)
        self.assertEqual(self.officer_client.get(f'{BILLS}{draft.pk}/document/').json()['not_final'], 'Draft')

    def test_internal_notes_are_never_on_it(self):
        draft = self.make_bill(self.buyer, '10.00', post=False)
        self.officer_client.patch(f'{BILLS}{draft.pk}/', {'notes': 'Not approved: trucking'}, format='json')
        self.assertNotIn('Not approved', self.officer_client.get(f'{BILLS}{draft.pk}/document/').content.decode())

    def test_someone_who_cannot_see_the_bill_gets_404(self):
        _, clerk = member_of('Clerk', 'clerk')
        self.assertEqual(clerk.get(self.url).status_code, 404)
        # A recovery officer sees only the customers whose case they own.
        self.assertEqual(self.recovery_client.get(self.url).status_code, 404)

    def test_the_schema_offers_it_only_where_it_is_declared(self):
        self.assertEqual(self.officer_client.get('/api/schema/billing/bill/').json()['document'], {'title': 'Invoice'})
        self.assertIsNone(self.officer_client.get('/api/schema/billing/payment/').json()['document'])
        self.assertEqual(self.officer_client.get('/api/data/billing/payment/1/document/').status_code, 404)

    def test_no_document_without_every_line_column(self):
        from django.contrib.auth.models import Permission

        lines = Permission.objects.get(codename='view_billline')
        self.officer.groups.first().permissions.remove(lines)
        self.assertIsNone(self.officer_client.get('/api/schema/billing/bill/').json()['document'])
        self.assertEqual(self.officer_client.get(self.url).status_code, 404)
