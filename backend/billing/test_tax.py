"""Sales tax on an invoice, what a sales tax invoice must show, and the locks on posted documents."""
import datetime
from decimal import Decimal
from unittest import mock

from django.db import DatabaseError, transaction
from django.test import TestCase

from core.models import Business, TaxRate
from foundation.numbering import next_number

from .models import Bill, BillLine, Payment
from .testing import BILLS, LINES, BillingWorld


class TaxInvoiceTests(BillingWorld, TestCase):
    def setUp(self):
        self.build_world()
        self.buyer = self.customer(name='Buyer', tax_id='1234567-8', city='Karachi')
        self.rate = TaxRate.objects.create(name='Sales tax 15%', percent=Decimal('15'), kind='services')
        self.business = Business.objects.create(
            address='1 Main Road', city='Karachi', sales_tax_number='S1234567-8', bank_account_number='PK00TEST'
        )

    def draft(self, customer=None, rate=None, price='1000.00', code='9999'):
        customer = customer or self.buyer
        response = self.officer_client.post(BILLS, {'customer': customer.pk, 'issue_date': '2026-08-01'}, format='json')
        bill_id = response.json()['id']
        line = self.officer_client.post(
            LINES,
            {'bill': bill_id, 'description': 'Service', 'quantity': '1', 'unit_price': price,
             'tax_rate': (rate or self.rate).pk, 'tax_code': code},
            format='json',
        )
        self.assertEqual(line.status_code, 201, line.content)
        return Bill.objects.get(pk=bill_id)

    def post(self, bill):
        return self.officer_client.post(f'{BILLS}{bill.pk}/transitions/post/', format='json')

    def sheet(self, bill):
        response = self.officer_client.get(f'{BILLS}{bill.pk}/document/')
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_tax_is_added_to_the_price_to_the_paisa(self):
        bill = self.draft(price='333.33')
        self.assertEqual((bill.amount_tax, bill.amount_total), (Decimal('50.00'), Decimal('383.33')))

    def test_a_complete_one_prints_as_a_sales_tax_invoice_with_everything_rule_29_asks(self):
        bill = self.draft()
        self.assertEqual(self.post(bill).status_code, 200)
        sheet = self.sheet(bill)
        self.assertEqual((sheet['title'], sheet['note']), ('Sales tax invoice', ''))
        self.assertIn('Sales tax no. S1234567-8', sheet['from_lines'])
        self.assertEqual(sheet['pay_to'], ['PK00TEST'])
        self.assertIn('1234567-8', [line['value'] for line in sheet['to']['lines']])
        self.assertEqual([c['name'] for c in sheet['columns']][-4:], ['tax_code', 'tax_percent', 'tax', 'gross'])
        self.assertEqual([t['value'] for t in sheet['totals']][:3], ['1000.00', '150.00', '1150.00'])

    def test_posting_is_refused_while_something_it_must_show_is_missing(self):
        bill = self.draft(customer=self.customer(name='No number', city='Karachi'), code='')
        response = self.post(bill)
        self.assertNotEqual(response.status_code, 200)
        self.assertContains(response, 'CNIC', status_code=response.status_code)
        self.assertContains(response, 'service code', status_code=response.status_code)
        self.assertEqual(self.sheet(bill)['title'], 'Invoice')

    def test_taxed_goods_never_print_as_a_sales_tax_invoice(self):
        goods = TaxRate.objects.create(name='Goods 18%', percent=Decimal('18'), kind='goods')
        bill = self.draft(rate=goods)
        self.assertEqual(self.post(bill).status_code, 200)
        self.assertEqual(self.sheet(bill)['note'], 'This is not a sales tax invoice.')

    def test_a_posted_one_keeps_the_sender_and_the_rate_it_was_issued_with(self):
        bill = self.draft()
        self.post(bill)
        Business.objects.update(sales_tax_number='CHANGED')
        self.assertIn('Sales tax no. S1234567-8', self.sheet(bill)['from_lines'])
        self.rate.percent = Decimal('16')
        with self.assertRaisesMessage(Exception, 'already charge this rate'):
            self.rate.full_clean()

    def test_only_the_top_role_changes_the_business_details(self):
        url = f'/api/data/core/business/{self.business.pk}/'
        refused = self.officer_client.patch(url, {'bank_account_number': 'PK99'}, format='json')
        self.assertIn(refused.status_code, (403, 404))
        self.assertEqual(self.manager_client.patch(url, {'bank_account_number': 'PK99'}, format='json').status_code, 200)

    def test_the_database_refuses_to_rewrite_a_posted_invoice(self):
        bill = self.draft()
        self.post(bill)
        self.make_payment(self.buyer, '100.00', 'ref-1')
        line = BillLine.objects.filter(bill=bill)
        for change in (
            lambda: Bill.objects.filter(pk=bill.pk).update(amount_total=1),
            lambda: Bill.objects.filter(pk=bill.pk).update(state='draft'),
            lambda: line.update(unit_price=1),
            lambda: line.delete(),
            lambda: Payment.objects.update(amount=1),
            lambda: Payment.objects.all().delete(),
        ):
            with self.assertRaises(DatabaseError), transaction.atomic():
                change()


class FinancialYearTests(BillingWorld, TestCase):
    def number_on(self, date):
        with mock.patch('django.utils.timezone.localdate', return_value=date), transaction.atomic():
            return next_number(Bill)

    def test_numbers_run_july_to_june(self):
        self.build_world()
        june, july = datetime.date(2027, 6, 30), datetime.date(2027, 7, 1)
        self.assertEqual(self.number_on(june), 'BILL-2627-00001')
        self.assertEqual(self.number_on(datetime.date(2026, 7, 1)), 'BILL-2627-00002')
        self.assertEqual(self.number_on(july), 'BILL-2728-00001')
