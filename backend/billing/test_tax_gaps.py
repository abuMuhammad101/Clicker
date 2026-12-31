"""Credit notes' tax, tax on invoices Clicker drafts itself, and reporting goods invoices to FBR."""
from decimal import Decimal
from unittest import mock

from django.db import DatabaseError, transaction
from django.test import TestCase, override_settings

from catalog.models import Product
from clearance.testing import ClearanceWorld
from core.models import Business, Contact, TaxRate
from foundation.roles import MANAGER
from foundation.test_roles import member_of

from . import fbr
from .models import Adjustment, Bill
from .testing import ADJUSTMENTS, BILLS, LINES, BillingWorld


class CreditNoteTests(BillingWorld, TestCase):
    def setUp(self):
        self.build_world()
        self.buyer = self.customer(name='Buyer', tax_id='1234567-8', city='Karachi')
        self.rate = TaxRate.objects.create(name='15%', percent=Decimal('15'))
        Business.objects.create(address='1 Road', sales_tax_number='S1')

    def bill(self, issue='2026-08-01'):
        bill = self.make_bill(self.buyer, post=False, issue=issue)
        bill.lines.update(tax_rate=self.rate, tax_percent=15, tax_code='1')
        line = bill.lines.get()
        self.officer_client.patch(f'{LINES}{line.pk}/', {'quantity': '1'}, format='json')
        self.assertEqual(self.officer_client.post(f'{BILLS}{bill.pk}/transitions/post/').status_code, 200)
        return Bill.objects.get(pk=bill.pk)

    def approve(self, bill, amount, kind='credit'):
        adjustment = self.make_adjustment(bill, amount, kind=kind)
        response = self.transition(self.manager_client, ADJUSTMENTS, adjustment, 'approve')
        self.assertEqual(response.status_code, 200, response.content)
        adjustment.refresh_from_db()
        return adjustment

    def test_a_credit_takes_back_its_share_of_the_tax_and_the_shares_add_up(self):
        bill = self.bill()
        self.assertEqual(bill.amount_total, Decimal('1150.00'))
        first = self.approve(bill, '575.00')
        second = self.approve(bill, '575.00')
        self.assertEqual((first.noted['tax'], first.noted['value']), ('75.00', '500.00'))
        self.assertEqual((second.noted['revised_tax'], second.noted['revised_value']), ('0.00', '0.00'))

    def test_after_180_days_the_balance_falls_but_the_tax_stays(self):
        note = self.approve(self.bill(issue='2026-01-01'), '115.00')
        self.assertEqual(note.noted['tax'], '0.00')

    def test_a_write_off_never_takes_tax_back(self):
        self.assertEqual(self.approve(self.bill(), '115.00', kind='write_off').noted['tax'], '0.00')

    def test_the_note_prints_what_rule_23_asks_and_is_then_final(self):
        bill = self.bill()
        note = self.approve(bill, '115.00')
        sheet = self.manager_client.get(f'{ADJUSTMENTS}{note.pk}/document/').json()
        self.assertEqual(sheet['title'], 'Credit note')
        labels = [f['label'] for f in sheet['facts']] + [t['label'] for t in sheet['totals']]
        for label in ('Original invoice', 'Invoice date', 'Original sales tax', 'Difference in sales tax', 'Revised sales tax'):
            self.assertIn(label, labels)
        self.assertIn('seal', sheet['signature'])
        self.assertIn('Disputed', sheet['note'])
        with self.assertRaises(DatabaseError), transaction.atomic():
            Adjustment.objects.filter(pk=note.pk).update(noted={'tax': '1.00'})


@override_settings(CLICKER_FBR_TOKEN='test-token', CLICKER_FBR_SANDBOX=True)
class FbrTests(BillingWorld, TestCase):
    def setUp(self):
        self.build_world()
        self.buyer = self.customer(name='Shop', city='Karachi', street='2 Lane', state='Sindh')
        rate = TaxRate.objects.create(name='Goods 18%', percent=Decimal('18'), kind='goods')
        Business.objects.create(address='1 Road', city='Karachi', tax_number='1234567-8', sales_tax_number='S1', province='sindh')
        self.product = Product.objects.create(name='Dates', unit='kg', sales_price=Decimal('100'), tax_rate=rate, tax_code='0804.1090')

    def draft(self):
        bill_id = self.officer_client.post(BILLS, {'customer': self.buyer.pk, 'issue_date': '2026-08-01'}, format='json').json()['id']
        line = {'bill': bill_id, 'product': self.product.pk, 'description': 'Dates', 'quantity': '2', 'unit_price': '100'}
        response = self.manager_client.post(LINES, line, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        return Bill.objects.get(pk=bill_id)

    def post(self, bill, answer):
        with mock.patch.object(fbr, '_call', side_effect=answer) as call, self.captureOnCommitCallbacks(execute=True):
            response = self.officer_client.post(f'{BILLS}{bill.pk}/transitions/post/')
        self.assertEqual(response.status_code, 200, response.content)
        bill.refresh_from_db()
        return call

    def sheet(self, bill):
        return self.officer_client.get(f'{BILLS}{bill.pk}/document/').json()

    def test_posting_reports_it_and_the_print_carries_fbrs_number_and_code(self):
        bill = self.draft()
        call = self.post(bill, [{'invoiceNumber': '1234567DI000', 'validationResponse': {'statusCode': '00'}}])
        path, body = call.call_args.args
        self.assertEqual(path, '/di_data/v1/di/postinvoicedata_sb')
        self.assertEqual((body['sellerNTNCNIC'], body['buyerRegistrationType'], body['scenarioId']), ('1234567', 'Unregistered', 'SN001'))
        self.assertEqual(
            (body['items'][0]['uoM'], body['items'][0]['rate'], body['items'][0]['salesTaxApplicable']), ('KG', '18%', 36.0)
        )
        self.assertEqual((body['buyerProvince'], body['buyerAddress'], body['items'][0]['hsCode']), ('Sindh', '2 Lane, Karachi', '0804.1090'))
        self.assertEqual(bill.fbr_number, '1234567DI000')
        sheet = self.sheet(bill)
        self.assertEqual((sheet['title'], sheet['stamp']['code']), ('Sales tax invoice', '1234567DI000'))
        refused = self.manager_client.post(f'{BILLS}{bill.pk}/transitions/cancel/', {'reason': 'x'}, format='json')
        self.assertContains(refused, 'reported to FBR', status_code=409)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Bill.objects.filter(pk=bill.pk).update(fbr_number='other')

    def test_a_refusal_leaves_it_posted_marked_offline_and_it_can_be_sent_again(self):
        bill = self.draft()
        self.post(bill, [{'validationResponse': {'statusCode': '01', 'error': 'HS code is wrong'}}])
        self.assertEqual((bill.state, bill.fbr_number), ('posted', ''))
        self.assertIn('HS code is wrong', bill.fbr_error)
        self.assertIn('within 24 hours', self.sheet(bill)['note'])
        with mock.patch.object(fbr, '_call', return_value={'invoiceNumber': 'N1', 'validationResponse': {'statusCode': '00'}}):
            again = self.officer_client.post(f'{BILLS}{bill.pk}/transitions/send_to_fbr/')
        self.assertEqual(again.status_code, 200, again.content)
        bill.refresh_from_db()
        self.assertEqual(bill.fbr_number, 'N1')

    def test_what_fbr_needs_is_asked_for_before_posting(self):
        self.buyer.state = ''
        self.buyer.save(update_fields=['state'])
        response = self.officer_client.post(f'{BILLS}{self.draft().pk}/transitions/post/')
        self.assertContains(response, 'province', status_code=response.status_code)
        self.assertNotEqual(response.status_code, 200)

    @override_settings(CLICKER_FBR_TOKEN='')
    def test_without_a_token_nothing_is_sent_and_it_is_not_a_tax_invoice(self):
        bill = self.draft()
        call = self.post(bill, [])
        call.assert_not_called()
        self.assertEqual(self.sheet(bill)['note'], 'This is not a sales tax invoice.')


class DraftedInvoiceTaxTests(TestCase):
    """Invoices Clicker writes itself carry the tax their source was given; with none given, none."""

    def test_a_recurring_charge_puts_its_tax_and_code_on_the_invoice(self):
        _, client = member_of(MANAGER, 'manager')
        customer = Contact.objects.create(name='Acme (test)', type='company', is_customer=True)
        rate = TaxRate.objects.create(name='15%', percent=Decimal('15'))
        api = '/api/data/recurring/'
        plan = client.post(api + 'plan/', {'name': 'Care', 'price': '100', 'tax_rate': rate.pk, 'tax_code': '8313'}, format='json').json()
        client.post(
            api + 'subscription/', {'customer': customer.pk, 'plan': plan['id'], 'first_bill_on': '2026-01-01'}, format='json'
        )
        run = client.post(api + 'run/', {'issue_date': '2026-01-01'}, format='json').json()
        self.assertEqual(client.post(f'{api}run/{run["id"]}/transitions/generate/').status_code, 200)
        line = Bill.objects.get().lines.get()
        self.assertEqual((line.tax_percent, line.tax_code, line.bill.amount_total), (Decimal('15'), '8313', Decimal('115.00')))


class JobInvoiceTaxTests(ClearanceWorld, TestCase):
    def test_the_fee_is_taxed_and_the_pass_through_costs_are_not(self):
        self.build_world()
        rate = TaxRate.objects.create(name='15%', percent=Decimal('15'))
        Business.objects.create(address='1 Road', service_tax_rate=rate, service_tax_code='9805')
        job = self.make_job(assigned=self.staff['agent'], fee='1000.00')
        self.make_disbursement(job, '500.00', approve_by=self.accounts_client)
        self.advance(job, 'released')
        self.assertEqual(self.move(self.coordinator_client, job, 'gate_out').status_code, 200)
        job.refresh_from_db()
        fee, cost = job.invoice.lines.order_by('pk')
        self.assertEqual((fee.tax_percent, fee.tax_code, cost.tax_percent), (Decimal('15'), '9805', Decimal('0')))
        self.assertEqual(job.invoice.amount_total, Decimal('1650.00'))
